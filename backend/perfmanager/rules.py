"""장비와 LLM 모델의 등록 API가 함께 쓰는 판단. 판단 함수만 여기 두고, 오류 문장은 각 곳에 둔다.
(문장을 한곳에 모으면 기존 시험의 문장 검사가 바뀌므로 문장은 그대로 둔다.)"""

import sqlite3


def model_names(conn: sqlite3.Connection, project_id: int) -> list[str]:
    return [row["name"] for row in conn.execute("SELECT name FROM llm_models WHERE project_id = ?", (project_id,))]


def device_names(conn: sqlite3.Connection, project_id: int) -> list[str]:
    return [row["name"] for row in conn.execute("SELECT name FROM devices WHERE project_id = ?", (project_id,))]


def name_taken(name: str, names) -> bool:
    """이름이 이미 다른 종류(장비 또는 모델)의 이름인지. 측정 대상 이름이 겹치면 값이 섞인다."""
    return name in names


def involves_windows(kinds) -> bool:
    """선을 잇는 장비 가운데 내 PC(Windows)가 있는지. 내 PC와는 잇지 않는다."""
    return any(kind == "windows" for kind in kinds)
