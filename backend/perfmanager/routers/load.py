from fastapi import APIRouter, HTTPException, Request

from ..jobs.load import LoadError, check_tool, validate_script_path
from ..load_tools import ToolError, describe
from ..schemas import LoadCheckIn, LoadCheckScriptIn, ToolDownloadIn

router = APIRouter(prefix="/api")


@router.post("/load/check")
def check_load_tool(body: LoadCheckIn):
    """부하 도구가 실행되는지 확인한다. 버전을 돌려준다. 실행하지 않는 것은 확인하지 않는다."""
    try:
        return check_tool(body.tool, body.tool_path)
    except LoadError as error:
        raise HTTPException(error.status, error.detail) from None


@router.post("/load/check-script")
def check_load_script(body: LoadCheckScriptIn):
    """시나리오 파일이 시작할 때와 같은 규칙으로 맞는지 본다. 파일 내용은 읽지도 돌려주지도 않는다."""
    try:
        validate_script_path(body.tool, body.script_path)
    except LoadError as error:
        raise HTTPException(error.status, error.detail) from None
    return {"ok": True}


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
