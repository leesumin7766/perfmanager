import json

from fastapi import APIRouter, HTTPException, Request

from ..db import Conn
from ..rules import DEVICE_KINDS, placeholders
from ..run_active import RunError
from ..schemas import Id, SeriesIn
from ..runs import interruption
from .runs import stats_of

router = APIRouter(prefix="/api")


@router.post("/projects/{project_id}/series", status_code=201)
def start_series(project_id: Id, body: SeriesIn, request: Request):
    """접속자 수마다 측정을 하나씩 같은 조건으로 차례로 잰다. 첫 측정만 바로 시작하고, 나머지는 뒤에서 시작한다."""
    try:
        return request.app.state.series.start(project_id, body, body.users, body.rest_sec)
    except RunError as error:
        raise HTTPException(error.status, error.detail) from None


@router.get("/projects/{project_id}/series/{first}")
def series_results(project_id: Id, first: Id, conn: Conn, request: Request):
    """차례 결과 표의 값: 첫 측정 번호로 모은다(서버를 다시 켠 뒤의 차례와 섞이지 않는다). 저장된 값만 읽고, 계산은 통계 함수가 한다.
    측정이 지워져도 남은 측정으로 표를 만든다. 장비 값은 장비 대상만 보인다(자체 사용량은 뺀다)."""
    project = conn.execute("SELECT name FROM projects WHERE id = ?", (project_id,)).fetchone()
    if project is None:
        raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
    runs = conn.execute(
        "SELECT * FROM runs WHERE project_id = ? AND json_extract(job, '$.series.first') = ?"
        " ORDER BY json_extract(job, '$.series.order')",
        (project_id, first)).fetchall()
    if not runs:
        raise HTTPException(404, "차례 결과를 찾을 수 없습니다.")
    marks = placeholders(DEVICE_KINDS)
    rows = []
    for run in runs:
        job = json.loads(run["job"]) if run["job"] else {}
        result = json.loads(run["job_result"]) if run["job_result"] else None
        device_names = {row["name"] for row in conn.execute(
            f"SELECT name FROM run_targets WHERE run_id = ? AND kind IN ({marks}) AND start_result IS NULL",
            (run["id"], *DEVICE_KINDS))}
        stats = stats_of(conn, run, request.app.state.runs)
        devices = []
        for target in stats["targets"]:
            if target["name"] not in device_names:
                continue
            metrics = target["metrics"]
            devices.append({"name": target["name"],
                            "cpu": metrics.get("cpu_percent", {}).get("avg"),
                            "mem": metrics.get("mem_percent", {}).get("avg")})
        state = interruption(conn, run)  # 멈춘 측정이면 "중간에 멈춤"과 그 시각을 보인다
        rows.append({"run_id": run["id"], "name": run["name"], "order": job["series"]["order"],
                     "users": (job.get("simple") or {}).get("users"),
                     "overall": result.get("overall") if result else None,
                     "devices": devices,
                     "interrupted": state["interrupted"], "interrupted_until_sec": state["until_sec"]})
    return {"project_name": project["name"], "first": first, "rows": rows}


@router.get("/series/active")
def active_series(request: Request):
    """진행 중인 차례(쉬는 동안도). 없으면 null이다. 비밀번호와 키는 응답에 없다."""
    return request.app.state.series.active()


@router.post("/series/{series_id}/stop")
def stop_series(series_id: Id, request: Request):
    """남은 차례를 취소하고 지금 측정도 끝낸다."""
    result = request.app.state.series.stop(series_id)
    if result is None:
        raise HTTPException(404, "진행 중인 차례를 찾을 수 없습니다.")
    return result
