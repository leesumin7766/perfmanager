"""LLM 서버와 통신한다. 소켓으로 HTTP를 직접 주고받는다(표준 라이브러리만 쓴다).

- 리다이렉트를 따라가지 않는다. API 키가 다른 서버로 가면 안 되기 때문이다(3xx는 실패).
- 받는 동안 짧은 간격(0.2초)으로 취소 신호와 전체 제한 시간을 확인한다. 이 PC에서는 다른 스레드가
  소켓 읽기를 막고 있을 때 shutdown으로 깨울 수 없으므로 이 방식을 쓴다. http.client는 읽는 중간에
  시간 초과가 나면 읽은 데이터를 잃을 수 있어서 쓰지 않는다.
- 한 줄과 전체 답변의 크기를 제한해 메모리가 끝없이 늘지 않게 한다.
- 측정 시간은 요청을 보내기 직전부터 잰다(접속과 TLS 시간은 빠진다). 전체 제한 시간은 접속 전부터 센다.
- 오류 문구는 API 키를 지운 뒤 자르고, 300자까지만 보여 준다. 키는 이 파일의 어떤 값에도 남기지 않는다.
"""

import ipaddress
import json
import socket
import ssl
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

CONNECT_TIMEOUT_SEC = 10
CHECK_TIMEOUT_SEC = 15
POLL_SEC = 0.2  # 받는 동안 취소와 제한 시간을 확인하는 간격
MAX_ANSWER_CHARS = 2_000_000
MAX_LINE_BYTES = 4 * 1024 * 1024
MAX_HEAD_BYTES = 64 * 1024
MAX_ERROR_BODY_BYTES = 1200
MAX_ERROR_CHARS = 300
MAX_CHECK_BYTES = 4 * 1024 * 1024
NANO = 1_000_000_000


class LlmError(Exception):
    """사용자에게 그대로 보이는 한국어 오류. 키는 이미 지워져 있다."""


@dataclass(frozen=True)
class ModelSpec:
    name: str
    api: str  # ollama 또는 openai
    base_url: str
    model: str
    external: bool


def is_external(base_url: str) -> bool:
    """루프백과 사설 IP, localhost는 내부다. 이름은 DNS로 조회하지 않으므로 그 밖은 외부로 본다."""
    host = urlsplit(base_url).hostname
    if not host:
        return True
    if host.lower() == "localhost":
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return True
    return not (address.is_loopback or address.is_private)


def scrub(text: str, api_key: str | None) -> str:
    """API 키를 *** 로 바꾸고 300자까지 자른다. 자르기 전에 바꿔야 키 일부가 남지 않는다."""
    if api_key:
        text = text.replace(api_key, "***")
    return text[:MAX_ERROR_CHARS]


class _Cancelled(Exception):
    pass


class _Timeout(Exception):
    pass


class _TooLong(Exception):
    pass


class _Disconnected(Exception):
    pass


