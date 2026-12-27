import sqlite3

from fastapi import APIRouter, HTTPException

from ..db import Conn, now_text
from ..collectors.base import CollectError
from ..collectors.linux import check_linux
from ..collectors.windows import CHECK_TIMEOUT_SEC, read_once
from ..schemas import DeviceCheckIn, DeviceCheckOut, DeviceCreate, DeviceOut, Id
from ..ssh import HostKeyError, SshTarget, known_hosts_path
from .projects import get_project_or_404

router = APIRouter(prefix="/api")


@router.get("/projects/{project_id}/devices", response_model=list[DeviceOut])
def list_devices(project_id: Id, conn: Conn):
    get_project_or_404(conn, project_id)
    rows = conn.execute("SELECT * FROM devices WHERE project_id = ? ORDER BY id", (project_id,))
    return [dict(row) for row in rows]


@router.post("/projects/{project_id}/devices", status_code=201, response_model=DeviceOut)
def create_device(project_id: Id, body: DeviceCreate, conn: Conn):
    get_project_or_404(conn, project_id)
    if conn.execute("SELECT 1 FROM llm_models WHERE project_id = ? AND name = ?", (project_id, body.name)).fetchone():
        raise HTTPException(409, "같은 이름의 LLM 모델이 이미 있습니다.")  # 측정 대상 이름이 겹치면 값이 섞인다
    try:
        with conn:
            cursor = conn.execute(
                "INSERT INTO devices (project_id, name, kind, host, port, username, key_path, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (project_id, body.name, body.kind, body.host, body.port, body.username, body.key_path, now_text()),
            )
    except sqlite3.IntegrityError as error:
        if error.sqlite_errorcode != sqlite3.SQLITE_CONSTRAINT_UNIQUE:
            raise
        if "devices.name" in str(error):
            raise HTTPException(409, "같은 이름의 장비가 이미 있습니다.") from None
        raise HTTPException(409, "Windows 장비는 프로젝트마다 1대만 등록할 수 있습니다.") from None
    row = conn.execute("SELECT * FROM devices WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return dict(row)


@router.delete("/devices/{device_id}", status_code=204)
def delete_device(device_id: Id, conn: Conn) -> None:
    busy = conn.execute(
        "SELECT 1 FROM run_targets t JOIN runs r ON r.id = t.run_id"
        " WHERE t.device_id = ? AND r.status = 'running'",
        (device_id,),
    ).fetchone()
    if busy:
        raise HTTPException(409, "측정이 진행 중이라 장비를 삭제할 수 없습니다.")
    with conn:
        cursor = conn.execute("DELETE FROM devices WHERE id = ?", (device_id,))
    if cursor.rowcount == 0:
        raise HTTPException(404, "장비를 찾을 수 없습니다.")


@router.post("/devices/{device_id}/check", response_model=DeviceCheckOut, response_model_exclude_none=True)
def check_device(device_id: Id, conn: Conn, body: DeviceCheckIn | None = None):
    row = conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "장비를 찾을 수 없습니다.")
    body = body or DeviceCheckIn()
    password = body.password or None
    if row["kind"] == "windows":
        if password is not None or body.accept_host_key is not None:
            raise HTTPException(422, "Windows 장비에는 비밀번호나 서버 지문을 보낼 수 없습니다.")
        try:
            total, missing = read_once(row["name"], CHECK_TIMEOUT_SEC)
        except CollectError as error:
            raise HTTPException(502, str(error)) from None
        with conn:
            conn.execute("UPDATE devices SET mem_total_bytes = ? WHERE id = ?", (total, device_id))
        return {"ok": True, "mem_total_bytes": total, "missing_metrics": missing}

    if row["key_path"] is None and password is None:
        raise HTTPException(422, "비밀번호 또는 SSH 키 파일이 필요합니다.")
    target = SshTarget(
        host=row["host"],
        port=row["port"],
        username=row["username"],
        key_path=row["key_path"],
        password=password,
        accept_host_key=body.accept_host_key,
    )
    try:
        result = check_linux(target, known_hosts_path())
    except HostKeyError as error:
        detail = {"code": error.code, "message": str(error)}
        if error.fingerprint:
            detail["fingerprint"] = error.fingerprint
        raise HTTPException(409, detail=detail) from None
    except CollectError as error:
        raise HTTPException(502, str(error)) from None
    with conn:
        conn.execute("UPDATE devices SET mem_total_bytes = ? WHERE id = ?", (result.mem_total_bytes, device_id))
    return {
        "ok": True,
        "mem_total_bytes": result.mem_total_bytes,
        "missing_metrics": result.missing_metrics,
        "clock_offset_sec": result.clock_offset_sec,
    }
