"""작업 전후 유휴 시간(31단계). 가짜 시계로 기다림을 넘기고, 가짜 도구와 가짜 수집기로 값을 만든다.

시작 전 유휴 동안의 값에는 LEAK(1999년) 시각을 붙인다. 저장되었다면 DB에서 찾을 수 있다.
"""

import dataclasses
import io
import json
import sys
import time
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from perfmanager import export, run_store
from perfmanager.collectors.base import Sample
from perfmanager.db import connect, now_text
from perfmanager.jobs.load import LoadJob
from perfmanager.main import create_app
from run_fakes import FakeClock, FakeFactories, FakeLinux, FakeSelf, FakeWindows, latest_started_at
from test_load_api import LoadFakes as _LoadFakes  # 부하 도구 실행 명령만 가짜로 바꾼다

FAKE = Path(__file__).parent / "fake_load_tool.py"
LEAK = "1999-01-01 00:00:00"
IDLE_CANCEL = "시작 전 유휴 중에 종료해 작업을 하지 않았습니다."


def _idle_window_emit(self):
    """가짜 장비 값: 유휴 동안(idle_stamp가 있으면)에는 옛날 시각을 붙인다."""
    owner = self._owner
    while not self._halt.wait(0.02):
        self._on_sample(Sample(owner.idle_stamp or now_text(), self.name, "cpu_percent", 1.0))


def _idle_self_emit(self):
    owner = self._owner
    while not self._halt.wait(0.02):
        if owner.self_silent:
            continue
        self._on_sample(Sample(owner.idle_stamp or now_text(), "perfmanager", "cpu_percent", 1.0))


class _LinuxIdle(FakeLinux):
    """정지할 때 옛날 시각의 값과 측정 시작 시각의 값을 함께 낸다. 옛날 값은 저장되면 안 된다."""

    def stop(self):
        self.script = [(LEAK, "mem_percent", 1.0), (latest_started_at(), "mem_percent", 2.0)]
        super().stop()


class IdleFakes(_LoadFakes):
    def __init__(self):
        super().__init__()
        self.idle_stamp = None  # 값에 붙일 고정 시각(유휴 동안만 쓴다)

    def linux(self, name, ssh_target, log_path, on_sample, interval_sec, duration_sec):
        collector = _LinuxIdle(name, ssh_target, log_path, on_sample, interval_sec, duration_sec, self)
        self.created.append(collector)
        return collector


class _FailingJob:
    """시작할 때 실패하는 작업. 대상 이름과 종류는 부하 작업과 같다."""
    kind = "load"
    finished = False
    ended_at = None

    def target_names(self):
        return ["main.js"]

    def start(self):
        raise RuntimeError("도구를 실행하지 못했습니다")

    def target_states(self):
        return {"main.js": ("running", None)}

    def stop(self, wait_sec):
        return True

    def result_json(self):
        return None


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("FAKE_MODE", "ok")
    monkeypatch.setattr(FakeWindows, "_emit", _idle_window_emit)
    monkeypatch.setattr(FakeSelf, "_emit", _idle_self_emit)
    fakes = IdleFakes()
    clock = FakeClock()
    app = create_app(fakes, run_options={"clock": clock, "watch_sec": 0.05, "retry_sec": 0.2})
    client = TestClient(app, base_url="http://localhost")
    yield app, client, fakes, clock
    for run in list(app.state.runs._active.values()):
        run.abort()
        app.state.runs._forget(run.run_id)


@pytest.fixture
def files(tmp_path):
    scenario = tmp_path / "scenario"
    scenario.mkdir()
    k6 = tmp_path / "tools" / "k6" / "k6.exe"
    k6.parent.mkdir(parents=True)
    k6.write_bytes(b"not really k6")
    script = scenario / "main.js"
    script.write_text("// scenario\n", encoding="utf-8")
    return {"k6": str(k6), "script": str(script)}


def _project(client):
    return client.post("/api/projects", json={"name": "유휴"}).json()["id"]


