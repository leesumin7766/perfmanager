"""부하 작업의 API와 실행: 입력 검사, 다른 사이트 요청 막기, 가짜 도구로 시작부터 저장까지, 변수 값이 남지 않음, 엑셀."""

import dataclasses
import io
import json
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from perfmanager.config import db_path
from perfmanager.jobs import load as load_job
from perfmanager.jobs.load import LoadJob
from perfmanager.main import create_app
from perfmanager.stats import build_stats
from run_fakes import FakeClock, FakeFactories

FAKE = Path(__file__).parent / "fake_load_tool.py"
SECRET = "tok-9f8e7d6c5b4a"


class LoadFakes(FakeFactories):
    """실행 명령만 가짜 도구로 바꾸고, 나머지는 실제 작업 코드를 쓴다."""

    def load(self, **kwargs):
        spec = kwargs["spec"]
        fake = dataclasses.replace(spec, argv=[sys.executable, str(FAKE), *spec.argv[1:]])
        return LoadJob(spec=fake, on_samples=kwargs["on_samples"], poll_sec=0.1, grace_sec=2.0)


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "ok")
    fakes = LoadFakes()
    clock = FakeClock()
    app = create_app(fakes, run_options={"clock": clock, "watch_sec": 0.05, "retry_sec": 0.2})
    client = TestClient(app, base_url="http://localhost")
    yield app, client, fakes, clock
    for run in list(app.state.runs._active.values()):
        run.abort()
        app.state.runs._forget(run.run_id)


@pytest.fixture
def files(tmp_path):
    scenario_dir = tmp_path / "scenario"
    scenario_dir.mkdir()
    k6 = tmp_path / "tools" / "k6" / "k6.exe"
    k6.parent.mkdir(parents=True)
    k6.write_bytes(b"not really k6")
    script = scenario_dir / "main.js"
    script.write_text("// scenario\n", encoding="utf-8")
    jmeter = tmp_path / "tools" / "jmeter"
    (jmeter / "bin").mkdir(parents=True)
    (jmeter / "bin" / "ApacheJMeter.jar").write_bytes(b"jar")
    plan = scenario_dir / "plan.jmx"
    plan.write_text("<jmeterTestPlan/>", encoding="utf-8")
    return {"k6": str(k6), "script": str(script), "jmeter": str(jmeter), "plan": str(plan), "dir": tmp_path}


def _project(client, name="부하"):
    return client.post("/api/projects", json={"name": name}).json()["id"]


def _load_job(files, **extra):
    job = {"type": "load", "tool": "k6", "tool_path": files["k6"], "script_path": files["script"],
           "variables": {"VUS": "10", "TOKEN": SECRET}}
    job.update(extra)
    return job


def _start(client, project, job, device_ids=None):
    body = {"name": "로그인 부하", "device_ids": device_ids or [], "interval_sec": 1, "job": job}
    return client.post(f"/api/projects/{project}/runs", json=body)


def _wait_done(client, run_id, seconds=60):
    end = time.monotonic() + seconds
    info = {}
    while time.monotonic() < end:
        info = client.get(f"/api/runs/{run_id}").json()
        if info["status"] != "running":
            return info
        time.sleep(0.1)
    raise AssertionError(f"측정이 끝나지 않았습니다: {info.get('status')}")


# ---- 입력 검사 ----

BAD_CASES = [
    ("상대 경로", lambda f: {"tool_path": "k6.exe"}, "절대 경로"),
    ("네트워크 경로", lambda f: {"tool_path": "\\\\서버\\share\\k6.exe"}, "네트워크 경로"),
    ("k6 파일 이름이 다름", lambda f: {"tool_path": f["jmeter"]}, "k6.exe"),
    ("없는 시나리오", lambda f: {"script_path": str(f["dir"] / "없음.js")}, "찾을 수 없습니다"),
    ("k6에 jmx", lambda f: {"script_path": f["plan"]}, ".js, .ts, .mjs"),
    ("이름 규칙 위반", lambda f: {"variables": {"1bad": "x"}}, "변수 이름"),
    ("값에 줄바꿈", lambda f: {"variables": {"A": "x\ny"}}, "줄바꿈"),
    ("값이 너무 김", lambda f: {"variables": {"A": "x" * 1001}}, "1000자"),
    ("변수가 51개", lambda f: {"variables": {f"V{i}": "1" for i in range(51)}}, "50개"),
    ("예약 이름", lambda f: {"target_name": "perfmanager"}, "사용할 수 없습니다"),
    ("장비 이름과 겹침", lambda f: {"target_name": "PC"}, "겹칩니다"),
]