class _Http:
    """소켓 하나. 읽을 때마다 취소와 전체 제한 시간을 확인한다. 데이터는 잃지 않는다(버퍼에 쌓는다)."""

    def __init__(self, base_url: str, deadline: float, cancel: threading.Event):
        parts = urlsplit(base_url)
        self.https = parts.scheme == "https"
        self.host = parts.hostname
        self.port = parts.port or (443 if self.https else 80)
        self.prefix = parts.path.rstrip("/")
        self.deadline = deadline
        self.cancel = cancel
        self.sock = None
        self.buf = b""
        self.eof = False

    def host_header(self) -> str:
        """Host 헤더 값. 기본 포트(http 80, https 443)면 포트를 뺀다. IPv6 주소는 대괄호로 감싼다."""
        host = f"[{self.host}]" if ":" in self.host else self.host
        default = 443 if self.https else 80
        return host if self.port == default else f"{host}:{self.port}"

    def _left(self) -> float:
        left = self.deadline - time.perf_counter()
        if left <= 0:
            raise _Timeout()
        return left

    def connect(self) -> None:
        if self.cancel.is_set():
            raise _Cancelled()
        sock = socket.create_connection((self.host, self.port), timeout=min(CONNECT_TIMEOUT_SEC, self._left()))
        if self.https:
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=self.host)
        self.sock = sock

    def close(self) -> None:
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None

    def send(self, method: str, path: str, headers: dict, body: bytes = b"") -> None:
        lines = [f"{method} {self.prefix + path} HTTP/1.1", f"Host: {self.host_header()}",
                 "Connection: close", f"Content-Length: {len(body)}"]
        lines += [f"{k}: {v}" for k, v in headers.items()]
        data = ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1") + body
        self._send_all(data)

    def _send_all(self, data: bytes) -> None:
        view = memoryview(data)
        while view:
            if self.cancel.is_set():
                raise _Cancelled()
            self.sock.settimeout(min(POLL_SEC, self._left()))
            try:
                sent = self.sock.send(view)
            except socket.timeout:
                continue
            view = view[sent:]

    def _fill(self) -> None:
        while True:
            if self.cancel.is_set():
                raise _Cancelled()
            self.sock.settimeout(min(POLL_SEC, self._left()))
            try:
                data = self.sock.recv(65536)
            except socket.timeout:
                continue
            if not data:
                self.eof = True
                return
            self.buf += data
            return

    def read_until(self, sep: bytes, limit: int) -> bytes:
        while sep not in self.buf:
            if len(self.buf) > limit:
                raise _TooLong()
            if self.eof:
                raise _Disconnected()
            self._fill()
        index = self.buf.index(sep) + len(sep)
        out, self.buf = self.buf[:index], self.buf[index:]
        return out

    def read_exact(self, size: int) -> bytes:
        while len(self.buf) < size:
            if self.eof:
                raise _Disconnected()
            self._fill()
        out, self.buf = self.buf[:size], self.buf[size:]
        return out

    def read_some(self) -> bytes:
        if not self.buf and not self.eof:
            self._fill()
        out, self.buf = self.buf, b""
        return out

    def read_head(self) -> tuple[int, dict]:
        head = self.read_until(b"\r\n\r\n", MAX_HEAD_BYTES)
        lines = head.decode("latin-1").split("\r\n")
        try:
            status = int(lines[0].split(" ")[1])
        except (IndexError, ValueError):
            raise _Disconnected() from None
        headers = {}
        for line in lines[1:]:
            if ":" in line:
                key, value = line.split(":", 1)
                headers[key.strip().lower()] = value.strip()
        return status, headers

    def body(self, headers: dict):
        """본문을 조각으로 내준다. chunked, Content-Length, 연결 종료 세 방식을 모두 처리한다."""
        if headers.get("transfer-encoding", "").lower() == "chunked":
            while True:
                size_line = self.read_until(b"\r\n", 256)
                try:
                    size = int(size_line.split(b";")[0].strip(), 16)
                except ValueError:
                    raise _Disconnected() from None
                if size == 0:
                    while self.read_until(b"\r\n", 8192) != b"\r\n":
                        pass  # 끝 표시 뒤의 빈 줄까지 읽는다
                    return
                remaining = size
                while remaining > 0:
                    part = self.read_exact(min(remaining, 65536))
                    remaining -= len(part)
                    yield part
                self.read_exact(2)
        if "content-length" in headers:
            remaining = int(headers["content-length"])
            while remaining > 0:
                part = self.read_exact(min(remaining, 65536))
                remaining -= len(part)
                yield part
            return
        while True:
            part = self.read_some()
            if not part:
                return
            yield part


def _lines(pieces, limit: int):
    """조각을 줄로 나눈다. 한 줄이 limit을 넘으면 _TooLong이다. 개행 없이 끝난 마지막 줄도 낸다."""
    pending = b""
    for piece in pieces:
        pending += piece
        while True:
            index = pending.find(b"\n")
            if index < 0:
                break
            line, pending = pending[:index + 1], pending[index + 1:]
            if len(line) > limit:
                raise _TooLong()
            yield line
        if len(pending) > limit:
            raise _TooLong()
    if pending:
        yield pending


def _headers(api_key: str | None, accept: str) -> dict:
    headers = {"Content-Type": "application/json", "Accept": accept}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


@dataclass
class _Event:
    """한 줄을 읽은 결과. 한 줄에 여러 가지가 함께 올 수 있다(글자, 사용량, 끝 표시)."""
    error: str | None = None
    bad: bool = False
    text: str = ""  # 답변 글자(생각 과정은 넣지 않는다)
    piece: bool = False  # 생각 과정을 포함한 첫 조각 판단에 쓴다
    done: bool = False
    finish: bool = False
    usage: dict | None = None
    final: dict | None = None  # Ollama 끝 줄의 수치


@dataclass
class AnswerResult:
    status: str  # completed, failed, cancelled
    text: str = ""
    error: str | None = None
    metrics: dict | None = None


