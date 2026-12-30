"""15단계 서버: DB 판 3, 장비 수정(PATCH), 관계 선, 연결되지 않은 장비가 있어도 측정.

포트 8000은 쓰지 않는다. 가짜 수집기와 가짜 작업을 쓰므로 실제 SSH나 부하 도구를 쓰지 않는다.
"""

import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from perfmanager import db
from perfmanager.collectors.base import CollectError, Sample
from perfmanager.db import db_path, init_db, now_text
from perfmanager.main import create_app
from perfmanager.runs import Factories
from perfmanager.ssh import ConnectStepError

SECRET = "pw-15-map-secret-7731"


# ---- 옛 판 DB를 손으로 만든다(판 1, 판 2). 지금 DDL이 아니라 그 판의 모양을 그대로 쓴다. ----

V2_DDL = """
CREATE TABLE projects (id INTEGER PRIMARY KEY, name TEXT NOT NULL, start_date TEXT, end_date TEXT,
    created_at TEXT NOT NULL);
CREATE TABLE devices (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('windows', 'linux')), host TEXT, port INTEGER,
    username TEXT, key_path TEXT, mem_total_bytes INTEGER, created_at TEXT NOT NULL, UNIQUE (project_id, name));
CREATE UNIQUE INDEX idx_devices_one_windows ON devices (project_id) WHERE kind = 'windows';
CREATE TABLE runs (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL, interval_sec INTEGER NOT NULL DEFAULT 1, duration_sec INTEGER,
    status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'failed')), started_at TEXT NOT NULL,
    ended_at TEXT, job TEXT, job_result TEXT);
CREATE TABLE samples (run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE, time TEXT NOT NULL,
    target TEXT NOT NULL, metric TEXT NOT NULL, value REAL NOT NULL);
CREATE TABLE run_targets (run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    device_id INTEGER REFERENCES devices(id) ON DELETE SET NULL, name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('windows', 'linux', 'self', 'llm', 'load')),
    status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'failed')), error TEXT, log_file TEXT,
    missing_metrics TEXT NOT NULL DEFAULT '[]', clock_offset_sec REAL, remote_info TEXT,
    PRIMARY KEY (run_id, name));
CREATE TABLE llm_models (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL, api TEXT NOT NULL CHECK (api IN ('ollama', 'openai')), base_url TEXT NOT NULL,
    model TEXT NOT NULL, needs_key INTEGER NOT NULL CHECK (needs_key IN (0, 1)), created_at TEXT NOT NULL,
    UNIQUE (project_id, name));
CREATE TABLE llm_answers (run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE, target TEXT NOT NULL,
    prompt_index INTEGER NOT NULL, repeat_index INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('completed', 'failed', 'cancelled')), error TEXT, text TEXT,
    started_at TEXT NOT NULL, metrics TEXT, PRIMARY KEY (run_id, target, prompt_index, repeat_index));
"""


