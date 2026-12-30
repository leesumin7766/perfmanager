"""예상 시간(사이클 36): 같은 모델(등록 번호)의 지난 완료 답변 평균으로 (질문 × 반복 × 평균)을 더한다. 지난 값이 없으면 None."""

import json

from perfmanager.db import connect, init_db, now_text
from perfmanager.llm_estimate import estimate_seconds


def _model(conn, name):
    return conn.execute(
        "INSERT INTO llm_models (project_id, name, api, base_url, model, needs_key, created_at)"
        " VALUES (1, ?, 'ollama', 'http://127.0.0.1:1', ?, 0, ?)", (name, name, now_text())).lastrowid


def _run_with_answers(conn, model_ids, name, answers):
    run_id = conn.execute(
        "INSERT INTO runs (project_id, name, interval_sec, status, started_at, job) VALUES (1, 'llm', 1, 'completed', ?, ?)",
        (now_text(), json.dumps({"type": "llm", "model_ids": model_ids}))).lastrowid
    for index, (status, seconds) in enumerate(answers, start=1):
        metrics = json.dumps({"llm_total_sec": seconds}) if seconds is not None else None
        conn.execute("INSERT INTO llm_answers (run_id, target, prompt_index, repeat_index, status, error, text, started_at, metrics)"
                     " VALUES (?, ?, ?, 1, ?, NULL, 't', ?, ?)", (run_id, name, index, status, now_text(), metrics))
    return run_id


def test_no_past_values_means_no_estimate(temp_data_dir):
    init_db()
    with connect() as conn:
        conn.execute("INSERT INTO projects (id, name, created_at) VALUES (1, 'p', ?)", (now_text(),))
        model = _model(conn, "m1")
        assert estimate_seconds(conn, 1, [model], 2, 2) is None


def test_average_of_completed_answers_times_requests(temp_data_dir):
    init_db()
    with connect() as conn:
        conn.execute("INSERT INTO projects (id, name, created_at) VALUES (1, 'p', ?)", (now_text(),))
        model = _model(conn, "m1")
        _run_with_answers(conn, [model], "m1", [("completed", 2.0), ("completed", 4.0), ("failed", 100.0)])
        # 실패한 100초는 평균에 넣지 않는다 → 평균 3초, 질문 2 × 반복 2 = 4번 → 12초
        assert estimate_seconds(conn, 1, [model], 2, 2) == 12.0


def test_one_model_without_history_hides_the_whole_estimate(temp_data_dir):
    init_db()
    with connect() as conn:
        conn.execute("INSERT INTO projects (id, name, created_at) VALUES (1, 'p', ?)", (now_text(),))
        known = _model(conn, "known")
        unknown = _model(conn, "unknown")
        _run_with_answers(conn, [known], "known", [("completed", 1.0)])
        assert estimate_seconds(conn, 1, [known, unknown], 1, 1) is None
