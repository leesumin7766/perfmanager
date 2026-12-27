"""검수용 가짜 LLM 서버(tools/fake-llm/server.py)가 문서대로 동작하는지. 두 형식 모두 확인한다.

느린 모델은 첫 글자를 2초 뒤에 보낸다(이전에는 바로 보내고 쉬었다). 실패 모델은 500, 긴 모델은 길다.
"""

import importlib.util
import json
import sys
import threading
import time
import urllib.request
from pathlib import Path

import pytest
from http.server import ThreadingHTTPServer

TOOL = Path(__file__).resolve().parents[2] / "tools" / "fake-llm" / "server.py"


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("fake_llm_tool", TOOL)
    module = importlib.util.module_from_spec(spec)
    sys.modules["fake_llm_tool"] = module
    spec.loader.exec_module(module)
    server = ThreadingHTTPServer(("127.0.0.1", 0), module.make_handler(None))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server.server_address[1], module
    server.shutdown()
    server.server_close()


def _post(port, path, body):
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode("utf-8"),
                                     method="POST", headers={"Content-Type": "application/json"})
    return urllib.request.urlopen(request, timeout=30)


def test_slow_model_waits_before_the_first_piece_ollama(tool):
    port, _module = tool
    started = time.monotonic()
    with _post(port, "/api/chat", {"model": "slow-model", "messages": [{"role": "user", "content": "q"}]}) as response:
        first = response.readline()
        first_at = time.monotonic() - started
        response.read()
    assert json.loads(first)["message"]["content"]  # 글자가 온다
    assert first_at >= 1.9  # 첫 글자는 2초쯤 뒤에 온다


def test_slow_model_waits_before_the_first_piece_openai(tool):
    port, _module = tool
    started = time.monotonic()
    with _post(port, "/v1/chat/completions", {"model": "slow-model", "messages": [{"role": "user", "content": "q"}]}) as response:
        first = response.readline()
        first_at = time.monotonic() - started
        response.read()
    assert first.startswith(b"data: ")
    assert first_at >= 1.9


def test_normal_model_answers_without_waiting(tool):
    port, _module = tool
    started = time.monotonic()
    with _post(port, "/api/chat", {"model": "normal-model", "messages": [{"role": "user", "content": "q"}]}) as response:
        response.readline()
    assert time.monotonic() - started < 1.5


def test_fail_model_is_500_and_long_model_is_long(tool):
    port, module = tool
    import urllib.error
    with pytest.raises(urllib.error.HTTPError) as info:
        _post(port, "/v1/chat/completions", {"model": "fail-model", "messages": [{"role": "user", "content": "q"}]})
    assert info.value.code == 500
    with _post(port, "/api/chat", {"model": "long-model", "messages": [{"role": "user", "content": "q"}]}) as response:
        body = response.read().decode("utf-8")
    text = "".join(json.loads(line)["message"]["content"] for line in body.splitlines() if line and not json.loads(line)["done"])
    assert len(text) >= 25000
    assert len(module.LONG_ANSWER) >= 25000
