"""차례로 잰 것 중 멈춘 측정(사이클 42): 끝난 것은 그대로, 멈춘 것은 "중간에 멈춤"과 그 시각을 보인다. 서버를 다시 켜도 보인다."""

import json

from fastapi.testclient import TestClient

from perfmanager.db import connect, init_db, now_text
from perfmanager.main import create_app
from perfmanager.runs import INTERRUPTED_TEXT
from run_fakes import FakeClock, FakeFactories


def _seed(temp_data_dir):
    init_db()
    with connect() as conn:
        conn.execute("INSERT INTO projects (id, name, created_at) VALUES (1, '차례', ?)", (now_text(),))
        for run_id, status, last in ((31, "completed", "2026-01-01 10:00:20"), (32, "failed", "2026-01-01 10:00:06")):
            job = {"type": "load", "tool": "k6", "script_path": "C:/s/x.js", "variables": {},
                   "simple": {"url": "http://a.test", "users": 10 * (run_id - 30), "duration_sec": 60, "think_sec": 0},
                   "series": {"id": 9, "order": run_id - 30, "first": 31}}
            conn.execute("INSERT INTO runs (id, project_id, name, interval_sec, status, started_at, ended_at, job)"
                         " VALUES (?, 1, ?, 1, ?, '2026-01-01 10:00:00', ?, ?)",
                         (run_id, f"{run_id}차", status, "2026-01-01 10:01:00", json.dumps(job)))
            error = None if status == "completed" else INTERRUPTED_TEXT
            conn.execute("INSERT INTO run_targets (run_id, name, device_id, kind, status, error, log_file, missing_metrics)"
                         " VALUES (?, 'PC', NULL, 'windows', ?, ?, '', '[]')", (run_id, "completed" if error is None else "failed", error))
            conn.execute("INSERT INTO samples (run_id, target, time, metric, value) VALUES (?, 'PC', ?, 'cpu_percent', 5)",
                         (run_id, last))


def test_series_lists_the_finished_and_the_interrupted_run(temp_data_dir):
    _seed(temp_data_dir)
    app = create_app(FakeFactories(), run_options={"clock": FakeClock(), "watch_sec": 0.05, "retry_sec": 0.2})
    client = TestClient(app, base_url="http://localhost")
    rows = client.get("/api/projects/1/series/31").json()["rows"]
    assert [row["interrupted"] for row in rows] == [False, True]
    assert rows[1]["interrupted_until_sec"] == 6
    app.state.runs.shutdown()
    # 서버를 다시 켠 것과 같다: 새 앱에서 같은 결과를 읽는다
    app2 = create_app(FakeFactories(), run_options={"clock": FakeClock(), "watch_sec": 0.05, "retry_sec": 0.2})
    again = TestClient(app2, base_url="http://localhost").get("/api/projects/1/series/31").json()["rows"]
    assert again == rows
    app2.state.runs.shutdown()
