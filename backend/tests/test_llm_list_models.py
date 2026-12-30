"""모델 목록 불러오기(사이클 34): 누를 때만 부르고, 키는 응답과 오류에 남지 않고, 리디렉션으로 키가 다른 호스트에 가지 않으며, 크기와 개수에 한도가 있다.
가짜 LLM 서버는 tools/fake-llm/server.py의 make_handler를 같은 프로세스에서 쓴다."""

import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from perfmanager import config
from perfmanager.llm_client import MAX_LIST_NAMES, list_models
from perfmanager.llm_client import LlmError
from perfmanager.main import create_app
from run_fakes import FakeClock, FakeFactories

KEY = "sk-test-KEY-SECRET-4242"
WRONG = "sk-wrong-KEY-SECRET-9999"


def _fake_llm():
    path = config.PROJECT_ROOT / "tools" / "fake-llm" / "server.py"
    spec = importlib.util.spec_from_file_location("fake_llm_server", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


FAKE = _fake_llm()


def _serve(handler):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_port}"


@pytest.fixture
def fake_server():
    httpd, url = _serve(FAKE.make_handler(KEY))
    yield url
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def api():
    app = create_app(FakeFactories(), run_options={"clock": FakeClock(), "watch_sec": 0.05, "retry_sec": 0.2})
    yield TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    app.state.runs.shutdown()


def test_ollama_names_come_from_the_server_without_the_key_in_the_answer(fake_server):
    result = list_models("ollama", fake_server, KEY)  # 가짜 서버는 키를 항상 요구한다
    assert result["models"] and all(isinstance(name, str) for name in result["models"])
    assert result["truncated"] is False
    assert KEY not in json.dumps(result)


def test_openai_names_with_the_right_key(fake_server):
    result = list_models("openai", fake_server + "/v1", KEY)
    assert result["models"] == sorted(set(result["models"]))
    assert KEY not in json.dumps(result)


def test_wrong_key_error_does_not_contain_the_key(fake_server):
    with pytest.raises(LlmError) as info:
        list_models("openai", fake_server + "/v1", WRONG)
    assert "HTTP 401" in str(info.value)
    assert WRONG not in str(info.value) and KEY not in str(info.value)


def test_redirect_to_another_host_is_refused_and_the_key_is_not_sent(api):
    received = []

    class Recorder(BaseHTTPRequestHandler):
        def do_GET(self):
            received.append(dict(self.headers))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    other, other_url = _serve(Recorder)

    class Redirect(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", other_url + "/models")
            self.end_headers()

        def log_message(self, *args):
            pass

    origin, origin_url = _serve(Redirect)
    try:
        with pytest.raises(LlmError) as info:
            list_models("openai", origin_url, KEY)
        assert "다른 주소로 보내려" in str(info.value)
        assert received == []  # 다른 호스트는 한 번도 불리지 않았다
        response = api.post("/api/llm-models/list-models", json={"api": "openai", "base_url": origin_url, "api_key": KEY})
        assert response.status_code == 502
        assert KEY not in response.text
        assert received == []
    finally:
        origin.shutdown()
        other.shutdown()


def test_response_size_has_a_limit(monkeypatch):
    class Big(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            chunk = b'{"data": [' + b'{"id": "m"},' * 400000  # 4MB를 넘는다
            self.wfile.write(chunk)

        def log_message(self, *args):
            pass

    httpd, url = _serve(Big)
    try:
        with pytest.raises(LlmError) as info:
            list_models("openai", url, KEY)
        assert "너무 큽니다" in str(info.value)
    finally:
        httpd.shutdown()


def test_names_are_capped_and_flagged(monkeypatch):
    from perfmanager import llm_client
    body = json.dumps({"data": [{"id": f"m{index:04d}"} for index in range(MAX_LIST_NAMES + 25)]}).encode()
    result = llm_client._model_names("openai", body)
    assert len(result["models"]) == MAX_LIST_NAMES
    assert result["truncated"] is True


def test_non_list_answer_is_a_korean_reason_without_echo():
    from perfmanager import llm_client
    with pytest.raises(LlmError) as info:
        llm_client._model_names("openai", b'{"error": "SECRET-ECHO-55"}')
    assert "모델 목록이 아닌" in str(info.value)
    assert "SECRET-ECHO-55" not in str(info.value)


def test_route_rejects_bad_address_and_bad_key_without_echo(api):
    bad_url = api.post("/api/llm-models/list-models", json={"api": "openai", "base_url": "ftp://x"})
    assert bad_url.status_code == 422
    bad_key = api.post("/api/llm-models/list-models",
                       json={"api": "openai", "base_url": "http://127.0.0.1:9", "api_key": " SECRET-KEY-1"})
    assert bad_key.status_code == 422
    assert "SECRET-KEY-1" not in bad_key.text
