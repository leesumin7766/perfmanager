import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Annotated

from fastapi import Depends

from .config import db_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    start_date TEXT,  -- 19단계부터 쓰지 않는다. 예전 값을 지키려고 칸은 남긴다
    end_date TEXT,  -- 위와 같다
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS devices (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('windows', 'linux', 'windows_remote', 'mac')),
    host TEXT,
    port INTEGER,
    username TEXT,
    key_path TEXT,
    mem_total_bytes INTEGER,
    created_at TEXT NOT NULL,
    is_vm INTEGER NOT NULL DEFAULT 0 CHECK (is_vm IN (0, 1)),
    map_x REAL,
    map_y REAL,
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
    ended_at TEXT,
    job TEXT,
    job_result TEXT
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
    kind TEXT NOT NULL CHECK (kind IN ('windows', 'linux', 'windows_remote', 'mac', 'self', 'llm', 'load')),
    status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'failed')),
    error TEXT,
    log_file TEXT,
    missing_metrics TEXT NOT NULL DEFAULT '[]',
    clock_offset_sec REAL,
    remote_info TEXT,
    start_result TEXT CHECK (start_result IN ('not_connected', 'start_failed')),
    PRIMARY KEY (run_id, name)
);
"""

# 15단계에서 더한 표. 맵에서 직접 그린 관계 선. a_id < b_id로 한 줄만 둔다.
LINKS_TABLE = """CREATE TABLE IF NOT EXISTS device_links (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    a_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    b_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    UNIQUE (a_id, b_id),
    CHECK (a_id < b_id)
)"""

# 15단계에서 더한 열. 새 DB의 표 정의와 옛 DB 마이그레이션이 같은 목록을 쓴다.
MAP_DEVICE_COLUMNS = [
    ("is_vm", "INTEGER NOT NULL DEFAULT 0 CHECK (is_vm IN (0, 1))"),
    ("map_x", "REAL"),
    ("map_y", "REAL"),
]
MAP_TARGET_COLUMNS = [
    ("start_result", "TEXT CHECK (start_result IN ('not_connected', 'start_failed'))"),
]

# 9단계에서 더한 표. 새 DB와 옛 DB 마이그레이션이 같은 문장을 쓴다.
LLM_TABLES = [
    """CREATE TABLE IF NOT EXISTS llm_models (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    api TEXT NOT NULL CHECK (api IN ('ollama', 'openai')),
    base_url TEXT NOT NULL,
    model TEXT NOT NULL,
    needs_key INTEGER NOT NULL CHECK (needs_key IN (0, 1)),
    created_at TEXT NOT NULL,
    UNIQUE (project_id, name)
)""",
    """CREATE TABLE IF NOT EXISTS llm_answers (
    run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    target TEXT NOT NULL,
    prompt_index INTEGER NOT NULL,
    repeat_index INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('completed', 'failed', 'cancelled')),
    error TEXT,
    text TEXT,
    started_at TEXT NOT NULL,
    metrics TEXT,
    PRIMARY KEY (run_id, target, prompt_index, repeat_index)
)""",
]

# 이 값은 PRAGMA user_version에 적는다. 0은 9단계 이전 DB, 1은 9단계 이후 DB, 2는 11단계 이후 DB,
# 3은 15단계(장비 맵) 이후 DB, 4는 18단계(준비된 측정) 이후 DB, 5는 29단계(원격 Windows와 Mac) 이후 DB다.
# 19단계에서 준비된 측정 기능을 뺐다. 기존 DB를 다시 바꾸지 않으려고 4판과 run_plans 표는 그대로 둔다(읽거나 쓰지 않는다).
SCHEMA_VERSION = 5

# 이제 쓰지 않는 표(위 설명). 4판의 모양을 맞추려고 만들기만 한다.
PLAN_TABLE = """CREATE TABLE IF NOT EXISTS run_plans (
    project_id INTEGER PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL
)"""


def connect() -> sqlite3.Connection:
    # FastAPI는 한 요청의 연결 생성과 처리를 서로 다른 스레드에서 할 수 있다.
    conn = sqlite3.connect(db_path(), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


class DatabaseVersionError(RuntimeError):
    """이 프로그램보다 새 DB다. 아무것도 바꾸지 않고 멈춘다."""


def _has_table(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone() is not None


def init_db() -> None:
    """DB를 준비한다. 새 DB는 최신 판으로 만들고, 0판 DB는 백업 뒤 한 트랜잭션으로 바꾼다."""
    db_path().parent.mkdir(parents=True, exist_ok=True)
    with closing(connect()) as conn:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        has_projects = _has_table(conn, "projects")
    if version > SCHEMA_VERSION:
        raise DatabaseVersionError(
            f"데이터 파일이 더 새 버전의 perfmanager에서 만들어졌습니다(판 {version}). "
            f"이 버전(판 {SCHEMA_VERSION})으로는 열 수 없습니다. 아무것도 바꾸지 않았습니다.")
    if version == 0 and has_projects:
        migrate_v0_to_latest(db_path())
        return
    if version == 0:
        create_new_database(db_path())
        return
    if version == 1:
        migrate_v1_to_v2(db_path())
        version = 2
    if version == 2:
        migrate_v2_to_v3(db_path())
        version = 3
    if version == 3:
        migrate_v3_to_v4(db_path())
        version = 4
    if version == 4:
        migrate_v4_to_v5(db_path())


def _statements(text: str) -> list[str]:
    return [part.strip() for part in text.split(";") if part.strip()]


def create_new_database(path: Path) -> None:
    """새 DB의 표와 판 번호를 한 트랜잭션으로 만든다. 중간에 꺼지면 아무 표도 남지 않는다.
    executescript는 쓰지 않는다. 그것은 중간에 commit하므로 표만 있고 판 번호가 0인 DB가 남을 수 있다."""
    conn = sqlite3.connect(path, isolation_level=None)  # 트랜잭션은 아래에서 직접 연다
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        try:
            for statement in _statements(SCHEMA) + LLM_TABLES + [LINKS_TABLE, PLAN_TABLE]:
                conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()


def _backup_path(path: Path, label: str = "v0") -> Path:
    candidate = path.with_name(f"perfmanager.{label}.bak")
    number = 1
    while candidate.exists():  # 이미 있으면 덮어쓰지 않고 번호를 붙인다
        candidate = path.with_name(f"perfmanager.{label}.bak.{number}")
        number += 1
    return candidate


def _count_rows(conn: sqlite3.Connection) -> tuple[int, int, int, int]:
    return tuple(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                 for table in ("projects", "devices", "runs", "samples", "run_targets"))


def backup_database(path: Path, label: str = "v0") -> Path:
    """DB를 sqlite3 백업 기능으로 복사하고, 행 수가 같은지 확인한다. 실패하면 복사본을 지우고 예외를 올린다."""
    target = _backup_path(path, label)
    try:
        source = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
        try:
            copy = sqlite3.connect(target)
            try:
                source.backup(copy)
            finally:
                copy.close()
        finally:
            source.close()
        with closing(sqlite3.connect(target)) as check, closing(sqlite3.connect(path)) as original:
            if _count_rows(check) != _count_rows(original):
                raise sqlite3.DatabaseError("백업의 행 수가 원본과 다릅니다")
    except Exception as error:
        target.unlink(missing_ok=True)
        raise RuntimeError(f"DB를 백업하지 못해 바꾸지 않았습니다: {error}") from None
    return target


# 5판의 devices와 run_targets 정의. 접속 종류(windows_remote, mac)가 CHECK에 들어 있다.
# 이 표를 다시 만드는 것은 CHECK를 바꾸려는 것이다. 열은 옛 표에 있는 것만 옮긴다.
DEVICES_DDL = """CREATE TABLE {name} (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('windows', 'linux', 'windows_remote', 'mac')),
    host TEXT,
    port INTEGER,
    username TEXT,
    key_path TEXT,
    mem_total_bytes INTEGER,
    created_at TEXT NOT NULL,
    is_vm INTEGER NOT NULL DEFAULT 0 CHECK (is_vm IN (0, 1)),
    map_x REAL,
    map_y REAL,
    UNIQUE (project_id, name)
)"""

RUN_TARGETS_DDL = """CREATE TABLE {name} (
    run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    device_id INTEGER REFERENCES devices(id) ON DELETE SET NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('windows', 'linux', 'windows_remote', 'mac', 'self', 'llm', 'load')),
    status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'failed')),
    error TEXT,
    log_file TEXT,
    missing_metrics TEXT NOT NULL DEFAULT '[]',
    clock_offset_sec REAL,
    remote_info TEXT,
    start_result TEXT CHECK (start_result IN ('not_connected', 'start_failed')),
    PRIMARY KEY (run_id, name)
)"""

KIND_TABLES = (("devices", DEVICES_DDL), ("run_targets", RUN_TARGETS_DDL))


def _kind_tables_current(conn) -> bool:
    """두 표의 CHECK에 mac이 들어 있으면 5판 모양이다."""
    for table, _ddl in KIND_TABLES:
        row = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()
        if row is None or "'mac'" not in row[0]:
            return False
    return True


def _rebuild_kind_tables(conn) -> None:
    """devices와 run_targets를 5판의 CHECK로 다시 만든다. 옛 표에 있는 열만 옮기고 rowid를 지킨다.
    이 함수는 외래 키 검사를 끈 뒤 트랜잭션 안에서 부른다. 끝에 외래 키 검사를 하는 것은 부르는 쪽이다."""
    for table, ddl in KIND_TABLES:
        new_name = f"{table}_v5"
        conn.execute(f"DROP TABLE IF EXISTS {new_name}")
        conn.execute(ddl.format(name=new_name))
        old_columns = _existing_columns(conn, table) if _has_table(conn, table) else set()
        if old_columns:
            new_columns = [row[1] for row in conn.execute(f"PRAGMA table_info({new_name})")]
            common = [column for column in new_columns if column in old_columns]
            if table == "run_targets":
                common = ["rowid"] + common  # 행의 순서를 지킨다
            names = ", ".join(common)
            conn.execute(f"INSERT INTO {new_name} ({names}) SELECT {names} FROM {table}")
            conn.execute(f"DROP TABLE {table}")
        conn.execute(f"ALTER TABLE {new_name} RENAME TO {table}")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_devices_one_windows ON devices (project_id) WHERE kind = 'windows'")


def _check_foreign_keys(conn) -> None:
    problems = conn.execute("PRAGMA foreign_key_check").fetchall()
    if problems:
        raise RuntimeError(f"외래 키 검사에서 {len(problems)}건이 맞지 않아 바꾸지 않았습니다")


def migrate_v0_to_latest(path: Path) -> None:
    """0판 → 최신 판. SQLite 문서의 절차를 따른다: 외래 키 검사를 끄고, 새 표를 만들어 옮기고, 바꾸고, 다시 검사한다.
    전부 한 트랜잭션이다. 중간에 실패하면 원래 상태로 남고 다음 실행 때 다시 시도한다.
    이전에 중간에 멈춘 시도가 남긴 변경은 건너뛴다(예: 이미 있는 job 열).
    백업은 0판의 것 하나만 만든다."""
    backup_database(path, "v0")
    conn = sqlite3.connect(path, isolation_level=None)  # 트랜잭션은 아래에서 직접 연다
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("BEGIN IMMEDIATE")
        if not _kind_tables_current(conn):
            _rebuild_kind_tables(conn)
        _add_run_columns(conn)
        for statement in LLM_TABLES:
            conn.execute(statement)
        _add_map_columns(conn)
        _create_device_links(conn)
        conn.execute(PLAN_TABLE)
        _check_foreign_keys(conn)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.close()


def _add_run_columns(conn) -> None:
    """runs에 9단계(job)와 11단계(job_result) 열을 더한다. 이미 있으면 건너뛴다."""
    columns = [row[1] for row in conn.execute("PRAGMA table_info(runs)")]
    if "job" not in columns:
        conn.execute("ALTER TABLE runs ADD COLUMN job TEXT")
    if "job_result" not in columns:
        conn.execute("ALTER TABLE runs ADD COLUMN job_result TEXT")


def _existing_columns(conn, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _add_map_columns(conn) -> None:
    """15단계 열을 더한다. 이미 있으면 건너뛴다. 장비 열과 측정 대상 열(start_result)."""
    devices = _existing_columns(conn, "devices")
    for column, definition in MAP_DEVICE_COLUMNS:
        if column not in devices:
            conn.execute(f"ALTER TABLE devices ADD COLUMN {column} {definition}")
    targets = _existing_columns(conn, "run_targets")
    for column, definition in MAP_TARGET_COLUMNS:
        if column not in targets:
            conn.execute(f"ALTER TABLE run_targets ADD COLUMN {column} {definition}")


def _create_device_links(conn) -> None:
    conn.execute(LINKS_TABLE)


def migrate_v2_to_v3(path: Path) -> None:
    """2판 → 3판: 장비 열(is_vm, map_x, map_y), 측정 대상 열(start_result), device_links 표를 더한다.
    백업 뒤 한 트랜잭션이다. 중간에 실패하면 아무것도 바뀌지 않고, 기존 행은 그대로 남는다."""
    backup_database(path, "v2")
    conn = sqlite3.connect(path, isolation_level=None)  # 트랜잭션은 아래에서 직접 연다
    try:
        conn.execute("BEGIN IMMEDIATE")
        _add_map_columns(conn)
        _create_device_links(conn)
        conn.execute("PRAGMA user_version = 3")
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def migrate_v3_to_v4(path: Path) -> None:
    """3판 → 4판: 준비된 측정 표(run_plans)를 더한다. 백업 뒤 한 트랜잭션이다. 행은 그대로 둔다."""
    backup_database(path, "v3")
    conn = sqlite3.connect(path, isolation_level=None)  # 트랜잭션은 아래에서 직접 연다
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(PLAN_TABLE)
        conn.execute("PRAGMA user_version = 4")
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def migrate_v4_to_v5(path: Path) -> None:
    """4판 → 5판: devices와 run_targets의 CHECK에 windows_remote와 mac을 더한다. 표를 다시 만든다.
    외래 키 검사는 트랜잭션 전에 끄고(SQLite 문서의 절차), 끝나면 다시 켠다. 백업 뒤 한 트랜잭션이다.
    실패하면 아무것도 바뀌지 않고 행과 선이 그대로 남는다."""
    backup_database(path, "v4")
    conn = sqlite3.connect(path, isolation_level=None)  # 트랜잭션은 아래에서 직접 연다
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("BEGIN IMMEDIATE")
        _rebuild_kind_tables(conn)
        _check_foreign_keys(conn)
        conn.execute("PRAGMA user_version = 5")
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.close()


def migrate_v1_to_v2(path: Path) -> None:
    """1판 → 2판: runs에 job_result 열을 더한다. 백업 뒤 한 트랜잭션이다. 행은 그대로 둔다."""
    backup_database(path, "v1")
    conn = sqlite3.connect(path, isolation_level=None)  # 트랜잭션은 아래에서 직접 연다
    try:
        conn.execute("BEGIN IMMEDIATE")
        _add_run_columns(conn)
        conn.execute("PRAGMA user_version = 2")
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def get_conn() -> Iterator[sqlite3.Connection]:
    with closing(connect()) as conn:
        yield conn


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


Conn = Annotated[sqlite3.Connection, Depends(get_conn)]
