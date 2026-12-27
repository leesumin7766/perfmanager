"""LLM 통신 테스트. 가짜 서버(fake_llm.py)만 쓴다. 외부 주소에 접속하지 않는다.

기대값은 직접 적었다. 시간 값은 허용 범위로 확인하고, 서버가 알려 준 값은 정확히 확인한다.
"""

import json
import socket
import threading
import time

import pytest

from fake_llm import FakeLlm, ollama_done, ollama_piece, send, sse, sse_done
from perfmanager import llm_client
from perfmanager.llm_client import ChatRequest, LlmError, ModelSpec, check_model, is_external, scrub

KEY = "sk-test-key-1234567890abcdef"  # HTTP 헤더는 ASCII만 되므로 키도 ASCII다


@pytest.fixture
def fake():
    server = FakeLlm()
    yield server
    server.close()


def _spec(fake, api, path_prefix="", model="m"):
    base = fake.base + path_prefix
    return ModelSpec(name="모델", api=api, base_url=base, model=model, external=False)


def _run(spec, prompt="질문", *, api_key=None, timeout=20, max_tokens=None, temperature=None):
    return ChatRequest(spec, api_key, prompt, max_tokens=max_tokens, temperature=temperature,
                       timeout_sec=timeout).run()


# ---- 정상 응답과 측정값 ----

def test_ollama_stream_text_and_exact_server_metrics(fake):
    fake.on("POST", "/api/chat", lambda h, body: send(h, 200, [
        ollama_piece("안녕"), ollama_piece(" 세상"), ollama_piece("!"),
        ollama_done(eval_count=10, eval_duration=2_000_000_000, prompt=7, load=500_000_000)]))
    result = _run(_spec(fake, "ollama"))
    assert result.status == "completed"
    assert result.text == "안녕 세상!"
    m = result.metrics
    assert m["llm_input_tokens"] == 7
    assert m["llm_output_tokens"] == 10
    assert m["llm_tokens_per_sec"] == pytest.approx(5.0)  # 10 ÷ 2초
    assert m["llm_load_sec"] == pytest.approx(0.5)
    assert 0 < m["llm_first_token_sec"] <= m["llm_total_sec"]


def test_ollama_thinking_is_not_counted_as_first_token(fake):
    fake.on("POST", "/api/chat", lambda h, body: send(h, 200, [
        ollama_piece("", thinking="생각 중"), (ollama_piece("", thinking="더 생각"), 0.3),
        ollama_piece("답"), ollama_done()]))
    result = _run(_spec(fake, "ollama"))
    assert result.status == "completed"
    assert result.metrics["llm_first_token_sec"] >= 0.25  # 생각 과정 뒤의 첫 답변 글자까지 걸린 시간


def test_ollama_request_body_and_options(fake):
    fake.on("POST", "/api/chat", lambda h, body: send(h, 200, [ollama_done()]))
    _run(_spec(fake, "ollama", model="llama3"), prompt="첫 질문", max_tokens=64, temperature=0.2)
    body = fake.posts("/api/chat")[0]["body"]
    assert body["model"] == "llama3"
    assert body["stream"] is True
    assert body["messages"] == [{"role": "user", "content": "첫 질문"}]
    assert body["options"] == {"num_predict": 64, "temperature": 0.2}


def test_omitted_options_are_not_sent(fake):
    fake.on("POST", "/api/chat", lambda h, body: send(h, 200, [ollama_done()]))
    _run(_spec(fake, "ollama"))
    assert "options" not in fake.posts("/api/chat")[0]["body"]


