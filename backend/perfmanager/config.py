import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"


def data_dir() -> Path:
    # 상대 경로는 현재 작업 폴더가 아니라 프로젝트 루트를 기준으로 한다.
    return PROJECT_ROOT / (os.environ.get("PERFMANAGER_DATA_DIR") or "data")


def db_path() -> Path:
    return data_dir() / "perfmanager.db"
