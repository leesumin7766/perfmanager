"""간단 시나리오: 만든 .jmx의 내용, 입력 검사, 가짜 도구로 시작부터 저장까지."""

from xml.etree import ElementTree as ET

import pytest

from perfmanager.jobs.simple_plan import split_url, write_k6_plan, write_plan
from test_load_api import _project, _start, _wait_done, env, files  # noqa: F401 - fixture

URL = "https://10.0.0.1:9000/siiru/index.do?a=1&b=<2>"


def _value(root, name):
    return next(item.text for item in root.iter() if item.get("name") == name)


def test_plan_has_what_was_asked(tmp_path):
    path = tmp_path / "scenario.jmx"
    write_plan(path, url=URL, users=30, duration_sec=120, think_sec=0.5)
    root = ET.parse(path).getroot()
    assert _value(root, "HTTPSampler.domain") == "10.0.0.1"
    assert _value(root, "HTTPSampler.port") == "9000"
    assert _value(root, "HTTPSampler.protocol") == "https"
    assert _value(root, "HTTPSampler.path") == "/siiru/index.do?a=1&b=%3C2%3E"
    assert _value(root, "ThreadGroup.num_threads") == "30"
    assert _value(root, "ThreadGroup.duration") == "120"
    assert _value(root, "ThreadGroup.ramp_time") == "10"
    assert _value(root, "ActionProcessor.duration") == "500"
    assert root.find(".//HTTPSamplerProxy").get("testname") == "GET /siiru/index.do"  # 질의는 이름에 없다


def test_no_pause_when_zero(tmp_path):
    path = tmp_path / "scenario.jmx"
    write_plan(path, url="http://a.test", users=1, duration_sec=3, think_sec=0)
    root = ET.parse(path).getroot()
    assert root.find(".//TestAction") is None
    assert _value(root, "ThreadGroup.ramp_time") == "0"


@pytest.mark.parametrize("url, expected", [
    ("http://a.test", ("http", "a.test", 80, "/")),
    ("https://a.test/%ED%95%9C", ("https", "a.test", 443, "/%ED%95%9C")),
    ("http://a.test/한", ("http", "a.test", 80, "/%ED%95%9C")),
    ("http://[::1]:8080/x", ("http", "[::1]", 8080, "/x")),
])
def test_split_url(url, expected):
    assert split_url(url) == expected


@pytest.mark.parametrize("url", ["", "a.test", "ftp://a.test", "http://", "http://a.test:99999", "http://a b.test",
                                 "http://user:pw@a.test", "http://a.test/${__threadNum}", "http://" + "a" * 70 + ".test"])
def test_bad_url(url):
    with pytest.raises(ValueError):
        split_url(url)


def _job(files, **extra):  # noqa: F811
    return {"type": "load", "tool": "jmeter", "tool_path": files["jmeter"],
            "simple": {"url": "http://a.test:81/x", "users": 2, "duration_sec": 5, "think_sec": 1}, **extra}


def test_run_without_a_scenario_file(env, files, monkeypatch, temp_data_dir):  # noqa: F811
    from perfmanager.jobs import load as load_job
    monkeypatch.setattr(load_job, "find_java", lambda: "java")
    app, client, fakes, clock = env
    response = _start(client, _project(client), _job(files))
    assert response.status_code == 201, response.text
    run_id = response.json()["id"]
    info = _wait_done(client, run_id)
    assert info["job"]["simple"] == {"url": "http://a.test:81/x", "users": 2, "duration_sec": 5, "think_sec": 1.0,
                                     "method": "GET", "body_kind": None}  # 본문은 DB에 남지 않는다
    assert info["job"]["target_name"] == "a.test"
    assert (temp_data_dir / "runs" / str(run_id) / "scenario.jmx").is_file()