def _device(client, project, name, kind):
    body = {"name": name, "kind": kind}
    if kind == "linux":
        body.update({"host": "127.0.0.1", "port": 2222, "username": "tester", "key_path": "/unused/key"})
    return client.post(f"/api/projects/{project}/devices", json=body).json()["id"]


def _job(files):
    return {"type": "load", "tool": "k6", "tool_path": files["k6"], "script_path": files["script"],
            "variables": {"VUS": "10"}}


def _start(client, project, job=None, device_ids=(), before=0, after=0, duration=None):
    body = {"name": "유휴 측정", "device_ids": list(device_ids), "interval_sec": 1,
            "idle_before_sec": before, "idle_after_sec": after}
    if job is not None:
        body["job"] = job
    if duration is not None:
        body["duration_sec"] = duration
    return client.post(f"/api/projects/{project}/runs", json=body)


def _info(client, run_id):
    return client.get(f"/api/runs/{run_id}").json()


def _wait_until(predicate, seconds=30):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError("시간 안에 조건이 되지 않았습니다")


def _wait_done(client, run_id, seconds=60):
    end = time.monotonic() + seconds
    info = {}
    while time.monotonic() < end:
        info = _info(client, run_id)
        if info["status"] != "running":
            return info
        time.sleep(0.05)
    raise AssertionError(f"측정이 끝나지 않았습니다: {info.get('status')}")


def _runs_of(project):
    with closing(connect()) as conn:
        return [dict(r) for r in conn.execute(
            "SELECT id, name, status FROM runs WHERE project_id = ? ORDER BY id", (project,))]


def _count(sql, *args):
    with closing(connect()) as conn:
        return conn.execute(sql, args).fetchone()[0]


# ---- 입력 ----

def test_zero_idle_keeps_the_job_run_as_before(env, files):
    app, client, fakes, clock = env
    project = _project(client)
    response = _start(client, project, job=_job(files))
    assert response.status_code == 201, response.text
    info = _wait_done(client, response.json()["id"])
    assert info["status"] == "completed"
    assert "idle" not in info["job"]
    assert info["idle_stage"] is None


def test_idle_without_a_job_is_refused_with_422(env):
    app, client, fakes, clock = env
    project = _project(client)
    device = _device(client, project, "PC", "windows")
    response = _start(client, project, device_ids=[device], before=5)
    assert response.status_code == 422
    assert "유휴 시간은 부하나 LLM 측정에서만 쓸 수 있습니다." in response.text


def test_idle_with_a_duration_is_refused_with_422(env, files):
    app, client, fakes, clock = env
    project = _project(client)
    response = _start(client, project, job=_job(files), after=5, duration=10)
    assert response.status_code == 422
    assert "유휴 시간은 측정 시간 지정과 함께 쓸 수 없습니다." in response.text


def test_idle_over_600_seconds_is_refused(env, files):
    app, client, fakes, clock = env
    project = _project(client)
    assert _start(client, project, job=_job(files), before=601).status_code == 422


def test_device_not_ready_is_refused_at_once_before_any_idle(env, files):
    app, client, fakes, clock = env
    project = _project(client)
    device = client.post(f"/api/projects/{project}/devices", json={"name": "서버", "kind": "linux"}).json()["id"]
    started = time.monotonic()  # 접속 정보가 없는 장비
    response = _start(client, project, job=_job(files), device_ids=[device], before=30)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "devices_not_ready"
    assert time.monotonic() - started < 10  # 유휴 30초를 기다리지 않는다


# ---- 실행 ----