def test_openai_stream_with_usage_and_reasoning_first(fake):
    def handler(h, body):
        send(h, 200, [
            (sse({"choices": [{"delta": {"reasoning_content": "생각"}, "finish_reason": None}]}), 0.5),
            (sse({"choices": [{"delta": {"content": "답"}, "finish_reason": None}]}), 0.2),
            sse({"choices": [{"delta": {"content": "변"}, "finish_reason": None}]}),
            sse({"choices": [{"delta": {}, "finish_reason": "stop"}]}),
            sse({"choices": [], "usage": {"prompt_tokens": 9, "completion_tokens": 4}}),
            sse_done(),
        ], content_type="text/event-stream")
    fake.on("POST", "/v1/chat/completions", handler)
    result = _run(_spec(fake, "openai", path_prefix="/v1"))
    assert result.status == "completed"
    assert result.text == "답변"
    m = result.metrics
    assert m["llm_input_tokens"] == 9 and m["llm_output_tokens"] == 4
    # 첫 조각(생각 과정)은 0초 부근, 첫 답변 글자는 0.5초 뒤다. 생각 과정을 답으로 세면 이 값이 0에 가깝다.
    assert m["llm_first_token_sec"] >= 0.45
    assert 0 < m["llm_tokens_per_sec"] < 100
    body = fake.posts("/v1/chat/completions")[0]["body"]
    assert body["stream_options"] == {"include_usage": True}


def test_openai_tokens_per_sec_uses_first_piece_formula(fake):
    def handler(h, body):
        send(h, 200, [
            (sse({"choices": [{"delta": {"content": "가"}, "finish_reason": None}]}), 0.5),
            sse({"choices": [{"delta": {"content": "나"}, "finish_reason": None}]}),
            sse({"choices": [{"delta": {}, "finish_reason": "stop"}]}),
            sse({"choices": [], "usage": {"prompt_tokens": 2, "completion_tokens": 5}}),
            sse_done(),
        ], content_type="text/event-stream")
    fake.on("POST", "/v1/chat/completions", handler)
    result = _run(_spec(fake, "openai", path_prefix="/v1"))
    # (출력 5 - 1) ÷ (끝 - 첫 조각). 첫 조각은 0.5초쯤, 끝은 그 뒤다. 값은 범위로 확인한다.
    assert 4 / 0.6 <= result.metrics["llm_tokens_per_sec"] <= 4 / 0.4


def test_openai_without_usage_omits_token_metrics(fake):
    fake.on("POST", "/v1/chat/completions", lambda h, body: send(h, 200, [
        sse({"choices": [{"delta": {"content": "값"}, "finish_reason": "stop"}]}), sse_done()],
        content_type="text/event-stream"))
    result = _run(_spec(fake, "openai", path_prefix="/v1"))
    assert result.status == "completed"
    assert "llm_output_tokens" not in result.metrics
    assert "llm_tokens_per_sec" not in result.metrics
    assert "llm_input_tokens" not in result.metrics


def test_multibyte_text_split_across_writes_is_intact(fake):
    data = "가나다라마 🙂 한글".encode("utf-8")
    cut = data.index("🙂".encode("utf-8")) + 2  # 이모지 한가운데에서 나눈다
    line = json.dumps({"message": {"content": data.decode("utf-8")}, "done": False}, ensure_ascii=False).encode("utf-8") + b"\n"
    head, tail = line[:line.index("🙂".encode("utf-8")) + 2], line[line.index("🙂".encode("utf-8")) + 2:]
    fake.on("POST", "/api/chat", lambda h, body: send(h, 200, [(head, 0.2), tail, ollama_done()]))
    result = _run(_spec(fake, "ollama"))
    assert result.status == "completed"
    assert result.text == "가나다라마 🙂 한글"


# ---- 실패와 끝 표시 ----

def test_ollama_error_line_is_failure_and_key_is_removed(fake):
    fake.on("POST", "/api/chat", lambda h, body: send(h, 200, [
        json.dumps({"error": f"잘못된 키 {KEY} 입니다"}).encode() + b"\n"]))
    result = _run(_spec(fake, "ollama"), api_key=KEY)
    assert result.status == "failed"
    assert KEY not in result.error and "***" in result.error


