"""검수용 가짜 LLM 서버. 표준 라이브러리만 쓰고 127.0.0.1에서만 연다. 외부에 접속하지 않는다.

지원하는 형식
- Ollama: GET /api/tags, POST /api/chat (줄마다 JSON, 마지막 줄 done: true)
- OpenAI 호환: GET /v1/models, POST /v1/chat/completions (SSE, usage, data: [DONE])

모델 이름으로 동작을 고른다(이름에 들어 있으면 된다)
- 이름에 "slow": 요청을 받고 2초를 기다린 뒤 첫 글자를 보내고, 그다음 글자마다 0.3초씩 쉰다.
- 이름에 "fail": 500 오류를 돌려준다(Ollama는 줄에 error를 넣는다).
- 이름에 "long": 답변이 아주 길다(약 30,000자).
- 그 밖의 이름: 보통 답변.
- 목록에는 normal-model, slow-model, fail-model, long-model 네 개가 있다.

--key 를 주면 Authorization: Bearer <키>가 맞아야 응답한다. 없으면 401이다.

실행 방법 (프로젝트 루트에서)
    .venv\\Scripts\\python tools\\fake-llm\\server.py --port 18900
    .venv\\Scripts\\python tools\\fake-llm\\server.py --port 18901 --key sk-test-1234
기본 포트는 18900이다. 끝내려면 Ctrl+C를 누르세요.
"""

import argparse
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODELS = ["normal-model", "slow-model", "fail-model", "long-model"]
LONG_ANSWER = "긴 답변입니다. " * 3000  # 약 30,000자
ANSWER_WORDS = ["가짜 ", "답변", "입니다. ", "질문은 ", "잘 받았습니다. "]


def behaviour(model: str) -> str:
    name = model.lower()
    if "fail" in name:
        return "fail"
    if "slow" in name:
        return "slow"
    if "long" in name:
        return "long"
    return "normal"


def timing(model: str) -> tuple[float, float]:
    """(첫 글자를 보내기 전에 기다릴 초, 글자 사이에 쉴 초)."""
    return (2.0, 0.3) if behaviour(model) == "slow" else (0.0, 0.0)


def pieces_for(model: str, question: str) -> list[str]:
    """보낼 글자 조각. 긴 답변은 여러 조각으로 나눈다."""
    if behaviour(model) == "long":
        return [LONG_ANSWER[i:i + 1000] for i in range(0, len(LONG_ANSWER), 1000)]
    return ANSWER_WORDS + [question[:20]]


def make_handler(api_key: str | None):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"  # 응답은 연결을 닫아 끝낸다

        def log_message(self, *args):
            pass

        def _auth_ok(self) -> bool:
            if api_key is None:
                return True
            return self.headers.get("Authorization") == f"Bearer {api_key}"

        def _json(self, status: int, payload) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)

        def _deny(self) -> None:
            self._json(401, {"error": "잘못된 API 키입니다."})

        def do_GET(self):
            if not self._auth_ok():
                return self._deny()
            if self.path == "/api/tags":
                return self._json(200, {"models": [{"name": f"{m}:latest", "model": f"{m}:latest"} for m in MODELS]})
            if self.path == "/v1/models":
                return self._json(200, {"object": "list", "data": [{"id": m, "object": "model"} for m in MODELS]})
            self._json(404, {"error": "없는 주소입니다."})

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            if not self._auth_ok():
                return self._deny()
            model = str(body.get("model", ""))
            question = str((body.get("messages") or [{}])[-1].get("content", ""))
            mode = behaviour(model)
            if self.path == "/api/chat":
                return self._ollama(model, question, mode)
            if self.path == "/v1/chat/completions":
                return self._openai(model, question, mode)
            self._json(404, {"error": "없는 주소입니다."})

        def _ollama(self, model, question, mode):
            if mode == "fail":
                return self._json(500, {"error": "모델을 불러오지 못했습니다(가짜 실패)."})
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.end_headers()
            pre_wait, gap = timing(model)
            time.sleep(pre_wait)  # 첫 글자를 보내기 전에 기다린다
            for text in pieces_for(model, question):
                line = {"model": model, "message": {"role": "assistant", "content": text}, "done": False}
                self.wfile.write((json.dumps(line, ensure_ascii=False) + "\n").encode("utf-8"))
                self.wfile.flush()
                if gap:
                    time.sleep(gap)
            done = {"model": model, "message": {"role": "assistant", "content": ""}, "done": True,
                    "prompt_eval_count": 12, "eval_count": 30, "eval_duration": 1_500_000_000,
                    "load_duration": 300_000_000}
            self.wfile.write((json.dumps(done) + "\n").encode("utf-8"))

        def _openai(self, model, question, mode):
            if mode == "fail":
                return self._json(500, {"error": {"message": "모델을 불러오지 못했습니다(가짜 실패)."}})
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            pre_wait, gap = timing(model)
            time.sleep(pre_wait)  # 첫 글자를 보내기 전에 기다린다
            for text in pieces_for(model, question):
                chunk = {"choices": [{"delta": {"content": text}, "finish_reason": None}]}
                self.wfile.write(("data: " + json.dumps(chunk, ensure_ascii=False) + "\n\n").encode("utf-8"))
                self.wfile.flush()
                if gap:
                    time.sleep(gap)
            stop = {"choices": [{"delta": {}, "finish_reason": "stop"}]}
            usage = {"choices": [], "usage": {"prompt_tokens": 12, "completion_tokens": 30}}
            self.wfile.write(("data: " + json.dumps(stop) + "\n\n").encode("utf-8"))
            self.wfile.write(("data: " + json.dumps(usage) + "\n\n").encode("utf-8"))
            self.wfile.write(b"data: [DONE]\n\n")

    return Handler


def main() -> int:
    parser = argparse.ArgumentParser(description="검수용 가짜 LLM 서버(127.0.0.1 전용)")
    parser.add_argument("--port", type=int, default=18900)
    parser.add_argument("--key", default=None, help="이 값이 있으면 Authorization: Bearer <키>가 맞아야 한다")
    options = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", options.port), make_handler(options.key))
    print(f"가짜 LLM 서버: http://127.0.0.1:{options.port}  (Ollama: /api/chat, OpenAI 호환: /v1/chat/completions)")
    print("모델: " + ", ".join(MODELS) + ("  (키 필요)" if options.key else ""))
    print("끝내려면 Ctrl+C를 누르세요.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