def test_before_idle_returns_at_once_and_the_job_starts_when_the_clock_passes(env, files):
    app, client, fakes, clock = env
    project = _project(client)
    started = time.monotonic()
    response = _start(client, project, job=_job(files), before=30)
    assert response.status_code == 201, response.text
    assert time.monotonic() - started < 5  # 30초를 기다리지 않고 돌아온다
    run_id = response.json()["id"]
    info = _info(client, run_id)
    assert info["status"] == "running"
    assert info["idle_stage"] == {"phase": "before", "remaining_sec": 30}
    assert info["job"]["idle"]["before_sec"] == 30
    assert set(info["job"]["idle"]["before"]) == {"start"}  # 기다리는 중에는 끝 시각이 없다
    time.sleep(0.5)
    assert _info(client, run_id)["job_result"] is None  # 아직 작업을 시작하지 않았다
    clock.advance(30)
    info = _wait_done(client, run_id)
    assert info["status"] == "completed"
    before = info["job"]["idle"]["before"]
    assert set(before) == {"start", "end"}
    assert before["end"] == info["started_at"]  # 작업을 시작한 때가 started_at이다
    assert "after" not in info["job"]["idle"]


def test_values_during_the_idle_are_not_stored_for_any_target(env, files):
    app, client, fakes, clock = env
    project = _project(client)
    pc = _device(client, project, "PC", "windows")
    server = _device(client, project, "서버", "linux")
    fakes.idle_stamp = LEAK  # 시작 전 유휴 동안 모든 값에 옛날 시각을 붙인다
    response = _start(client, project, job=_job(files), device_ids=[pc, server], before=30)
    assert response.status_code == 201, response.text
    run_id = response.json()["id"]
    time.sleep(1.5)  # 유휴 동안 값이 계속 온다
    clock.advance(30)
    _wait_until(lambda: _info(client, run_id)["job"]["idle"].get("before", {}).get("end"))
    fakes.idle_stamp = None  # 작업 중의 값은 현재 시각을 쓴다
    info = _wait_done(client, run_id)
    assert info["status"] == "completed", info
    assert _count("SELECT COUNT(*) FROM samples WHERE run_id = ? AND time LIKE '1999%'", run_id) == 0
    targets = {t["name"] for t in info["targets"]}
    assert "perfmanager" in targets and "PC" in targets and "서버" in targets
    assert _count("SELECT COUNT(*) FROM samples WHERE run_id = ? AND target = 'PC'", run_id) > 0
    assert _count("SELECT COUNT(*) FROM samples WHERE run_id = ? AND target = 'perfmanager'", run_id) > 0
    assert _count("SELECT COUNT(*) FROM samples WHERE run_id = ? AND target = '서버'", run_id) > 0


def test_stop_during_the_before_idle_fails_the_run_and_never_starts_the_job(env, files):
    app, client, fakes, clock = env
    project = _project(client)
    run_id = _start(client, project, job=_job(files), before=30).json()["id"]
    response = client.post(f"/api/runs/{run_id}/stop")
    assert response.status_code < 300, response.text
    info = _info(client, run_id)
    assert info["status"] == "failed"
    job_target = next(t for t in info["targets"] if t["kind"] == "load")
    assert (job_target["status"], job_target["error"]) == ("failed", IDLE_CANCEL)
    assert info["job_result"] is None
    assert set(info["job"]["idle"]["before"]) == {"start", "end"}
    assert "after" not in info["job"]["idle"]
    assert info["idle_stage"] is None
    assert _count("SELECT COUNT(*) FROM samples WHERE run_id = ?", run_id) == 0


def test_after_idle_waits_for_the_clock_then_closes_at_the_job_end(env, files):
    app, client, fakes, clock = env
    project = _project(client)
    run_id = _start(client, project, job=_job(files), after=20).json()["id"]
    _wait_until(lambda: (_info(client, run_id)["idle_stage"] or {}).get("phase") == "after")
    info = _info(client, run_id)
    assert info["status"] == "running"  # 유휴가 끝나기 전에는 닫지 않는다
    assert info["idle_stage"]["remaining_sec"] == 20
    clock.advance(20)
    info = _wait_done(client, run_id)
    assert info["status"] == "completed"
    idle = info["job"]["idle"]
    assert idle["before_sec"] == 0 and idle["after_sec"] == 20
    assert "before" not in idle
    assert set(idle["after"]) == {"start", "end"}
    assert info["ended_at"] == idle["after"]["start"]  # 측정의 끝은 작업이 끝난 시각이다
    assert idle["after"]["end"] >= idle["after"]["start"]


