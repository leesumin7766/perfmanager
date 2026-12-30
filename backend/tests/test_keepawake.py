"""절전 막기(사이클 41): 측정 중에만 켜고, 정상 종료, 실패, 서버 종료에서 되돌린다. 실제 전원 설정은 건드리지 않는다.
가짜 함수가 부른 스레드를 기록한다. 켜기와 끄기는 모두 같은 전용 스레드에서 불러야 한다."""

import threading
import time

import pytest

from perfmanager import keepawake
from perfmanager.keepawake import ES_CONTINUOUS, ES_SYSTEM_REQUIRED, KeepAwake
from fastapi.testclient import TestClient

from perfmanager.main import create_app
from run_fakes import FakeClock, FakeFactories


def _wait_until(predicate, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.1)
    return predicate()


@pytest.fixture
def fakes():
    return FakeFactories()


@pytest.fixture
def app_client(fakes):
    app = create_app(fakes, run_options={"clock": FakeClock(), "watch_sec": 0.05, "retry_sec": 0.2})
    client = TestClient(app, base_url="http://localhost")
    client.app = app  # 시험이 서버 종료를 부를 수 있게 한다
    yield client
    for run in list(app.state.runs._active.values()):
        run.abort()
        app.state.runs._active.pop(run.run_id, None)


@pytest.fixture
def devices(app_client):
    project = app_client.post("/api/projects", json={"name": "절전"}).json()["id"]
    windows = app_client.post(f"/api/projects/{project}/devices", json={"name": "내 PC", "kind": "windows"}).json()["id"]
    return project, windows, None

ON = ES_CONTINUOUS | ES_SYSTEM_REQUIRED
OFF = ES_CONTINUOUS


class Recorder:
    def __init__(self):
        self.calls = []  # (플래그, 부른 스레드 번호)

    def __call__(self, flags):
        self.calls.append((flags, threading.get_ident()))


def _until(recorder, count, seconds=3):
    end = time.monotonic() + seconds
    while len(recorder.calls) < count and time.monotonic() < end:
        time.sleep(0.01)
    return len(recorder.calls) == count


@pytest.fixture
def recorder(monkeypatch):
    rec = Recorder()
    monkeypatch.setattr(keepawake, "default", KeepAwake(setter=rec, enabled=True))
    return rec


def test_first_holder_turns_on_last_turns_off_from_one_thread(recorder):
    awake = keepawake.default
    awake.acquire(1)
    awake.acquire(2)  # 두 번째 측정은 이미 켜진 상태를 그대로 둔다
    awake.release(1)
    assert _until(recorder, 1)
    assert [flags for flags, _ in recorder.calls] == [ON]
    awake.release(2)
    assert _until(recorder, 2)
    assert [flags for flags, _ in recorder.calls] == [ON, OFF]
    threads = {thread for _, thread in recorder.calls}
    assert len(threads) == 1  # 켜기와 끄기는 같은 스레드
    assert threading.get_ident() not in threads  # 부른 쪽(시험 스레드)이 아니라 전용 스레드


def test_nothing_happens_when_disabled(monkeypatch):
    rec = Recorder()
    monkeypatch.setattr(keepawake, "default", KeepAwake(setter=rec, enabled=False))
    keepawake.default.acquire(1)
    keepawake.default.release(1)
    keepawake.default.shutdown()
    assert rec.calls == []


def test_shutdown_restores_a_still_held_state(recorder):
    awake = keepawake.default
    awake.acquire(1)
    awake.shutdown()
    assert [flags for flags, _ in recorder.calls] == [ON, OFF]


def test_normal_stop_restores(recorder, app_client, devices):
    project, windows, _linux = devices
    run = app_client.post(f"/api/projects/{project}/runs", json={"name": "정상", "device_ids": [windows], "interval_sec": 1}).json()
    assert [flags for flags, _ in recorder.calls] == [ON]
    response = app_client.post(f"/api/runs/{run['id']}/stop", json={"force": True})
    assert response.status_code in (200, 204)
    assert _wait_until(lambda: [flags for flags, _ in recorder.calls] == [ON, OFF], 20)


def test_all_devices_failing_ends_the_run_and_restores(recorder, app_client, devices, fakes):
    project, windows, _linux = devices
    app_client.post(f"/api/projects/{project}/runs", json={"name": "실패", "device_ids": [windows], "interval_sec": 1})
    assert _wait_until(lambda: any(c.name == "내 PC" for c in fakes.created), 10)
    time.sleep(0.2)
    fakes.by_name("내 PC")[0].fail_now()
    assert _wait_until(lambda: [flags for flags, _ in recorder.calls] == [ON, OFF], 30)


def test_server_shutdown_restores(recorder, app_client, devices):
    project, windows, _linux = devices
    app_client.post(f"/api/projects/{project}/runs", json={"name": "서버 종료", "device_ids": [windows], "interval_sec": 1})
    app_client.app.state.runs.shutdown(wait_sec=10)
    assert [flags for flags, _ in recorder.calls][-1] == OFF


def test_job_only_run_without_devices_also_keeps_the_machine_awake(recorder, tmp_path):
    from perfmanager.run_active import ActiveRun
    run = ActiveRun(9, tmp_path, FakeFactories(), 1, clock=FakeClock(1000.0), watch_sec=10_000, retry_sec=0.2,
                    on_done=lambda *a: None)
    run.begin("2026-01-01 10:00:00", 1060.0)  # 장비 없이 작업만 있는 측정
    assert _until(recorder, 1)
    run.abort()
    assert _until(recorder, 2)
    assert [flags for flags, _ in recorder.calls] == [ON, OFF]


def test_acquire_after_shutdown_does_not_wake_or_wait(recorder):
    awake = keepawake.default
    awake.shutdown()
    before = len(recorder.calls)
    start = time.monotonic()
    awake.acquire(5)  # 서버가 꺼진 뒤에는 새로 켜지 않는다
    assert time.monotonic() - start < 1
    assert len(recorder.calls) == before


def test_acquire_does_not_wait_for_the_worker(monkeypatch):
    gate = threading.Event()

    def slow(flags):
        gate.wait(3)

    monkeypatch.setattr(keepawake, "default", KeepAwake(setter=slow, enabled=True))
    start = time.monotonic()
    keepawake.default.acquire(1)  # 전용 스레드가 느려도 측정 시작은 기다리지 않는다
    assert time.monotonic() - start < 1
    gate.set()
