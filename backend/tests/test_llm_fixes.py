"""9단계 검수 수정 12건의 회귀 테스트. 각 테스트는 고치기 전 코드에서 실패하도록 짰다(가능한 것은 확인했다).

1 측정 시간은 요청을 보내기 직전부터 잰다. 2 한 조각의 usage, 글자, 끝 표시를 모두 처리한다.
3 "error": null은 오류가 아니다. 4 Ollama 끝 줄의 글자도 더한다. 5 종료가 요청을 만드는 사이에 와도 보내지 않는다.
6 새 DB 만들기는 한 트랜잭션이고, 중간에 멈춘 0판 DB는 다시 바꿀 수 있다. 7 주소의 공백과 ASCII가 아닌 글자는 422.
8 Host 헤더: 기본 포트는 뺀다, IPv6는 대괄호. 9 키 번호는 전부 숫자여야 한다. 10 엑셀 상태 "중단".
11 엑셀 셀 한도는 UTF-16 단위다. 12 답변과 측정값은 한 트랜잭션이다.
"""

import io
import json
import socket
import sqlite3
import threading
import time
from contextlib import closing

import pytest
from openpyxl import load_workbook
from pydantic import ValidationError

from fake_llm import FakeLlm, ollama_done, ollama_piece, send, sse, sse_done
from perfmanager import db, export, llm_client, run_store
from perfmanager.collectors.base import Sample
from perfmanager.db import SCHEMA_VERSION, connect, db_path, init_db
from perfmanager.jobs import llm as llm_jobs
from perfmanager.jobs.llm import LlmJob, ModelConfig
from perfmanager.llm_client import ChatRequest, ModelSpec, _Http
from perfmanager.schemas import LlmJobIn, LlmModelCreate
from schema_v0 import SCHEMA_V0


@pytest.fixture
def fake():
    server = FakeLlm()
    yield server
    server.close()


def _spec(fake, api="ollama", prefix="", model="m"):
    return ModelSpec(name="모델", api=api, base_url=fake.base + prefix, model=model, external=False)


def _run(spec, timeout=20):
    return ChatRequest(spec, None, "질문", max_tokens=None, temperature=None, timeout_sec=timeout).run()


# ---- 1: 측정 시간은 요청을 보내기 직전부터 ----

def test_connect_time_is_not_counted_in_the_answer_time(fake, monkeypatch):
    real = socket.create_connection

    def slow_connect(*args, **kwargs):
        time.sleep(1.5)  # 이 PC에서 ::1 을 먼저 시도하며 생기는 지연을 흉내 낸다
        return real(*args, **kwargs)

    monkeypatch.setattr(llm_client.socket, "create_connection", slow_connect)
    fake.on("POST", "/api/chat", lambda h, body: send(h, 200, [ollama_piece("답"), ollama_done()]))
    result = _run(_spec(fake))
    assert result.status == "completed"
    assert result.metrics["llm_total_sec"] < 1.0  # 접속 1.5초는 빠진다
    assert result.metrics["llm_first_token_sec"] < 1.0


def test_connect_time_still_counts_toward_the_total_limit(fake, monkeypatch):
    real = socket.create_connection

    def slow_connect(*args, **kwargs):
        time.sleep(1.5)
        return real(*args, **kwargs)

    monkeypatch.setattr(llm_client.socket, "create_connection", slow_connect)
    fake.on("POST", "/api/chat", lambda h, body: send(h, 200, [ollama_done()]))
    result = _run(_spec(fake), timeout=1)
    assert result.status == "failed"
    assert "응답 시간이 1초" in result.error  # 전체 제한은 접속 전부터 센다


# ---- 2: 한 조각의 usage, 글자, 끝 표시를 모두 처리 ----

def test_openai_chunk_with_usage_and_text_keeps_the_text(fake):
    fake.on("POST", "/v1/chat/completions", lambda h, body: send(h, 200, [
        sse({"choices": [{"delta": {"content": "안녕"}, "finish_reason": "stop"}],
             "usage": {"prompt_tokens": 3, "completion_tokens": 2}}),
        sse_done()], content_type="text/event-stream"))
    result = _run(_spec(fake, api="openai", prefix="/v1"))
    assert result.status == "completed"
    assert result.text == "안녕"  # "안"으로 잘리지 않는다
    assert result.metrics["llm_output_tokens"] == 2 and result.metrics["llm_input_tokens"] == 3


# ---- 3: error가 null이면 정상 ----

def test_ollama_error_null_is_not_a_failure(fake):
    fake.on("POST", "/api/chat", lambda h, body: send(h, 200, [
        json.dumps({"error": None, "message": {"content": "x"}, "done": False}).encode() + b"\n",
        ollama_done()]))
    result = _run(_spec(fake))
    assert result.status == "completed" and result.text == "x"


def test_openai_error_null_is_not_a_failure(fake):
    fake.on("POST", "/v1/chat/completions", lambda h, body: send(h, 200, [
        sse({"error": None, "choices": [{"delta": {"content": "y"}, "finish_reason": None}]}),
        sse_done()], content_type="text/event-stream"))
    result = _run(_spec(fake, api="openai", prefix="/v1"))
    assert result.status == "completed" and result.text == "y"