def test_failing_to_start_after_the_idle_fails_the_job_and_closes_the_run(env, files):
    app, client, fakes, clock = env
    project = _project(client)
    fakes.load = lambda **kwargs: _FailingJob()
    run_id = _start(client, project, job=_job(files), before=5).json()["id"]
    clock.advance(5)
    info = _wait_done(client, run_id)
    assert info["status"] == "failed"
    job_target = next(t for t in info["targets"] if t["kind"] == "load")
    assert job_target["status"] == "failed"
    assert job_target["error"].startswith("작업을 시작하지 못했습니다:")
    assert set(info["job"]["idle"]["before"]) == {"start", "end"}


def test_a_failed_start_time_write_does_not_stop_the_run_and_finalize_writes_it(env, files, monkeypatch):
    app, client, fakes, clock = env
    project = _project(client)
    original = run_store.update_run_started
    calls = {"n": 0}

    def flaky(run_id, started_at):
        calls["n"] += 1
        if calls["n"] == 2:  # 첫 번째는 POST, 두 번째는 작업을 시작할 때의 기록이다
            raise RuntimeError("디스크에 쓰지 못했습니다")
        original(run_id, started_at)

    monkeypatch.setattr(run_store, "update_run_started", flaky)
    run_id = _start(client, project, job=_job(files), before=5).json()["id"]
    clock.advance(5)
    info = _wait_done(client, run_id)
    assert info["status"] == "completed", info
    assert info["job_result"] is not None  # 작업은 끝까지 돌았다
    assert set(info["job"]["idle"]["before"]) == {"start", "end"}
    assert info["job"]["idle"]["before"]["end"] == info["started_at"]  # 작업이 시작된 때가 started_at이다
    assert calls["n"] >= 3  # 마감 때 다시 썼다


def test_all_devices_failing_during_the_after_idle_does_not_cut_the_idle(env, files):
    app, client, fakes, clock = env
    project = _project(client)
    pc = _device(client, project, "PC", "windows")
    run_id = _start(client, project, job=_job(files), device_ids=[pc], after=20).json()["id"]
    _wait_until(lambda: (_info(client, run_id)["idle_stage"] or {}).get("phase") == "after")
    windows = next(c for c in fakes.created if c.name == "PC")
    windows.fail_now()  # 장비가 모두 실패했다. 종료 전 유휴는 그래도 끝까지 기다린다
    time.sleep(0.5)
    info = _info(client, run_id)
    assert info["status"] == "running", info
    assert info["idle_stage"] is not None and info["idle_stage"]["phase"] == "after"
    clock.advance(20)
    info = _wait_done(client, run_id)
    assert info["status"] == "failed"  # 장비가 실패했으므로 측정은 실패로 닫힌다
    assert set(info["job"]["idle"]["after"]) == {"start", "end"}
    assert info["ended_at"] == info["job"]["idle"]["after"]["start"]


def test_the_export_lists_the_idle_rows_and_a_run_without_idle_has_none(env, files):
    app, client, fakes, clock = env
    project = _project(client)
    run_id = _start(client, project, job=_job(files), before=5, after=5).json()["id"]
    clock.advance(5)
    _wait_until(lambda: (_info(client, run_id)["idle_stage"] or {}).get("phase") == "after")
    clock.advance(5)
    assert _wait_done(client, run_id)["status"] == "completed"
    book = load_workbook(io.BytesIO(client.get(f"/api/runs/{run_id}/export").content))
    labels = [book["측정 정보"].cell(row=r, column=1).value for r in range(1, 30)]
    assert "구간" in labels
    assert "시작 전 유휴" in labels and "종료 전 유휴" in labels
    plain = _start(client, project, job=_job(files)).json()["id"]
    _wait_done(client, plain)
    book = load_workbook(io.BytesIO(client.get(f"/api/runs/{plain}/export").content))
    assert "구간" not in [book["측정 정보"].cell(row=r, column=1).value for r in range(1, 30)]


