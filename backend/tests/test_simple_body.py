"""간단 시나리오의 본문(사이클 30): 본문은 그대로 전달되고, DB에 남지 않으며, 측정이 끝나면 JMeter 시나리오에서 지운다."""

import json
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from fastapi.testclient import TestClient

from perfmanager.jobs import load as load_job
from perfmanager.jobs.simple_plan import BODY_ENV, write_k6_plan, write_plan
from perfmanager.main import create_app
from run_fakes import FakeClock, FakeFactories

# 따옴표, 줄바꿈, 백틱, ${...}(JMeter 제외), 한글, XML 특수 문자, 역슬래시
TRICKY = 'He said "hi"\nline2 `tick` ${HOME} 한글 <a href="x">&amp;</a> \\ end'
JMETER_TRICKY = 'He said "hi"\nline2 `tick` 한글 <a href="x">&amp;</a> \\ end'
URL = "https://10.0.0.1:9000/api/items?a=1"


def _value(root, name):
    return next(item.text for item in root.iter() if item.get("name") == name)


def test_jmeter_post_body_is_sent_exactly(tmp_path):
    path = tmp_path / "scenario.jmx"
    write_plan(path, url=URL, users=1, duration_sec=5, think_sec=0, method="POST", body_kind="json", body=JMETER_TRICKY)
    root = ET.parse(path).getroot()
    assert _value(root, "HTTPSampler.method") == "POST"
    assert _value(root, "HTTPSampler.postBodyRaw") == "true"
    argument = root.find(".//elementProp[@elementType='HTTPArgument']/stringProp[@name='Argument.value']")
    assert argument.text == JMETER_TRICKY  # XML 이스케이프는 읽을 때 원래 값으로 돌아온다
    assert _value(root, "Header.value") == "application/json"
    assert root.find(".//HTTPSamplerProxy").get("testname") == "POST /api/items"  # 요청 이름에는 본문이 없다


def test_jmeter_form_content_type(tmp_path):
    path = tmp_path / "scenario.jmx"
    write_plan(path, url=URL, users=1, duration_sec=5, think_sec=0, method="POST", body_kind="form", body="a=1&b=%ED%95%9C")
    root = ET.parse(path).getroot()
    assert _value(root, "Header.value") == "application/x-www-form-urlencoded"


def test_k6_body_is_not_in_the_scenario_file(tmp_path):
    path = tmp_path / "scenario.js"
    write_k6_plan(path, url=URL, users=1, duration_sec=5, think_sec=0, method="POST", body_kind="json", body=TRICKY)
    text = path.read_text(encoding="utf-8")
    assert f"http.post({json.dumps(URL)}, __ENV.{BODY_ENV}, " in text
    assert "'Content-Type': \"application/json\"" in text
    assert TRICKY not in text and "tick" not in text  # 본문은 파일에 쓰지 않는다


def test_k6_get_has_no_body_call(tmp_path):
    path = tmp_path / "scenario.js"
    write_k6_plan(path, url=URL, users=1, duration_sec=5, think_sec=0)
    text = path.read_text(encoding="utf-8")
    assert "http.get(" in text and "http.post(" not in text


@pytest.fixture
def api(tmp_path):
    app = create_app(FakeFactories(), run_options={"clock": FakeClock(), "watch_sec": 0.05, "retry_sec": 0.2})
    yield TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    app.state.runs.shutdown()


SIMPLE = {"url": "http://a.test", "users": 1, "duration_sec": 5, "think_sec": 0}


@pytest.mark.parametrize("extra, message", [
    ({"body": "x"}, "GET 방식에는 본문을 넣을 수 없습니다."),
    ({"method": "POST"}, "POST 방식은 본문 종류와 본문이 필요합니다."),
    ({"method": "POST", "body_kind": "json", "body": "{bad json SECRET-BODY-7"}, "JSON 본문이 올바르지 않습니다."),
    ({"method": "POST", "body_kind": "form", "body": "x" * (32 * 1024 + 1)}, "본문은 32KB까지"),
])
def test_body_rules_are_checked_and_never_echoed(api, extra, message):
    from pydantic import ValidationError
    from perfmanager.main import korean_errors
    from perfmanager.schemas import SimplePlanIn
    with pytest.raises(ValidationError) as info:
        SimplePlanIn(**SIMPLE, **extra)
    shown = [(list(loc), text, kind) for loc, text, kind in korean_errors(info.value.errors())]
    assert any(message in text for _, text, _ in shown)
    # 응답에는 입력값을 싣지 않는다(main.py의 오류 응답과 같은 처리)
    assert "SECRET-BODY-7" not in json.dumps(shown, ensure_ascii=False)