def test_real_error_value_is_still_a_failure(fake):
    fake.on("POST", "/api/chat", lambda h, body: send(h, 200, [json.dumps({"error": "모델 없음"}).encode() + b"\n"]))
    assert _run(_spec(fake)).status == "failed"


# ---- 4: 끝 줄의 글자도 더한다 ----

def test_글자_in_the_done_line_is_kept(fake):
    fake.on("POST", "/api/chat", lambda h, body: send(h, 200, [
        ollama_piece("앞"),
        json.dumps({"message": {"content": "끝"}, "done": True, "prompt_eval_count": 1, "eval_count": 2,
                    "eval_duration": 1_000_000_000}).encode() + b"\n"]))
    result = _run(_spec(fake))
    assert result.status == "completed"
    assert result.text == "앞끝"


# ---- 5: 요청을 만드는 사이에 종료가 오면 보내지 않는다 ----

class _Recorder:
    def __init__(self):
        self.answers, self.samples = [], []

    def on_record(self, row, samples):
        self.answers.append(row)
        self.samples.extend(samples)


def test_stop_during_request_creation_sends_nothing(fake, monkeypatch):
    real = llm_jobs.ChatRequest
    holder = {}

    def stop_right_after_creating(*args, **kwargs):
        request = real(*args, **kwargs)
        holder["job"].stop(0)  # 요청을 만든 뒤, 실행 상태에 넣기 전에 종료가 온다
        return request

    monkeypatch.setattr(llm_jobs, "ChatRequest", stop_right_after_creating)
    fake.on("POST", "/api/chat", lambda h, body: send(h, 200, [ollama_done()]))
    rec = _Recorder()
    job = LlmJob([ModelConfig(_spec(fake, model="모델A"))], ["q1"], repeat=1, max_tokens=None,
                 temperature=None, timeout_sec=20, on_record=rec.on_record)
    holder["job"] = job
    job.start()
    deadline = time.monotonic() + 15
    while not job.finished and time.monotonic() < deadline:
        time.sleep(0.05)
    assert job.finished
    assert fake.posts("/api/chat") == []  # 보내지 않았다
    assert rec.answers == []  # 기록도 하지 않았다


# ---- 6: 새 DB 만들기는 한 트랜잭션, 중간에 멈춘 0판은 다시 바꾼다 ----

def test_new_database_creation_is_all_or_nothing(temp_data_dir, monkeypatch):
    path = db_path()
    monkeypatch.setattr(db, "LLM_TABLES", list(db.LLM_TABLES) + ["CREATE TABLE broken ("])
    with pytest.raises(sqlite3.OperationalError):
        init_db()
    with closing(sqlite3.connect(path)) as conn:
        tables = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        version = conn.execute("PRAGMA user_version").fetchone()[0]
    assert tables == [] and version == 0  # 표도 판 번호도 남지 않았다
    monkeypatch.undo()
    init_db()
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION


def test_half_migrated_database_with_job_column_is_repaired(temp_data_dir):
    """검수가 재현한 것: 표는 있고 판 번호는 0인데 runs에 job 열이 이미 있다. 예전에는 "duplicate column name: job"으로 멈췄다."""
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript(SCHEMA_V0)
        conn.execute("INSERT INTO projects (id, name, created_at) VALUES (1, '남은 프로젝트', '2026-12-26 10:00:00')")
        conn.execute("ALTER TABLE runs ADD COLUMN job TEXT")
        conn.commit()
    init_db()
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        assert conn.execute("SELECT name FROM projects").fetchone()[0] == "남은 프로젝트"


# ---- 7: 주소의 공백과 ASCII가 아닌 글자는 422 ----

@pytest.mark.parametrize("url", ["http://local host:11434", "http://a\nb", "http://a\x01b",
                                 "http://한국.example", "http://a\tb", "http://ex ample.com"])
def test_url_with_space_control_or_non_ascii_is_rejected(url):
    with pytest.raises(ValidationError):
        LlmModelCreate(name="a", api="ollama", base_url=url, model="m")


def test_plain_url_is_accepted():
    assert LlmModelCreate(name="a", api="ollama", base_url="http://localhost:11434", model="m").base_url


# ---- 8: Host 헤더 ----

@pytest.mark.parametrize("url,expected", [
    ("http://localhost", "localhost"),
    ("http://localhost:80", "localhost"),
    ("http://localhost:8080", "localhost:8080"),
    ("https://h.example:443", "h.example"),
    ("https://h.example:8443", "h.example:8443"),
    ("http://[::1]:8080", "[::1]:8080"),
    ("http://[::1]", "[::1]"),
])
def test_host_header_drops_default_port_and_brackets_ipv6(url, expected):
    assert _Http(url, time.perf_counter() + 5, threading.Event()).host_header() == expected