def test_openai_error_chunk_is_failure(fake):
    fake.on("POST", "/v1/chat/completions", lambda h, body: send(h, 200, [
        sse({"error": {"message": "모델이 없습니다"}}), sse_done()], content_type="text/event-stream"))
    result = _run(_spec(fake, "openai", path_prefix="/v1"))
    assert result.status == "failed"


def test_http_4xx_and_5xx_are_failures_with_status(fake):
    fake.on("POST", "/api/chat", lambda h, body: send(h, 401, [b"no access"]))
    result = _run(_spec(fake, "ollama"))
    assert result.status == "failed" and "401" in result.error
    fake.on("POST", "/api/chat", lambda h, body: send(h, 500, [b"boom"]))
    result = _run(_spec(fake, "ollama"))
    assert result.status == "failed" and "500" in result.error


def test_redirect_is_not_followed(fake):
    fake.on("POST", "/api/chat", lambda h, body: (h.send_response(302),
                                                  h.send_header("Location", fake.base + "/elsewhere"),
                                                  h.end_headers()))
    fake.on("POST", "/elsewhere", lambda h, body: send(h, 200, [ollama_done()]))
    result = _run(_spec(fake, "ollama"), api_key=KEY)
    assert result.status == "failed"
    assert "리다이렉트" in result.error
    assert fake.posts("/elsewhere") == []  # 키를 가진 요청이 다른 주소로 가지 않았다


def test_ollama_stream_without_done_is_failure(fake):
    fake.on("POST", "/api/chat", lambda h, body: send(h, 200, [ollama_piece("끊긴 답")]))
    result = _run(_spec(fake, "ollama"))
    assert result.status == "failed"
    assert "끝나기 전에" in result.error


def test_openai_without_done_or_finish_is_failure(fake):
    fake.on("POST", "/v1/chat/completions", lambda h, body: send(h, 200, [
        sse({"choices": [{"delta": {"content": "끊긴"}, "finish_reason": None}]})],
        content_type="text/event-stream"))
    assert _run(_spec(fake, "openai", path_prefix="/v1")).status == "failed"


def test_openai_finish_reason_then_disconnect_is_completed(fake):
    fake.on("POST", "/v1/chat/completions", lambda h, body: send(h, 200, [
        sse({"choices": [{"delta": {"content": "완료"}, "finish_reason": "stop"}]})],
        content_type="text/event-stream"))
    result = _run(_spec(fake, "openai", path_prefix="/v1"))
    assert result.status == "completed" and result.text == "완료"


def test_total_time_limit_applies_even_when_chunks_keep_coming(fake):
    fake.on("POST", "/api/chat", lambda h, body: send(h, 200, [(ollama_piece("조각"), 0.3)] * 100))
    started = time.monotonic()
    result = _run(_spec(fake, "ollama"), timeout=1)
    assert result.status == "failed"
    assert "응답 시간이 1초" in result.error
    assert time.monotonic() - started < 6


def test_connection_refused_is_failure_not_exception():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()  # 아무도 듣지 않는 포트
    spec = ModelSpec("모델", "ollama", f"http://127.0.0.1:{port}", "m", False)
    result = _run(spec)
    assert result.status == "failed"
    assert "연결하지 못했습니다" in result.error


def test_line_too_long_is_failure(fake, monkeypatch):
    monkeypatch.setattr(llm_client, "MAX_LINE_BYTES", 500)
    fake.on("POST", "/api/chat", lambda h, body: send(h, 200, [b"x" * 2000 + b"\n", ollama_done()]))
    result = _run(_spec(fake, "ollama"))
    assert result.status == "failed" and "너무 깁니다" in result.error


def test_answer_size_limit_is_failure(fake, monkeypatch):
    monkeypatch.setattr(llm_client, "MAX_ANSWER_CHARS", 10)
    fake.on("POST", "/api/chat", lambda h, body: send(h, 200, [ollama_piece("가" * 20), ollama_done()]))
    result = _run(_spec(fake, "ollama"))
    assert result.status == "failed" and "2,000,000자" in result.error


