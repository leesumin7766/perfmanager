"""부하 도구 가짜 프로그램(테스트용). k6처럼 `run ...`을, JMeter처럼 `-jar ...`를 받아 같은 형식의 결과를 쓴다.
실제 k6나 JMeter는 쓰지 않고, 어떤 서버에도 부하를 주지 않는다.

동작은 환경 변수 FAKE_MODE로 고른다:
  ok         결과를 쓰고 0으로 끝난다
  threshold  결과를 쓰고 99로 끝난다(k6 기준 미달)
  fail       결과를 쓰고 3으로 끝난다. 콘솔에 변수 값을 찍는다
  echo       결과를 쓰고 0으로 끝난다. 콘솔에 변수 값을 찍는다
  ignore     CTRL_BREAK를 무시하고 오래 돈다
  break      CTRL_BREAK를 받으면 FAKE_MARK 파일을 쓰고 0으로 끝난다
  child      자식 프로세스를 만들고 그 PID를 FAKE_PIDFILE에 쓴 뒤 오래 돈다
  flood      콘솔에 12MB를 쓰고 결과를 쓴 뒤 0으로 끝난다
  nohttp     HTTP 요청 없이 vus만 쓰고 0으로 끝난다
  empty      아무것도 쓰지 않고 0으로 끝난다
  stall      결과를 쓰지 않고 오래 돈다
  broken     결과를 쓰지 않고 시나리오 오류를 콘솔에 남긴 뒤 2로 끝난다
"""

import os
import signal
import subprocess
import sys
import time

K6_HEADER = ("metric_name,timestamp,metric_value,check,error,error_code,expected_response,group,method,name,"
             "proto,scenario,service,status,subproto,tls_version,url,extra_tags,metadata")
JMETER_HEADER = ("timeStamp,elapsed,label,responseCode,responseMessage,threadName,dataType,success,"
                 "failureMessage,bytes,sentBytes,grpThreads,allThreads,URL,Latency,IdleTime,Connect")
MODE = os.environ.get("FAKE_MODE", "ok")


def _value_of(argv, flag):
    return argv[argv.index(flag) + 1]


def _variables(argv, flag):
    out = {}
    for index, item in enumerate(argv):
        if item == flag and index + 1 < len(argv):
            name, _, value = argv[index + 1].partition("=")
            out[name] = value
    return out


def _k6_out(argv):
    value = _value_of(argv, "--out")
    return value.split("=", 1)[1]


def _write_k6(path, now_ms, requests=6, vus=True, nohttp=False):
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
        lines.append(f"vus,{now_ms},3.000000,,,,,,,,,default,,,,,,,")
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write("\n".join(lines) + "\n")


def _write_jmeter(path, now_ms, requests=6):
    lines = [JMETER_HEADER]
    for i in range(requests):
        start = now_ms + i * 100
        label = "로그인, \"인증\"" if i % 2 == 0 else "목록"
        success = "false" if i % 3 == 0 else "true"
        quoted = '"' + label.replace('"', '""') + '"'
        lines.append(f"{start},{10 + i},{quoted},200,OK,Thread 1-1,text,{success},,100,50,1,2,,5,0,1")
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write("\n".join(lines) + "\n")


def _say(text: str) -> None:
    sys.stdout.buffer.write((text + "\n").encode("utf-8"))
    sys.stdout.flush()


def _wait(seconds: float) -> None:
    """짧게 나눠 잔다. Python의 신호 처리기는 잠에서 깨어나야 돌기 때문이다(실제 도구는 즉시 반응한다)."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        time.sleep(0.05)


def _break_handler(signum, frame):
    with open(os.environ["FAKE_MARK"], "w", encoding="utf-8") as handle:
        handle.write("break")
    os._exit(0)


def main(argv):
    if len(argv) > 1 and argv[1] == "version":  # k6 version(버전 확인용)
        _say("k6 v0.50.0 (fake, for tests)")
        return 0
    if len(argv) > 1 and argv[1] == "-version":  # java -version(버전 확인용). 글은 오류 출력으로 간다
        sys.stderr.write('openjdk version "17.0.0" (fake)\n')
        return 0
    is_k6 = len(argv) > 1 and argv[1] == "run"
    now_ms = int(time.time() * 1000)
    if is_k6:
        out = _k6_out(argv)
        variables = _variables(argv, "-e")
    else:
        out = _value_of(argv, "-l")
        # JMeter는 -J이름=값을 한 덩이로 받는다(k6의 -e 이름=값과 다르다)
        variables = {}
        for item in argv:
            if item.startswith("-J") and "=" in item and not item.startswith("-Jjmeter."):
                name, _, value = item[2:].partition("=")
                variables[name] = value

    if MODE == "ignore":
        signal.signal(signal.SIGBREAK, signal.SIG_IGN) if hasattr(signal, "SIGBREAK") else None
        _wait(60)
        return 0
    if MODE == "break":
        signal.signal(signal.SIGBREAK, _break_handler)
        _wait(60)
        return 0
    if MODE == "child":
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        with open(os.environ["FAKE_PIDFILE"], "w", encoding="utf-8") as handle:
            handle.write(str(child.pid))
        _wait(120)
        return 0
    if MODE == "broken":  # 시나리오 문법 오류: 결과를 쓰지 않고 이유를 콘솔에 남긴 뒤 2로 끝난다
        _say("SyntaxError: main.js line 3: unexpected token")
        return 2
    if MODE == "stall":
        _wait(60)
        return 0
    if MODE == "flood":
        chunk = "x" * 1023 + "\n"
        for _ in range(12 * 1024):
            sys.stdout.write(chunk)
        sys.stdout.flush()
    if not is_k6 and "-j" in argv:
        # JMeter는 -J로 받은 값을 로그에 그대로 남긴다(실제 jmeter.log와 같은 줄)
        log_path = _value_of(argv, "-j")
        with open(log_path, "a", encoding="utf-8") as log:
            for name, value in variables.items():
                log.write(f"INFO Setting JMeter property: {name}={value}\n")
    if MODE in ("fail", "echo"):
        for name, value in variables.items():
            _say(f"variable {name} is {value}")
            # k6 로그는 따옴표와 역슬래시를 이스케이프하고, 주소와 JSON에는 다른 꼴로 들어간다
            _say(f"escaped {value.replace(chr(92), chr(92) * 2).replace(chr(34), chr(92) + chr(34))}")
            _say(f"json {__import__('json').dumps(value)[1:-1]}")
            _say(f"url {__import__('urllib.parse').parse.quote(value, safe='')}")
    if MODE == "empty":
        out_path = out
        open(out_path, "w", encoding="utf-8").close()
        return 0
    if MODE == "nohttp":
        _write_k6(out, now_ms, requests=0, vus=True, nohttp=True) if is_k6 else _write_jmeter(out, now_ms, requests=0)
        return 0

    if is_k6:
        _write_k6(out, now_ms, requests=6)
    else:
        _write_jmeter(out, now_ms, requests=6)
    if MODE == "threshold":
        return 99
    if MODE == "fail":
        _say("boom")
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
