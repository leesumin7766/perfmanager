"""테스트용 가짜 LLM 서버. 127.0.0.1의 임의 포트에서 켜고, 테스트 안에서만 쓴다. 외부에 접속하지 않는다.

응답은 연결을 닫아 끝나는 방식(HTTP/1.0)으로 보낸다. 줄 단위로 쓰고 사이에 지연을 넣을 수 있다.
"""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class FakeLlm:
    def __init__(self):
        self.requests: list[dict] = []
        self.routes: dict[tuple[str, str], object] = {}
        self._lock = threading.Lock()
        self.release = threading.Event()  # hang 응답을 풀 때 쓴다
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *args):
                pass

            def _serve(self, method):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                body = json.loads(raw.decode("utf-8")) if raw else None
                with outer._lock:
                    outer.requests.append({
                        "method": method, "path": self.path, "body": body,
                        "auth": self.headers.get("Authorization"),
                    })
                handler = outer.routes.get((method, self.path))
                if handler is None:
                    self.send_response(404)
                    self.send_header("Content-Type", "text/plain")
                    self.end_headers()
                    self.wfile.write(b"not found")
                    return
                handler(self, body)

            def do_GET(self):
                self._serve("GET")

            def do_POST(self):
                self._serve("POST")

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self.port = self._server.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self):
        self.release.set()
        self._server.shutdown()
        self._server.server_close()

    def on(self, method: str, path: str, handler):
        self.routes[(method, path)] = handler

    def posts(self, path: str) -> list[dict]:
        with self._lock:
            return [r for r in self.requests if r["method"] == "POST" and r["path"] == path]


def send(handler, status: int, lines: list, *, content_type="application/x-ndjson", pause=0.0):
    """lines: bytes 또는 (bytes, 뒤에 기다릴 초). 각 조각을 쓰고 바로 밀어낸다."""
    handler.send_response(status)
    handler.send_header("Content-Type", content_type)
    handler.end_headers()
    for item in lines:
        data, wait = (item if isinstance(item, tuple) else (item, pause))
        handler.wfile.write(data)
        handler.wfile.flush()
        if wait:
            time.sleep(wait)


def ollama_done(eval_count=10, eval_duration=2_000_000_000, prompt=7, load=500_000_000):
    return json.dumps({"model": "m", "message": {"role": "assistant", "content": ""}, "done": True,
                       "prompt_eval_count": prompt, "eval_count": eval_count,
                       "eval_duration": eval_duration, "load_duration": load}).encode() + b"\n"


def ollama_piece(text: str, thinking: str = ""):
    return json.dumps({"model": "m", "message": {"role": "assistant", "content": text,
                                                 "thinking": thinking}, "done": False}).encode() + b"\n"


def sse(obj) -> bytes:
    return b"data: " + json.dumps(obj, ensure_ascii=False).encode("utf-8") + b"\n\n"


def sse_done() -> bytes:
    return b"data: [DONE]\n\n"
