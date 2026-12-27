"""검수용 가짜 k6. 실제 k6를 쓰지 않고, 어떤 서버에도 부하를 주지 않는다.

11단계 테스트의 가짜 도구에서 k6 부분만 다시 쓴 것이다. k6 0.50의 명령 모양과 CSV 열을 흉내 낸다.
- `k6 version`: 버전 한 줄을 쓴다(도구 확인 버튼이 쓴다).
- `k6 run ... --out csv=<결과> [-e 이름=값] <시나리오>`: 결과 CSV를 쓰고 종료 코드를 정한다.

동작은 환경 변수 FAKE_MODE로 고른다(없으면 ok).
  ok         요청 6건을 쓰고 0으로 끝난다(실패 2건)
  threshold  같은 결과를 쓰고 99로 끝난다(기준 미달)
  fail       같은 결과를 쓰고 3으로 끝난다. 콘솔에 변수 값과 그 꼴들을 찍는다
  echo       같은 결과를 쓰고 0으로 끝난다. 콘솔에 변수 값과 그 꼴들을 찍는다
  empty      아무것도 쓰지 않고 0으로 끝난다(요청 0건)
  nohttp     HTTP 요청 없이 vus만 쓰고 0으로 끝난다
  broken     아무것도 쓰지 않고 시나리오 오류를 콘솔에 남긴 뒤 2로 끝난다
  stall      아무것도 쓰지 않고 오래 돈다(중단 확인용)

실행 방법 (프로젝트 루트에서). 파이썬으로 직접 실행한다.
    .venv\\Scripts\\python tools\\fake-k6\\fake_k6.py version
    .venv\\Scripts\\python tools\\fake-k6\\fake_k6.py run --out csv=결과.csv 시나리오.js
    set FAKE_MODE=fail && .venv\\Scripts\\python tools\\fake-k6\\fake_k6.py run --out csv=결과.csv 시나리오.js

k6.exe가 필요하면 저장소에 실행 파일을 넣지 말고 아래처럼 만든다. 파일 이름은 k6.exe여야 한다.
    .venv\\Scripts\\python -m PyInstaller --onefile --noconfirm --name k6 --distpath dist-k6 --workpath build-k6 --specpath build-k6 tools\\fake-k6\\fake_k6.py
    결과: dist-k6\\k6.exe. 이 파일의 전체 경로를 부하 도구 경로(k6.exe 파일)에 적는다.
    dist-k6, build-k6 폴더는 확인이 끝나면 지워도 된다. 저장소에는 넣지 않는다.
"""

import json
import os
import sys
import time
import urllib.parse

K6_HEADER = ("metric_name,timestamp,metric_value,check,error,error_code,expected_response,group,method,name,"
             "proto,scenario,service,status,subproto,tls_version,url,extra_tags,metadata")
MODE = os.environ.get("FAKE_MODE", "ok")


def _say(text: str) -> None:
    sys.stdout.buffer.write((text + "\n").encode("utf-8"))
    sys.stdout.flush()


def _wait(seconds: float) -> None:
    """짧게 나눠 잔다. Python의 신호 처리기는 잠에서 깨어나야 돌기 때문이다."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        time.sleep(0.05)


def _value_of(argv, flag):
    return argv[argv.index(flag) + 1]


def _variables(argv):
    out = {}
    for index, item in enumerate(argv):
        if item == "-e" and index + 1 < len(argv):
            name, _, value = argv[index + 1].partition("=")
            out[name] = value
    return out


def _write_results(path, now_ms, requests=6, vus=True, nohttp=False):
    lines = [K6_HEADER]
    for i in range(requests):
        moment = now_ms + i * 100
        name = "첫 화면, \"메인\"" if i % 2 == 0 else "http://example.test/bad"
        failed = 1.0 if i % 3 == 0 else 0.0
        if not nohttp:
            lines.append(f"http_reqs,{moment},1.000000,,,,true,,GET,\"{name}\",HTTP/1.1,default,,200,,,,,")
            lines.append(f"http_req_duration,{moment},{10.0 + i:.6f},,,,true,,GET,\"{name}\",HTTP/1.1,default,,200,,,,,")
            lines.append(f"http_req_blocked,{moment},1.000000,,,,true,,GET,\"{name}\",HTTP/1.1,default,,200,,,,,")
            lines.append(f"http_req_failed,{moment},{failed:.6f},,,,true,,GET,\"{name}\",HTTP/1.1,default,,200,,,,,")
    if vus:
        lines.append("vus,%d,3.000000,,,,,,,,,default,,,,,,,," % now_ms)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write("\n".join(lines) + "\n")


def _echo_forms(value: str) -> None:
    """k6 로그가 쓰는 꼴들. 가리기 검사에 쓴다."""
    _say(f"variable {value}")
    _say(f"escaped {value.replace(chr(92), chr(92) * 2).replace(chr(34), chr(92) + chr(34))}")
    _say(f"json {json.dumps(value)[1:-1]}")
    _say(f"url {urllib.parse.quote(value, safe='')}")


def main(argv):
    if len(argv) > 1 and argv[1] == "version":
        _say("k6 v0.50.0 (fake, for review)")
        return 0
    if len(argv) < 2 or argv[1] != "run":
        _say("사용법: fake_k6.py version | run --out csv=<결과> [-e 이름=값] <시나리오>")
        return 2
    out = _value_of(argv, "--out").split("=", 1)[1]
    variables = _variables(argv)
    now_ms = int(time.time() * 1000)

    if MODE == "stall":
        _wait(60)
        return 0
    if MODE == "broken":
        _say("SyntaxError: main.js line 3: unexpected token")
        return 2
    if MODE == "empty":
        open(out, "w", encoding="utf-8").close()
        return 0
    if MODE == "nohttp":
        _write_results(out, now_ms, requests=0, vus=True, nohttp=True)
        return 0
    if MODE in ("fail", "echo"):
        for name, value in variables.items():
            _say(f"{name} is set")
            _echo_forms(value)
    _write_results(out, now_ms, requests=6)
    if MODE == "threshold":
        return 99
    if MODE == "fail":
        _say("boom")
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