@pytest.mark.parametrize("change, message", [
    ({"script_path": "C:\\a.jmx"}, "하나를 입력하세요"),
    ({"simple": None}, "하나를 입력하세요"),
    ({"variables": {"A": "1"}}, "변수를 넣을 수 없습니다"),
    ({"simple": {"url": "http://u:secret-pw@a.test", "users": 1, "duration_sec": 5, "think_sec": 0}}, "비밀번호를 넣을 수 없습니다"),
    ({"simple": {"url": "http://a.test", "users": 1001, "duration_sec": 5, "think_sec": 0}}, ""),
])
def test_bad_simple_job(env, files, change, message):  # noqa: F811
    app, client, fakes, clock = env
    response = _start(client, _project(client), _job(files, **change))
    assert response.status_code == 422
    assert message in response.text
    assert "secret-pw" not in response.text


# ---- k6 간단 시나리오(사이클 7): JMeter와 같은 조건 ----

import json  # noqa: E402


def _k6_text(tmp_path, **kwargs):
    path = tmp_path / "scenario.js"
    args = {"url": URL, "users": 30, "duration_sec": 120, "think_sec": 0.5}
    args.update(kwargs)
    write_k6_plan(path, **args)
    return path.read_text(encoding="utf-8")


def test_k6_plan_has_what_was_asked(tmp_path):
    text = _k6_text(tmp_path)
    assert "'ramping-vus'" in text
    assert '{"duration": "10s", "target": 30}, {"duration": "110s", "target": 30}' in text  # 늘리는 10초, 그다음 유지
    assert json.dumps("https://10.0.0.1:9000/siiru/index.do?a=1&b=%3C2%3E") in text  # 주소는 JMeter와 같다
    assert json.dumps("GET /siiru/index.do") in text  # 요청 이름에는 질의가 없다
    assert "{ timeout: '30s'" in text  # 응답 제한 30초
    assert "http.expectedStatuses({ min: 200, max: 399 })" in text  # 400 이상과 연결 실패는 실패다
    assert "sleep(0.5);" in text  # 요청 뒤에 쉰다


def test_k6_no_pause_when_zero(tmp_path):
    assert "sleep(" not in _k6_text(tmp_path, think_sec=0)


def test_k6_values_are_json_quoted(tmp_path):
    # 따옴표, 역슬래시, 꺽쇠는 퍼센트 부호화되어 코드 안에서 문자열로만 남는다
    text = _k6_text(tmp_path, url='http://a.test/x"quoted\\back?q=<tag>')
    assert json.dumps("http://a.test/x%22quoted%5Cback?q=%3Ctag%3E") in text
    assert "</script>" not in text
    with pytest.raises(ValueError):  # 공백이 든 주소는 막는다
        _k6_text(tmp_path, url='http://a.test/x"); process.exit(1); //')


def test_k6_run_without_a_scenario_file(env, files, monkeypatch, temp_data_dir):  # noqa: F811
    app, client, fakes, clock = env
    job = {"type": "load", "tool": "k6", "tool_path": files["k6"],
           "simple": {"url": "http://a.test:81/x", "users": 2, "duration_sec": 5, "think_sec": 1}}
    response = _start(client, _project(client), job)
    assert response.status_code == 201, response.text
    run_id = response.json()["id"]
    info = _wait_done(client, run_id)
    assert info["job"]["simple"] == {"url": "http://a.test:81/x", "users": 2, "duration_sec": 5, "think_sec": 1.0,
                                     "method": "GET", "body_kind": None}  # 본문은 DB에 남지 않는다
    assert (temp_data_dir / "runs" / str(run_id) / "scenario.js").is_file()
    assert not (temp_data_dir / "runs" / str(run_id) / "scenario.jmx").exists()


def test_k6_without_ramp_starts_at_full_users(tmp_path):
    text = _k6_text(tmp_path, duration_sec=4, users=7)  # 시험 시간 5초 미만이면 늘릴 시간이 없다
    assert "startVUs: 7," in text
    assert '{"duration": "4s", "target": 7}' in text


def test_k6_with_ramp_starts_at_zero(tmp_path):
    assert "startVUs: 0," in _k6_text(tmp_path)


def test_k6_omits_default_ports_and_keeps_other_ports(tmp_path):
    assert '"http://a.test/x"' in _k6_text(tmp_path, url="http://a.test:80/x")
    assert '"https://a.test/x"' in _k6_text(tmp_path, url="https://a.test:443/x")
    assert '"https://a.test:8443/x"' in _k6_text(tmp_path, url="https://a.test:8443/x")
