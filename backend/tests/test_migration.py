"""기존 DB(0판) 바꾸기 테스트. 0판 DB는 9단계 이전 스키마(schema_v0.py)로 직접 만든다.

확인: 모든 값과 행의 순서(rowid)가 그대로, 백업이 생김, 두 번 실행해도 그대로, 중간 실패는 원래대로,
더 새 판은 아무것도 바꾸지 않고 멈춤, 백업 이름은 덮어쓰지 않음, 외래 키가 깨지지 않음.
실제 data/ 폴더는 쓰지 않는다(테스트의 임시 데이터 폴더만 쓴다).
"""

import hashlib
import sqlite3
from contextlib import closing

import pytest

from perfmanager import db
from perfmanager.config import db_path
from perfmanager.db import DatabaseVersionError, init_db
from schema_v0 import SCHEMA_V0


def _make_v0(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA_V0)
        conn.execute("INSERT INTO projects (id, name, start_date, end_date, created_at) VALUES (1, '시험', NULL, NULL, '2026-12-26 10:00:00')")
        conn.execute("INSERT INTO devices (id, project_id, name, kind, host, port, username, key_path, mem_total_bytes, created_at)"
                     " VALUES (1, 1, 'PC', 'windows', NULL, NULL, NULL, NULL, 8000, '2026-12-26 10:00:00')")
        conn.execute("INSERT INTO devices (id, project_id, name, kind, host, port, username, key_path, mem_total_bytes, created_at)"
                     " VALUES (2, 1, 'DB', 'linux', '10.0.0.5', 22, 'me', NULL, NULL, '2026-12-26 10:00:00')")
        conn.execute("INSERT INTO runs (id, project_id, name, interval_sec, duration_sec, status, started_at, ended_at)"
                     " VALUES (1, 1, '첫 측정', 1, NULL, 'completed', '2026-12-26 10:00:00', '2026-12-26 10:00:05')")
        conn.execute("INSERT INTO runs (id, project_id, name, interval_sec, duration_sec, status, started_at, ended_at)"
                     " VALUES (2, 1, '둘째 측정', 1, NULL, 'failed', '2026-12-26 11:00:00', '2026-12-26 11:00:05')")
        # rowid에 빈자리가 생기도록 넣고 지운다. 옮긴 뒤에도 rowid와 순서가 그대로여야 한다.
        for name, device, kind in [("PC", 1, "windows"), ("DB", 2, "linux"), ("perfmanager", None, "self")]:
            conn.execute("INSERT INTO run_targets (run_id, device_id, name, kind, status, missing_metrics)"
                         " VALUES (1, ?, ?, ?, 'completed', '[]')", (device, name, kind))
        conn.execute("INSERT INTO run_targets (run_id, device_id, name, kind, status, missing_metrics)"
                     " VALUES (2, 1, 'PC', 'windows', 'failed', '[]')")
        conn.execute("DELETE FROM run_targets WHERE run_id = 1 AND name = 'DB'")
        conn.execute("INSERT INTO run_targets (run_id, device_id, name, kind, status, missing_metrics, error)"
                     " VALUES (1, 2, 'DB', 'linux', 'failed', '[\"disk_read_bytes_per_sec\"]', '연결이 끊겼습니다')")
        conn.execute("INSERT INTO samples (run_id, time, target, metric, value) VALUES (1, '2026-12-26 10:00:01', 'PC', 'cpu_percent', 12.5)")
        conn.execute("INSERT INTO samples (run_id, time, target, metric, value) VALUES (1, '2026-12-26 10:00:01', 'PC', 'cpu_percent', 77.0)")
        conn.commit()


