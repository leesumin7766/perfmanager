"""주소 한 번 불러 보기(사이클 29): 상태 코드와 걸린 시간만, 본문은 돌려주지 않는다. 오류에는 주소가 없다."""

import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient

from perfmanager.address_probe import probe_address
from perfmanager.main import create_app
from run_fakes import FakeClock, FakeFactories

BODY = "BODY-SECRET-PAGE-999"
TOKEN = "TOKEN-IN-URL-321"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/missing"):
            self.send_response(404)
        else:
            self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(BODY.encode())

    def log_message(self, *args):
        pass


@pytest.fixture(autouse=True)
def no_system_proxy(monkeypatch):
    # 이 PC의 프록시 설정이 127.0.0.1 요청을 바꾸지 않게 한다(테스트는 로컬 서버만 부른다)
    monkeypatch.setenv("NO_PROXY", "*")
    monkeypatch.setenv("no_proxy", "*")


@pytest.fixture
def server():
    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()


def closed_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def test_returns_status_and_time_only(server):
    result = probe_address(server + "/ok")
    assert result["status"] == 200
    assert isinstance(result["elapsed_ms"], int) and result["elapsed_ms"] >= 0
    assert set(result) == {"status", "elapsed_ms"}
    assert BODY not in str(result)


def test_error_status_is_reported_as_status(server):
    assert probe_address(server + "/missing")["status"] == 404


def test_refused_is_a_korean_reason_without_the_url():
    url = f"http://127.0.0.1:{closed_port()}/x"
    with pytest.raises(Exception) as info:
        probe_address(url)
    assert getattr(info.value, "detail", "") == "서버에 연결하지 못했습니다."


def test_credentials_in_the_address_are_refused_without_echo():
    with pytest.raises(Exception) as info:
        probe_address(f"http://user:{TOKEN}@127.0.0.1:9/x")
    assert getattr(info.value, "detail", "") == "주소에 사용자 이름이나 비밀번호를 넣지 마세요."
    assert TOKEN not in str(info.value)


def test_only_http_and_https_are_probed():
    with pytest.raises(Exception) as info:
        probe_address("file:///C:/secret.txt")
    assert getattr(info.value, "detail", "") == "http 또는 https 주소만 확인할 수 있습니다."


def test_route_maps_errors_to_422(server):
    app = create_app(FakeFactories(), run_options={"clock": FakeClock(), "watch_sec": 0.05, "retry_sec": 0.2})
    client = TestClient(app, base_url="http://localhost")
    ok = client.post("/api/load/probe", json={"url": server + "/ok"})
    assert ok.status_code == 200 and ok.json()["status"] == 200
    bad = client.post("/api/load/probe", json={"url": "ftp://x/y"})
    assert bad.status_code == 422
    app.state.runs.shutdown()
