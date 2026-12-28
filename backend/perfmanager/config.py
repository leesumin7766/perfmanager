import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def is_frozen() -> bool:
    """PyInstaller로 묶은 실행 파일로 도는지."""
    return bool(getattr(sys, "frozen", False))


def app_root() -> Path:
    """데이터를 두는 기준 폴더. 소스 실행은 프로젝트 루트, 실행 파일은 perfmanager.exe가 있는 폴더."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return PROJECT_ROOT


def resource_root() -> Path:
    """화면 파일 같이 실행 파일에 묶인 파일이 있는 폴더. 실행 파일이면 sys._MEIPASS다."""
    if is_frozen():
        return Path(sys._MEIPASS)  # noqa: SLF001 - PyInstaller가 정한 임시 풀이 폴더
    return PROJECT_ROOT


FRONTEND_DIST = resource_root() / "frontend" / "dist"


INSTALLED_FLAG = "installed.flag"  # 설치 파일(perfmanager-setup)만 이 파일을 만든다


def installed_data_dir() -> Path:
    """설치한 경우의 데이터 폴더. 설치 파일은 프로그램 폴더를 지워도 데이터가 남도록 여기에 둔다."""
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "perfmanager" / "data"


def data_dir() -> Path:
    """데이터 폴더. 순서: PERFMANAGER_DATA_DIR → 설치한 실행 파일의 %LOCALAPPDATA% → exe 옆(또는 프로젝트 루트)의 data.
    상대 경로는 현재 작업 폴더가 아니라 app_root()를 기준으로 한다. 절대 경로는 그대로 쓴다."""
    env = os.environ.get("PERFMANAGER_DATA_DIR")
    if env:
        return app_root() / env
    if is_frozen() and (app_root() / INSTALLED_FLAG).is_file():
        return installed_data_dir()
    return app_root() / "data"


def db_path() -> Path:
    return data_dir() / "perfmanager.db"