class ChatRequest:
    """질문 하나. cancel()은 다른 스레드에서 불러도 된다. 받는 중이라면 0.2초 안에 멈춘다."""

    def __init__(self, spec: ModelSpec, api_key: str | None, prompt: str, *,
                 max_tokens: int | None, temperature: float | None, timeout_sec: int):
        self.spec = spec
        self._key = api_key
        self._prompt = prompt
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._timeout = timeout_sec
        self._cancelled = threading.Event()
        self._texts: list[str] = []

    def cancel(self) -> None:
        self._cancelled.set()

    def _body(self) -> dict:
        messages = [{"role": "user", "content": self._prompt}]
        if self.spec.api == "ollama":
            body = {"model": self.spec.model, "messages": messages, "stream": True}
            options = {}
            if self._max_tokens is not None:
                options["num_predict"] = self._max_tokens
            if self._temperature is not None:
                options["temperature"] = self._temperature
            if options:
                body["options"] = options
            return body
        body = {"model": self.spec.model, "messages": messages, "stream": True,
                "stream_options": {"include_usage": True}}
        if self._max_tokens is not None:
            body["max_tokens"] = self._max_tokens
        if self._temperature is not None:
            body["temperature"] = self._temperature
        return body

    def run(self) -> AnswerResult:
        deadline = time.perf_counter() + self._timeout  # 전체 제한 시간은 접속 전부터 센다
        http = _Http(self.spec.base_url, deadline, self._cancelled)
        path = "/api/chat" if self.spec.api == "ollama" else "/chat/completions"
        accept = "application/x-ndjson" if self.spec.api == "ollama" else "text/event-stream"
        try:
            http.connect()
            payload = json.dumps(self._body(), ensure_ascii=False).encode("utf-8")
            sent_at = time.perf_counter()  # 측정 시간은 요청을 보내기 직전부터 잰다
            http.send("POST", path, _headers(self._key, accept), payload)
            status, headers = http.read_head()
            if 300 <= status < 400:
                return AnswerResult("failed", error=f"서버가 다른 주소로 보내려 했습니다(HTTP {status}). "
                                                     "API 키를 보내지 않도록 리다이렉트는 따라가지 않습니다.")
            if status >= 400:
                body = b"".join(self._take(http.body(headers), MAX_ERROR_BODY_BYTES))
                text = body.decode("utf-8", "replace")
                return AnswerResult("failed", error=scrub(f"서버가 오류를 돌려주었습니다(HTTP {status}): {text}",
                                                          self._key))
            return self._read_stream(http.body(headers), sent_at, deadline)
        except _Cancelled:
            return AnswerResult("cancelled", text="".join(self._texts))
        except _Timeout:
            return AnswerResult("failed", text="".join(self._texts),
                                error=f"응답 시간이 {self._timeout}초를 넘었습니다.")
        except _TooLong:
            return AnswerResult("failed", text="".join(self._texts), error="응답 한 줄이 너무 깁니다.")
        except _Disconnected:
            return AnswerResult("failed", text="".join(self._texts), error="응답 중 연결이 끊겼습니다.")
        except (OSError, ValueError) as error:
            if self._cancelled.is_set():
                return AnswerResult("cancelled", text="".join(self._texts))
            return AnswerResult("failed", text="".join(self._texts),
                                error=scrub(f"서버에 연결하지 못했거나 연결이 끊겼습니다: {error}", self._key))
        finally:
            http.close()

    @staticmethod
    def _take(pieces, limit: int):
        got = 0
        for piece in pieces:
            yield piece[:max(0, limit - got)]
            got += len(piece)
            if got >= limit:
                return

    def _read_stream(self, pieces, sent_at: float, deadline: float) -> AnswerResult:
        chars = 0
        first_token_at = None
        first_piece_at = None
        usage: dict = {}
        final: dict = {}
        done = False
        finish_seen = False
        for line in _lines(pieces, MAX_LINE_BYTES):
            if self._cancelled.is_set():
                raise _Cancelled()
            now = time.perf_counter()
            event = self._parse(line)
            if event.error is not None:
                return AnswerResult("failed", text="".join(self._texts), error=scrub(event.error, self._key))
            if event.bad:
                return AnswerResult("failed", text="".join(self._texts), error="서버 응답 형식을 읽지 못했습니다.")
            if event.piece and first_piece_at is None:
                first_piece_at = now
            if event.text:  # 같은 줄의 글자는 끝 표시보다 먼저 더한다
                if first_token_at is None:
                    first_token_at = now
                chars += len(event.text)
                if chars > MAX_ANSWER_CHARS:
                    return AnswerResult("failed", text="".join(self._texts),
                                        error="답변이 2,000,000자를 넘어 중단했습니다.")
                self._texts.append(event.text)
            if event.usage:
                usage.update(event.usage)
            if event.finish:
                finish_seen = True
            if event.done:
                done = True
                final = event.final or {}
                break
        ended = time.perf_counter()
        text = "".join(self._texts)
        if not done and not finish_seen:
            return AnswerResult("failed", text=text, error="답변이 끝나기 전에 연결이 끊겼습니다.")
        metrics = self._metrics(sent_at, first_token_at, first_piece_at, ended, usage, final)
        return AnswerResult("completed", text=text, metrics=metrics)

    def _parse(self, line: bytes) -> _Event:
        try:
            raw = line.decode("utf-8").strip()
        except UnicodeDecodeError:
            return _Event(bad=True)
        if self.spec.api == "ollama":
            if not raw:
                return _Event()
            try:
                data = json.loads(raw)
            except ValueError:
                return _Event(bad=True)
            if not isinstance(data, dict):
                return _Event(bad=True)
            if data.get("error"):  # 값이 있을 때만 오류다. "error": null은 정상이다
                return _Event(error=str(data["error"]))
            message = data.get("message") or {}
            if not isinstance(message, dict):
                return _Event(bad=True)
            content = str(message.get("content") or "")
            thinking = str(message.get("thinking") or "")
            done = data.get("done") is True
            return _Event(text=content, piece=bool(content or thinking), done=done,
                          final=data if done else None)
        if not raw or raw.startswith(":") or not raw.startswith("data:"):
            return _Event()
        payload = raw[5:].strip()
        if payload == "[DONE]":
            return _Event(done=True)
        try:
            data = json.loads(payload)
        except ValueError:
            return _Event(bad=True)
        if not isinstance(data, dict):
            return _Event(bad=True)
        if data.get("error"):
            return _Event(error=str(data["error"]))
        event = _Event()
        if isinstance(data.get("usage"), dict):
            event.usage = data["usage"]  # 같은 조각의 글자와 끝 표시도 함께 처리한다
        for choice in data.get("choices") or []:
            if not isinstance(choice, dict):
                continue
            delta = choice.get("delta") or {}
            content = str(delta.get("content") or "")
            reasoning = str(delta.get("reasoning_content") or "")
            if content or reasoning:
                event.piece = True
            event.text += content
            if choice.get("finish_reason"):
                event.finish = True
        return event

    def _metrics(self, sent_at, first_token_at, first_piece_at, ended, usage, final) -> dict:
        metrics: dict = {"llm_total_sec": round(ended - sent_at, 6)}
        if first_token_at is not None:
            metrics["llm_first_token_sec"] = round(first_token_at - sent_at, 6)
        if self.spec.api == "ollama":
            if "prompt_eval_count" in final:
                metrics["llm_input_tokens"] = int(final["prompt_eval_count"])
            if "eval_count" in final:
                out = int(final["eval_count"])
                metrics["llm_output_tokens"] = out
                duration = final.get("eval_duration") or 0
                if out >= 2 and duration > 0:
                    metrics["llm_tokens_per_sec"] = round(out / (duration / NANO), 6)
            if final.get("load_duration") is not None:
                metrics["llm_load_sec"] = round(int(final["load_duration"]) / NANO, 6)
            return metrics
        if "prompt_tokens" in usage:
            metrics["llm_input_tokens"] = int(usage["prompt_tokens"])
        if "completion_tokens" in usage:
            out = int(usage["completion_tokens"])
            metrics["llm_output_tokens"] = out
            if out >= 2 and first_piece_at is not None and ended > first_piece_at:
                metrics["llm_tokens_per_sec"] = round((out - 1) / (ended - first_piece_at), 6)
        return metrics


