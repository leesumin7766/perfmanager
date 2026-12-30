"""멈춘 측정(사이클 39): 결과 파일의 잘린 마지막 줄은 버리고, 읽을 수 있는 줄까지만 세며, 한 번만 읽어 저장한다."""

import json

from fake_load_tool import K6_HEADER
from perfmanager.db import connect, init_db, now_text
from perfmanager.load_results import read_partial_result
from perfmanager.runs import INTERRUPTED_TEXT, get_run_info

BASE_MS = 1_700_000_000_000


def _k6_rows(count: int) -> list[str]:
    rows = []
    for index in range(count):
        moment = BASE_MS + index * 100
        for metric, value in (("http_reqs", "1.000000"), ("http_req_duration", f"{10.0 + index:.6f}"),
                              ("http_req_failed", "0.000000")):
            rows.append(f"{metric},{moment},{value},,,,true,,GET,\"page\",HTTP/1.1,default,,200,,,,,")
    return rows


def _write(path, rows, truncated_tail: str | None):
    text = "\n".join([K6_HEADER, *rows]) + "\n"
    if truncated_tail is not None:
        text += truncated_tail  # 줄바꿈 없이 잘린 마지막 줄
    path.write_text(text, encoding="utf-8")


def test_truncated_last_line_is_dropped_and_complete_requests_are_counted(tmp_path):
    path = tmp_path / "result.csv"
    _write(path, _k6_rows(4), truncated_tail="http_reqs," + str(BASE_MS + 400) + ",1.0,,,")
    result = read_partial_result("k6", path)
    assert result["overall"]["count"] == 4  # 잘린 다섯째 요청은 세지 않는다
    assert result["overall"]["failed"] == 0


def test_no_file_or_no_requests_gives_none(tmp_path):
    assert read_partial_result("k6", tmp_path / "없음.csv") is None
    path = tmp_path / "result.csv"
    _write(path, [], truncated_tail=None)
    assert read_partial_result("k6", path) is None


def test_recovered_result_is_read_once_and_stored(temp_data_dir):
    init_db()
    run_dir = temp_data_dir / "runs" / "1"
    run_dir.mkdir(parents=True)
    _write(run_dir / "result.csv", _k6_rows(3), truncated_tail="http_reqs,1")
    job = {"type": "load", "tool": "k6", "script_path": "C:/s/x.js", "variables": {}}
    with connect() as conn:
        conn.execute("INSERT INTO projects (id, name, created_at) VALUES (1, 'p', ?)", (now_text(),))
        conn.execute("INSERT INTO runs (id, project_id, name, interval_sec, status, started_at, ended_at, job)"
                     " VALUES (1, 1, 'r', 1, 'failed', ?, ?, ?)", (now_text(), now_text(), json.dumps(job)))
        conn.execute("INSERT INTO run_targets (run_id, name, device_id, kind, status, error, log_file, missing_metrics)"
                     " VALUES (1, 'perfmanager', NULL, 'self', 'failed',"
                     " 'perfmanager가 비정상 종료되어 측정이 중단되었습니다.', '', '[]')")
    info = get_run_info(1)
    assert info["job_result"]["overall"]["count"] == 3
    with connect() as conn:
        stored = conn.execute("SELECT job_result FROM runs WHERE id = 1").fetchone()[0]
    assert json.loads(stored)["overall"]["count"] == 3  # 저장되었다
    _write(run_dir / "result.csv", _k6_rows(9), truncated_tail=None)  # 파일이 바뀌어도 다시 읽지 않는다
    assert get_run_info(1)["job_result"]["overall"]["count"] == 3


def _interrupted_run(temp_data_dir, run_id):
    job = {"type": "load", "tool": "k6", "script_path": "C:/s/x.js", "variables": {}}
    with connect() as conn:
        conn.execute("INSERT OR IGNORE INTO projects (id, name, created_at) VALUES (1, 'p', ?)", (now_text(),))
        conn.execute("INSERT INTO runs (id, project_id, name, interval_sec, status, started_at, ended_at, job)"
                     " VALUES (?, 1, 'r', 1, 'failed', ?, ?, ?)", (run_id, now_text(), now_text(), json.dumps(job)))
        conn.execute("INSERT INTO run_targets (run_id, name, device_id, kind, status, error, log_file, missing_metrics)"
                     " VALUES (?, 'perfmanager', NULL, 'self', 'failed', ?, '', '[]')", (run_id, INTERRUPTED_TEXT))


def test_partial_result_is_marked_partial(tmp_path):
    path = tmp_path / "result.csv"
    _write(path, _k6_rows(2), truncated_tail=None)
    assert read_partial_result("k6", path)["partial"] is True


def test_an_unreadable_file_is_tried_only_once(temp_data_dir, monkeypatch):
    import perfmanager.runs as runs_module
    init_db()
    calls = []
    monkeypatch.setattr(runs_module, "_PARTIAL_TRIED", set())
    monkeypatch.setattr(runs_module.load_results, "read_partial_result", lambda tool, path: calls.append(path) or None)
    _interrupted_run(temp_data_dir, 7)
    get_run_info(7)
    get_run_info(7)
    get_run_info(7)
    assert len(calls) == 1  # 못 읽은 파일을 화면을 열 때마다 다시 읽지 않는다


def test_two_simultaneous_requests_read_once(temp_data_dir, monkeypatch):
    import threading as _threading
    import time as _time
    import perfmanager.runs as runs_module
    init_db()
    calls = []

    def slow_read(tool, path):
        calls.append(path)
        _time.sleep(0.3)
        return None

    monkeypatch.setattr(runs_module, "_PARTIAL_TRIED", set())
    monkeypatch.setattr(runs_module.load_results, "read_partial_result", slow_read)
    _interrupted_run(temp_data_dir, 8)
    workers = [_threading.Thread(target=get_run_info, args=(8,)) for _ in range(2)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    assert len(calls) == 1  # 동시에 와도 한 번만 읽는다


def test_interruption_reports_the_last_value_time_only_for_interrupted_runs(temp_data_dir):
    from perfmanager.runs import interruption
    init_db()
    with connect() as conn:
        conn.execute("INSERT INTO projects (id, name, created_at) VALUES (1, 'p', ?)", (now_text(),))
        conn.execute("INSERT INTO runs (id, project_id, name, interval_sec, status, started_at, job)"
                     " VALUES (21, 1, 'r', 1, 'failed', '2026-01-01 10:00:00', '{}')")
        conn.execute("INSERT INTO run_targets (run_id, name, device_id, kind, status, error, log_file, missing_metrics)"
                     " VALUES (21, 'PC', NULL, 'windows', 'failed', ?, '', '[]')", (INTERRUPTED_TEXT,))
        conn.execute("INSERT INTO samples (run_id, target, time, metric, value) VALUES (21, 'PC', '2026-01-01 10:03:20', 'cpu_percent', 1)")
        run = conn.execute("SELECT * FROM runs WHERE id = 21").fetchone()
        assert interruption(conn, run) == {"interrupted": True, "until_sec": 200}
        conn.execute("INSERT INTO runs (id, project_id, name, interval_sec, status, started_at, job)"
                     " VALUES (22, 1, 'ok', 1, 'completed', '2026-01-01 10:00:00', '{}')")
        done = conn.execute("SELECT * FROM runs WHERE id = 22").fetchone()
        assert interruption(conn, done) == {"interrupted": False, "until_sec": None}
