"""LLM 모델 등록, 목록, 삭제, 연결 확인."""

import json
import sqlite3

from fastapi import APIRouter, HTTPException

from ..db import Conn, now_text
from ..llm_client import LlmError, ModelSpec, check_model, is_external, list_models as list_server_models
from ..rules import device_names, involves_windows, model_names, name_taken
from ..llm_estimate import estimate_seconds
from ..schemas import Id, LlmCheckIn, LlmEstimateIn, LlmModelCreate, LlmModelListIn, LlmModelOut
from .projects import get_project_or_404

router = APIRouter(prefix="/api")


def _out(row) -> dict:
    data = dict(row)
    data["needs_key"] = bool(data["needs_key"])
    data["external"] = is_external(data["base_url"])
    return data


def _spec(row) -> ModelSpec:
    return ModelSpec(row["name"], row["api"], row["base_url"], row["model"], is_external(row["base_url"]))


@router.get("/projects/{project_id}/llm-models", response_model=list[LlmModelOut])
def list_models(project_id: Id, conn: Conn):
    get_project_or_404(conn, project_id)
    return [_out(row) for row in conn.execute("SELECT * FROM llm_models WHERE project_id = ? ORDER BY id", (project_id,))]


@router.post("/projects/{project_id}/llm-models", status_code=201, response_model=LlmModelOut)
def create_model(project_id: Id, body: LlmModelCreate, conn: Conn):
    get_project_or_404(conn, project_id)
    if name_taken(body.name, device_names(conn, project_id)):
        raise HTTPException(409, "같은 이름의 장비가 이미 있습니다.")  # 측정 대상 이름이 겹치면 값이 섞인다
    try:
        with conn:
            cursor = conn.execute(
                "INSERT INTO llm_models (project_id, name, api, base_url, model, needs_key, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (project_id, body.name, body.api, body.base_url, body.model, int(body.needs_key), now_text()),
            )
    except sqlite3.IntegrityError as error:
        if error.sqlite_errorcode != sqlite3.SQLITE_CONSTRAINT_UNIQUE:
            raise
        raise HTTPException(409, "같은 이름의 LLM 모델이 이미 있습니다.") from None
    row = conn.execute("SELECT * FROM llm_models WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return _out(row)


@router.delete("/llm-models/{model_id}", status_code=204)
def delete_model(model_id: Id, conn: Conn) -> None:
    row = conn.execute("SELECT * FROM llm_models WHERE id = ?", (model_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "LLM 모델을 찾을 수 없습니다.")
    for run in conn.execute("SELECT job FROM runs WHERE status = 'running' AND job IS NOT NULL"):
        if model_id in json.loads(run["job"]).get("model_ids", []):
            raise HTTPException(409, "진행 중인 측정이 이 모델을 쓰고 있어 삭제할 수 없습니다.")
    with conn:
        conn.execute("DELETE FROM llm_models WHERE id = ?", (model_id,))


@router.post("/projects/{project_id}/llm-estimate")
def llm_estimate(project_id: Id, body: LlmEstimateIn, conn: Conn):
    """예상 시간(초)을 돌려준다. 지난 값이 없으면 null이다. 저장하지 않는다."""
    get_project_or_404(conn, project_id)
    return {"seconds": estimate_seconds(conn, project_id, body.model_ids, body.prompts, body.repeat)}


@router.post("/llm-models/list-models")
def list_models_route(body: LlmModelListIn):
    """모델 등록 칸의 "모델 불러오기". 누를 때만 부른다. 저장하지 않는다."""
    try:
        return list_server_models(body.api, body.base_url, body.api_key)
    except LlmError as error:
        raise HTTPException(502, str(error)) from None


@router.post("/llm-models/{model_id}/check")
def check_model_route(model_id: Id, conn: Conn, body: LlmCheckIn | None = None):
    row = conn.execute("SELECT * FROM llm_models WHERE id = ?", (model_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "LLM 모델을 찾을 수 없습니다.")
    try:
        return check_model(_spec(row), body.api_key if body else None)
    except LlmError as error:
        raise HTTPException(502, str(error)) from None