# ---- 취소 ----

def test_cancel_while_waiting_returns_cancelled_quickly(fake):
    fake.on("POST", "/api/chat", lambda h, body: (fake.release.wait(30), send(h, 200, [ollama_done()])))
    request = ChatRequest(_spec(fake, "ollama"), None, "질문", max_tokens=None, temperature=None, timeout_sec=60)
    out = {}
    thread = threading.Thread(target=lambda: out.setdefault("r", request.run()), daemon=True)
    thread.start()
    time.sleep(0.5)
    started = time.monotonic()
    request.cancel()
    thread.join(10)
    assert not thread.is_alive()
    assert out["r"].status == "cancelled"
    assert time.monotonic() - started < 5
    fake.release.set()


# ---- 연결 확인 ----

def test_check_ollama_finds_model_with_latest_suffix(fake):
    fake.on("GET", "/api/tags", lambda h, body: send(h, 200, [json.dumps(
        {"models": [{"name": "llama3:latest", "model": "llama3:latest"}]}).encode()],
        content_type="application/json"))
    spec = _spec(fake, "ollama", model="llama3")
    assert check_model(spec, None) == {"ok": True, "model_found": True}


def test_check_ollama_model_missing(fake):
    fake.on("GET", "/api/tags", lambda h, body: send(h, 200, [json.dumps(
        {"models": [{"name": "other:7b"}]}).encode()], content_type="application/json"))
    assert check_model(_spec(fake, "ollama", model="llama3"), None)["model_found"] is False


def test_check_openai_list_and_unreadable_list(fake):
    fake.on("GET", "/v1/models", lambda h, body: send(h, 200, [json.dumps(
        {"data": [{"id": "gpt-local"}]}).encode()], content_type="application/json"))
    assert check_model(_spec(fake, "openai", "/v1", model="gpt-local"), KEY)["model_found"] is True
    assert fake.posts  # 요청이 갔다
    assert [r for r in fake.requests if r["path"] == "/v1/models"][0]["auth"] == f"Bearer {KEY}"
    fake.on("GET", "/v1/models", lambda h, body: send(h, 200, [b"<html>not json</html>"],
                                                       content_type="text/html"))
    assert check_model(_spec(fake, "openai", "/v1", model="gpt-local"), None)["model_found"] is None


def test_check_connection_failure_raises_korean_error_without_key():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    spec = ModelSpec("모델", "openai", f"http://127.0.0.1:{port}/v1", "m", False)
    with pytest.raises(LlmError) as info:
        check_model(spec, KEY)
    assert "연결하지 못했습니다" in str(info.value)
    assert KEY not in str(info.value)


def test_check_server_error_message_has_no_key(fake):
    fake.on("GET", "/api/tags", lambda h, body: send(h, 401, [f"bad {KEY}".encode()]))
    with pytest.raises(LlmError) as info:
        check_model(_spec(fake, "ollama"), KEY)
    assert "401" in str(info.value)
    assert KEY not in str(info.value)


# ---- 외부 여부와 오류 문구 ----

@pytest.mark.parametrize("url,external", [
    ("http://localhost:11434", False),
    ("http://127.0.0.1:8080/v1", False),
    ("http://10.1.2.3:11434", False),
    ("http://192.168.0.7", False),
    ("http://[::1]:8080", False),
    ("https://api.example.com/v1", True),
    ("http://8.8.8.8", True),
    ("http://my-server.lan", True),
])
def test_external_detection(url, external):
    assert is_external(url) is external


def test_scrub_removes_key_before_truncating():
    text = "앞" * 290 + KEY + "뒤" * 50
    result = scrub(text, KEY)
    assert KEY not in result
    assert len(result) <= llm_client.MAX_ERROR_CHARS
    assert scrub("키 없음", None) == "키 없음"
