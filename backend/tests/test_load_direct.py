"""부하 작업을 HTTP 없이 직접 확인한다(소켓을 쓰지 않는다). 입력 검사, 실행 관리자, 다른 사이트 요청 막기, 엑셀, 마이그레이션.
test_load_api.py는 같은 동작을 HTTP로 확인한다. 이 PC의 소켓 오류 때문에 그쪽이 자주 실패할 수 있다."""

import dataclasses
import io
import json
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

import pytest
from openpyxl import load_workbook
from pydantic import ValidationError

from perfmanager import db, export, run_store
from perfmanager.config import db_path
from perfmanager.db import SCHEMA_VERSION, connect, init_db
from perfmanager.guard import OriginGuard, origin_allowed
from perfmanager.jobs import load as load_job
from perfmanager.jobs.load import LoadError, LoadJob
from perfmanager.runs import RunError, RunManager, get_run_info
from perfmanager.schemas import LoadJobIn, RunCreate
from run_fakes import FakeClock, FakeFactories
from schema_v0 import SCHEMA_V0

FAKE = Path(__file__).parent / "fake_load_tool.py"
SECRET = "tok-9f8e7d6c5b4a"


class LoadFakes(FakeFactories):
    def load(self, **kwargs):
        spec = kwargs["spec"]
        fake = dataclasses.replace(spec, argv=[sys.executable, str(FAKE), *spec.argv[1:]])
        return LoadJob(spec=fake, on_samples=kwargs["on_samples"], poll_sec=0.1, grace_sec=2.0)


@pytest.fixture
def files(tmp_path):
    scenario = tmp_path / "scenario"
    scenario.mkdir()
    k6 = tmp_path / "tools" / "k6" / "k6.exe"
    k6.parent.mkdir(parents=True)
    k6.write_bytes(b"not really k6")
    script = scenario / "main.js"
    script.write_text("// scenario\n", encoding="utf-8")
    jmeter = tmp_path / "tools" / "jmeter"
    (jmeter / "bin").mkdir(parents=True)
    (jmeter / "bin" / "ApacheJMeter.jar").write_bytes(b"jar")
    plan = scenario / "plan.jmx"
    plan.write_text("<jmeterTestPlan/>", encoding="utf-8")
    return {"k6": str(k6), "script": str(script), "jmeter": str(jmeter), "plan": str(plan), "dir": tmp_path}


@pytest.fixture(autouse=True)
def database(temp_data_dir):
    init_db()  # 서버가 시작할 때 하는 일이다(테스트의 임시 데이터 폴더에 만든다)


@pytest.fixture
def manager(monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "ok")
    mgr = RunManager(LoadFakes(), clock=FakeClock(), watch_sec=0.05, retry_sec=0.2)
    yield mgr
    for run in mgr.active_runs():
        run.abort()
        mgr._forget(run.run_id)


def _project(name="부하") -> int:
    with closing(connect()) as conn, conn:
        cursor = conn.execute("INSERT INTO projects (name, created_at) VALUES (?, '2026-12-27 10:00:00')", (name,))
        return cursor.lastrowid


def _device(project: int, name: str = "PC") -> int:
    with closing(connect()) as conn, conn:
        cursor = conn.execute(
            "INSERT INTO devices (project_id, name, kind, created_at) VALUES (?, ?, 'windows', '2026-12-27 10:00:00')",
            (project, name))
        return cursor.lastrowid


def _body(files, job_changes=None, device_ids=None, **extra) -> RunCreate:
    job = {"type": "load", "tool": "k6", "tool_path": files["k6"], "script_path": files["script"],
           "variables": {"VUS": "10", "TOKEN": SECRET}}
    job.update(job_changes or {})
    data = {"name": "로그인 부하", "device_ids": device_ids or [], "interval_sec": 1, "job": job}
    data.update(extra)
    return RunCreate(**data)


def _wait(manager, run_id, seconds=60):
    end = time.monotonic() + seconds
    info = {}
    while time.monotonic() < end:
        info = get_run_info(run_id, manager)
        if info["status"] != "running":
            return info
        time.sleep(0.1)
    raise AssertionError(f"측정이 끝나지 않았습니다: {info.get('status')}")


# ---- 입력 검사 (schemas와 load.prepare) ----