def test_host_header_is_what_goes_on_the_wire(monkeypatch):
    sent = []
    monkeypatch.setattr(_Http, "_send_all", lambda self, data: sent.append(data))
    http = _Http("http://localhost:80/v1", time.perf_counter() + 5, threading.Event())
    http.send("POST", "/chat/completions", {"Accept": "text/event-stream"}, b"{}")
    assert b"Host: localhost\r\n" in sent[0]
    assert b"Host: localhost:80" not in sent[0]


# ---- 9: 키 번호는 숫자만 ----

@pytest.mark.parametrize("key", ["²", "١", "1a", " 1", ""])
def test_api_key_index_must_be_plain_digits(key):
    with pytest.raises(ValidationError):
        LlmJobIn(type="llm", model_ids=[1], prompts=["q"], api_keys={key: "sk-ok"})


def test_api_key_index_with_plain_digits_is_accepted():
    assert LlmJobIn(type="llm", model_ids=[1], prompts=["q"], api_keys={"1": "sk-ok"}).api_keys == {"1": "sk-ok"}


# ---- 10, 11: 엑셀 ----

def _run_with_answers(statuses, extra_text=None):
    init_db()
    with closing(connect()) as conn, conn:
        project = conn.execute("INSERT INTO projects (name, created_at) VALUES ('엑셀', '2026-12-26 10:00:00')").lastrowid
        run = conn.execute(
            "INSERT INTO runs (project_id, name, interval_sec, status, started_at, ended_at, job)"
            " VALUES (?, '시험', 1, 'failed', '2026-12-26 10:00:00', '2026-12-26 10:00:05', ?)",
            (project, json.dumps({"type": "llm", "prompts": ["질문 하나"]}, ensure_ascii=False))).lastrowid
        conn.execute("INSERT INTO run_targets (run_id, device_id, name, kind, status) VALUES (?, NULL, '모델A', 'llm', 'failed')",
                     (run,))
        for index, status in enumerate(statuses, start=1):
            conn.execute(
                "INSERT INTO llm_answers (run_id, target, prompt_index, repeat_index, status, error, text, started_at, metrics)"
                " VALUES (?, '모델A', 1, ?, ?, NULL, ?, '2026-12-26 10:00:01', NULL)",
                (run, index, status, extra_text if status == "completed" and extra_text else "글"))
    return run


def test_cancelled_answers_are_labelled_중단_in_the_workbook():
    run = _run_with_answers(["completed", "failed", "cancelled"])
    data, _name = export.build_workbook(run)
    sheet = load_workbook(io.BytesIO(data), data_only=True)["LLM 응답"]
    statuses = [row[3] for row in sheet.iter_rows(min_row=2, values_only=True)]
    assert statuses == ["완료", "실패", "중단"]


def test_cell_limit_counts_utf16_units_and_never_splits_a_character():
    emojis = "😀" * 20000  # 글자 20,000개지만 UTF-16으로는 40,000 단위다
    cell = export._cell(emojis)
    assert export._utf16_length(cell) <= export.CELL_LIMIT
    assert cell.endswith(export.CELL_CUT)
    body = cell[:-len(export.CELL_CUT)]
    assert body == "😀" * len(body)  # 이모지가 반으로 잘리지 않았다
    cell.encode("utf-16")  # 짝 없는 서로게이트가 있으면 여기서 실패한다


def test_long_emoji_answer_is_cut_inside_the_workbook():
    run = _run_with_answers(["completed"], extra_text="😀" * 20000)
    data, _name = export.build_workbook(run)
    text = load_workbook(io.BytesIO(data), data_only=True)["LLM 응답"]["L2"].value
    assert export._utf16_length(text) <= export.CELL_LIMIT and text.endswith(export.CELL_CUT)


# ---- 12: 답변과 측정값은 한 트랜잭션 ----

def test_answer_and_values_are_written_together_or_not_at_all():
    init_db()
    with closing(connect()) as conn, conn:
        project = conn.execute("INSERT INTO projects (name, created_at) VALUES ('트랜잭션', '2026-12-26 10:00:00')").lastrowid
        run = conn.execute("INSERT INTO runs (project_id, name, interval_sec, status, started_at) VALUES (?, '시험', 1, 'running', '2026-12-26 10:00:00')",
                           (project,)).lastrowid
    row = {"target": "모델A", "prompt_index": 1, "repeat_index": 1, "status": "completed", "error": None,
           "text": "답", "started_at": "2026-12-26 10:00:01", "metrics": {"llm_total_sec": 1.0}}
    samples = [("모델A", Sample("2026-12-26 10:00:02", "모델A", "llm_total_sec", 1.0)),
               ("모델A", Sample("2026-12-26 10:00:02", "모델A", "llm_output_tokens", None))]  # 값이 없어 저장이 실패한다
    with pytest.raises(sqlite3.IntegrityError):
        run_store.save_answer_with_samples(run, row, samples)
    with closing(connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM llm_answers").fetchone()[0] == 0  # 답변도 남지 않았다
        assert conn.execute("SELECT COUNT(*) FROM samples").fetchone()[0] == 0  # 앞의 측정값도 남지 않았다
    run_store.save_answer_with_samples(run, row, samples[:1])  # 정상 값은 함께 남는다
    with closing(connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM llm_answers").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM samples").fetchone()[0] == 1
