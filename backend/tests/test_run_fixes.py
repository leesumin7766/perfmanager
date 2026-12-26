"""4-2 검수 결함 3건(시작 중 종료, 여러 Linux, 측정 시각 범위)과 자체 사용량 연결을 확인한다."""

import sqlite3
import threading
import time
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from perfmanager import run_store
from perfmanager.collectors.base import CollectError
from perfmanager.collectors.base import Sample
from perfmanager.db import connect, now_text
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
    project = client.post("/api/projects", json={"name": "수정"}).json()["id"]
    url = f"/api/projects/{project}/devices"
    ids = {}
    for name, kind in devices:
        body = {"name": name, "kind": kind}
        if kind == "linux":
            body.update({"host": "127.0.0.1", "port": 2222, "username": "tester", "key_path": "/unused/key"})
        ids[name] = client.post(url, json=body).json()["id"]
    return project, ids


def _count(run_id, name):
    with closing(connect()) as conn:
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


# ---- 결함 1: 시작 중 종료 요청은 409이고 아무것도 바꾸지 않는다 ----

def test_stop_during_start_is_409_and_changes_nothing(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("DB 서버", "linux"), ("내 PC", "windows")])
    fakes.block_start = threading.Event()
    result = {}
    starter = threading.Thread(target=lambda: result.update(
        r=client.post(f"/api/projects/{project}/runs", json={"name": "x", "device_ids": [ids["DB 서버"], ids["내 PC"]]})))
    starter.start()
    assert _wait_for(lambda: len(app.state.runs.active_runs()) == 1, 5)
    run_id = app.state.runs.active_runs()[0].run_id
    response = client.post(f"/api/runs/{run_id}/stop", json={})
    assert response.status_code == 409
    assert "시작하는 중" in response.json()["detail"]
    assert _run_row(run_id)["status"] == "running"
    info = client.get(f"/api/runs/{run_id}").json()  # 시작 중에도 조회는 된다
    assert info["status"] == "running"
    fakes.block_start.set()
    starter.join(10)
    assert result["r"].status_code == 201
    assert app.state.runs.get(run_id).begun
    time.sleep(0.3)  # 값이 나올 시간을 준다
    response = client.post(f"/api/runs/{run_id}/stop", json={})
    assert response.status_code == 200
    assert response.json()["status"] == "completed"


# ---- 결함 2: Linux가 여러 대일 때 한 대가 실패해도 나머지를 모두 시도한다 ----

def test_one_linux_failure_still_fetches_the_others(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("서버 A", "linux"), ("서버 B", "linux")])
    run_id = client.post(f"/api/projects/{project}/runs",
                         json={"name": "x", "device_ids": [ids["서버 A"], ids["서버 B"]]}).json()["id"]
    a = fakes.by_name("서버 A")[0]
    b = fakes.by_name("서버 B")[0]
    a.stop_errors = [CollectError("A 응답 없음")]
    response = client.post(f"/api/runs/{run_id}/stop", json={})
    assert response.status_code == 502
    assert b.stops == 1  # A가 실패해도 B는 종료를 시도했다
    assert "서버 A" in response.json()["detail"] and "서버 B" not in response.json()["detail"]
    info = client.get(f"/api/runs/{run_id}").json()
    assert info["last_error"] == "장비 '서버 A': A 응답 없음"
    response = client.post(f"/api/runs/{run_id}/stop", json={})
    assert response.status_code == 200
    assert b.stops == 1  # 성공한 장비는 다시 처리하지 않는다
    assert a.stops == 2


def test_both_linux_failures_are_reported_together(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("서버 A", "linux"), ("서버 B", "linux")])
    run_id = client.post(f"/api/projects/{project}/runs",
                         json={"name": "x", "device_ids": [ids["서버 A"], ids["서버 B"]]}).json()["id"]
    fakes.by_name("서버 A")[0].stop_errors = [CollectError("A 실패")]
    fakes.by_name("서버 B")[0].stop_errors = [CollectError("B 실패")]
    response = client.post(f"/api/runs/{run_id}/stop", json={})
    assert response.status_code == 502
    detail = response.json()["detail"]
    assert "서버 A" in detail and "서버 B" in detail
    assert "서버 A" in client.get(f"/api/runs/{run_id}").json()["last_error"]
    assert "서버 B" in client.get(f"/api/runs/{run_id}").json()["last_error"]


# ---- 결함 3: 측정 시작부터 종료까지의 값만 저장한다 ----

def _started(run_id):
    return _run_row(run_id)["started_at"]


def test_values_outside_start_and_end_are_dropped(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("DB 서버", "linux")])
    run_id = client.post(f"/api/projects/{project}/runs",
                         json={"name": "x", "device_ids": [ids["DB 서버"]]}).json()["id"]
    started = _started(run_id)
    linux = fakes.by_name("DB 서버")[0]
    later = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() + 3600))
    earlier = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 3600))
    linux.times = [earlier, started, later]  # 앞의 값과 뒤의 값은 버리고 시작 시각의 값만 남긴다
    linux.deliver = 3
    response = client.post(f"/api/runs/{run_id}/stop", json={})
    assert response.status_code == 200
    assert _count(run_id, "DB 서버") == 1
    with closing(connect()) as conn:
        kept = conn.execute("SELECT time FROM samples WHERE run_id = ?", (run_id,)).fetchone()[0]
    assert kept == started