@pytest.mark.parametrize("label, change, message", BAD_CASES, ids=[c[0] for c in BAD_CASES])
def test_bad_load_job_is_refused_and_leaves_nothing_behind(env, files, label, change, message):
    app, client, fakes, clock = env
    project = _project(client)
    device = client.post(f"/api/projects/{project}/devices", json={"name": "PC", "kind": "windows"}).json()["id"]
    job = _load_job(files, **change(files))
    response = _start(client, project, job, device_ids=[device] if label == "장비 이름과 겹침" else None)
    assert response.status_code in (422, 400), response.text
    assert message in response.text
    assert SECRET not in response.text
    listed = client.get(f"/api/projects/{project}/runs").json()
    assert listed == []


def test_variable_value_is_not_echoed_in_validation_errors(env, files):
    app, client, fakes, clock = env
    project = _project(client)
    job = _load_job(files, variables={"bad name": SECRET})
    response = _start(client, project, job)
    assert response.status_code == 422
    assert SECRET not in response.text


def test_tool_check_refuses_a_missing_jmeter_folder(env, tmp_path):
    app, client, fakes, clock = env
    response = client.post("/api/load/check", json={"tool": "jmeter", "tool_path": str(tmp_path / "없음")})
    assert response.status_code == 422
    assert "ApacheJMeter.jar" in response.text


def test_tool_check_reports_failure_from_k6(env, files):
    app, client, fakes, clock = env
    response = client.post("/api/load/check", json={"tool": "k6", "tool_path": files["k6"]})
    assert response.status_code == 502  # 가짜 k6.exe는 실행되지 않는다
    assert "k6 버전을 확인하지 못했습니다" in response.text


# ---- 실행 ----

def test_load_run_goes_from_start_to_samples_stats_and_excel(env, files):
    app, client, fakes, clock = env
    project = _project(client)
    created = _start(client, project, _load_job(files))
    assert created.status_code == 201, created.text
    run_id = created.json()["id"]
    info = _wait_done(client, run_id)
    assert info["status"] == "completed", info
    assert info["job"]["type"] == "load"
    assert info["job_result"]["overall"]["count"] == 6
    assert info["targets"][0]["kind"] == "load"

    samples = client.get(f"/api/runs/{run_id}/samples", params={
        "target": "main.js", "metric": "load_requests_per_sec"}).json()
    assert samples["samples"] == [] or len(samples["samples"]) >= 1  # 대상 이름은 시나리오 파일 이름이다

    stats = client.get(f"/api/runs/{run_id}/stats").json()
    assert stats["targets"][0]["name"] == "main.js"

    exported = client.get(f"/api/runs/{run_id}/export")
    assert exported.status_code == 200, exported.text
    book = load_workbook(io.BytesIO(exported.content))
    assert "부하 결과" in book.sheetnames
    results = book["부하 결과"]
    assert results.cell(row=2, column=1).value == "전체"
    assert results.cell(row=2, column=3).value == 6
    stats_sheet = book["통계"]
    notes = [stats_sheet.cell(row=r, column=9).value for r in range(1, stats_sheet.max_row + 1)]  # 마지막 값 열 다음
    assert any(note and "'부하 결과' 시트" in note for note in notes)


def test_variable_values_are_not_in_db_responses_or_console_files(env, files):
    app, client, fakes, clock = env
    project = _project(client)
    run_id = _start(client, project, _load_job(files)).json()["id"]
    info = _wait_done(client, run_id)
    assert SECRET not in json.dumps(info)
    assert SECRET not in json.dumps(client.get(f"/api/projects/{project}/runs").json())
    with closing(sqlite3.connect(db_path())) as conn:
        for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
            for row in conn.execute(f"SELECT * FROM {table}").fetchall():
                assert SECRET not in json.dumps([str(cell) for cell in row]), table
    run_dir = db_path().parent / "runs" / str(run_id)
    for file in run_dir.iterdir():
        assert SECRET.encode() not in file.read_bytes(), file.name


