"""측정 종료(4-2) 테스트: 지시서의 5~9번, 11번. 가짜 수집기와 가짜 시계를 쓴다."""

import sqlite3
import threading
import time
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from perfmanager import run_store
from perfmanager.collectors.base import CollectError
from perfmanager.db import connect
from perfmanager.main import create_app
from run_fakes import FakeClock, FakeFactories


@pytest.fixture
def env():
    fakes = FakeFactories()
    clock = FakeClock()
    app = create_app(fakes, run_options={"clock": clock, "watch_sec": 0.05, "retry_sec": 0.2})
    client = TestClient(app, base_url="http://localhost")
    yield app, client, fakes, clock
    for run in list(app.state.runs._active.values()):
        run.abort()
        app.state.runs._forget(run.run_id)


def _project(client, devices):
    project = client.post("/api/projects", json={"name": "종료"}).json()["id"]
    url = f"/api/projects/{project}/devices"
    ids = {}
    for name, kind in devices:
        body = {"name": name, "kind": kind}
        if kind == "linux":
            body.update({"host": "127.0.0.1", "port": 2222, "username": "tester", "key_path": "/unused/key"})
        ids[name] = client.post(url, json=body).json()["id"]
    return project, ids


def _start(client, project, device_ids, **extra):
    body = {"name": "측정", "device_ids": device_ids, "interval_sec": 1}
    body.update(extra)
    response = client.post(f"/api/projects/{project}/runs", json=body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _count(run_id, name=None):
    with closing(connect()) as conn:
        if name is None:
            return conn.execute("SELECT COUNT(*) FROM samples WHERE run_id = ?", (run_id,)).fetchone()[0]
        return conn.execute("SELECT COUNT(*) FROM samples WHERE run_id = ? AND target = ?",
                            (run_id, name)).fetchone()[0]


def _run_row(run_id):
    with closing(connect()) as conn:
        return dict(conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone())


def _wait_for(predicate, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


# ---- 5. 직접 종료와 자동 종료가 겹쳐도 값은 한 번만 ----

def test_concurrent_stops_save_values_once(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("내 PC", "windows")])
    run_id = _start(client, project, [ids["내 PC"]])
    time.sleep(0.2)
    results = []
    barrier = threading.Barrier(2)

    def stop():
        barrier.wait()
        results.append(app.state.runs.stop(run_id, False))

    threads = [threading.Thread(target=stop) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["already", "done"]
    emitted = fakes.by_name("내 PC")[0].emitted
    assert _count(run_id, "내 PC") == emitted  # 한 번 저장된 값과 수집기가 낸 값이 같다
    assert _run_row(run_id)["status"] == "completed"


# ---- 6. Linux 가져오기 실패, force, 저장 실패 뒤 재종료 ----

def test_linux_fetch_failure_is_502_running_then_retry_completes(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("DB 서버", "linux")])
    run_id = _start(client, project, [ids["DB 서버"]])
    linux = fakes.by_name("DB 서버")[0]
    linux.stop_errors = [CollectError("서버가 응답하지 않습니다.")]
    response = client.post(f"/api/runs/{run_id}/stop", json={})
    assert response.status_code == 502
    assert "서버가 응답하지 않습니다" in response.json()["detail"]
    info = client.get(f"/api/runs/{run_id}").json()
    assert info["status"] == "running" and info["stopping"] is True
    assert info["last_error"] == "장비 'DB 서버': 서버가 응답하지 않습니다."
    response = client.post(f"/api/runs/{run_id}/stop", json={})
    assert response.status_code == 200
    assert response.json()["status"] == "completed"
    assert _count(run_id, "DB 서버") == linux.deliver


def test_retry_clears_last_error_while_stopping(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("DB 서버", "linux")])
    run_id = _start(client, project, [ids["DB 서버"]])
    linux = fakes.by_name("DB 서버")[0]
    linux.stop_errors = [CollectError("서버가 응답하지 않습니다.")]
    assert client.post(f"/api/runs/{run_id}/stop", json={}).status_code == 502
    info = client.get(f"/api/runs/{run_id}").json()
    assert info["stopping"] is True and info["last_error"]  # 실패 뒤에는 문구가 남는다
    linux.delay = 1.0  # 다시 종료하는 동안 확인할 수 있게 지연시킨다
    stopper = threading.Thread(target=lambda: client.post(f"/api/runs/{run_id}/stop", json={}))
    stopper.start()
    try:
        assert _wait_for(lambda: linux.stops == 2, 5)
        info = client.get(f"/api/runs/{run_id}").json()
        assert info["stopping"] is True
        assert info["last_error"] is None
    finally:
        stopper.join()
    assert client.get(f"/api/runs/{run_id}").json()["status"] == "completed"


