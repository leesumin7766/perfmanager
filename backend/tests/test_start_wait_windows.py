"""측정 시작 전 이 PC의 머리글을 기다린다(30단계 사이클 37). 가짜 수집기와 가짜 시계를 쓴다."""

import time

import pytest
from fastapi.testclient import TestClient

from perfmanager import run_active
from perfmanager.main import create_app
from run_fakes import FakeClock, FakeFactories, FakeWindows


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


def _project(client):
    project = client.post("/api/projects", json={"name": "시작 기다림"}).json()["id"]
    device = client.post(f"/api/projects/{project}/devices", json={"name": "내 PC", "kind": "windows"}).json()["id"]
    return project, device


def test_run_waits_for_windows_header_before_the_measurement_starts(env, monkeypatch):
    app, client, fakes, clock = env
    order = []
    real_begin = run_active.ActiveRun.begin

    def wait_ready(self, timeout_sec):
        order.append(("ready", timeout_sec))
        return True

    def begin(self, started_at, end_epoch):
        order.append(("begin", None))
        return real_begin(self, started_at, end_epoch)

    monkeypatch.setattr(FakeWindows, "wait_ready", wait_ready)
    monkeypatch.setattr(run_active.ActiveRun, "begin", begin)
    project, device = _project(client)
    response = client.post(f"/api/projects/{project}/runs", json={"name": "측정", "device_ids": [device], "interval_sec": 1})
    assert response.status_code == 201
    client.post(f"/api/runs/{response.json()['id']}/stop", json={})
    assert [name for name, _ in order] == ["ready", "begin"]
    assert order[0][1] == pytest.approx(run_active.WINDOWS_READY_SEC, abs=1)  # 남은 시간으로 넘긴다


def test_interval_of_ten_seconds_or_more_starts_without_waiting(env, monkeypatch):
    app, client, fakes, clock = env
    waited = []
    monkeypatch.setattr(FakeWindows, "wait_ready", lambda self, timeout_sec: waited.append(timeout_sec) or True)
    project, device = _project(client)
    response = client.post(f"/api/projects/{project}/runs", json={"name": "측정", "device_ids": [device], "interval_sec": 10, "duration_sec": 20})
    assert response.status_code == 201
    assert waited == []  # 머리글이 10초 안에 나오지 않으므로 기다리지 않는다
    client.post(f"/api/runs/{response.json()['id']}/stop", json={})


def test_no_header_only_delays_the_start_and_the_run_still_starts(env, monkeypatch):
    app, client, fakes, clock = env
    monkeypatch.setattr(run_active, "WINDOWS_READY_SEC", 0.3)
    waited = []

    def never_ready(self, timeout_sec):
        waited.append(time.monotonic())
        time.sleep(timeout_sec)
        return False

    monkeypatch.setattr(FakeWindows, "wait_ready", never_ready)
    project, device = _project(client)
    started = time.monotonic()
    response = client.post(f"/api/projects/{project}/runs", json={"name": "측정", "device_ids": [device], "interval_sec": 1})
    elapsed = time.monotonic() - started
    assert response.status_code == 201
    assert elapsed < 5  # 기다림은 최대 10초(여기서는 0.3초)를 넘지 않는다
    assert len(waited) == 1
    client.post(f"/api/runs/{response.json()['id']}/stop", json={})
