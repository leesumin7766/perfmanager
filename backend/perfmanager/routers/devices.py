import re
import sqlite3
from pathlib import Path

from fastapi import APIRouter, HTTPException

from ..db import Conn, now_text
from ..collectors.base import CollectError
from ..collectors.linux import check_linux
from ..collectors.mac import check_mac
from ..collectors.windows import CHECK_TIMEOUT_SEC, read_once
from ..collectors.windows_remote import check_windows_remote
from ..rules import CONNECTED_KINDS, device_names, involves_windows, model_names, name_taken
from ..schemas import (DeviceCheckIn, DeviceCheckOut, DeviceCreate, DeviceOut, DevicePatch, Id, LinkCreate,
                       LinkOut)
from ..ssh import HostKeyError, SshTarget, known_hosts_path
from .projects import get_project_or_404

router = APIRouter(prefix="/api")

# 개인 키의 첫 줄: -----BEGIN OPENSSH PRIVATE KEY----- 같은 모양
_PRIVATE_KEY_LINE = re.compile(rb"^-----BEGIN ([A-Z0-9]+ )*PRIVATE KEY-----$")


@router.get("/ssh-keys")
def ssh_keys():
    """이 PC 사용자의 .ssh 폴더(하위 폴더는 보지 않는다)에 있는 개인 키 파일의 경로만 돌려준다.
    내용은 읽어 내보내지 않는다. 첫 줄만 보고 개인 키인지 정한다."""
    folder = Path.home() / ".ssh"
    paths = []
    if folder.is_dir():
        for child in sorted(folder.iterdir()):
            if not child.is_file():
                continue
            try:
                with child.open("rb") as handle:
                    first = handle.readline(256).strip()
            except OSError:
                continue
            if _PRIVATE_KEY_LINE.match(first):
                paths.append(str(child))
    return {"paths": paths}

# 접속하는 장비의 연결 확인. 종류마다 확인하는 명령이 다르다.
CHECKERS = {"linux": check_linux, "windows_remote": check_windows_remote, "mac": check_mac}


@router.get("/projects/{project_id}/devices", response_model=list[DeviceOut])
def list_devices(project_id: Id, conn: Conn):
    get_project_or_404(conn, project_id)
    rows = conn.execute("SELECT * FROM devices WHERE project_id = ? ORDER BY id", (project_id,))
    return [dict(row) for row in rows]


@router.post("/projects/{project_id}/devices", status_code=201, response_model=DeviceOut)
def create_device(project_id: Id, body: DeviceCreate, conn: Conn):
    get_project_or_404(conn, project_id)
    if name_taken(body.name, model_names(conn, project_id)):
        raise HTTPException(409, "같은 이름의 LLM 모델이 이미 있습니다.")  # 측정 대상 이름이 겹치면 값이 섞인다
    try:
        with conn:
            cursor = conn.execute(
                "INSERT INTO devices (project_id, name, kind, host, port, username, key_path, created_at,"
                " is_vm, map_x, map_y) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (project_id, body.name, body.kind, body.host, body.port, body.username, body.key_path, now_text(),
                 1 if body.is_vm else 0, body.map_x, body.map_y),
            )
    except sqlite3.IntegrityError as error:
        if error.sqlite_errorcode != sqlite3.SQLITE_CONSTRAINT_UNIQUE:
            raise
        if "devices.name" in str(error):
            raise HTTPException(409, "같은 이름의 장비가 이미 있습니다.") from None
        raise HTTPException(409, "이 PC는 프로젝트마다 1대만 등록할 수 있습니다.") from None
    row = conn.execute("SELECT * FROM devices WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return dict(row)


def device_busy(conn, device_id: int) -> bool:
    return conn.execute(
        "SELECT 1 FROM run_targets t JOIN runs r ON r.id = t.run_id"
        " WHERE t.device_id = ? AND r.status = 'running'",
        (device_id,),
    ).fetchone() is not None


@router.patch("/devices/{device_id}", response_model=DeviceOut)
def update_device(device_id: Id, body: DevicePatch, conn: Conn):
    """보낸 항목만 바꾼다. 이름과 위치는 언제나 바꿀 수 있다. 접속 정보는 측정 중이면 409다."""
    row = conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "장비를 찾을 수 없습니다.")
    sent = body.model_fields_set
    connection = {"host", "port", "username", "key_path"} & sent
    if row["kind"] == "windows" and connection:
        raise HTTPException(422, "이 PC에는 접속 정보를 입력할 수 없습니다.")
    # 종류는 접속하는 장비끼리만 바꾼다. 이 PC가 끼면 422다.
    kind_change = "kind" in sent and body.kind is not None and body.kind != row["kind"]
    if kind_change and (row["kind"] not in CONNECTED_KINDS or body.kind not in CONNECTED_KINDS):
        raise HTTPException(422, "이 PC는 종류를 바꿀 수 없습니다. 접속하는 장비끼리만 바꿀 수 있습니다.")
    if (connection or kind_change) and device_busy(conn, device_id):
        raise HTTPException(409, "측정이 진행 중이라 접속 정보를 바꿀 수 없습니다.")
    values: dict = {}
    if kind_change:
        values["kind"] = body.kind
    if "name" in sent and body.name is not None:
        if row["kind"] != "windows" or body.name != row["name"]:
            if name_taken(body.name, model_names(conn, row["project_id"])):
                raise HTTPException(409, "같은 이름의 LLM 모델이 이미 있습니다.")
        values["name"] = body.name
    for key in ("host", "port", "username", "key_path"):
        if key in sent:
            values[key] = getattr(body, key)
    if values.get("key_path") and ("\n" in values["key_path"] or "-----BEGIN" in values["key_path"]):
        raise HTTPException(422, "SSH 키의 내용이 아니라 파일 경로를 입력하세요.")
    for key in ("map_x", "map_y"):
        if key in sent:
            values[key] = getattr(body, key)
    # 접속 주소나 계정, 종류가 바뀌면 전에 잰 메모리 전체 값이 맞지 않으므로 지운다
    if kind_change or any(key in values and values[key] != row[key] for key in ("host", "port", "username")):
        values["mem_total_bytes"] = None
    if not values:
        return dict(row)
    assignments = ", ".join(f"{column} = ?" for column in values)
    try:
        with conn:
            conn.execute(f"UPDATE devices SET {assignments} WHERE id = ?", (*values.values(), device_id))
    except sqlite3.IntegrityError as error:
        if error.sqlite_errorcode != sqlite3.SQLITE_CONSTRAINT_UNIQUE or "devices.name" not in str(error):
            raise
        raise HTTPException(409, "같은 이름의 장비가 이미 있습니다.") from None
    return dict(conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone())


