import sqlite3

from fastapi import APIRouter, HTTPException

from ..db import Conn, now_text
from ..collectors.windows import CHECK_TIMEOUT_SEC, CollectError, read_once
from ..schemas import DeviceCheckOut, DeviceCreate, DeviceOut, Id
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
    with conn:
        cursor = conn.execute("DELETE FROM devices WHERE id = ?", (device_id,))
    if cursor.rowcount == 0:
        raise HTTPException(404, "장비를 찾을 수 없습니다.")


@router.post("/devices/{device_id}/check", response_model=DeviceCheckOut)
def check_device(device_id: Id, conn: Conn):
    row = conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "장비를 찾을 수 없습니다.")
    if row["kind"] == "linux":
        raise HTTPException(501, "Linux 연결 확인은 아직 지원하지 않습니다.")
    try:
        total, missing = read_once(row["name"], CHECK_TIMEOUT_SEC)
    except CollectError as error:
        raise HTTPException(502, str(error)) from None
    with conn:
        conn.execute("UPDATE devices SET mem_total_bytes = ? WHERE id = ?", (total, device_id))
    return {"ok": True, "mem_total_bytes": total, "missing_metrics": missing}
