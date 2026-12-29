"""4판(준비된 측정 표)으로 가는 이주. 0·1·2·3판에서 모두 4판이 된다. 29단계 이후에는 5판까지 간다(판 번호만 달라졌다)."""

import sqlite3
from contextlib import closing

import pytest

from perfmanager import db
from perfmanager.config import db_path
from perfmanager.db import init_db
from test_migration import _make_v0


def _tables(path):
    with closing(sqlite3.connect(path)) as conn:
        return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _version(path):
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute("PRAGMA user_version").fetchone()[0]


def _rows(path):
    with closing(sqlite3.connect(path)) as conn:
        return [conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in ("projects", "devices", "runs", "run_targets")]


def _downgrade_to(path, version):
    """최신 DB에서 run_plans만 지우고 판 번호를 낮춘다. 나머지 열과 표는 그대로 둔다(이전 판과 같은 모양으로 본다)."""
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        conn.execute("DROP TABLE IF EXISTS run_plans")
        conn.execute(f"PRAGMA user_version = {version}")


def test_new_database_is_version_4_with_run_plans(temp_data_dir):
    init_db()
    assert _version(db_path()) == 5
    assert "run_plans" in _tables(db_path())


@pytest.mark.parametrize("version", [2, 3])
def test_database_from_version_2_or_3_gets_run_plans_and_keeps_rows(temp_data_dir, version):
    init_db()
    rows = _rows(db_path())
    _downgrade_to(db_path(), version)
    init_db()
    assert _version(db_path()) == 5
    assert "run_plans" in _tables(db_path())
    assert _rows(db_path()) == rows
    assert (temp_data_dir / f"perfmanager.v{version}.bak").exists()


def test_version_1_database_goes_through_to_4(temp_data_dir):
    init_db()
    rows = _rows(db_path())
    _downgrade_to(db_path(), 1)
    init_db()
    assert _version(db_path()) == 5
    assert _rows(db_path()) == rows


def test_version_0_database_is_migrated_to_4(temp_data_dir):
    _make_v0(db_path())
    init_db()
    assert _version(db_path()) == 5
    assert "run_plans" in _tables(db_path())
    assert (temp_data_dir / "perfmanager.v0.bak").exists()


def test_second_start_at_4_changes_nothing(temp_data_dir):
    init_db()
    before = db_path().read_bytes()
    init_db()
    assert _version(db_path()) == 5
    assert db_path().read_bytes() == before
