import sqlite3

from fastapi import APIRouter, HTTPException

from ..config import data_dir
from ..db import Conn, now_text
from ..run_store import remove_run_folders
from ..schemas import Id, ProjectCreate, ProjectOut

router = APIRouter(prefix="/api/projects")


def get_project_or_404(conn: sqlite3.Connection, project_id: int) -> dict:
    row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
    return dict(row)


@router.get("", response_model=list[ProjectOut])
def list_projects(conn: Conn):
    return [dict(row) for row in conn.execute("SELECT * FROM projects ORDER BY id DESC")]


@router.post("", status_code=201, response_model=ProjectOut)
def create_project(body: ProjectCreate, conn: Conn):
    with conn:
        cursor = conn.execute(
            "INSERT INTO projects (name, start_date, end_date, created_at) VALUES (?, ?, ?, ?)",
            (body.name, body.start_date, body.end_date, now_text()),
        )
    return get_project_or_404(conn, cursor.lastrowid)


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(project_id: Id, conn: Conn):
    return get_project_or_404(conn, project_id)


@router.delete("/{project_id}", status_code=204)
def delete_project(project_id: Id, conn: Conn) -> None:
    if conn.execute("SELECT 1 FROM runs WHERE project_id = ? AND status = 'running'", (project_id,)).fetchone():
        raise HTTPException(409, "측정이 진행 중이라 프로젝트를 삭제할 수 없습니다.")
    run_ids = [row["id"] for row in conn.execute("SELECT id FROM runs WHERE project_id = ?", (project_id,))]
    with conn:
        cursor = conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    if cursor.rowcount == 0:
        raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
    # DB를 먼저 지운 뒤 이 프로젝트의 측정 폴더만 지운다. 못 지워도 삭제는 성공이다.
    remove_run_folders(run_ids, data_dir() / "runs")