def test_force_gives_failed_with_pid_and_path(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("DB 서버", "linux")])
    run_id = _start(client, project, [ids["DB 서버"]])
    fakes.by_name("DB 서버")[0].stop_errors = [CollectError("연결이 끊겼습니다.")]
    response = client.post(f"/api/runs/{run_id}/stop", json={"force": True})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "failed"
    message = [t["error"] for t in body["targets"] if t["name"] == "DB 서버"][0]
    assert "4242" in message and "vmstat-0123456789abcdef.log" in message


def test_failed_value_save_is_not_completed_and_retry_saves_once(env, monkeypatch):
    app, client, fakes, clock = env
    project, ids = _project(client, [("DB 서버", "linux")])
    run_id = _start(client, project, [ids["DB 서버"]])
    linux = fakes.by_name("DB 서버")[0]
    real_save = run_store.save_samples
    broken = threading.Event()
    broken.set()

    def save_failing_while_broken(run_id_arg, pairs):
        # 감시 스레드가 0.2초 뒤 스스로 다시 저장하므로 횟수로 막으면 확인하기 전에 저장될 수 있다
        if broken.is_set():
            raise sqlite3.OperationalError("disk full")
        return real_save(run_id_arg, pairs)

    monkeypatch.setattr(run_store, "save_samples", save_failing_while_broken)
    response = client.post(f"/api/runs/{run_id}/stop", json={})
    assert response.status_code == 502
    assert _run_row(run_id)["status"] == "running"  # completed가 되지 않았다
    assert _count(run_id, "DB 서버") == 0
    broken.clear()
    response = client.post(f"/api/runs/{run_id}/stop", json={})
    assert response.status_code == 200
    assert response.json()["status"] == "completed"
    assert _count(run_id, "DB 서버") == linux.deliver  # 한 번만, 빠짐없이
    assert linux.stops == 1  # 로그는 다시 받지 않았다


def test_final_status_write_failure_is_retried(env, monkeypatch):
    app, client, fakes, clock = env
    project, ids = _project(client, [("DB 서버", "linux")])
    run_id = _start(client, project, [ids["DB 서버"]])
    real_update = run_store.update_run
    calls = {"n": 0}

    def fail_first(run_id_arg, **fields):
        calls["n"] += 1
        if calls["n"] == 1:
            raise sqlite3.OperationalError("disk full")
        return real_update(run_id_arg, **fields)

    monkeypatch.setattr(run_store, "update_run", fail_first)
    assert client.post(f"/api/runs/{run_id}/stop", json={}).status_code == 502
    assert _run_row(run_id)["status"] == "running"
    response = client.post(f"/api/runs/{run_id}/stop", json={})
    assert response.status_code == 200
    assert _run_row(run_id)["status"] == "completed"
    assert _count(run_id, "DB 서버") == fakes.by_name("DB 서버")[0].deliver


def test_info_answers_quickly_while_stop_is_slow(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("DB 서버", "linux")])
    run_id = _start(client, project, [ids["DB 서버"]])
    fakes.by_name("DB 서버")[0].delay = 1.5
    stopper = threading.Thread(target=lambda: client.post(f"/api/runs/{run_id}/stop", json={}))
    stopper.start()
    time.sleep(0.3)
    began = time.monotonic()
    info = client.get(f"/api/runs/{run_id}").json()
    assert time.monotonic() - began < 0.5
    assert info["stopping"] is True
    stopper.join()


# ---- 7. 장비 일부 실패와 전부 실패 ----

def test_one_device_failure_others_continue_and_run_is_failed(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("내 PC", "windows"), ("보조 서버", "linux")])
    run_id = _start(client, project, [ids["내 PC"], ids["보조 서버"]])
    fakes.by_name("내 PC")[0].fail_now()
    time.sleep(0.4)
    assert _run_row(run_id)["status"] == "running"  # 나머지는 계속 측정 중이다
    assert fakes.by_name("보조 서버")[0].status == "running"
    info = client.get(f"/api/runs/{run_id}").json()
    assert {t["name"]: t["status"] for t in info["targets"]}["내 PC"] == "failed"
    response = client.post(f"/api/runs/{run_id}/stop", json={})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "failed"
    states = {t["name"]: t["status"] for t in body["targets"]}
    assert {k: v for k, v in states.items() if k != "perfmanager"} == {"내 PC": "failed", "보조 서버": "completed"}
    assert _count(run_id, "보조 서버") > 0


def test_all_devices_failed_ends_run_automatically(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("내 PC", "windows")])
    run_id = _start(client, project, [ids["내 PC"]])
    fakes.by_name("내 PC")[0].fail_now()
    assert _wait_for(lambda: _run_row(run_id)["status"] == "failed", 5)
    assert app.state.runs.get(run_id) is None