def _make_old_db(path: Path, version: int) -> None:
    """판 2 DB(또는 판 1: runs에 job_result가 없다)를 만들고 행을 몇 개 넣는다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    ddl = V2_DDL
    if version == 1:
        ddl = ddl.replace(", job_result TEXT", "")
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript(ddl)
        conn.execute("INSERT INTO projects (id, name, created_at) VALUES (1, '옛 프로젝트', '2026-12-26 10:00:00')")
        conn.execute("INSERT INTO devices (id, project_id, name, kind, host, port, username, key_path, created_at)"
                     " VALUES (1, 1, '내 PC', 'windows', NULL, NULL, NULL, NULL, '2026-12-26 10:00:00')")
        conn.execute("INSERT INTO devices (id, project_id, name, kind, host, port, username, key_path, created_at)"
                     " VALUES (2, 1, 'DB 서버', 'linux', '192.0.2.5', 22, 'u', '/k', '2026-12-26 10:00:00')")
        conn.execute("INSERT INTO runs (id, project_id, name, interval_sec, status, started_at, ended_at)"
                     " VALUES (1, 1, '옛 측정', 1, 'completed', '2026-12-26 10:00:00', '2026-12-26 10:05:00')")
        conn.execute("INSERT INTO run_targets (run_id, device_id, name, kind, status) VALUES (1, 1, '내 PC', 'windows', 'completed')")
        conn.execute("INSERT INTO samples (run_id, time, target, metric, value) VALUES (1, '2026-12-26 10:00:01', '내 PC', 'cpu_percent', 12.5)")
        conn.execute(f"PRAGMA user_version = {version}")
        conn.commit()


def _snapshot(path: Path) -> dict:
    with closing(sqlite3.connect(path)) as conn:
        return {
            "version": conn.execute("PRAGMA user_version").fetchone()[0],
            "projects": conn.execute("SELECT * FROM projects ORDER BY id").fetchall(),
            "devices": conn.execute("SELECT id, project_id, name, kind, host, port, username, key_path,"
                                    " mem_total_bytes, created_at FROM devices ORDER BY id").fetchall(),
            "samples": conn.execute("SELECT * FROM samples ORDER BY rowid").fetchall(),
        }


# ---- DB 판 3 ----

def test_v2_database_moves_to_v3_keeping_rows_and_leaves_a_backup(temp_data_dir):
    path = db_path()
    _make_old_db(path, 2)
    before = _snapshot(path)
    init_db()
    after = _snapshot(path)
    assert after["version"] == db.SCHEMA_VERSION == 5
    assert after["projects"] == before["projects"]
    assert after["samples"] == before["samples"]
    assert [row[:10] for row in after["devices"]] == before["devices"]
    backup = path.with_name("perfmanager.v2.bak")
    assert backup.exists()
    assert _snapshot(backup)["version"] == 2  # 바꾸기 전 DB 그대로


def test_v1_database_goes_through_v2_to_v3(temp_data_dir):
    path = db_path()
    _make_old_db(path, 1)
    init_db()
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 5  # 29단계: 체인은 5판까지 간다
        assert {"is_vm", "map_x", "map_y"} <= {row[1] for row in conn.execute("PRAGMA table_info(devices)")}
        assert conn.execute("SELECT COUNT(*) FROM device_links").fetchone()[0] == 0
    assert path.with_name("perfmanager.v1.bak").exists()
    assert path.with_name("perfmanager.v2.bak").exists()


def test_failure_in_the_middle_keeps_the_v2_database(temp_data_dir, monkeypatch):
    path = db_path()
    _make_old_db(path, 2)
    before = _snapshot(path)

    def broken(conn):
        raise sqlite3.OperationalError("시험용 중간 실패")

    monkeypatch.setattr(db, "_create_device_links", broken)
    with pytest.raises(sqlite3.OperationalError):
        init_db()
    # 열 추가도 되돌아갔다. 판 번호와 행은 바꾸기 전과 같다.
    with closing(sqlite3.connect(path)) as conn:
        assert "is_vm" not in {row[1] for row in conn.execute("PRAGMA table_info(devices)")}
        assert "start_result" not in {row[1] for row in conn.execute("PRAGMA table_info(run_targets)")}
    assert _snapshot(path) == before


def test_second_start_changes_nothing_after_v3(temp_data_dir):
    path = db_path()
    _make_old_db(path, 2)
    init_db()
    digest = path.read_bytes()
    init_db()
    assert path.read_bytes() == digest


def test_newer_version_is_refused_without_changes(temp_data_dir):
    path = db_path()
    _make_old_db(path, 2)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(f"PRAGMA user_version = {db.SCHEMA_VERSION + 1}")
        conn.commit()
    digest = path.read_bytes()
    with pytest.raises(db.DatabaseVersionError):
        init_db()
    assert path.read_bytes() == digest


# ---- 장비 수정(PATCH) ----

LINUX = {"name": "DB 서버", "kind": "linux", "host": "192.0.2.10", "username": "tester", "key_path": "/k/id"}


@pytest.fixture
def client(temp_data_dir):
    app = create_app(FakeFactories(), run_options={"watch_sec": 0.2, "retry_sec": 0.2})
    client = TestClient(app, base_url="http://localhost")
    client.app_ref = app
    yield client
    for run in list(app.state.runs._active.values()):
        run.abort()
        app.state.runs._active.pop(run.run_id, None)


@pytest.fixture
def project(client):
    return client.post("/api/projects", json={"name": "지도"}).json()["id"]


def _device(client, project, body):
    response = client.post(f"/api/projects/{project}/devices", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_patch_changes_only_the_sent_fields(client, project):
    device = _device(client, project, LINUX)
    response = client.patch(f"/api/devices/{device['id']}", json={"map_x": 0.25, "map_y": 0.5})
    assert response.status_code == 200
    body = response.json()
    assert (body["map_x"], body["map_y"]) == (0.25, 0.5)
    assert body["host"] == "192.0.2.10" and body["name"] == "DB 서버"


def test_patch_name_conflicts_and_reserved_name(client, project):
    _device(client, project, {"name": "웹", "kind": "linux"})
    other = _device(client, project, LINUX)
    assert client.patch(f"/api/devices/{other['id']}", json={"name": "웹"}).status_code == 409
    assert client.patch(f"/api/devices/{other['id']}", json={"name": "perfmanager"}).status_code == 422
    client.post(f"/api/projects/{project}/llm-models", json={
        "name": "모델이름", "api": "ollama", "base_url": "http://127.0.0.1:9", "model": "m"})
    assert client.patch(f"/api/devices/{other['id']}", json={"name": "모델이름"}).status_code == 409


def test_patch_refuses_kind_and_is_vm(client, project):
    device = _device(client, project, LINUX)
    assert client.patch(f"/api/devices/{device['id']}", json={"kind": "windows"}).status_code == 422
    assert client.patch(f"/api/devices/{device['id']}", json={"is_vm": True}).status_code == 422


def test_patch_windows_only_name_and_position(client, project):
    windows = _device(client, project, {"name": "내 PC", "kind": "windows"})
    assert client.patch(f"/api/devices/{windows['id']}", json={"host": "192.0.2.1"}).status_code == 422
    response = client.patch(f"/api/devices/{windows['id']}", json={"name": "내 노트북", "map_x": 0.4})
    assert response.status_code == 200
    assert response.json()["name"] == "내 노트북"


def test_patch_connection_while_measuring_is_409_but_name_and_position_are_allowed(client, project, monkeypatch):
    device = _device(client, project, LINUX)
    monkeypatch.setattr(client.app_ref.state.runs, "_db_has_running_run", lambda: False)
    with closing(db.connect()) as conn, conn:
        conn.execute("INSERT INTO runs (id, project_id, name, interval_sec, status, started_at)"
                     " VALUES (50, ?, '진행', 1, 'running', ?)", (project, now_text()))
        conn.execute("INSERT INTO run_targets (run_id, device_id, name, kind, status)"
                     " VALUES (50, ?, 'DB 서버', 'linux', 'running')", (device["id"],))
    assert client.patch(f"/api/devices/{device['id']}", json={"host": "192.0.2.99"}).status_code == 409
    assert client.patch(f"/api/devices/{device['id']}", json={"name": "새 이름", "map_y": 0.1}).status_code == 200


def test_patch_host_change_clears_the_memory_total(client, project):
    device = _device(client, project, LINUX)
    with closing(db.connect()) as conn, conn:
        conn.execute("UPDATE devices SET mem_total_bytes = 8589934592 WHERE id = ?", (device["id"],))
    response = client.patch(f"/api/devices/{device['id']}", json={"host": "192.0.2.77"})
    assert response.json()["mem_total_bytes"] is None
    with closing(db.connect()) as conn, conn:
        conn.execute("UPDATE devices SET mem_total_bytes = 8589934592 WHERE id = ?", (device["id"],))
    same = client.patch(f"/api/devices/{device['id']}", json={"host": "192.0.2.77"})
    assert same.json()["mem_total_bytes"] == 8589934592  # 바뀌지 않았으면 그대로


def test_patch_position_range_and_key_content(client, project):
    device = _device(client, project, LINUX)
    assert client.patch(f"/api/devices/{device['id']}", json={"map_x": 1.5}).status_code == 422
    assert client.patch(f"/api/devices/{device['id']}", json={"key_path": "-----BEGIN OPENSSH"}).status_code == 422


def test_check_without_host_is_422_before_any_connection(client, project):
    device = _device(client, project, {"name": "빈 장비", "kind": "linux"})
    response = client.post(f"/api/devices/{device['id']}/check", json={"password": "x"})
    assert response.status_code == 422
    assert response.json()["detail"] == "접속 정보를 먼저 입력하세요. 맵에서 주소와 계정을 넣을 수 있습니다."


# ---- 관계 선 ----

def test_link_order_is_normalized_and_duplicate_is_409(client, project):
    a = _device(client, project, {"name": "가", "kind": "linux"})
    b = _device(client, project, {"name": "나", "kind": "linux"})
    first = client.post(f"/api/projects/{project}/links", json={"a_id": b["id"], "b_id": a["id"]})
    assert first.status_code == 201
    assert (first.json()["a_id"], first.json()["b_id"]) == tuple(sorted((a["id"], b["id"])))
    assert client.post(f"/api/projects/{project}/links", json={"a_id": a["id"], "b_id": b["id"]}).status_code == 409


def test_link_refusals(client, project):
    windows = _device(client, project, {"name": "내 PC", "kind": "windows"})
    linux = _device(client, project, {"name": "리눅스", "kind": "linux"})
    other_project = client.post("/api/projects", json={"name": "다른"}).json()["id"]
    foreign = _device(client, other_project, {"name": "남의 장비", "kind": "linux"})
    url = f"/api/projects/{project}/links"
    assert client.post(url, json={"a_id": linux["id"], "b_id": linux["id"]}).status_code == 422
    assert client.post(url, json={"a_id": windows["id"], "b_id": linux["id"]}).status_code == 422
    assert client.post(url, json={"a_id": foreign["id"], "b_id": linux["id"]}).status_code == 422


def test_link_is_removed_with_its_device_and_can_be_deleted(client, project):
    a = _device(client, project, {"name": "가", "kind": "linux"})
    b = _device(client, project, {"name": "나", "kind": "linux"})
    link = client.post(f"/api/projects/{project}/links", json={"a_id": a["id"], "b_id": b["id"]}).json()
    assert client.delete(f"/api/links/{link['id']}").status_code == 204
    assert client.delete(f"/api/links/{link['id']}").status_code == 404
    link = client.post(f"/api/projects/{project}/links", json={"a_id": a["id"], "b_id": b["id"]}).json()
    assert client.delete(f"/api/devices/{a['id']}").status_code == 204
    assert client.get(f"/api/projects/{project}/links").json() == []
    assert link["id"] not in [row["id"] for row in client.get(f"/api/projects/{project}/links").json()]


# ---- 연결되지 않은 장비가 있어도 측정 ----

class FakeWindows:
    def __init__(self, name, log_path, on_sample, interval_sec, owner):
        self.name = name
        self.on_sample = on_sample
        self.owner = owner
        self.status = "stopped"
        self.error = None

    def start(self):
        if self.name in self.owner.windows_start_error:
            raise CollectError("typeperf를 실행하지 못했습니다(시험).")
        self.status = "running"
        self.on_sample(Sample(now_text(), self.name, "cpu_percent", 10.0))
        if self.name in self.owner.windows_fail_after_start:
            self.status = "failed"
            self.error = "수집이 실패했습니다(시험)."

    def stop(self):
        if self.status == "running":
            self.status = "stopped"

    def missing_metrics(self):
        return []

    def wait_ready(self, timeout_sec):
        return self.status == "running"  # 실제 수집기처럼 머리글 대신 시작 여부로 준비를 알린다


class FakeLinux:
    def __init__(self, name, ssh_target, log_path, on_sample, interval_sec, duration_sec, owner):
        self.name = name
        self.owner = owner
        self.status = "stopped"
        self.error = None
        self.remote_info = {}
        self.clock_offset_sec = 0.0
        self.password = ssh_target.password

    def start(self):
        self.owner.started.append(self.name)
        time.sleep(self.owner.linux_delay.get(self.name, 0.0))
        if self.name in self.owner.linux_connect_error:
            raise self.owner.linux_connect_error[self.name]
        self.status = "running"

    def stop(self):
        self.status = "stopped"

    def missing_metrics(self):
        return []


class FakeJob:
    kind = "llm"

    def __init__(self, owner):
        self._owner = owner
        self._done = False

    def target_names(self):
        return ["모델"]  # 실제 작업의 대상 이름은 LLM 모델 이름이다(runs._prepare_job이 DB에 같은 이름을 적는다)

    def start(self):
        self._owner.job_started.set()

    @property
    def finished(self):
        return self._done

    def stop(self, wait_sec):
        self._done = True
        return True

    def target_states(self):
        return {"모델": ("completed" if self._done else "running", None)}

    def result_json(self):
        return None


class FakeFactories(Factories):
    def __init__(self):
        self.windows_start_error = set()
        self.windows_fail_after_start = set()
        self.linux_connect_error = {}
        self.linux_delay = {}
        self.started = []
        self.job_started = threading.Event()

    def windows(self, name, log_path, on_sample, interval_sec):
        return FakeWindows(name, log_path, on_sample, interval_sec, self)

    def linux(self, name, ssh_target, log_path, on_sample, interval_sec, duration_sec):
        return FakeLinux(name, ssh_target, log_path, on_sample, interval_sec, duration_sec, self)

    def llm(self, **kwargs):
        return FakeJob(self)


def _run_body(name, device_ids, **extra):
    return {"name": name, "device_ids": device_ids, **extra}


def _targets(response_json):
    return {t["name"]: t for t in response_json["targets"]}


def test_partly_connected_run_completes_and_records_why_the_other_did_not_start(client, project):
    windows = _device(client, project, {"name": "내 PC", "kind": "windows"})
    linux = _device(client, project, {"name": "DB 서버", "kind": "linux", "host": "192.0.2.10",
                                      "username": "tester"})  # 키도 비밀번호도 없다
    response = client.post(f"/api/projects/{project}/runs", json=_run_body("일부", [windows["id"], linux["id"]]))
    assert response.status_code == 201, response.text
    body = response.json()
    targets = _targets(body)
    assert targets["DB 서버"]["start_result"] == "not_connected"
    assert targets["DB 서버"]["status"] == "failed"
    assert targets["내 PC"]["start_result"] is None
    stopped = client.post(f"/api/runs/{body['id']}/stop", json={"force": True})
    assert stopped.status_code == 200, stopped.text
    final = client.get(f"/api/runs/{body['id']}").json()
    assert final["status"] == "completed"  # 시작한 장비는 모두 정상이다. 못 시작한 장비는 실패로 세지 않는다.
    stats = client.get(f"/api/runs/{body['id']}/stats")
    assert stats.status_code == 200
    assert "DB 서버" not in stats.text  # 시작하지 못한 장비는 그래프와 요약 숫자를 만들지 않는다


def test_all_unconnected_without_a_job_is_502_and_leaves_nothing(client, project, tmp_path):
    linux = _device(client, project, {"name": "웹", "kind": "linux", "host": "192.0.2.10", "username": "t"})
    response = client.post(f"/api/projects/{project}/runs", json=_run_body("없음", [linux["id"]]))
    assert response.status_code == 502
    assert "측정을 시작하지 못했습니다. 연결된 장비가 없습니다." in response.json()["detail"]
    assert "웹" in response.json()["detail"]
    with closing(db.connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
    runs_dir = tmp_path / "runs"
    assert not runs_dir.exists() or not any(runs_dir.iterdir())


def test_all_unconnected_with_a_job_stops_unless_allowed(client, project, tmp_path):
    """24단계: 연결 안 된 장비가 있으면 작업 전에 멈추고, 사용자가 진행을 고르면 전과 같이 시작한다."""
    client.post(f"/api/projects/{project}/llm-models", json={
        "name": "모델", "api": "ollama", "base_url": "http://127.0.0.1:9", "model": "m"})
    model_id = client.get(f"/api/projects/{project}/llm-models").json()[0]["id"]
    linux = _device(client, project, {"name": "웹", "kind": "linux", "host": "192.0.2.10", "username": "t"})
    body = _run_body("작업", [linux["id"]], job={"type": "llm", "model_ids": [model_id], "prompts": ["안녕"]})
    refused = client.post(f"/api/projects/{project}/runs", json=body)
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["code"] == "devices_not_ready"
    assert [d["name"] for d in refused.json()["detail"]["devices"]] == ["웹"]
    assert client.get(f"/api/projects/{project}/runs").json() == []
    response = client.post(f"/api/projects/{project}/runs", json={**body, "allow_missing_devices": True})
    assert response.status_code == 201, response.text
    assert _targets(response.json())["웹"]["start_result"] == "not_connected"
    assert _targets(response.json())["모델"]["status"] == "running"
    client.post(f"/api/runs/{response.json()['id']}/stop", json={"force": True})


def test_connect_failure_is_not_connected_and_start_failure_is_start_failed(client, project):
    windows = _device(client, project, {"name": "내 PC", "kind": "windows"})
    key = {"name": "키장비", "kind": "linux", "host": "192.0.2.10", "username": "t", "key_path": "/k"}
    pw = {"name": "비번장비", "kind": "linux", "host": "192.0.2.11", "username": "t"}
    keyed = _device(client, project, key)
    _device(client, project, pw)
    fakes = client.app_ref.state.runs.factories
    fakes.linux_connect_error["키장비"] = ConnectStepError("서버에 연결하지 못했습니다.")
    fakes.windows_start_error.add("내 PC")
    response = client.post(f"/api/projects/{project}/runs", json=_run_body(
        "구분", [windows["id"], keyed["id"]]))
    assert response.status_code == 502  # 시작한 장비가 하나도 없다
    fakes.linux_connect_error.clear()
    response = client.post(f"/api/projects/{project}/runs", json=_run_body("구분2", [windows["id"], keyed["id"]]))
    assert response.status_code == 201
    targets = _targets(response.json())
    assert targets["내 PC"]["start_result"] == "start_failed"
    assert targets["키장비"]["start_result"] is None
    client.post(f"/api/runs/{response.json()['id']}/stop", json={"force": True})


def test_a_started_device_that_fails_later_makes_the_run_failed(client, project):
    windows = _device(client, project, {"name": "내 PC", "kind": "windows"})
    linux = _device(client, project, {"name": "웹", "kind": "linux", "host": "192.0.2.10", "username": "t"})
    client.app_ref.state.runs.factories.windows_fail_after_start.add("내 PC")
    response = client.post(f"/api/projects/{project}/runs", json=_run_body("중간 실패", [windows["id"], linux["id"]]))
    assert response.status_code == 201
    client.post(f"/api/runs/{response.json()['id']}/stop", json={"force": True})
    final = client.get(f"/api/runs/{response.json()['id']}").json()
    assert final["status"] == "failed"
    assert _targets(final)["내 PC"]["start_result"] is None
    assert _targets(final)["웹"]["start_result"] == "not_connected"


def test_linux_devices_start_at_the_same_time(client, project):
    fakes = client.app_ref.state.runs.factories
    fakes.linux_delay = {"느린 A": 1.0, "느린 B": 1.0}
    first = _device(client, project, {"name": "느린 A", "kind": "linux", "host": "192.0.2.10", "username": "t",
                                      "key_path": "/k"})
    second = _device(client, project, {"name": "느린 B", "kind": "linux", "host": "192.0.2.11", "username": "t",
                                       "key_path": "/k"})
    started = time.monotonic()
    response = client.post(f"/api/projects/{project}/runs", json=_run_body("동시", [first["id"], second["id"]]))
    elapsed = time.monotonic() - started
    assert response.status_code == 201
    assert elapsed < 1.9, f"두 장비가 한 대씩 기다렸다: {elapsed:.2f}초"
    client.post(f"/api/runs/{response.json()['id']}/stop", json={"force": True})


def test_password_is_not_in_db_response_or_files_when_the_device_is_started(client, project, tmp_path):
    linux = _device(client, project, {"name": "웹", "kind": "linux", "host": "192.0.2.10", "username": "t"})
    windows = _device(client, project, {"name": "내 PC", "kind": "windows"})
    response = client.post(f"/api/projects/{project}/runs", json=_run_body(
        "비번", [windows["id"], linux["id"]], passwords={str(linux["id"]): SECRET}))
    assert response.status_code == 201
    assert SECRET not in response.text
    assert SECRET.encode() not in db_path().read_bytes()
    for path in (tmp_path / "runs").rglob("*"):
        if path.is_file():
            assert SECRET.encode() not in path.read_bytes()
    client.post(f"/api/runs/{response.json()['id']}/stop", json={"force": True})


def test_unknown_host_key_is_not_connected_with_the_map_sentence(client, project):
    windows = _device(client, project, {"name": "내 PC", "kind": "windows"})
    linux = _device(client, project, {"name": "새 서버", "kind": "linux", "host": "192.0.2.10", "username": "t",
                                      "key_path": "/k"})
    from perfmanager.ssh import HostKeyError

    client.app_ref.state.runs.factories.linux_connect_error["새 서버"] = HostKeyError(
        "unknown_host_key", "처음 접속하는 서버입니다. 지문을 확인하세요.", "SHA256:zz")
    response = client.post(f"/api/projects/{project}/runs", json=_run_body("지문", [windows["id"], linux["id"]]))
    assert response.status_code == 201
    target = _targets(response.json())["새 서버"]
    assert target["start_result"] == "not_connected"
    assert target["error"] == "처음 접속하는 서버입니다. 맵에서 연결을 확인하고 서버 지문을 수락하세요."
    assert "SHA256:zz" not in response.text
    client.post(f"/api/runs/{response.json()['id']}/stop", json={"force": True})


def test_export_lists_the_unconnected_device_without_a_sheet_or_empty_rows(client, project, tmp_path):
    """15단계 검수 3: 엑셀의 대상 상태. 시작하지 못한 장비는 시트와 빈 통계 행을 만들지 않고, 정보 시트에만 이유가 나온다."""
    from io import BytesIO

    import openpyxl

    windows = _device(client, project, {"name": "내 PC", "kind": "windows"})
    linux = _device(client, project, {"name": "빠진 서버", "kind": "linux", "host": "192.0.2.10", "username": "t"})
    response = client.post(f"/api/projects/{project}/runs", json=_run_body("엑셀", [windows["id"], linux["id"]]))
    assert response.status_code == 201, response.text
    run_id = response.json()["id"]
    client.post(f"/api/runs/{run_id}/stop", json={"force": True})
    exported = client.get(f"/api/runs/{run_id}/export")
    assert exported.status_code == 200, exported.text
    workbook = openpyxl.load_workbook(BytesIO(exported.content))
    assert not any("빠진 서버" in title for title in workbook.sheetnames)
    info = workbook["측정 정보"]
    cells = [str(cell.value) for row in info.iter_rows() for cell in row if cell.value is not None]
    assert "연결 안 됨" in cells
