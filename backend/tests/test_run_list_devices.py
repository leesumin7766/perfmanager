"""측정 목록의 has_devices(8: 장비 지표가 있는 측정만 비교할 수 있다는 판단에 쓴다).

라우트 함수를 직접 부른다(HTTP 연결을 쓰지 않는다). 확인: 장비만 있는 측정, 장비 없는 LLM 측정,
장비와 LLM이 함께 있는 측정, 자체 사용량만 있는 측정.
"""

from contextlib import closing

from perfmanager.db import connect, init_db
from perfmanager.routers.runs import list_runs


def _run(conn, project, name, targets, job=None):
    run = conn.execute(
        "INSERT INTO runs (project_id, name, interval_sec, status, started_at, ended_at, job)"
        " VALUES (?, ?, 1, 'completed', '2026-12-27 10:00:00', '2026-12-27 10:00:05', ?)",
        (project, name, job)).lastrowid
    for target_name, kind in targets:
        conn.execute("INSERT INTO run_targets (run_id, device_id, name, kind, status) VALUES (?, NULL, ?, ?, 'completed')",
                     (run, target_name, kind))
    return run


def test_has_devices_tells_device_runs_from_llm_only_runs(temp_data_dir):
    init_db()
    with closing(connect()) as conn, conn:
        project = conn.execute("INSERT INTO projects (name, created_at) VALUES ('목록', '2026-12-27 09:00:00')").lastrowid
        device_run = _run(conn, project, "장비만", [("PC", "windows"), ("perfmanager", "self")])
        llm_only = _run(conn, project, "LLM만", [("모델A", "llm"), ("perfmanager", "self")], job='{"type": "llm"}')
        mixed = _run(conn, project, "함께", [("PC", "windows"), ("모델A", "llm")], job='{"type": "llm"}')
        linux_run = _run(conn, project, "리눅스", [("DB", "linux")])
        self_only = _run(conn, project, "자체만", [("perfmanager", "self")])
    with closing(connect()) as conn:
        rows = {row["name"]: row for row in list_runs(project, conn)}
    assert rows["장비만"]["has_devices"] is True
    assert rows["LLM만"]["has_devices"] is False
    assert rows["LLM만"]["job_type"] == "llm"
    assert rows["함께"]["has_devices"] is True and rows["함께"]["job_type"] == "llm"
    assert rows["리눅스"]["has_devices"] is True
    assert rows["자체만"]["has_devices"] is False
    assert rows["장비만"]["job_type"] is None
    assert all(isinstance(row["has_devices"], bool) for row in rows.values())
    assert {device_run, llm_only, mixed, linux_run, self_only} == {row["id"] for row in rows.values()}