def check_model(spec: ModelSpec, api_key: str | None) -> dict:
    """연결 확인. 접속하지 못하면 LlmError. 목록을 읽지 못하면 model_found는 None이다."""
    deadline = time.perf_counter() + CHECK_TIMEOUT_SEC
    http = _Http(spec.base_url, deadline, threading.Event())
    path = "/api/tags" if spec.api == "ollama" else "/models"
    try:
        http.connect()
        http.send("GET", path, _headers(api_key, "application/json"))
        status, headers = http.read_head()
        if 300 <= status < 400:
            raise LlmError(f"서버가 다른 주소로 보내려 했습니다(HTTP {status}). 주소를 확인하세요.")
        if status >= 400:
            raise LlmError(scrub(f"서버가 오류를 돌려주었습니다(HTTP {status}).", api_key))
        body = b"".join(ChatRequest._take(http.body(headers), MAX_CHECK_BYTES))
    except _Timeout:
        raise LlmError(f"서버가 {CHECK_TIMEOUT_SEC}초 안에 답하지 않았습니다.") from None
    except (OSError, ValueError, _Disconnected, _TooLong) as error:
        raise LlmError(scrub(f"서버에 연결하지 못했습니다: {error}", api_key)) from None
    finally:
        http.close()
    return {"ok": True, "model_found": _model_found(spec, body)}


