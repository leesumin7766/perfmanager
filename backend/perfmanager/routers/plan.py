"""AI 설정안 검사와 적용, 프로젝트의 준비된 측정.

본문은 FastAPI가 읽게 두지 않고 직접 읽는다. FastAPI의 JSON 오류 응답은 본문 조각을 그대로 돌려주기 때문이다.
"""

import json
from contextlib import closing

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from ..db import Conn, connect
from ..plan import apply_text, check_text, read_plan
from ..schemas import Id
from .projects import get_project_or_404

router = APIRouter(prefix="/api")


async def _text_of(request: Request) -> str:
    raw = await request.body()
    try:
        data = json.loads(raw)
    except RecursionError:
        raise HTTPException(422, "요청 본문이 너무 깊게 중첩되어 있습니다.") from None
    except ValueError:  # JSON 문법 오류, 너무 긴 숫자, 잘못된 글자 모두 여기
        raise HTTPException(422, "요청 본문이 JSON 객체가 아닙니다.") from None
    if not isinstance(data, dict) or "text" not in data:
        raise HTTPException(422, "text 칸에 설정안 글을 넣어 보내세요.")
    return data["text"]


def _run(function, text):
    with closing(connect()) as conn:
        return function(conn, text)


@router.post("/plan/check")
async def check(request: Request):
    """설정안을 검사만 한다. 문제는 200과 ok: false로 알린다."""
    text = await _text_of(request)
    return await run_in_threadpool(_run, check_text, text)


@router.post("/plan/apply")
async def apply(request: Request):
    """검사를 다시 하고 한 트랜잭션으로 적용한다. 문제가 있으면 아무것도 바꾸지 않고 422다."""
    text = await _text_of(request)
    result = await run_in_threadpool(_run, apply_text, text)
    if not result["ok"]:
        return JSONResponse(result, status_code=422)
    return result


@router.get("/projects/{project_id}/plan")
def get_plan(project_id: Id, conn: Conn):
    get_project_or_404(conn, project_id)
    return read_plan(conn, project_id)


@router.delete("/projects/{project_id}/plan", status_code=204)
def delete_plan(project_id: Id, conn: Conn) -> None:
    get_project_or_404(conn, project_id)
    with conn:
        conn.execute("DELETE FROM run_plans WHERE project_id = ?", (project_id,))
    return Response(status_code=204)
