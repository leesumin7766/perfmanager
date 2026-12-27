"""다른 웹사이트에서 오는 요청을 막는다. 이제 서버가 PC의 프로그램을 실행하므로 쓰기 요청을 가린다.

- GET, HEAD, OPTIONS가 아닌 /api 요청에 Origin이 있으면 http://localhost:포트나 http://127.0.0.1:포트여야 하고,
  포트는 Host 헤더의 것과 같아야 한다. 아니면 403이다(Origin: null도 403).
- Origin이 없으면 브라우저가 아닌 요청이므로 그대로 받는다.
- 본문이 있는 /api 요청은 Content-Type이 application/json이어야 한다. 아니면 415다.
"""

import json
from urllib.parse import urlsplit

ALLOWED_HOSTS = {"localhost", "127.0.0.1"}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _port(netloc_or_url: str, scheme_default: int) -> int | None:
    try:
        port = urlsplit(netloc_or_url).port
    except ValueError:
        return None
    return port if port is not None else scheme_default


def origin_allowed(origin: str, host: str) -> bool:
    try:
        parts = urlsplit(origin)
        port = parts.port
    except ValueError:
        return False
    if parts.scheme != "http" or parts.hostname not in ALLOWED_HOSTS:
        return False
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        return False
    origin_port = port if port is not None else 80
    host_port = _port("//" + host, 80)
    return host_port is not None and origin_port == host_port


def has_body(headers: dict[str, str]) -> bool:
    if "transfer-encoding" in headers:
        return True
    length = headers.get("content-length", "0").strip()
    return length.isdigit() and int(length) > 0


def is_json(content_type: str) -> bool:
    return content_type.split(";")[0].strip().lower() == "application/json"


class OriginGuard:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api"):
            await self.app(scope, receive, send)
            return
        headers: dict[str, str] = {}
        for name, value in scope["headers"]:
            headers.setdefault(name.decode("latin-1").lower(), value.decode("latin-1"))
        if scope["method"] not in SAFE_METHODS and "origin" in headers:
            if not origin_allowed(headers["origin"], headers.get("host", "")):
                await _reply(send, 403, "다른 웹사이트에서 온 요청은 받을 수 없습니다.")
                return
        if has_body(headers) and not is_json(headers.get("content-type", "")):
            await _reply(send, 415, "요청 본문은 application/json 형식이어야 합니다.")
            return
        await self.app(scope, receive, send)


async def _reply(send, status: int, message: str) -> None:
    body = json.dumps({"detail": message}, ensure_ascii=False).encode("utf-8")
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json; charset=utf-8"),
                            (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})
