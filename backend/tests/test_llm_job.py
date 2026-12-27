"""LLM 비교 작업 테스트(작업 단독, DB 없이 콜백으로 기록을 모은다). 가짜 서버만 쓴다."""

import json
import threading
import time

import pytest

from fake_llm import FakeLlm, ollama_done, ollama_piece, send
from perfmanager.collectors.base import Sample
from perfmanager.jobs.llm import LlmJob, ModelConfig
from perfmanager.llm_client import ModelSpec


@pytest.fixture
def fake():
    server = FakeLlm()
    yield server
    server.close()


class Recorder:
    def __init__(self):
        self.samples = []
        self.answers = []
        self.lock = threading.Lock()

    def on_record(self, row, samples):
        with self.lock:
            self.answers.append(row)
            self.samples.extend(samples)


def _config(fake, name, path="/api/chat", api="ollama", key=None, needs_key=False):
    spec = ModelSpec(name=name, api=api, base_url=fake.base, model=name, external=False)
    return ModelConfig(spec=spec, api_key=key)


def _job(fake_models, prompts, recorder, *, repeat=1, timeout=20, **extra):
    return LlmJob(fake_models, prompts, repeat=repeat, max_tokens=None, temperature=None,
                  timeout_sec=timeout, on_record=recorder.on_record, **extra)