# ---- 8. DB 저장 실패는 failed ----

def test_db_storage_failure_marks_failed_never_completed(env, monkeypatch):
    app, client, fakes, clock = env
    project, ids = _project(client, [("내 PC", "windows")])
    run_id = _start(client, project, [ids["내 PC"]])
    real_connect = run_store.connect
    broken = threading.Event()
    broken.set()

    def flaky(*args, **kwargs):
        if broken.is_set() and threading.current_thread().name == "value-writer":
            raise sqlite3.OperationalError("disk full")
        return real_connect(*args, **kwargs)

    monkeypatch.setattr(run_store, "connect", flaky)
    assert _wait_for(lambda: _run_row(run_id)["status"] == "running", 0.1)
    response = client.post(f"/api/runs/{run_id}/stop", json={})
    assert response.status_code == 200
    assert response.json()["status"] == "failed"
    assert {t["name"]: t["status"] for t in response.json()["targets"]}["내 PC"] == "failed"


# ---- 9. 종료 시각이 지난 상태로 깨어나면 바로 끝난다. 자동 종료 재시도도 시계로 본다 ----

def test_end_time_passed_ends_run_automatically(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("내 PC", "windows")])
    run_id = _start(client, project, [ids["내 PC"]], duration_sec=60)
    clock.advance(120)  # 절전에서 깨어나 시각이 지났다
    assert _wait_for(lambda: _run_row(run_id)["status"] == "completed", 5)


def test_auto_stop_retries_after_thirty_seconds_of_clock(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("DB 서버", "linux")])
    run_id = _start(client, project, [ids["DB 서버"]], duration_sec=60)
    linux = fakes.by_name("DB 서버")[0]
    linux.stop_errors = [CollectError("일시 오류")]
    clock.advance(120)
    assert _wait_for(lambda: app.state.runs.get(run_id) is not None
                     and "일시 오류" in (app.state.runs.get(run_id).last_error or ""), 5)
    assert _run_row(run_id)["status"] == "running"
    clock.advance(31)  # 30초 재시도 시각이 지났다
    assert _wait_for(lambda: _run_row(run_id)["status"] == "completed", 5)


# ---- 11. 측정 중 프로젝트·장비 삭제는 409 ----

def test_delete_project_or_device_during_run_is_409(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("내 PC", "windows")])
    run_id = _start(client, project, [ids["내 PC"]])
    assert client.delete(f"/api/devices/{ids['내 PC']}").status_code == 409
    assert client.delete(f"/api/projects/{project}").status_code == 409
    client.post(f"/api/runs/{run_id}/stop", json={})
    assert client.delete(f"/api/devices/{ids['내 PC']}").status_code == 204


# ---- 종료 API의 상태 코드 ----

def test_stop_missing_and_finished_runs(env):
    app, client, fakes, clock = env
    assert client.post("/api/runs/999999/stop", json={}).status_code == 404
    project, ids = _project(client, [("내 PC", "windows")])
    run_id = _start(client, project, [ids["내 PC"]])
    assert client.post(f"/api/runs/{run_id}/stop", json={}).status_code == 200
    assert client.post(f"/api/runs/{run_id}/stop", json={}).status_code == 409


def test_passwords_are_released_after_finish(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("DB 서버", "linux")])
    run_id = _start(client, project, [ids["DB 서버"]])
    run = app.state.runs.get(run_id)
    assert run.targets["DB 서버"].collector is not None
    client.post(f"/api/runs/{run_id}/stop", json={})
    assert run.targets["DB 서버"].collector is None
    assert app.state.runs.get(run_id) is None


def test_postponed_failure_is_not_lost_when_another_write_succeeds(env, monkeypatch):
    """실패 상태를 DB에 쓰지 못해 미뤄 둔 뒤 다른 항목의 쓰기가 성공해도, 미뤄 둔 상태와 이유가 남아야 한다."""
    app, client, fakes, clock = env
    project, ids = _project(client, [("DB 서버", "linux")])
    run_id = _start(client, project, [ids["DB 서버"]])
    run = app.state.runs.get(run_id)
    real_update = run_store.update_target
    with run._state:  # 감시 스레드가 끼어들지 못하게 한다
        def refuse(*args, **kwargs):
            raise sqlite3.OperationalError("disk full")

        monkeypatch.setattr(run_store, "update_target", refuse)
        run._fail(run.targets["DB 서버"], "시험 실패 이유")
        monkeypatch.setattr(run_store, "update_target", real_update)
        run._persist("DB 서버", missing_metrics=[])
    with closing(connect()) as conn:
        row = conn.execute("SELECT status, error FROM run_targets WHERE run_id = ? AND name = 'DB 서버'", (run_id,)).fetchone()
    assert tuple(row) == ("failed", "시험 실패 이유")