PATH_CASES = [
    ("상대 경로", lambda f: {"tool_path": "k6.exe"}, "절대 경로"),
    ("네트워크 경로", lambda f: {"tool_path": "\\\\서버\\share\\k6.exe"}, "네트워크 경로"),
    ("k6 파일 이름이 다름", lambda f: {"tool_path": f["jmeter"]}, "k6.exe"),
    ("없는 시나리오", lambda f: {"script_path": str(f["dir"] / "없음.js")}, "찾을 수 없습니다"),
    ("k6에 jmx", lambda f: {"script_path": f["plan"]}, ".js, .ts, .mjs"),
]


@pytest.mark.parametrize("label, change, message", PATH_CASES, ids=[c[0] for c in PATH_CASES])
def test_bad_paths_are_refused_before_anything_starts(files, label, change, message):
    values = {"tool": "k6", "tool_path": files["k6"], "script_path": files["script"], **change(files)}
    with pytest.raises(LoadError) as info:
        load_job.prepare(values["tool"], values["tool_path"], values["script_path"], {}, None, files["dir"], [])
    assert info.value.status == 422
    assert message in info.value.detail


@pytest.mark.parametrize("variables, message", [
    ({"1bad": "x"}, "변수 이름"),
    ({"A": "x\ny"}, "줄바꿈"),
    ({"A": "x" * 1001}, "1000자"),
    ({f"V{i}": "1" for i in range(51)}, "50개"),
])
def test_bad_variables_are_refused(files, variables, message):
    with pytest.raises(LoadError) as info:
        load_job.prepare("k6", files["k6"], files["script"], variables, None, files["dir"], [])
    assert message in info.value.detail
    assert "x\ny" not in info.value.detail


def test_variable_value_is_never_in_an_error_message(files):
    with pytest.raises(LoadError) as info:
        load_job.prepare("k6", files["k6"], files["script"], {"bad name": SECRET}, None, files["dir"], [])
    assert SECRET not in info.value.detail


def test_reserved_and_device_names_are_refused(files):
    with pytest.raises(LoadError) as reserved:
        load_job.prepare("k6", files["k6"], files["script"], {}, "perfmanager", files["dir"], [])
    assert "사용할 수 없습니다" in reserved.value.detail
    with pytest.raises(LoadError) as clash:
        load_job.prepare("k6", files["k6"], files["script"], {}, "PC", files["dir"], ["PC"])
    assert "겹칩니다" in clash.value.detail


def test_target_name_defaults_to_the_scenario_file_name(files, tmp_path):
    spec, job_json = load_job.prepare("k6", files["k6"], files["script"], {"VUS": "unique-value-x77"}, None,
                                      tmp_path, [])
    assert spec.target == "main.js"
    saved = json.loads(job_json)
    assert saved["variables"] == ["VUS"]  # 이름만 남는다
    assert "unique-value-x77" not in job_json


def test_schema_refuses_more_than_fifty_variables():
    with pytest.raises(ValidationError):
        LoadJobIn(type="load", tool="k6", tool_path="C:\\k6.exe", script_path="C:\\a.js",
                  variables={f"V{i}": "1" for i in range(51)})


def test_network_path_is_refused_before_touching_disk():
    with pytest.raises(LoadError) as info:
        load_job.validate_script_path("k6", "\\\\서버\\share\\main.js")
    assert "네트워크" in info.value.detail


def test_relative_script_is_refused():
    with pytest.raises(LoadError):
        load_job.validate_script_path("k6", "main.js")


# ---- 실행 관리자 ----

def test_load_run_goes_from_start_to_stored_samples_and_result(manager, files):
    project = _project()
    run = manager.start(project, _body(files))
    info = _wait(manager, run["id"])
    assert info["status"] == "completed", info
    assert info["job"]["type"] == "load"
    assert info["job_result"]["overall"]["count"] == 6
    assert info["targets"][0]["kind"] == "load"
    assert info["targets"][0]["name"] == "main.js"
    with closing(connect()) as conn:
        count = conn.execute("SELECT COUNT(*) FROM samples WHERE run_id = ? AND metric = 'load_requests_per_sec'",
                             (run["id"],)).fetchone()[0]
    assert count >= 1


def test_variable_values_are_not_stored_anywhere(manager, files):
    project = _project()
    info = _wait(manager, manager.start(project, _body(files))["id"])
    assert SECRET not in json.dumps(info)
    with closing(sqlite3.connect(db_path())) as conn:
        for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
            for row in conn.execute(f"SELECT * FROM {table}").fetchall():
                assert SECRET not in json.dumps([str(cell) for cell in row]), table
    run_dir = db_path().parent / "runs" / str(info["id"])
    for file in run_dir.iterdir():
        assert SECRET.encode() not in file.read_bytes(), file.name