def test_valid_post_body_is_accepted_by_schema():
    from perfmanager.schemas import SimplePlanIn
    model = SimplePlanIn(**SIMPLE, method="POST", body_kind="json", body='{"a": 1}')
    assert model.body == '{"a": 1}'


def test_prepare_keeps_body_out_of_the_stored_job_and_passes_it_to_k6(tmp_path, monkeypatch):
    monkeypatch.setattr(load_job, "validate_tool_path", lambda tool, path: Path(path))
    simple = dict(SIMPLE, method="POST", body_kind="json", body=TRICKY)
    spec, job_json = load_job.prepare("k6", str(tmp_path / "k6.exe"), None, {}, None, tmp_path, [], simple=simple)
    assert spec.env[BODY_ENV] == TRICKY  # 그대로 전달된다
    assert TRICKY not in job_json and "tick" not in job_json  # DB에 남지 않는다
    assert "body" not in json.loads(job_json)["simple"]
    assert json.loads(job_json)["simple"]["method"] == "POST"
    assert spec.scratch == ()  # k6는 파일에 본문을 쓰지 않으므로 지울 파일이 없다
    assert TRICKY not in (tmp_path / "scenario.js").read_text(encoding="utf-8")


def test_prepare_rejects_dollar_brace_in_jmeter_body(tmp_path, monkeypatch):
    monkeypatch.setattr(load_job, "validate_tool_path", lambda tool, path: Path(path))
    monkeypatch.setattr(load_job, "find_java", lambda: "java")
    simple = dict(SIMPLE, method="POST", body_kind="form", body="a=${HOME}")
    with pytest.raises(load_job.LoadError) as info:
        load_job.prepare("jmeter", str(tmp_path), None, {}, None, tmp_path, [], simple=simple)
    assert info.value.status == 422
    assert "${" in info.value.detail
    assert "HOME" not in info.value.detail


def test_prepare_marks_jmeter_scenario_for_removal(tmp_path, monkeypatch):
    monkeypatch.setattr(load_job, "validate_tool_path", lambda tool, path: Path(path))
    monkeypatch.setattr(load_job, "find_java", lambda: "java")
    simple = dict(SIMPLE, method="POST", body_kind="json", body=JMETER_TRICKY)
    spec, job_json = load_job.prepare("jmeter", str(tmp_path), None, {}, None, tmp_path, [], simple=simple)
    assert spec.scratch == (str(tmp_path / "scenario.jmx"),)
    assert JMETER_TRICKY not in job_json


def test_jmeter_scenario_is_deleted_when_the_run_ends(tmp_path):
    from perfmanager.jobs.load import LoadJob, LoadSpec
    scenario = tmp_path / "scenario.jmx"
    scenario.write_text("<body>SECRET-IN-FILE</body>", encoding="utf-8")
    spec = LoadSpec(tool="k6", target="t", argv=[sys.executable, "-c", "pass"], workdir=str(tmp_path),
                    result_path=str(tmp_path / "result.csv"), console_path=str(tmp_path / "console.log"),
                    scratch=(str(scenario),))
    job = LoadJob(spec=spec, on_samples=lambda *args: None, poll_sec=0.05, grace_sec=0)
    job.start()
    for _ in range(600):
        if job.finished:
            break
        __import__("time").sleep(0.05)
    assert job.finished
    assert not scenario.exists()


def test_condition_text_shows_post_and_body_kind_but_never_the_body():
    from perfmanager.export import simple_condition_text
    get = {"url": "http://a.test/x", "users": 5, "duration_sec": 60, "think_sec": 0.5, "method": "GET", "body_kind": None}
    assert simple_condition_text(get) == "http://a.test/x · 동시 접속자 5명 · 60초 · 요청 사이 0.5초 쉼"
    post = dict(get, method="POST", body_kind="json")
    assert simple_condition_text(post).startswith("POST http://a.test/x · JSON 본문 · ")
    form = dict(get, method="POST", body_kind="form", think_sec=1.0)
    assert simple_condition_text(form) == "POST http://a.test/x · 폼 본문 · 동시 접속자 5명 · 60초 · 요청 사이 1초 쉼"
    assert "SECRET" not in simple_condition_text(dict(post, body="SECRET-IN-BODY"))