def test_all_values_outside_range_gives_no_values_failed(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("DB 서버", "linux")])
    run_id = client.post(f"/api/projects/{project}/runs",
                         json={"name": "x", "device_ids": [ids["DB 서버"]]}).json()["id"]
    later = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() + 3600))
    fakes.by_name("DB 서버")[0].times = [later, later, later]
    response = client.post(f"/api/runs/{run_id}/stop", json={})
    body = response.json()
    assert body["status"] == "failed"
    assert {t["name"]: t["error"] for t in body["targets"]}["DB 서버"] == "측정값이 없습니다."


# ---- 자체 사용량 연결 ----

def test_self_usage_is_recorded_as_its_own_target(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("내 PC", "windows")])
    run_id = client.post(f"/api/projects/{project}/runs", json={"name": "x", "device_ids": [ids["내 PC"]]}).json()["id"]
    time.sleep(0.3)
    client.post(f"/api/runs/{run_id}/stop", json={})
    body = client.get(f"/api/runs/{run_id}").json()
    states = {t["name"]: t["status"] for t in body["targets"]}
    assert states == {"내 PC": "completed", "perfmanager": "completed"}
    assert _count(run_id, "perfmanager") > 0
    assert body["status"] == "completed"


def test_self_usage_start_failure_does_not_fail_the_run(env):
    app, client, fakes, clock = env
    fakes.self_start_error = "테스트 실패"
    project, ids = _project(client, [("내 PC", "windows")])
    run_id = client.post(f"/api/projects/{project}/runs", json={"name": "x", "device_ids": [ids["내 PC"]]}).json()["id"]
    time.sleep(0.2)
    body = client.post(f"/api/runs/{run_id}/stop", json={}).json()
    states = {t["name"]: (t["status"], t["error"]) for t in body["targets"]}
    assert states["perfmanager"][0] == "failed"
    assert "자체 사용량을 시작하지 못했습니다" in states["perfmanager"][1]
    assert states["내 PC"][0] == "completed"
    assert body["status"] == "completed"


def test_self_usage_without_values_is_failed_but_run_completes(env):
    app, client, fakes, clock = env
    fakes.self_silent = True
    project, ids = _project(client, [("내 PC", "windows")])
    run_id = client.post(f"/api/projects/{project}/runs", json={"name": "x", "device_ids": [ids["내 PC"]]}).json()["id"]
    time.sleep(0.2)
    body = client.post(f"/api/runs/{run_id}/stop", json={}).json()
    states = {t["name"]: (t["status"], t["error"]) for t in body["targets"]}
    assert states["perfmanager"] == ("failed", "측정값이 없습니다.")
    assert body["status"] == "completed"


def test_self_usage_failing_mid_run_is_visible_and_run_continues(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("내 PC", "windows")])
    run_id = client.post(f"/api/projects/{project}/runs", json={"name": "x", "device_ids": [ids["내 PC"]]}).json()["id"]
    time.sleep(0.1)
    fakes.self_created[0].fail_now()
    assert _wait_for(lambda: {t["name"]: t["status"] for t in client.get(f"/api/runs/{run_id}").json()["targets"]}
                     ["perfmanager"] == "failed", 3)
    assert _run_row(run_id)["status"] == "running"  # 측정 전체는 계속 중이다
    body = client.post(f"/api/runs/{run_id}/stop", json={}).json()
    assert body["status"] == "completed"


def test_self_failure_alone_does_not_end_the_run_automatically(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("내 PC", "windows")])
    run_id = client.post(f"/api/projects/{project}/runs", json={"name": "x", "device_ids": [ids["내 PC"]]}).json()["id"]
    time.sleep(0.1)
    fakes.self_created[0].fail_now()
    time.sleep(0.5)
    assert _run_row(run_id)["status"] == "running"
    client.post(f"/api/runs/{run_id}/stop", json={})


# ---- 장비 이름 perfmanager는 등록할 때 거부된다 ----

def test_device_named_perfmanager_is_422(client, project_id):
    response = client.post(f"/api/projects/{project_id}/devices", json={"name": "PerfManager", "kind": "windows"})
    assert response.status_code == 422
    assert "사용할 수 없습니다" in response.text


# ---- DB 쓰기 실패가 종료를 붙잡지 않는다 ----

def test_shutdown_does_not_hang_when_final_write_keeps_failing(env, monkeypatch):
    app, client, fakes, clock = env
    project, ids = _project(client, [("내 PC", "windows")])
    run_id = client.post(f"/api/projects/{project}/runs", json={"name": "x", "device_ids": [ids["내 PC"]]}).json()["id"]

    def always_fail(run_id_arg, **fields):
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(run_store, "update_run", always_fail)
    began = time.monotonic()
    app.state.runs.shutdown(wait_sec=1.0)
    assert time.monotonic() - began < 5
    assert _run_row(run_id)["status"] == "running"  # 다음 시작 때 복구된다