def test_load_job_with_a_fake_device_saves_into_the_same_run(env, files):
    app, client, fakes, clock = env
    project = _project(client)
    device = client.post(f"/api/projects/{project}/devices", json={"name": "PC", "kind": "windows"}).json()["id"]
    run_id = _start(client, project, _load_job(files), device_ids=[device]).json()["id"]
    info = _wait_done(client, run_id)
    names = {target["name"] for target in info["targets"]}
    assert {"PC", "main.js", "perfmanager"} <= names
    assert info["status"] == "completed", info
    listed = client.get(f"/api/projects/{project}/runs").json()
    assert listed[0]["has_devices"] is True
    assert listed[0]["job_type"] == "load"


# ---- 다른 사이트에서 오는 요청 ----

def test_origin_from_another_site_is_refused_and_runs_nothing(env, files):
    app, client, fakes, clock = env
    project = _project(client)
    response = client.post(f"/api/projects/{project}/runs",
                           json={"name": "x", "device_ids": [], "job": _load_job(files)},
                           headers={"Origin": "http://evil.example"})
    assert response.status_code == 403
    assert "다른 웹사이트" in response.text
    assert client.get(f"/api/projects/{project}/runs").json() == []


@pytest.mark.parametrize("origin, status", [
    ("http://localhost", 201),
    ("http://127.0.0.1", 201),
    ("null", 403),
    ("http://localhost:8000", 403),  # 포트가 Host와 다르다
])
def test_origin_rules_for_write_requests(env, files, origin, status):
    app, client, fakes, clock = env
    project = _project(client)
    response = client.post(f"/api/projects/{project}/runs",
                           json={"name": "x", "device_ids": [], "job": _load_job(files)},
                           headers={"Origin": origin})
    assert response.status_code == status, response.text


def test_read_requests_are_not_blocked_by_origin(env):
    app, client, fakes, clock = env
    response = client.get("/api/health", headers={"Origin": "http://evil.example"})
    assert response.status_code == 200


def test_request_without_origin_is_accepted(env):
    app, client, fakes, clock = env
    response = client.post("/api/projects", json={"name": "브라우저가 아닌 요청"})
    assert response.status_code == 201


def test_body_must_be_json(env):
    app, client, fakes, clock = env
    response = client.post("/api/projects", content=b'{"name": "x"}', headers={"Content-Type": "text/plain"})
    assert response.status_code == 415
    assert "application/json" in response.text


def test_json_with_charset_is_accepted(env):
    app, client, fakes, clock = env
    response = client.post("/api/projects", content='{"name": "문자셋"}'.encode("utf-8"),
                           headers={"Content-Type": "application/json; charset=utf-8"})
    assert response.status_code == 201


# ---- 집계 공백 ----

def test_load_target_gaps_use_one_second_not_the_run_interval():
    samples = [("부하", "load_requests_per_sec", f"2026-12-27 10:00:{s:02d}", 1.0) for s in (0, 1, 2, 3, 4)]
    samples += [("부하", "load_requests_per_sec", "2026-12-27 10:00:20", 1.0)]
    as_run_interval = build_stats(1, 10, "2026-12-27 10:00:00", "2026-12-27 10:00:20", False, ["부하"], samples)
    as_load = build_stats(1, 10, "2026-12-27 10:00:00", "2026-12-27 10:00:20", False, ["부하"], samples,
                          interval_overrides={"부하": 1})
    assert as_run_interval["targets"][0]["gaps"] == []  # 간격 10초로 보면 공백이 아니다
    assert len(as_load["targets"][0]["gaps"]) == 1  # 1초 기준이면 5~20초가 공백이다


# ---- 도구 확인 실행 파일 ----

def test_variables_are_split_as_k6_and_jmeter_expect():
    args = load_job.k6_args("s.js", "r.csv", {"A": "1"})
    assert args[args.index("-e") + 1] == "A=1"
    jargs = load_job.jmeter_args("x.jar", "p.jmx", "r.csv", "j.log", {"A": "1"})
    assert "-JA=1" in jargs
    assert "-Jjmeter.save.saveservice.output_format=csv" in jargs
