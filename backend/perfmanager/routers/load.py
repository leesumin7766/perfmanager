import os
import string
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

from ..address_probe import ProbeError, probe_address
from ..jobs.load import LoadError, check_tool, is_network_path, scenario_variable_names, validate_script_path
from ..load_tools import ToolError, describe
from ..schemas import LoadCheckIn, LoadCheckScriptIn, ProbeIn, ToolDownloadIn

router = APIRouter(prefix="/api")


@router.post("/load/check")
def check_load_tool(body: LoadCheckIn):
    """부하 도구가 실행되는지 확인한다. 버전을 돌려준다. 실행하지 않는 것은 확인하지 않는다."""
    try:
        return check_tool(body.tool, body.tool_path)
    except LoadError as error:
        raise HTTPException(error.status, error.detail) from None


@router.post("/load/probe")
def probe(body: ProbeIn):
    """주소를 한 번 불러 상태 코드와 걸린 시간을 본다. 누를 때만 부른다."""
    try:
        return probe_address(body.url)
    except ProbeError as error:
        raise HTTPException(error.status, error.detail) from None


@router.post("/load/check-script")
def check_load_script(body: LoadCheckScriptIn):
    """시나리오 파일이 시작할 때와 같은 규칙으로 맞는지 본다. 파일을 읽어 변수 이름만 돌려준다. 파일 내용과 기본값은 돌려주지 않는다."""
    try:
        names = scenario_variable_names(body.tool, body.script_path)
    except LoadError as error:
        raise HTTPException(error.status, error.detail) from None
    return {"ok": True, "variables": names}


# 시나리오 파일로 보는 확장자: k6는 자바스크립트 계열, JMeter는 .jmx
SCENARIO_EXTENSIONS = {"k6": (".js", ".ts", ".mjs"), "jmeter": (".jmx",)}
LIST_LIMIT = 500  # 한 번에 보여 주는 파일 수


@router.get("/load/files")
def list_scenario_files(tool: str, folder: str = ""):
    """시나리오 파일을 고르려고 폴더를 본다. 이름만 돌려주고 파일 내용은 읽지 않는다.
    folder가 비면 드라이브와 문서, 바탕 화면, 다운로드 폴더를 보인다. 네트워크 경로와 읽을 수 없는 폴더는 거절한다."""
    if tool not in SCENARIO_EXTENSIONS:
        raise HTTPException(422, "도구는 k6 또는 jmeter여야 합니다.")
    if folder == "":
        home = Path.home()
        roots = [f"{letter}:\\" for letter in string.ascii_uppercase if Path(f"{letter}:\\").exists()]
        roots += [str(home / name) for name in ("Documents", "Desktop", "Downloads") if (home / name).is_dir()]
        return {"folder": "", "parent": None, "roots": roots, "folders": [], "files": [], "truncated": False}
    if is_network_path(folder):
        raise HTTPException(422, "네트워크 경로는 찾아볼 수 없습니다. 이 PC의 폴더를 고르세요.")
    path = Path(folder)
    if not path.is_absolute():
        raise HTTPException(422, "폴더는 전체 경로로 적어야 합니다.")
    if not path.is_dir():
        raise HTTPException(422, "폴더를 찾을 수 없습니다.")
    try:
        entries = sorted(os.scandir(path), key=lambda entry: entry.name.casefold())
    except OSError:
        raise HTTPException(422, "이 폴더를 읽을 수 없습니다.") from None
    folders = []
    files = []
    extensions = SCENARIO_EXTENSIONS[tool]
    for entry in entries:
        try:
            if entry.is_dir(follow_symlinks=False):
                folders.append(entry.name)
            elif entry.is_file(follow_symlinks=False) and entry.name.lower().endswith(extensions):
                files.append(entry.name)
        except OSError:
            continue
    truncated = len(files) > LIST_LIMIT or len(folders) > LIST_LIMIT  # 폴더와 파일 가운데 하나라도 넘으면 잘랐다고 알린다
    parent = str(path.parent) if path.parent != path else None
    return {"folder": str(path), "parent": parent, "roots": None,
            "folders": folders[:LIST_LIMIT], "files": files[:LIST_LIMIT], "truncated": truncated}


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