MAX_LIST_NAMES = 500  # 목록은 이만큼만 보인다
MAX_LIST_NAME_CHARS = 200


def _read_capped(pieces, limit: int) -> bytes:
    """한도를 넘으면 잘라 쓰지 않고 거절한다(잘린 JSON을 목록으로 착각하지 않는다)."""
    data = bytearray()
    for piece in pieces:
        data += piece
        if len(data) > limit:
            raise LlmError("서버의 모델 목록이 너무 큽니다.")
    return bytes(data)


def list_models(api: str, base_url: str, api_key: str | None) -> dict:
    """서버가 가진 모델 이름 목록을 한 번 부른다. 저장하지 않는다.
    리디렉션은 따라가지 않는다(다른 주소로 가면 키를 보내지 않고 거절한다). 키는 응답과 오류 문장에 넣지 않는다.
    응답은 MAX_CHECK_BYTES까지만 읽고, 이름은 MAX_LIST_NAMES개와 MAX_LIST_NAME_CHARS자까지만 쓴다."""
    deadline = time.perf_counter() + CHECK_TIMEOUT_SEC
    http = _Http(base_url, deadline, threading.Event())
    path = "/api/tags" if api == "ollama" else "/models"
    try:
        http.connect()
        http.send("GET", path, _headers(api_key, "application/json"))
        status, headers = http.read_head()
        if 300 <= status < 400:
            raise LlmError("서버가 다른 주소로 보내려 했습니다. 목록을 가져오지 않았습니다. 주소를 확인하세요.")
        if status >= 400:
            raise LlmError(scrub(f"서버가 오류를 돌려주었습니다(HTTP {status}).", api_key))
        body = _read_capped(http.body(headers), MAX_CHECK_BYTES)
    except _Timeout:
        raise LlmError(f"서버가 {CHECK_TIMEOUT_SEC}초 안에 답하지 않았습니다.") from None
    except (OSError, ValueError, _Disconnected) as error:
        raise LlmError(scrub(f"서버에 연결하지 못했습니다: {error}", api_key)) from None
    finally:
        http.close()
    return _model_names(api, body)


def _model_names(api: str, body: bytes) -> dict:
    """응답에서 이름만 꺼낸다. 응답 내용은 오류 문장에 넣지 않는다."""
    try:
        data = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise LlmError("서버가 모델 목록이 아닌 응답을 보냈습니다.") from None
    items = None
    if isinstance(data, dict):
        items = data.get("models") if api == "ollama" else data.get("data")
    if not isinstance(items, list):
        raise LlmError("서버가 모델 목록이 아닌 응답을 보냈습니다.")
    keys = ("name", "model") if api == "ollama" else ("id",)
    names: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        for key in keys:
            value = item.get(key)
            if isinstance(value, str) and value.strip() and value.isprintable() and len(value) <= MAX_LIST_NAME_CHARS:
                names.add(value)
                break
    ordered = sorted(names)
    return {"models": ordered[:MAX_LIST_NAMES], "truncated": len(ordered) > MAX_LIST_NAMES}


def _normal(name: str) -> str:
    return name if ":" in name else f"{name}:latest"  # Ollama는 :latest를 생략해도 같은 모델이다


def _model_found(spec: ModelSpec, body: bytes):
    try:
        data = json.loads(body.decode("utf-8"))
        if spec.api == "ollama":
            names = []
            for item in data["models"]:
                for key in ("name", "model"):
                    if isinstance(item.get(key), str):
                        names.append(item[key])
            return any(_normal(n) == _normal(spec.model) for n in names)
        ids = [item["id"] for item in data["data"] if isinstance(item.get("id"), str)]
        return spec.model in ids
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