# ---- 차례로 재기 ----

def test_each_run_of_a_series_gets_its_own_idle_and_series_marks(env, files):
    app, client, fakes, clock = env
    project = _project(client)
    body = {"name": "차례", "device_ids": [], "interval_sec": 1, "users": [2, 3], "rest_sec": 0, "idle_after_sec": 2,
            "job": {"type": "load", "tool": "k6", "tool_path": files["k6"],
                    "simple": {"url": "http://a.test/x", "users": 1, "duration_sec": 5, "think_sec": 0}}}
    response = client.post(f"/api/projects/{project}/series", json=body)
    assert response.status_code == 201, response.text

    def finished():
        clock.advance(2)  # 종료 전 유휴를 가짜 시계로 넘긴다
        active = client.get("/api/series/active").json()
        return active is None or active["state"]["status"] not in ("running", "rest")

    _wait_until(finished, 60)  # 시간이 지나면 예외로 실패한다
    runs = _runs_of(project)
    assert [r["status"] for r in runs] == ["completed", "completed"]
    for order, run in enumerate(runs, start=1):
        info = client.get(f"/api/runs/{run['id']}").json()
        assert info["job"]["series"]["order"] == order
        assert info["job"]["series"]["first"] == runs[0]["id"]
        assert info["job"]["idle"]["after_sec"] == 2
        assert set(info["job"]["idle"]["after"]) == {"start", "end"}
        assert "before" not in info["job"]["idle"]
        assert info["ended_at"] == info["job"]["idle"]["after"]["start"]


# ---- 앞 측정과의 간격 (차례로 재기) ----

def test_gap_before_the_second_run_of_a_series_comes_from_the_first_runs_idle_end(env):
    app, client, fakes, clock = env
    project = _project(client)
    first_job = {"type": "load", "series": {"id": 1, "order": 1, "first": 9001},
                 "idle": {"before_sec": 0, "after_sec": 5,
                          "after": {"start": "2020-01-01 10:00:10", "end": "2020-01-01 10:00:15"}}}
    second_job = {"type": "load", "series": {"id": 1, "order": 2, "first": 9001},
                  "idle": {"before_sec": 10, "after_sec": 0,
                           "before": {"start": "2020-01-01 10:00:30", "end": "2020-01-01 10:00:40"}}}
    run_store.insert_run("1", project, 1, None, "2020-01-01 10:00:00", [], run_id=9001,
                         job_json=json.dumps(first_job))
    run_store.update_run(9001, status="completed", ended_at="2020-01-01 10:00:10")
    run_store.insert_run("2", project, 1, None, "2020-01-01 10:00:40", [], run_id=9002,
                         job_json=json.dumps(second_job))
    run_store.update_run(9002, status="completed", ended_at="2020-01-01 10:01:00")
    with closing(connect()) as conn:
        second = dict(conn.execute("SELECT * FROM runs WHERE id = 9002").fetchone())
    assert export._idle_rows(second) == [
        ("앞 측정과의 간격", "2020-01-01 10:00:15", "2020-01-01 10:00:30", 15.0),
        ("시작 전 유휴", "2020-01-01 10:00:30", "2020-01-01 10:00:40", 10.0),
    ]
    run_store.delete_run(9001)  # 앞 측정이 지워졌으면 간격은 쓰지 않는다
    with closing(connect()) as conn:
        second = dict(conn.execute("SELECT * FROM runs WHERE id = 9002").fetchone())
    assert export._idle_rows(second) == [("시작 전 유휴", "2020-01-01 10:00:30", "2020-01-01 10:00:40", 10.0)]
