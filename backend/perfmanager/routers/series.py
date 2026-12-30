from fastapi import APIRouter, HTTPException, Request

from ..run_active import RunError
from ..schemas import Id, SeriesIn

router = APIRouter(prefix="/api")


@router.post("/projects/{project_id}/series", status_code=201)
def start_series(project_id: Id, body: SeriesIn, request: Request):
    """접속자 수마다 측정을 하나씩 같은 조건으로 차례로 잰다. 첫 측정만 바로 시작하고, 나머지는 뒤에서 시작한다."""
    try:
        return request.app.state.series.start(project_id, body, body.users, body.rest_sec)
    except RunError as error:
        raise HTTPException(error.status, error.detail) from None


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
