import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import datetime
from typing import Annotated

from fastapi import Depends

from .config import db_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    start_date TEXT,
    end_date TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS devices (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('windows', 'linux')),
    host TEXT,
    port INTEGER,
    username TEXT,
    key_path TEXT,
    mem_total_bytes INTEGER,
    created_at TEXT NOT NULL,
    UNIQUE (project_id, name)
);

-- Windows 장비는 프로젝트마다 1대만 허용한다.
CREATE UNIQUE INDEX IF NOT EXISTS idx_devices_one_windows
    ON devices (project_id) WHERE kind = 'windows';

CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    interval_sec INTEGER NOT NULL DEFAULT 1,
    duration_sec INTEGER,
    status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'failed')),
    started_at TEXT NOT NULL,
    ended_at TEXT
);

CREATE TABLE IF NOT EXISTS samples (
    run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    time TEXT NOT NULL,
    target TEXT NOT NULL,
    metric TEXT NOT NULL,
    value REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_samples_series
    ON samples (run_id, target, metric, time);

CREATE TABLE IF NOT EXISTS run_targets (
    run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    device_id INTEGER REFERENCES devices(id) ON DELETE SET NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('windows', 'linux', 'self')),
    status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'failed')),
    error TEXT,
    log_file TEXT,
    missing_metrics TEXT NOT NULL DEFAULT '[]',
    clock_offset_sec REAL,
    remote_info TEXT,
    PRIMARY KEY (run_id, name)
);
"""


def connect() -> sqlite3.Connection:
    # FastAPI는 한 요청의 연결 생성과 처리를 서로 다른 스레드에서 할 수 있다.
    conn = sqlite3.connect(db_path(), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    db_path().parent.mkdir(parents=True, exist_ok=True)
    with closing(connect()) as conn:
        conn.executescript(SCHEMA)


def get_conn() -> Iterator[sqlite3.Connection]:
    with closing(connect()) as conn:
        yield conn


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


Conn = Annotated[sqlite3.Connection, Depends(get_conn)]