@router.get("/projects/{project_id}/links", response_model=list[LinkOut])
def list_links(project_id: Id, conn: Conn):
    get_project_or_404(conn, project_id)
    rows = conn.execute("SELECT id, a_id, b_id FROM device_links WHERE project_id = ? ORDER BY id", (project_id,))
    return [dict(row) for row in rows]


@router.post("/projects/{project_id}/links", status_code=201, response_model=LinkOut)
def create_link(project_id: Id, body: LinkCreate, conn: Conn):
    """직접 그린 관계 선. 순서를 바꿔 보내도 같은 선이다(작은 번호가 a)."""
    get_project_or_404(conn, project_id)
    if body.a_id == body.b_id:
        raise HTTPException(422, "같은 장비끼리는 이을 수 없습니다.")
    a_id, b_id = sorted((body.a_id, body.b_id))
    found = {row["id"]: row for row in conn.execute(
        "SELECT id, project_id, kind FROM devices WHERE id IN (?, ?)", (a_id, b_id))}
    if len(found) != 2 or any(row["project_id"] != project_id for row in found.values()):
        raise HTTPException(422, "이 프로젝트의 장비만 이을 수 있습니다.")
    if involves_windows(row["kind"] for row in found.values()):
        raise HTTPException(422, "내 PC(Windows 장비)와는 선을 이을 수 없습니다.")
    try:
        with conn:
            cursor = conn.execute(
                "INSERT INTO device_links (project_id, a_id, b_id) VALUES (?, ?, ?)", (project_id, a_id, b_id))
    except sqlite3.IntegrityError as error:
        if error.sqlite_errorcode != sqlite3.SQLITE_CONSTRAINT_UNIQUE:
            raise
        raise HTTPException(409, "이미 이어진 장비입니다.") from None
    return {"id": cursor.lastrowid, "a_id": a_id, "b_id": b_id}


@router.delete("/links/{link_id}", status_code=204)
def delete_link(link_id: Id, conn: Conn) -> None:
    with conn:
        cursor = conn.execute("DELETE FROM device_links WHERE id = ?", (link_id,))
    if cursor.rowcount == 0:
        raise HTTPException(404, "선을 찾을 수 없습니다.")


@router.delete("/devices/{device_id}", status_code=204)
def delete_device(device_id: Id, conn: Conn) -> None:
    if device_busy(conn, device_id):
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

    if not row["host"] or not row["username"]:
        raise HTTPException(422, "접속 정보를 먼저 입력하세요. 맵에서 주소와 계정을 넣을 수 있습니다.")  # 접속하지 않고 이 문장을 준다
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
        result = CHECKERS[row["kind"]](target, known_hosts_path())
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
