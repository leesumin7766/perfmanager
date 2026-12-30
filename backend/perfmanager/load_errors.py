"""도구 오류를 쉬운 말로(사이클 32). 지시서의 네 가지만 가려낸다: 시나리오 문법 오류(줄 번호), 파일 없음, 주소를 찾을 수 없음, 접속 거절.
가려내지 못하면 None이다. 짐작하지 않는다. 호출하는 쪽이 도구 출력의 마지막 줄을 그대로 쓴다.
입력은 이미 가린 출력이어야 한다(본문과 변수 값이 여기서 다시 나오지 않도록)."""

import re

SYNTAX = re.compile(r"SyntaxError|Unexpected token|SAXParseException|Error parsing|Invalid character", re.IGNORECASE)
LINE_NUMBER = (
    re.compile(r"\.(?:js|ts|mjs|jmx):(?P<line>\d+)"),  # k6: scenario.js:12:5
    re.compile(r"lineNumber[:=]\s*(?P<line>\d+)", re.IGNORECASE),  # JMeter XML 오류
    re.compile(r"\bline (?P<line>\d+)", re.IGNORECASE),
)
MISSING = re.compile(r"no such file or directory|FileNotFoundException|cannot find the (?:file|path)|system cannot find", re.IGNORECASE)
HOST = re.compile(r"no such host|UnknownHostException|getaddrinfo|name or service not known|nodename nor servname", re.IGNORECASE)
REFUSED = re.compile(r"connection refused|ConnectException|actively refused|connectex", re.IGNORECASE)


def explain(output: str) -> str | None:
    """도구 출력(가린 뒤)에서 네 가지 가운데 하나를 찾는다. 없으면 None."""
    if SYNTAX.search(output):
        for pattern in LINE_NUMBER:
            found = pattern.search(output)
            if found:
                return f"시나리오 문법 오류입니다({found.group('line')}번째 줄)."
        return "시나리오 문법 오류입니다."
    if MISSING.search(output):
        return "시나리오 또는 도구 파일을 찾을 수 없습니다."
    if HOST.search(output):
        return "주소를 찾을 수 없습니다. 주소의 서버 이름을 확인하세요."
    if REFUSED.search(output):
        return "접속이 거절되었습니다. 주소의 포트와 서버 상태를 확인하세요."
    return None


def reason_text(output: str) -> str:
    """한 줄 이유와 원문을 한 문자열로 묶는다: 이유 + 빈 줄 + 원문. 이유를 가려내지 못하면 출력의 마지막 줄이다."""
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    last = lines[-1] if lines else ""
    reason = explain(output) or last[:300] or "도구가 오류로 끝났습니다."
    return f"{reason}\n\n{output}" if output else reason
