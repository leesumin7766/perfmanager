"""주소 한 번 불러 보기(사이클 29). 누를 때 GET으로 한 번만 부르고 상태 코드와 걸린 시간만 돌려준다.
응답 내용은 읽지도 저장하지도 않는다. 주소에 비밀번호가 있을 수 있으므로 오류 문장에도 주소를 넣지 않는다."""

import socket
import time
import urllib.error
import urllib.parse
import urllib.request

PROBE_TIMEOUT_SEC = 10


class ProbeError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def probe_address(url: str) -> dict:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ProbeError(422, "http 또는 https 주소만 확인할 수 있습니다.")
    if parts.username is not None or parts.password is not None:
        raise ProbeError(422, "주소에 사용자 이름이나 비밀번호를 넣지 마세요.")  # 주소는 기록에 남는다
    request = urllib.request.Request(url, method="GET", headers={"User-Agent": "perfmanager"})
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=PROBE_TIMEOUT_SEC) as response:
            status = response.status  # 본문은 읽지 않는다
    except urllib.error.HTTPError as error:
        status = error.code  # 오류 상태도 응답이므로 상태 코드를 그대로 보인다
    except urllib.error.URLError as error:
        if isinstance(error.reason, (socket.timeout, TimeoutError)):
            raise ProbeError(422, f"서버 응답이 {PROBE_TIMEOUT_SEC}초를 넘었습니다.") from None
        if isinstance(error.reason, socket.gaierror):
            raise ProbeError(422, "주소를 찾을 수 없습니다.") from None
        raise ProbeError(422, "서버에 연결하지 못했습니다.") from None
    except (TimeoutError, socket.timeout):
        raise ProbeError(422, f"서버 응답이 {PROBE_TIMEOUT_SEC}초를 넘었습니다.") from None
    except (OSError, ValueError):
        raise ProbeError(422, "서버에 연결하지 못했습니다.") from None
    elapsed_ms = round((time.monotonic() - started) * 1000)
    return {"status": status, "elapsed_ms": elapsed_ms}