def _snapshot(path):
    with closing(sqlite3.connect(path)) as conn:
        out = {}
        for table in ("projects", "devices", "runs", "samples"):
            out[table] = conn.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
        out["run_targets"] = conn.execute("SELECT rowid, * FROM run_targets ORDER BY rowid").fetchall()
        out["version"] = conn.execute("PRAGMA user_version").fetchone()[0]
        return out


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_v0_database_is_migrated_with_all_values_and_row_order(temp_data_dir):
    path = db_path()
    _make_v0(path)
    before = _snapshot(path)
    init_db()
    after = _snapshot(path)
    assert after["version"] == db.SCHEMA_VERSION
    # 바뀌지 않은 표: 모든 열과 순서가 같다
    for table in ("projects", "samples"):
        assert after[table] == before[table], table
    # devices: 원래 열 열 개와 순서는 같고, 15단계 열(is_vm, map_x, map_y)은 뒤에 기본값으로 생긴다
    assert [tuple(row)[:10] for row in after["devices"]] == [tuple(row) for row in before["devices"]]
    assert [tuple(row)[10:] for row in after["devices"]] == [(0, None, None)] * len(before["devices"])
    # runs는 job 열이 뒤에 생겼다. 앞의 여덟 열과 순서는 같다.
    assert [tuple(row)[:8] for row in after["runs"]] == [tuple(row) for row in before["runs"]]
    assert [row[-1] for row in after["runs"]] == [None, None]  # 새 열 job은 NULL이다
    # run_targets: rowid와 원래 열, 순서가 같다. 15단계 열 start_result는 뒤에 NULL로 생긴다.
    assert [tuple(row)[:11] for row in after["run_targets"]] == [tuple(row) for row in before["run_targets"]]
    assert [tuple(row)[11:] for row in after["run_targets"]] == [(None,)] * len(before["run_targets"])


def test_backup_is_created_and_matches_original(temp_data_dir):
    path = db_path()
    _make_v0(path)
    before = _snapshot(path)
    init_db()
    backup = path.with_name("perfmanager.v0.bak")
    assert backup.exists()
    copied = _snapshot(backup)
    assert copied["version"] == 0  # 백업은 옛 판 그대로다
    assert copied["run_targets"] == before["run_targets"]
    assert copied["samples"] == before["samples"]


def test_foreign_keys_are_consistent_after_migration(temp_data_dir):
    path = db_path()
    _make_v0(path)
    init_db()
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_llm_kind_is_allowed_after_migration(temp_data_dir):
    path = db_path()
    _make_v0(path)
    init_db()
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("INSERT INTO run_targets (run_id, device_id, name, kind, status) VALUES (2, NULL, 'llm-a', 'llm', 'running')")
        conn.execute("INSERT INTO run_targets (run_id, device_id, name, kind, status) VALUES (2, NULL, 'load-a', 'load', 'running')")
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO run_targets (run_id, device_id, name, kind, status) VALUES (2, NULL, 'bad', 'ftp', 'running')")


def test_second_start_changes_nothing(temp_data_dir):
    path = db_path()
    _make_v0(path)
    init_db()
    first = _digest(path)
    init_db()
    assert _digest(path) == first
    assert not path.with_name("perfmanager.v0.bak.1").exists()


def test_failure_in_the_middle_keeps_the_original(temp_data_dir, monkeypatch):
    path = db_path()
    _make_v0(path)
    before = _snapshot(path)
    monkeypatch.setattr(db, "LLM_TABLES", ["CREATE TABLE llm_models (broken"])  # 옮긴 뒤에 실패하게 한다
    with pytest.raises(sqlite3.OperationalError):
        init_db()
    assert _snapshot(path) == before  # 원래 상태 그대로(트랜잭션이 되돌아감)
    monkeypatch.undo()
    init_db()  # 다음 실행 때 다시 시도해 성공한다
    assert _snapshot(path)["version"] == db.SCHEMA_VERSION


def test_backup_failure_stops_before_any_change(temp_data_dir, monkeypatch):
    path = db_path()
    _make_v0(path)
    digest = _digest(path)

    def no_backup(_path, _label="v0"):
        raise RuntimeError("DB를 백업하지 못해 바꾸지 않았습니다: 테스트")

    monkeypatch.setattr(db, "backup_database", no_backup)
    with pytest.raises(RuntimeError, match="백업하지 못해"):
        init_db()
    assert _digest(path) == digest


def test_existing_backup_is_not_overwritten(temp_data_dir):
    path = db_path()
    _make_v0(path)
    old = path.with_name("perfmanager.v0.bak")
    old.write_bytes(b"older backup")
    init_db()
    assert old.read_bytes() == b"older backup"
    assert path.with_name("perfmanager.v0.bak.1").exists()


def test_newer_version_stops_without_changes(temp_data_dir):
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(f"PRAGMA user_version = {db.SCHEMA_VERSION + 1}")
        conn.commit()
    digest = _digest(path)
    with pytest.raises(DatabaseVersionError) as info:
        init_db()
    assert "더 새 버전" in str(info.value)
    assert _digest(path) == digest
    assert not path.with_name("perfmanager.v0.bak").exists()


def test_new_database_is_created_at_latest_version(temp_data_dir):
    init_db()
    with closing(sqlite3.connect(db_path())) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 5  # 29단계: 새 DB는 5판이다
        names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"llm_models", "llm_answers", "run_targets", "runs"} <= names
