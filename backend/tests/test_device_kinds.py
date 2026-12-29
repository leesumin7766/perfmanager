"""29단계: 장비 종류(windows_remote, mac)와 DB 5판. 옮기기는 행과 선을 지키고, 실패하면 원래대로 남는다."""

import sqlite3
from contextlib import closing

import pytest

from perfmanager import db
from perfmanager.config import db_path
from perfmanager.db import create_new_database, init_db
from test_migration import _make_v0


def _version(path) -> int:
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute("PRAGMA user_version").fetchone()[0]


def _make_v4(path) -> None:
    """5판 DB를 만든 뒤, devices와 run_targets를 4판의 CHECK(새 종류 없음)로 바꾸고 판 번호를 4로 둔다."""
    create_new_database(path)
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("BEGIN")
        conn.execute("DROP TABLE devices")
        conn.execute("DROP TABLE run_targets")
        conn.execute(db.DEVICES_DDL.format(name="devices").replace("'linux', 'windows_remote', 'mac'", "'linux'"))
        conn.execute(db.RUN_TARGETS_DDL.format(name="run_targets").replace(
            "'linux', 'windows_remote', 'mac', 'self'", "'linux', 'self'"))
        conn.execute("CREATE UNIQUE INDEX idx_devices_one_windows ON devices (project_id) WHERE kind = 'windows'")
        conn.execute("PRAGMA user_version = 4")
        conn.execute("COMMIT")
        conn.execute("PRAGMA foreign_keys = ON")


def _seed_rows(path) -> None:
    """프로젝트, 장비 셋(이 PC, Linux, 옛 종류가 아닌 VM), 선, 측정, 측정 대상을 넣는다(4판의 종류만)."""
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("INSERT INTO projects (id, name, created_at) VALUES (1, '시험', '2026-12-30 10:00:00')")
        conn.execute("INSERT INTO devices (id, project_id, name, kind, host, port, username, created_at, is_vm, map_x, map_y)"
                     " VALUES (1, 1, 'PC', 'windows', NULL, NULL, NULL, '2026-12-30 10:00:00', 0, 0.1, 0.2)")
        conn.execute("INSERT INTO devices (id, project_id, name, kind, host, port, username, created_at, is_vm, map_x, map_y)"
                     " VALUES (2, 1, 'DB', 'linux', '10.0.0.5', 22, 'me', '2026-12-30 10:00:00', 1, 0.3, 0.4)")
        conn.execute("INSERT INTO device_links (project_id, a_id, b_id) VALUES (1, 1, 2)")
        conn.execute("INSERT INTO runs (id, project_id, name, interval_sec, status, started_at, ended_at)"
                     " VALUES (1, 1, '옛 측정', 1, 'completed', '2026-12-30 10:00:00', '2026-12-30 10:01:00')")
        conn.execute("INSERT INTO run_targets (run_id, device_id, name, kind, status, start_result)"
                     " VALUES (1, 2, 'DB', 'linux', 'completed', NULL)")
        conn.commit()


def _snapshot(path) -> dict:
    with closing(sqlite3.connect(path)) as conn:
        conn.row_factory = sqlite3.Row
        return {
            "version": conn.execute("PRAGMA user_version").fetchone()[0],
            "devices": [tuple(row) for row in conn.execute("SELECT id, name, kind, host, is_vm, map_x FROM devices ORDER BY id")],
            "links": [tuple(row) for row in conn.execute("SELECT id, a_id, b_id FROM device_links ORDER BY id")],
            "targets": [tuple(row) for row in conn.execute("SELECT run_id, name, device_id, kind FROM run_targets ORDER BY rowid")],
            "fk_problems": conn.execute("PRAGMA foreign_key_check").fetchall(),
        }


# ---- 옮기기 ----

def test_version_4_moves_to_5_keeping_rows_links_and_targets(temp_data_dir):
    path = db_path()
    _make_v4(path)
    _seed_rows(path)
    before = _snapshot(path)
    assert before["version"] == 4
    init_db()
    after = _snapshot(path)
    assert after["version"] == 5
    assert after["devices"] == before["devices"]
    assert after["links"] == before["links"]
    assert after["targets"] == before["targets"]
    assert after["fk_problems"] == []
    assert path.with_name("perfmanager.v4.bak").exists()


def test_version_4_database_accepts_the_new_kinds_after_the_move(temp_data_dir):
    path = db_path()
    _make_v4(path)
    _seed_rows(path)
    init_db()
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("INSERT INTO devices (project_id, name, kind, created_at) VALUES (1, 'W', 'windows_remote', 'x')")
        conn.execute("INSERT INTO devices (project_id, name, kind, created_at) VALUES (1, 'M', 'mac', 'x')")
        conn.execute("INSERT INTO run_targets (run_id, name, kind, status) VALUES (1, 'M', 'mac', 'running')")
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO devices (project_id, name, kind, created_at) VALUES (1, 'X', 'solaris', 'x')")