def _wait(job, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not job.finished:
        time.sleep(0.05)
    return job.finished


def _ok(h, body):
    send(h, 200, [ollama_piece("답"), ollama_done()])


# ---- 순서와 한 번에 하나 ----

def test_order_is_repeat_then_prompt_then_model_and_one_at_a_time(fake):
    in_flight = {"now": 0, "max": 0}
    lock = threading.Lock()

    def handler(h, body):
        with lock:
            in_flight["now"] += 1
            in_flight["max"] = max(in_flight["max"], in_flight["now"])
        time.sleep(0.05)
        send(h, 200, [ollama_piece("답"), ollama_done()])
        with lock:
            in_flight["now"] -= 1

    fake.on("POST", "/api/chat", handler)
    rec = Recorder()
    job = _job([_config(fake, "모델A"), _config(fake, "모델B")], ["질문1", "질문2"], rec, repeat=2)
    job.start()
    assert _wait(job)
    order = [(r["body"]["model"], r["body"]["messages"][0]["content"]) for r in fake.posts("/api/chat")]
    assert order == [
        ("모델A", "질문1"), ("모델B", "질문1"), ("모델A", "질문2"), ("모델B", "질문2"),
        ("모델A", "질문1"), ("모델B", "질문1"), ("모델A", "질문2"), ("모델B", "질문2"),
    ]
    assert in_flight["max"] == 1  # 요청은 한 번에 하나만 나갔다


def test_each_request_carries_only_the_one_user_message(fake):
    fake.on("POST", "/api/chat", _ok)
    rec = Recorder()
    job = _job([_config(fake, "모델A")], ["첫 질문", "둘째 질문"], rec)
    job.start()
    assert _wait(job)
    for request in fake.posts("/api/chat"):
        assert len(request["body"]["messages"]) == 1  # 이전 답변을 넣지 않는다
        assert request["body"]["messages"][0]["role"] == "user"


# ---- 연속 실패와 다른 모델 ----

def test_three_consecutive_failures_halt_only_that_model(fake):
    fake.on("POST", "/api/chat", lambda h, body: send(h, 500, [b"no"]) if body["model"] == "나쁜" else _ok(h, body))
    rec = Recorder()
    job = _job([_config(fake, "나쁜"), _config(fake, "좋은")], ["q1", "q2", "q3", "q4", "q5"], rec)
    job.start()
    assert _wait(job)
    assert len([r for r in fake.posts("/api/chat") if r["body"]["model"] == "나쁜"]) == 3  # 3번 뒤 중단
    assert len([r for r in fake.posts("/api/chat") if r["body"]["model"] == "좋은"]) == 5  # 다른 모델은 계속
    states = job.target_states()
    assert states["나쁜"][0] == "failed" and "연속 3번 실패" in states["나쁜"][1]
    assert states["좋은"] == ("completed", None)


def test_success_resets_the_consecutive_count(fake):
    calls = {"n": 0}

    def flaky(h, body):
        calls["n"] += 1
        if calls["n"] in (1, 2, 4, 5):
            send(h, 500, [b"no"])
        else:
            _ok(h, body)

    fake.on("POST", "/api/chat", flaky)
    rec = Recorder()
    job = _job([_config(fake, "모델A")], ["q1", "q2", "q3", "q4", "q5", "q6"], rec)
    job.start()
    assert _wait(job)
    assert len(fake.posts("/api/chat")) == 6  # 3번째 성공으로 세기가 초기화되어 끝까지 보낸다
    assert job.target_states()["모델A"] == ("completed", None)


def test_model_with_no_completed_answer_is_failed(fake):
    fake.on("POST", "/api/chat", lambda h, body: send(h, 500, [b"no"]))
    rec = Recorder()
    job = _job([_config(fake, "모델A")], ["q1"], rec)
    job.start()
    assert _wait(job)
    assert job.target_states()["모델A"][0] == "failed"


# ---- 저장되는 기록 ----

def test_answers_are_recorded_with_status_and_metrics_only_when_completed(fake):
    fake.on("POST", "/api/chat", lambda h, body: send(h, 200, [
        ollama_piece("가"), ollama_done(eval_count=3, eval_duration=1_000_000_000)]))
    rec = Recorder()
    job = _job([_config(fake, "모델A")], ["q1"], rec)
    job.start()
    assert _wait(job)
    row = rec.answers[0]
    assert row["status"] == "completed" and row["text"] == "가"
    assert row["metrics"]["llm_output_tokens"] == 3
    assert row["metrics"]["llm_tokens_per_sec"] == pytest.approx(3.0)
    names = {sample.metric for _target, sample in rec.samples}
    assert names == set(row["metrics"])  # 답변의 수치만큼 측정값이 생겼다
    assert all(target == "모델A" for target, _s in rec.samples)


def test_failed_answers_store_no_values(fake):
    fake.on("POST", "/api/chat", lambda h, body: send(h, 500, [b"no"]))
    rec = Recorder()
    job = _job([_config(fake, "모델A")], ["q1"], rec)
    job.start()
    assert _wait(job)
    assert rec.answers[0]["status"] == "failed" and rec.answers[0]["metrics"] is None
    assert rec.samples == []  # 완료되지 않은 답변의 값은 넣지 않는다


def test_answer_save_failure_halts_that_model_with_reason(fake):
    fake.on("POST", "/api/chat", _ok)
    rec = Recorder()

    def broken(row, samples):
        raise OSError("디스크가 가득 찼습니다")

    job = LlmJob([_config(fake, "모델A")], ["q1", "q2"], repeat=1, max_tokens=None, temperature=None,
                 timeout_sec=20, on_record=broken)
    job.start()
    assert _wait(job)
    assert len(fake.posts("/api/chat")) == 1  # 저장하지 못하면 그 모델은 멈춘다
    state = job.target_states()["모델A"]
    assert state[0] == "failed" and "저장하지 못했습니다" in state[1]


# ---- API 키 ----

def test_api_key_is_sent_only_to_the_keyed_model_and_never_recorded(fake):
    key = "sk-only-for-model-b-42"
    fake.on("POST", "/v1/chat/completions", lambda h, body: send(h, 401, [f"bad key {key}".encode()]))
    fake.on("POST", "/api/chat", _ok)
    rec = Recorder()
    keyed = ModelConfig(ModelSpec("모델B", "openai", fake.base + "/v1", "m", False), api_key=key)
    plain = _config(fake, "모델A")
    job = _job([plain, keyed], ["q1"], rec)
    job.start()
    assert _wait(job)
    auth_plain = [r["auth"] for r in fake.posts("/api/chat")]
    auth_keyed = [r["auth"] for r in fake.posts("/v1/chat/completions")]
    assert auth_plain == [None]
    assert auth_keyed == [f"Bearer {key}"]
    dumped = json.dumps(rec.answers, ensure_ascii=False) + repr(rec.samples) + repr(job.target_states())
    assert key not in dumped and "***" in dumped


# ---- 멈춤 ----

def test_stop_cancels_a_hanging_answer_and_records_it_as_cancelled(fake):
    fake.on("POST", "/api/chat", lambda h, body: (fake.release.wait(30), send(h, 200, [ollama_done()])))
    rec = Recorder()
    job = _job([_config(fake, "모델A")], ["q1", "q2", "q3"], rec, timeout=60)
    job.start()
    time.sleep(0.4)
    started = time.monotonic()
    assert job.stop(15) is True
    assert time.monotonic() - started < 5  # 15초 안에 끝난다(실제로는 몇백 밀리초)
    assert [r["status"] for r in rec.answers] == ["cancelled"]  # 보내지 않은 질문은 기록하지 않는다
    assert len(fake.posts("/api/chat")) == 1
    assert job.finished
    fake.release.set()


def test_stop_before_any_request_records_nothing(fake):
    fake.on("POST", "/api/chat", _ok)
    rec = Recorder()
    job = _job([_config(fake, "모델A")], ["q1", "q2"], rec)
    job.start()
    assert job.stop(15) is True
    sent = len(fake.posts("/api/chat"))
    # 시작한 요청은 답변 하나로 남고(취소될 수 있다), 그 뒤에 시작한 요청은 없다.
    # 서버가 받은 요청 수는 기록된 답변 수를 넘지 않는다.
    assert sent <= len(rec.answers) <= 1
    assert all(row["status"] == "cancelled" for row in rec.answers)


def test_stop_that_times_out_drops_late_answers(fake):
    fake.on("POST", "/api/chat", lambda h, body: (fake.release.wait(30), send(h, 200, [ollama_done()])))
    rec = Recorder()
    job = _job([_config(fake, "모델A")], ["q1", "q2"], rec, timeout=60)
    job.start()
    time.sleep(0.4)
    assert job.stop(0) is False  # 기다리지 않고 멈춤 표시만 한다
    fake.release.set()
    assert _wait(job)
    time.sleep(0.3)
    assert rec.answers == []  # 멈추지 못한 뒤의 늦은 답변은 기록하지 않는다
    assert rec.samples == []


def test_no_requests_are_sent_after_stop(fake):
    fake.on("POST", "/api/chat", _ok)
    rec = Recorder()
    job = _job([_config(fake, "모델A")], [f"q{i}" for i in range(20)], rec)
    job.start()
    time.sleep(0.2)
    job.stop(15)
    count = len(fake.posts("/api/chat"))
    time.sleep(0.5)
    assert len(fake.posts("/api/chat")) == count
