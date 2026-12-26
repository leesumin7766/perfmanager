"""시작 오류 처리(4-1 결함 1~5 수정)와 장비 상태 저장을 확인한다. 가짜 수집기를 쓴다."""

import shutil
import sqlite3
import threading
import time
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from perfmanager import run_store
from perfmanager.db import connect
from perfmanager.main import create_app
from perfmanager.ssh import HostKeyError
from run_fakes import FakeClock, FakeFactories


@pytest.fixture
def env():
    fakes = FakeFactories()
    clock = FakeClock()
    app = create_app(fakes, run_options={"clock": clock, "watch_sec": 0.05, "retry_sec": 0.2})
    client = TestClient(app, base_url="http://localhost")
    yield app, client, fakes
    for run in list(app.state.runs._active.values()):
        run.abort()
        app.state.runs._forget(run.run_id)


def _devices(client):
    project = client.post("/api/projects", json={"name": "오류"}).json()["id"]
    url = f"/api/projects/{project}/devices"
    windows = client.post(url, json={"name": "내 PC", "kind": "windows"}).json()["id"]
    linux = client.post(url, json={"name": "DB 서버", "kind": "linux", "host": "127.0.0.1", "port": 2222,
                                   "username": "tester", "key_path": "/unused/key"}).json()["id"]
    return project, windows, linux


def _db_count(sql, *args):
    with closing(connect()) as conn:
        return conn.execute(sql, args).fetchone()[0]


def test_runs_folder_is_a_file_gives_502_and_frees_the_slot(env, tmp_path):
    app, client, fakes = env
    project, windows, linux = _devices(client)
    (tmp_path / "runs").write_text("파일", encoding="utf-8")  # 폴더를 만들 수 없게 한다
    response = client.post(f"/api/projects/{project}/runs", json={"name": "x", "device_ids": [windows]})
    assert response.status_code == 502
    assert "측정을 시작하지 못했습니다" in response.json()["detail"]
    assert app.state.runs._active == {}
    assert _db_count("SELECT COUNT(*) FROM runs") == 0
    (tmp_path / "runs").unlink()
    assert client.post(f"/api/projects/{project}/runs", json={"name": "y", "device_ids": [windows]}).status_code == 201


def test_failure_after_all_started_rolls_back(env, monkeypatch):
    app, client, fakes = env
    project, windows, linux = _devices(client)

    def broken(run_id, started_at):
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(run_store, "update_run_started", broken)
    response = client.post(f"/api/projects/{project}/runs", json={"name": "x", "device_ids": [linux, windows]})
    assert response.status_code == 502
    assert all(c.status != "running" for c in fakes.created)  # 모두 멈췄다
    assert app.state.runs._active == {}
    assert _db_count("SELECT COUNT(*) FROM runs") == 0


def test_host_key_409_keeps_fields_when_cleanup_leaves_something(env, monkeypatch, tmp_path):
    app, client, fakes = env
    project, windows, linux = _devices(client)
    fakes.start_errors["DB 서버"] = None  # 아래에서 직접 예외를 낸다
    real_linux = fakes.linux

    def linux_with_hostkey(name, ssh_target, log_path, on_sample, interval_sec, duration_sec):
        collector = real_linux(name, ssh_target, log_path, on_sample, interval_sec, duration_sec)

        def refuse():
            raise HostKeyError("unknown_host_key", "처음 접속하는 서버입니다. 지문을 확인하세요.", "SHA256:zzz")
        collector.start = refuse
        return collector

    monkeypatch.setattr(fakes, "linux", linux_with_hostkey)
    windows_fake_start = fakes.windows
    monkeypatch.setattr(shutil, "rmtree", lambda *a, **k: (_ for _ in ()).throw(OSError("잠긴 파일")))
    response = client.post(f"/api/projects/{project}/runs", json={"name": "x", "device_ids": [linux, windows]})
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert isinstance(detail, dict)
    assert detail["code"] == "unknown_host_key"
    assert detail["fingerprint"] == "SHA256:zzz"
    assert detail["device"] == "DB 서버"
    assert "처음 접속하는 서버입니다" in detail["message"]
    assert "정리하지 못한 것" in detail["message"]
    assert "로그 폴더" in detail["message"]


def test_bad_password_key_gives_422_not_500(env):
    app, client, fakes = env
    project, windows, linux = _devices(client)
    response = client.post(f"/api/projects/{project}/runs", json={
        "name": "x", "device_ids": [linux], "passwords": {"²": "pw"}})
    assert response.status_code == 422


def test_writer_survives_db_failure_and_marks_device_failed(env, monkeypatch):
    app, client, fakes = env
    project, windows, linux = _devices(client)
    broken = threading.Event()
    real_connect = run_store.connect

    def flaky_connect(*args, **kwargs):
        # 저장 스레드의 연결만 막는다. 시작 기록은 정상이어야 한다.
        if broken.is_set() and threading.current_thread().name == "value-writer":
            raise sqlite3.OperationalError("database or disk is full")
        return real_connect(*args, **kwargs)

    monkeypatch.setattr(run_store, "connect", flaky_connect)
    body = client.post(f"/api/projects/{project}/runs", json={"name": "x", "device_ids": [windows]}).json()
    broken.set()
    run = app.state.runs.get(body["id"])
    assert _wait_for(lambda: run.targets["내 PC"].status == "failed", 3)
    assert run.writer._thread.is_alive()  # 저장 스레드는 죽지 않았다
    info = client.get(f"/api/runs/{body['id']}").json()
    assert {t["name"]: t["status"] for t in info["targets"]}["내 PC"] == "failed"  # 메모리 기준
    broken.clear()
    assert _wait_for(lambda: _db_status(body["id"], "내 PC") == "failed", 3)  # DB가 회복되면 다시 쓴다


def test_mark_failed_db_error_is_retried_later(env, monkeypatch):
    app, client, fakes = env
    project, windows, linux = _devices(client)
    failing = threading.Event()
    real_update = run_store.update_target

    def flaky_update(run_id, name, **fields):
        if failing.is_set():
            raise sqlite3.OperationalError("disk full")
        return real_update(run_id, name, **fields)

    monkeypatch.setattr(run_store, "update_target", flaky_update)
    body = client.post(f"/api/projects/{project}/runs", json={"name": "x", "device_ids": [windows]}).json()
    run = app.state.runs.get(body["id"])
    failing.set()  # 시작 뒤에만 DB를 막는다
    run._fail(run.targets["내 PC"], "테스트 실패")
    assert run.targets["내 PC"].status == "failed"
    failing.clear()
    assert _wait_for(lambda: _db_status(body["id"], "내 PC") == "failed", 3)


def _db_status(run_id, name):
    with closing(connect()) as conn:
        row = conn.execute("SELECT status FROM run_targets WHERE run_id = ? AND name = ?", (run_id, name)).fetchone()
        return row["status"] if row else None


def _wait_for(predicate, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()