def test_version_0_database_gets_the_new_kinds_too(temp_data_dir):
    path = db_path()
    _make_v0(path)
    init_db()
    assert _version(path) == 5
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("INSERT INTO devices (project_id, name, kind, created_at) VALUES (1, 'W', 'windows_remote', 'x')")
        conn.execute("INSERT INTO devices (project_id, name, kind, created_at) VALUES (1, 'M', 'mac', 'x')")
        conn.commit()
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_failed_move_leaves_version_4_and_the_old_rows(temp_data_dir, monkeypatch):
    path = db_path()
    _make_v4(path)
    _seed_rows(path)
    before = _snapshot(path)

    def broken(conn):
        raise RuntimeError("시험용 실패")

    monkeypatch.setattr(db, "_check_foreign_keys", broken)
    with pytest.raises(RuntimeError):
        init_db()
    after = _snapshot(path)
    assert after["version"] == 4
    assert after["devices"] == before["devices"]
    assert after["links"] == before["links"]
    assert after["targets"] == before["targets"]


def test_newer_database_is_refused_without_change(temp_data_dir):
    path = db_path()
    create_new_database(path)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA user_version = 6")
        conn.commit()
    with pytest.raises(db.DatabaseVersionError):
        init_db()
    assert _version(path) == 6


# ---- API: 종류 만들기와 바꾸기 ----

def _device(client, project_id, **body):
    return client.post(f"/api/projects/{project_id}/devices", json=body)


def test_new_remote_kinds_are_created_with_optional_connection_and_vm_flag(client, project_id):
    windows = _device(client, project_id, name="원격 Windows", kind="windows_remote", host="10.0.0.7",
                      username="admin", is_vm=True)
    assert windows.status_code == 201
    assert windows.json()["kind"] == "windows_remote"
    assert windows.json()["is_vm"] is True
    mac = _device(client, project_id, name="맥", kind="mac")
    assert mac.status_code == 201
    assert mac.json()["port"] == 22
    assert mac.json()["host"] is None


def test_unknown_kind_and_vm_on_this_pc_are_422(client, project_id):
    assert _device(client, project_id, name="x", kind="solaris").status_code == 422
    assert _device(client, project_id, name="pc", kind="windows", is_vm=True).status_code == 422


def test_patch_kind_moves_between_connected_kinds_and_clears_the_memory_total(client, project_id):
    created = _device(client, project_id, name="서버", kind="linux", host="10.0.0.5", username="me").json()
    with closing(sqlite3.connect(db_path())) as conn:
        conn.execute("UPDATE devices SET mem_total_bytes = 123 WHERE id = ?", (created["id"],))
        conn.commit()
    response = client.patch(f"/api/devices/{created['id']}", json={"kind": "mac"})
    assert response.status_code == 200
    assert response.json()["kind"] == "mac"
    assert response.json()["mem_total_bytes"] is None
    back = client.patch(f"/api/devices/{created['id']}", json={"kind": "windows_remote"})
    assert back.status_code == 200


def test_patch_kind_refuses_this_pc_in_either_direction(client, project_id):
    pc = _device(client, project_id, name="이 PC", kind="windows").json()
    linux = _device(client, project_id, name="서버", kind="linux", host="10.0.0.5", username="me").json()
    assert client.patch(f"/api/devices/{linux['id']}", json={"kind": "windows"}).status_code == 422
    assert client.patch(f"/api/devices/{pc['id']}", json={"kind": "mac"}).status_code == 422


def test_patch_kind_refuses_unknown_kind_and_vm_change(client, project_id):
    linux = _device(client, project_id, name="서버", kind="linux", host="10.0.0.5", username="me").json()
    assert client.patch(f"/api/devices/{linux['id']}", json={"kind": "solaris"}).status_code == 422
    assert client.patch(f"/api/devices/{linux['id']}", json={"is_vm": True}).status_code == 422


def test_patch_kind_during_a_run_is_409(client, project_id):
    linux = _device(client, project_id, name="서버", kind="linux", host="10.0.0.5", username="me").json()
    with closing(sqlite3.connect(db_path())) as conn:
        conn.execute("INSERT INTO runs (project_id, name, interval_sec, status, started_at)"
                     " VALUES (?, '진행', 1, 'running', '2026-12-30 10:00:00')", (project_id,))
        run_id = conn.execute("SELECT id FROM runs ORDER BY id DESC LIMIT 1").fetchone()[0]
        conn.execute("INSERT INTO run_targets (run_id, device_id, name, kind, status) VALUES (?, ?, '서버', 'linux', 'running')",
                     (run_id, linux["id"]))
        conn.commit()
    response = client.patch(f"/api/devices/{linux['id']}", json={"kind": "mac"})
    assert response.status_code == 409
