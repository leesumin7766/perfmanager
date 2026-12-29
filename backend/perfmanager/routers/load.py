from fastapi import APIRouter, HTTPException, Request

from ..jobs.load import LoadError, check_tool
from ..load_tools import ToolError, describe
from ..schemas import LoadCheckIn, ToolDownloadIn

router = APIRouter(prefix="/api")


@router.post("/load/check")
def check_load_tool(body: LoadCheckIn):
    """부하 도구가 실행되는지 확인한다. 버전을 돌려준다. 실행하지 않는 것은 확인하지 않는다."""
    try:
        return check_tool(body.tool, body.tool_path)
    except LoadError as error:
        raise HTTPException(error.status, error.detail) from None


@router.get("/load/tools")
def load_tools(request: Request):
    """이 PC에 부하 도구가 있는지와 내려받기 진행 상태."""
    download = request.app.state.tools.status()  # 상태를 먼저 읽어야 "끝남"일 때 경로도 반드시 있다
    return {"items": describe(), "download": download}


@router.post("/load/tools/download", status_code=202)
def download_tools(body: ToolDownloadIn, request: Request):
    try:
        request.app.state.tools.start(body.items)
    except ToolError as error:
        raise HTTPException(409, str(error)) from None
    return load_tools(request)


@router.post("/load/tools/cancel")
def cancel_download(request: Request):
    request.app.state.tools.cancel()
    return load_tools(request)
