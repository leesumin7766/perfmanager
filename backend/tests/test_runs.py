"""측정 시작(4-1)을 가짜 수집기로 확인한다. 측정 종료는 아직 없으므로 테스트가 직접 정리한다."""

import threading
import time
from contextlib import closing

import pytest

from perfmanager.collectors.base import CollectError, Sample
from perfmanager.db import connect
from perfmanager.runs import Factories
from perfmanager.ssh import HostKeyError

SECRET = "pw-should-never-leak-123"


class FakeWindows:
    def __init__(self, name, log_path, on_sample, interval_sec, owner):
        self.name = name
        self.log_path = log_path
        self._on_sample = on_sample
        self._owner = owner
        self._stop = threading.Event()
        self._thread = None
        self.status = "stopped"
        self.error = None
        self.stopped = False

    def start(self):
        error = self._owner.fail.get(self.name)
        if error:
            raise error
        self.log_path.write_text("fake\n", encoding="utf-8")
        self.status = "running"
        self._thread = threading.Thread(target=self._emit, daemon=True)
        self._thread.start()

    def _emit(self):
        n = 0
        while not self._stop.wait(0.05):
            n += 1
            self._on_sample(Sample(f"2026-12-26 10:00:{n % 60:02d}", self.name, "cpu_percent", float(n)))

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join()
        self.stopped = True
        self.status = "stopped"

    def missing_metrics(self):
        return []


class FakeLinux:
    def __init__(self, name, ssh_target, log_path, on_sample, interval_sec, duration_sec, owner):
        self.name = name
        self.ssh_target = ssh_target
        self.log_path = log_path
        self._owner = owner
        self.status = "stopped"
        self.error = None
        self.stopped = False
        self.remote_info = None
        self.clock_offset_sec = None

    def start(self):
        error = self._owner.fail.get(self.name)
        if error:
            raise error
        self.remote_info = {"pid": 4242, "path": "/home/tester/.perfmanager/vmstat-0123456789abcdef.log"}
        self.clock_offset_sec = 0.25
        self.status = "running"

    def stop(self):
        self.stopped = True
        self.status = "stopped"

    def missing_metrics(self):
        return []


class FakeFactories(Factories):
    def __init__(self):
        self.fail = {}
        self.created = []

    def windows(self, name, log_path, on_sample, interval_sec):
        collector = FakeWindows(name, log_path, on_sample, interval_sec, self)
        self.created.append(collector)
        return collector

    def linux(self, name, ssh_target, log_path, on_sample, interval_sec, duration_sec):
        collector = FakeLinux(name, ssh_target, log_path, on_sample, interval_sec, duration_sec, self)
        self.created.append(collector)
        return collector


@pytest.fixture
def fakes():
    return FakeFactories()


@pytest.fixture
def app_client(fakes, tmp_path):
    from fastapi.testclient import TestClient

    from perfmanager.main import create_app

    app = create_app(fakes)
    client = TestClient(app, base_url="http://localhost")
    yield client
    # 4-1에는 측정 종료 API가 없으므로, 테스트가 남긴 측정을 직접 정리한다.
    for run in list(app.state.runs._active.values()):
        run.abort()
        app.state.runs._active.pop(run.run_id, None)


@pytest.fixture
def devices(app_client):
    project = app_client.post("/api/projects", json={"name": "시험"}).json()["id"]
    url = f"/api/projects/{project}/devices"
    windows = app_client.post(url, json={"name": "내 PC", "kind": "windows"}).json()["id"]
    linux = app_client.post(url, json={
        "name": "DB 서버", "kind": "linux", "host": "127.0.0.1", "port": 2222,
        "username": "tester", "key_path": "/unused/key"}).json()["id"]
    return project, windows, linux


def _wait_until(predicate, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.1)
    return predicate()


def test_start_creates_run_with_targets_and_folder(app_client, devices, tmp_path):
    project, windows, linux = devices
    response = app_client.post(f"/api/projects/{project}/runs", json={
        "name": "시험 측정", "device_ids": [windows, linux], "interval_sec": 1, "duration_sec": 60})
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "running"
    assert body["started_at"]
    names = {t["name"]: t for t in body["targets"]}
    assert set(names) == {"내 PC", "DB 서버", "perfmanager"}  # 자체 사용량 대상도 기록된다
    assert names["DB 서버"]["kind"] == "linux" and names["내 PC"]["kind"] == "windows"
    assert names["DB 서버"]["log_file"] == f"runs/{body['id']}/{linux}-linux.log"
    assert (tmp_path / "runs" / str(body["id"])).is_dir()


def test_remote_info_and_clock_offset_are_saved_after_linux_start(app_client, devices):
    project, windows, linux = devices
    body = app_client.post(f"/api/projects/{project}/runs", json={
        "name": "시험", "device_ids": [linux]}).json()
    with closing(connect()) as conn:
        row = conn.execute("SELECT remote_info, clock_offset_sec FROM run_targets WHERE run_id = ?",
                           (body["id"],)).fetchone()
    assert "4242" in row["remote_info"]
    assert row["clock_offset_sec"] == 0.25


def test_second_start_while_running_is_409(app_client, devices):
    project, windows, linux = devices
    url = f"/api/projects/{project}/runs"
    assert app_client.post(url, json={"name": "첫째", "device_ids": [windows]}).status_code == 201
    assert app_client.post(url, json={"name": "둘째", "device_ids": [windows]}).status_code == 409