def test_load_job_with_a_device_saves_into_the_same_run(manager, files):
    project = _project()
    device = _device(project)
    info = _wait(manager, manager.start(project, _body(files, device_ids=[device]))["id"])
    names = {target["name"] for target in info["targets"]}
    assert {"PC", "main.js", "perfmanager"} <= names
    assert info["status"] == "completed", info


def test_zero_requests_fail_the_run(manager, files, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "empty")
    info = _wait(manager, manager.start(_project(), _body(files))["id"])
    target = next(t for t in info["targets"] if t["kind"] == "load")
    assert target["status"] == "failed"
    assert target["error"] == "측정값이 없습니다."
    assert info["status"] == "failed"


def test_excel_has_the_load_result_sheet_and_the_p95_note(manager, files):
    run_id = manager.start(_project(), _body(files))["id"]
    _wait(manager, run_id)
    content, _name = export.build_workbook(run_id)
    book = load_workbook(io.BytesIO(content))
    assert "부하 결과" in book.sheetnames
    results = book["부하 결과"]
    assert results.cell(row=1, column=1).value == "구분"
    assert results.cell(row=2, column=1).value == "전체"
    assert results.cell(row=2, column=3).value == 6
    assert results.cell(row=2, column=4).value == 2  # 실패 수
    stats = book["통계"]
    notes = [stats.cell(row=r, column=9).value for r in range(1, stats.max_row + 1)]  # 마지막 값 열 다음
    assert any(note and "'부하 결과' 시트" in note for note in notes)


def test_second_load_run_is_refused_while_one_runs(manager, files, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "stall")
    project = _project()
    first = manager.start(project, _body(files))["id"]
    with pytest.raises(RunError) as info:
        manager.start(project, _body(files))
    assert info.value.status == 409
    manager.stop(first, force=True)


# ---- 다른 사이트에서 오는 요청 (ASGI 직접 호출) ----

def _run(coro):
    """미들웨어는 기다리는 곳이 없어 한 번에 끝난다. 이벤트 루프를 만들지 않으려고 직접 돌린다(Windows 소켓 쌍 회피)."""
    try:
        coro.send(None)
    except StopIteration as done:
        return done.value
    raise AssertionError("미들웨어가 기다리는 곳에서 멈췄습니다")


def _call(scope_headers, method="POST", path="/api/projects", body=b"{}"):
    sent = []
    seen = []

    async def app(scope, receive, send):
        seen.append(True)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": method, "path": path,
             "headers": [(k.encode(), v.encode()) for k, v in scope_headers]}
    _run(OriginGuard(app)(scope, receive, send))
    status = sent[0]["status"]
    return status, bool(seen)


JSON = ("content-type", "application/json")


@pytest.mark.parametrize("origin, expected", [
    ("http://localhost", 200),
    ("http://127.0.0.1", 200),
    ("null", 403),
    ("http://localhost:8000", 403),
    ("http://evil.example", 403),
    ("https://localhost", 403),
])
def test_origin_rules(origin, expected):
    status, reached = _call([("host", "localhost"), JSON, ("origin", origin)])
    assert status == expected
    assert reached == (expected == 200)


def test_refused_origin_does_not_reach_the_app():
    status, reached = _call([("host", "localhost"), JSON, ("origin", "http://evil.example")])
    assert status == 403 and reached is False


def test_read_requests_are_not_checked_for_origin():
    status, reached = _call([("host", "localhost"), ("origin", "http://evil.example")], method="GET", body=b"")
    assert status == 200 and reached


def test_no_origin_is_accepted():
    status, _ = _call([("host", "localhost"), JSON])
    assert status == 200


def test_body_must_be_json():
    status, reached = _call([("host", "localhost"), ("content-type", "text/plain"), ("content-length", "2")])
    assert status == 415 and reached is False


def test_json_with_charset_is_accepted():
    status, _ = _call([("host", "localhost"), ("content-type", "application/json; charset=utf-8"),
                       ("content-length", "2")])
    assert status == 200


def test_origin_host_port_comparison():
    assert origin_allowed("http://localhost:5173", "localhost:5173") is True
    assert origin_allowed("http://localhost:5173", "localhost:8000") is False
    assert origin_allowed("http://localhost", "localhost:80") is True


# ---- 판 번호 올리기: 0판과 1판 ----

