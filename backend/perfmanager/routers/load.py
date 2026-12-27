from fastapi import APIRouter, HTTPException

from ..jobs.load import LoadError, check_tool
from ..schemas import LoadCheckIn

router = APIRouter(prefix="/api")


@router.post("/load/check")
def check_load_tool(body: LoadCheckIn):
    """부하 도구가 실행되는지 확인한다. 버전을 돌려준다. 실행하지 않는 것은 확인하지 않는다."""
    try:
        return check_tool(body.tool, body.tool_path)
    except LoadError as error:
        raise HTTPException(error.status, error.detail) from None