@pytest.mark.parametrize("body", [
    {"name": "x", "device_ids": []},
    {"name": "x", "device_ids": [1, 1]},
    {"name": "x", "device_ids": [1], "interval_sec": 0},
    {"name": "x", "device_ids": [1], "interval_sec": 61},
    {"name": "x", "device_ids": [1], "interval_sec": 5, "duration_sec": 3},
    {"name": "x", "device_ids": [1], "duration_sec": 86401},
    {"name": "x", "device_ids": [1], "interval_sec": True},
])
def test_invalid_shape_is_422(app_client, devices, body):
    project, _, _ = devices
    assert app_client.post(f"/api/projects/{project}/runs", json=body).status_code == 422


def test_device_from_other_project_is_422(app_client, devices):
    project, windows, _ = devices
    other = app_client.post("/api/projects", json={"name": "다른"}).json()["id"]
    response = app_client.post(f"/api/projects/{other}/runs", json={"name": "x", "device_ids": [windows]})
    assert response.status_code == 422


def test_password_rules_are_422(app_client, devices):
    project, windows, linux = devices
    url = f"/api/projects/{project}/runs"
    assert app_client.post(url, json={"name": "x", "device_ids": [windows],
                                      "passwords": {str(windows): SECRET}}).status_code == 422
    assert app_client.post(url, json={"name": "x", "device_ids": [windows],
                                      "passwords": {str(linux): SECRET}}).status_code == 422
    assert app_client.post(url, json={"name": "x", "device_ids": [windows],
                                      "passwords": {"abc": SECRET}}).status_code == 422


def test_linux_without_key_or_password_is_422(app_client, devices):
    project, _, _ = devices
    no_key = app_client.post(f"/api/projects/{project}/devices", json={
        "name": "키없음", "kind": "linux", "host": "127.0.0.1", "username": "tester"}).json()["id"]
    response = app_client.post(f"/api/projects/{project}/runs", json={"name": "x", "device_ids": [no_key]})
    assert response.status_code == 422


def test_password_is_not_in_response_db_or_files(app_client, devices, tmp_path, fakes):
    project, windows, _ = devices
    body = app_client.post(f"/api/projects/{project}/devices", json={
        "name": "비번서버", "kind": "linux", "host": "127.0.0.1", "username": "pwtester"}).json()["id"]
    response = app_client.post(f"/api/projects/{project}/runs", json={
        "name": "x", "device_ids": [body], "passwords": {str(body): SECRET}})
    assert response.status_code == 201
    assert SECRET not in response.text
    assert SECRET not in response.text.encode().decode("utf-8")
    assert fakes.created[0].ssh_target.password == SECRET  # 수집기는 메모리에만 쥔다
    db_bytes = (tmp_path / "perfmanager.db").read_bytes()
    assert SECRET.encode() not in db_bytes
    for path in (tmp_path / "runs").rglob("*"):
        if path.is_file():
            assert SECRET.encode() not in path.read_bytes()


def test_second_device_failure_rolls_back_everything(app_client, devices, tmp_path, fakes):
    project, windows, linux = devices
    fakes.fail["내 PC"] = CollectError("typeperf를 실행하지 못했습니다.")
    response = app_client.post(f"/api/projects/{project}/runs", json={
        "name": "실패", "device_ids": [windows, linux]})
    assert response.status_code == 502
    assert "내 PC" in response.json()["detail"]
    linux_fake = [c for c in fakes.created if c.name == "DB 서버"][0]
    assert linux_fake.stopped  # 먼저 시작한 Linux는 멈췄다
    with closing(connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM run_targets").fetchone()[0] == 0
    assert not (tmp_path / "runs").exists() or not any((tmp_path / "runs").iterdir())


def test_host_key_problem_is_409_with_device_and_fingerprint(app_client, devices, fakes):
    project, windows, linux = devices
    fakes.fail["DB 서버"] = HostKeyError("unknown_host_key", "처음 접속하는 서버입니다. 지문을 확인하세요.",
                                         "SHA256:abc")
    response = app_client.post(f"/api/projects/{project}/runs", json={"name": "x", "device_ids": [linux]})
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "unknown_host_key"
    assert detail["fingerprint"] == "SHA256:abc"
    assert detail["device"] == "DB 서버"


def test_windows_values_are_saved_by_the_writer(app_client, devices):
    project, windows, _ = devices
    body = app_client.post(f"/api/projects/{project}/runs", json={
        "name": "값", "device_ids": [windows]}).json()

    def saved():
        with closing(connect()) as conn:
            return conn.execute("SELECT COUNT(*) FROM samples WHERE run_id = ?", (body["id"],)).fetchone()[0]

    assert _wait_until(lambda: saved() > 0, 5)


def test_run_info_and_list(app_client, devices):
    project, windows, _ = devices
    body = app_client.post(f"/api/projects/{project}/runs", json={
        "name": "조회", "device_ids": [windows]}).json()
    assert app_client.get(f"/api/runs/{body['id']}").json()["name"] == "조회"
    assert app_client.get("/api/runs/999999").status_code == 404
    listed = app_client.get(f"/api/projects/{project}/runs").json()
    assert [r["id"] for r in listed] == [body["id"]]
