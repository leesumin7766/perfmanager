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
    def wait_ready(self, timeout_sec):
        return self.status == "running"  # 실제 수집기처럼 시작 여부로 준비를 알린다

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


def test_linux_without_key_or_password_is_not_connected_and_alone_is_refused(app_client, devices, fakes):
    """15단계: 비밀번호가 없어도 422로 막지 않는다. 그 장비는 '연결 안 됨'이고, 잴 것이 없으면 측정을 만들지 않는다."""
    project, _, _ = devices
    no_key = app_client.post(f"/api/projects/{project}/devices", json={
        "name": "키없음", "kind": "linux", "host": "127.0.0.1", "username": "tester"}).json()["id"]
    response = app_client.post(f"/api/projects/{project}/runs", json={"name": "x", "device_ids": [no_key]})
    assert response.status_code == 502
    assert "연결된 장비가 없습니다" in response.json()["detail"]
    assert "비밀번호가 없어" in response.json()["detail"]
    assert fakes.created == []  # 접속하지 않았다
    with closing(connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0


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


def test_failed_device_start_is_start_failed_and_the_others_continue(app_client, devices, fakes):
    """15단계: 장비 하나가 시작하지 못해도 측정 전체를 취소하지 않는다(옛 규칙: 전부 취소, 502).
    그 장비는 start_failed로 남고, 나머지는 계속 잰다."""
    project, windows, linux = devices
    fakes.fail["내 PC"] = CollectError("typeperf를 실행하지 못했습니다.")
    response = app_client.post(f"/api/projects/{project}/runs", json={
        "name": "실패", "device_ids": [windows, linux]})
    assert response.status_code == 201, response.text
    body = response.json()
    targets = {t["name"]: t for t in body["targets"]}
    assert targets["내 PC"]["start_result"] == "start_failed"
    assert targets["내 PC"]["status"] == "failed"
    assert "typeperf를 실행하지 못했습니다." in targets["내 PC"]["error"]
    assert targets["DB 서버"]["start_result"] is None
    linux_fake = [c for c in fakes.created if c.name == "DB 서버"][0]
    assert linux_fake.status == "running"
    app_client.post(f"/api/runs/{body['id']}/stop", json={"force": True})


def test_unknown_host_key_is_not_connected_and_never_accepted_automatically(app_client, devices, fakes):
    """15단계: 처음 보는 지문은 자동으로 받지 않는다(옛 규칙: 409와 지문). 그 장비는 연결 안 됨이다."""
    project, windows, linux = devices
    fakes.fail["DB 서버"] = HostKeyError("unknown_host_key", "처음 접속하는 서버입니다. 지문을 확인하세요.",
                                         "SHA256:abc")
    response = app_client.post(f"/api/projects/{project}/runs", json={
        "name": "x", "device_ids": [windows, linux]})
    assert response.status_code == 201, response.text
    target = {t["name"]: t for t in response.json()["targets"]}["DB 서버"]
    assert target["start_result"] == "not_connected"
    assert target["error"] == "처음 접속하는 서버입니다. 맵에서 연결을 확인하고 서버 지문을 수락하세요."
    assert "SHA256:abc" not in response.text
    app_client.post(f"/api/runs/{response.json()['id']}/stop", json={"force": True})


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
