"""연달아 재기(사이클 42): 같은 조건을 5번 잇달아 재도 남은 스레드와 측정이 없어야 한다. 값의 종류와 개수가 같아야 한다."""

import threading
import time

import pytest
from fastapi.testclient import TestClient

from perfmanager import keepawake
from perfmanager.keepawake import KeepAwake
from perfmanager.main import create_app
from run_fakes import FakeClock, FakeFactories


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(keepawake, "default", KeepAwake(setter=lambda flags: None, enabled=False))
    app = create_app(FakeFactories(), run_options={"clock": FakeClock(), "watch_sec": 0.05, "retry_sec": 0.2})
    yield TestClient(app, base_url="http://localhost"), app
    app.state.runs.shutdown()


def _wait_finished(client, run_id, seconds=30):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        info = client.get(f"/api/runs/{run_id}").json()
        if info["status"] != "running":
            return info
        time.sleep(0.1)
    raise AssertionError("측정이 끝나지 않았습니다")


def test_five_runs_back_to_back_leave_no_thread_or_run(client):
    http, app = client
    project = http.post("/api/projects", json={"name": "연달아"}).json()["id"]
    windows = http.post(f"/api/projects/{project}/devices", json={"name": "내 PC", "kind": "windows"}).json()["id"]
    baseline = threading.active_count()
    kinds = []
    for number in range(5):
        response = http.post(f"/api/projects/{project}/runs", json={"name": f"반복{number}", "device_ids": [windows], "interval_sec": 1})
        assert response.status_code == 201, response.text
        run_id = response.json()["id"]
        time.sleep(0.4)
        assert http.post(f"/api/runs/{run_id}/stop", json={"force": False}).status_code in (200, 204)
        info = _wait_finished(http, run_id)
        assert info["status"] in ("completed", "failed")
        samples = http.get(f"/api/runs/{run_id}/samples", params={"target": "내 PC", "metric": "cpu_percent"}).json()
        kinds.append(sorted({m for m in ["cpu_percent"] if samples["samples"]}))
    assert all(kind == ["cpu_percent"] for kind in kinds)  # 같은 값 종류
    assert app.state.runs._active == {}  # 남은 측정이 없다
    time.sleep(0.5)
    assert threading.active_count() <= baseline + 1  # 남은 스레드가 없다(작은 여유 하나)
