"""비정상 종료 뒤 복구(사이클 32 보충): 주소 방식 JMeter가 만든 본문 시나리오만 지운다. 사용자의 파일은 건드리지 않는다."""

import json

from perfmanager.config import data_dir
from perfmanager.db import connect, init_db, now_text
from perfmanager.runs import recover_interrupted


def _run(conn, name, job):
    conn.execute("INSERT OR IGNORE INTO projects (id, name, created_at) VALUES (1, 'p', ?)", (now_text(),))
    cursor = conn.execute(
        "INSERT INTO runs (project_id, name, status, started_at, job) VALUES (1, ?, 'running', ?, ?)",
        (name, now_text(), json.dumps(job)))
    run_id = cursor.lastrowid
    folder = data_dir() / "runs" / str(run_id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "scenario.jmx").write_text("<body>SECRET-BODY</body>", encoding="utf-8")
    return folder / "scenario.jmx"


def test_only_the_body_scenario_of_a_simple_jmeter_run_is_removed(temp_data_dir):
    init_db()
    simple = {"url": "http://a.test", "users": 1, "duration_sec": 5, "think_sec": 0, "method": "POST", "body_kind": "json"}
    with connect() as conn:
        scratch = _run(conn, "본문", {"type": "load", "tool": "jmeter", "script_path": None, "simple": simple})
        get_plan = _run(conn, "GET", {"type": "load", "tool": "jmeter", "script_path": None,
                                       "simple": dict(simple, method="GET", body_kind=None)})
        user_file = _run(conn, "사용자 파일", {"type": "load", "tool": "jmeter", "script_path": "C:\\my\\plan.jmx"})
        k6 = _run(conn, "k6", {"type": "load", "tool": "k6", "script_path": None, "simple": simple})
    recover_interrupted()
    assert not scratch.exists()
    assert get_plan.exists()  # 본문이 없는 방식의 파일은 우리가 만든 본문 파일이 아니다
    assert user_file.exists()  # 사용자의 시나리오 파일 방식은 지우지 않는다
    assert k6.exists()  # k6는 이 파일 이름을 쓰지 않는다


def test_a_damaged_job_is_left_alone(temp_data_dir):
    init_db()
    with connect() as conn:
        kept = _run(conn, "깨짐", None)
        kept.write_text("keep", encoding="utf-8")
    recover_interrupted()
    assert kept.read_text(encoding="utf-8") == "keep"