def _v1_database(path: Path) -> None:
    init_db()
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("ALTER TABLE runs DROP COLUMN job_result")
        conn.execute("PRAGMA user_version = 1")
        conn.execute("INSERT INTO projects (id, name, created_at) VALUES (1, '옛 프로젝트', '2026-12-26 10:00:00')")
        conn.execute("INSERT INTO runs (id, project_id, name, interval_sec, status, started_at, ended_at, job)"
                     " VALUES (7, 1, '옛 측정', 1, 'completed', '2026-12-26 10:00:00', '2026-12-26 10:01:00', NULL)")
        conn.execute("INSERT INTO samples (run_id, time, target, metric, value)"
                     " VALUES (7, '2026-12-26 10:00:01', 'PC', 'cpu_percent', 12.5)")
        conn.commit()


def test_v1_database_moves_to_latest_with_backup_and_same_rows(temp_data_dir):
    path = db_path()
    path.unlink(missing_ok=True)  # 자동으로 만들어진 DB 대신 옛 판을 만든다
    path.parent.mkdir(parents=True, exist_ok=True)
    _v1_database(path)
    before = sqlite3.connect(path).execute("SELECT * FROM samples").fetchall()
    init_db()
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        columns = [row[1] for row in conn.execute("PRAGMA table_info(runs)")]
        assert "job_result" in columns
        assert conn.execute("SELECT name FROM projects WHERE id = 1").fetchone()[0] == "옛 프로젝트"
        assert conn.execute("SELECT * FROM samples").fetchall() == before
    assert path.with_name("perfmanager.v1.bak").exists()
    assert not path.with_name("perfmanager.v0.bak").exists()


def test_v0_database_moves_to_latest_and_gets_job_result(temp_data_dir):
    path = db_path()
    path.unlink(missing_ok=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript(SCHEMA_V0)
        conn.execute("INSERT INTO projects (id, name, created_at) VALUES (1, '아주 옛', '2026-12-25 10:00:00')")
        conn.commit()
    init_db()
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        assert "job_result" in [row[1] for row in conn.execute("PRAGMA table_info(runs)")]
    assert path.with_name("perfmanager.v0.bak").exists()
    assert not path.with_name("perfmanager.v1.bak").exists()


def test_new_database_is_latest_version_with_job_result(temp_data_dir):
    # 29단계: 새 DB는 최신 판(5판)이다. 11단계의 열(job_result)은 그대로 있다.
    init_db()
    with closing(sqlite3.connect(db_path())) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 5
        assert "job_result" in [row[1] for row in conn.execute("PRAGMA table_info(runs)")]


# ---- 보이는 변수, 변수 이름 문구, 값의 꼴 ----

def test_variable_name_message_is_the_agreed_sentence(files):
    with pytest.raises(LoadError) as info:
        load_job.prepare("k6", files["k6"], files["script"], {"1bad": "x"}, None, files["dir"], [])
    assert info.value.detail == "변수 이름은 영문이나 밑줄로 시작하고 영문, 숫자, 밑줄, 점만 쓸 수 있습니다."


def test_visible_variable_is_left_out_of_the_secrets_and_only_names_are_stored(files, tmp_path):
    spec, job_json = load_job.prepare("k6", files["k6"], files["script"],
                                      {"BASE_URL": "http://app.test/login", "TOKEN": SECRET}, None, tmp_path, [],
                                      visible=["BASE_URL"])
    assert SECRET in spec.secrets
    assert not any("app.test" in secret for secret in spec.secrets)
    saved = json.loads(job_json)
    assert saved["visible_variables"] == ["BASE_URL"]
    assert saved["variables"] == ["BASE_URL", "TOKEN"]
    assert "app.test" not in job_json and SECRET not in job_json


def test_visible_name_must_be_one_of_the_variables(files, tmp_path):
    with pytest.raises(LoadError) as info:
        load_job.prepare("k6", files["k6"], files["script"], {"A": "1"}, None, tmp_path, [], visible=["B"])
    assert info.value.status == 422
    assert "'B'" in info.value.detail


def test_schema_refuses_a_visible_name_that_is_not_a_variable():
    with pytest.raises(ValidationError):
        LoadJobIn(type="load", tool="k6", tool_path="C:\\k6.exe", script_path="C:\\a.js",
                  variables={"A": "1"}, visible_variables=["B"])


def test_secret_forms_cover_raw_escaped_json_and_url_encodings():
    from perfmanager.jobs.load import secret_forms
    forms = secret_forms('p@ss&"%x 한글')
    for expected in ['p@ss&"%x 한글', 'p@ss&\\"%x 한글', 'p@ss&\\"%x \\ud55c\\uae00',
                     'p%40ss%26%22%25x%20%ED%95%9C%EA%B8%80', 'p%40ss%26%22%25x+%ed%95%9c%ea%b8%80']:
        assert expected in forms, expected
