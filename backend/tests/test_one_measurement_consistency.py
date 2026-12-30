"""사이클 46: 하나의 측정(부하 + 장비 1대, 값은 손으로 정함)을 DB에 넣고 API와 엑셀의 값이 같은지 본다.
손 계산: CPU 10, 20, 30, 40, 50 (5초) → 평균 30, 최대 50, 95백분위 48(위치 3.8, 40 + 10 × 0.8).
부하 결과(저장된 job_result): 평균 13.75, 95백분위 14, 초당 요청 수 2.5."""

import io
import json

import openpyxl
from fastapi.testclient import TestClient

from perfmanager.db import connect, init_db, now_text
from perfmanager.main import create_app
from run_fakes import FakeClock, FakeFactories

LOAD_RESULT = {"tool": "k6", "overall": {"count": 3, "failed": 0, "failure_percent": 0.0, "avg": 13.75, "median": 13.0,
                                         "p95": 14.0, "p99": 14.0, "max": 15.0, "rps": 2.5, "rate_seconds": 1.2},
               "names": [], "groups": [], "late_samples": 0, "unpaired_requests": 0, "threshold_failed": False}


def _seed(temp_data_dir):
    init_db()
    job = {"type": "load", "tool": "k6", "script_path": "C:/s/x.js", "variables": {},
           "simple": {"url": "http://a.test", "users": 3, "duration_sec": 5, "think_sec": 1}}
    with connect() as conn:
        conn.execute("INSERT INTO projects (id, name, created_at) VALUES (1, '일치', ?)", (now_text(),))
        conn.execute("INSERT INTO runs (id, project_id, name, interval_sec, status, started_at, ended_at, job, job_result)"
                     " VALUES (1, 1, '한 측정', 1, 'completed', '2026-01-01 10:00:00', '2026-01-01 10:00:05', ?, ?)",
                     (json.dumps(job), json.dumps(LOAD_RESULT)))
        conn.execute("INSERT INTO devices (id, project_id, name, kind, created_at) VALUES (1, 1, '내 PC', 'windows_remote', ?)", (now_text(),))
        conn.execute("INSERT INTO run_targets (run_id, name, device_id, kind, status, error, log_file, missing_metrics)"
                     " VALUES (1, '내 PC', 1, 'windows_remote', 'completed', NULL, '', '[]')")
        conn.execute("INSERT INTO run_targets (run_id, name, device_id, kind, status, error, log_file, missing_metrics)"
                     " VALUES (1, 'k6-시험', NULL, 'load', 'completed', NULL, '', '[]')")
        for second, value in enumerate([10, 20, 30, 40, 50]):
            conn.execute("INSERT INTO samples (run_id, target, time, metric, value) VALUES (1, '내 PC', ?, 'cpu_percent', ?)",
                         (f"2026-01-01 10:00:0{second}", value))


def test_api_and_excel_show_the_same_numbers(temp_data_dir):
    _seed(temp_data_dir)
    app = create_app(FakeFactories(), run_options={"clock": FakeClock(), "watch_sec": 0.05, "retry_sec": 0.2})
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    try:
        info = client.get("/api/runs/1").json()
        assert info["job_result"]["overall"]["avg"] == 13.75
        stats = client.get("/api/runs/1/stats").json()
        cpu = next(t for t in stats["targets"] if t["name"] == "내 PC")["metrics"]["cpu_percent"]
        assert (cpu["avg"], cpu["max"], cpu["p95"], cpu["count"]) == (30.0, 50.0, 48.0, 5)  # 손 계산과 같다
        response = client.get("/api/runs/1/export")
        assert response.status_code == 200
        book = openpyxl.load_workbook(io.BytesIO(response.content), data_only=True)
        load_sheet = book["부하 결과"]
        overall = next(row for row in load_sheet.iter_rows(values_only=True) if row[0] == "전체")
        assert overall[5] == 13.75 and overall[7] == 14.0 and overall[10] == 2.5  # 평균, 95백분위, 초당 요청 수
        stats_sheet = book["통계"]
        cpu_row = next(row for row in stats_sheet.iter_rows(values_only=True) if str(row[0]).startswith("내 PC") and row[1] == "CPU 사용률")  # 장비 이름 뒤에 종류가 붙는다
        assert (cpu_row[3], cpu_row[4], cpu_row[5], cpu_row[6]) == (30.0, 50.0, 48.0, 5)
    finally:
        app.state.runs.shutdown()
