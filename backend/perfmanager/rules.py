"""장비와 LLM 모델의 등록 API가 함께 쓰는 판단. 판단 함수만 여기 두고, 오류 문장은 각 곳에 둔다.
(문장을 한곳에 모으면 기존 시험의 문장 검사가 바뀌므로 문장은 그대로 둔다.)"""

import sqlite3

# 장비 종류의 정의. 종류를 나열하는 곳은 모두 이 값을 쓴다(SQL 포함: 값은 ? 매개변수로 넣는다).
# 접속하는 장비: 주소와 계정으로 SSH에 들어간다. is_vm은 이 종류에만 쓸 수 있다.
CONNECTED_KINDS = ("linux", "windows_remote", "mac")
# 장비: 접속하는 장비와 이 PC(windows). 이 PC는 프로젝트마다 1대이고 접속 정보가 없다.
DEVICE_KINDS = CONNECTED_KINDS + ("windows",)
# 측정 대상: 장비, 자체 사용량, LLM 모델, 부하 테스트
TARGET_KINDS = DEVICE_KINDS + ("self", "llm", "load")
# 측정 중에 값이 바로 나오는 장비(이 PC와 같은 방식). Linux는 측정이 끝난 뒤 가져온다.
STREAMING_KINDS = ("windows", "windows_remote", "mac")


def placeholders(values) -> str:
    """SQL의 IN 목록에 넣을 ?, ?, ? 문자열. 값은 매개변수로 함께 넘긴다."""
    return ", ".join("?" for _ in values)


def model_names(conn: sqlite3.Connection, project_id: int) -> list[str]:
    return [row["name"] for row in conn.execute("SELECT name FROM llm_models WHERE project_id = ?", (project_id,))]


def device_names(conn: sqlite3.Connection, project_id: int) -> list[str]:
    return [row["name"] for row in conn.execute("SELECT name FROM devices WHERE project_id = ?", (project_id,))]


def name_taken(name: str, names) -> bool:
    """이름이 이미 다른 종류(장비 또는 모델)의 이름인지. 측정 대상 이름이 겹치면 값이 섞인다."""
    return name in names


def involves_windows(kinds) -> bool:
    """선을 잇는 장비 가운데 이 PC(windows)가 있는지. 이 PC와는 잇지 않는다."""
    return any(kind == "windows" for kind in kinds)
