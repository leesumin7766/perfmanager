"""백엔드 테스트를 파일마다 새 프로세스로 나누어 돌리고, 실패한 테스트만 새 프로세스로 다시 돌린다.

이 PC는 Windows 소켓 호출이 WinError 10014 등으로 불규칙하게 실패해 전체 실행이 한 번에 통과하지 못한다.
소켓 호출마다 다시 부르는 장치(socket-retry)를 넣어 돌리고, 그래도 실패하면 새 프로세스로 다시 돌린다.
실패를 숨기지 않으려고 모든 실패를 이유별로 보여 주고, 소켓 오류로 볼 수 없는 실패는 따로 모두 적는다.

실행: backend 폴더에서  ..\\.venv\\Scripts\\python ..\\tools\\run_tests.py [파일 이름 일부 ...] [--rounds 6]
종료 코드: 모든 테스트가 1번 이상 통과했고 건너뛴 것이 없고, 소켓 오류가 아닌 실패가 없으면 0, 아니면 1.
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

SOCKET_MARKS = ("WinError 10014", "WinError 10022")
SEQUENTIAL = "test_run_real"  # 실제 측정 간격을 보므로 다른 테스트와 함께 돌리지 않는다
SUMMARY = re.compile(r"^(?:\d+ \w+|no tests ran).* in \d+(?:\.\d+)?s\b")  # pytest 요약 줄: "N passed, M skipped in 12.3s"


SOCKET_RETRY = Path(__file__).resolve().parent / "socket-retry"  # 10014로 실패한 소켓 호출만 다시 부르는 장치


def run_once(ids, folder, tag, timeout):
    """pytest 한 번. {테스트: (결과, 이유)}와 비정상 종료 이유를 돌려준다."""
    report = folder / f"{tag}.xml"
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
               "-o", "junit_family=xunit1", "--junitxml", str(report), *ids]
    try:
        env = {**os.environ, "PYTHONPATH": str(SOCKET_RETRY)}
        done = subprocess.run(command, capture_output=True, timeout=timeout, env=env)
        output = (done.stdout + done.stderr).decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return {}, f"{timeout}초 안에 끝나지 않음"
    if not report.exists():
        return {}, output[-400:]
    # 온전히 끝난 실행만 쓴다: pytest 종료 코드(0 또는 1), 마지막 요약 줄, 이름 있는 testcase
    if done.returncode not in (0, 1):
        return {}, f"pytest 종료 코드 {done.returncode}"
    # 요약 줄은 어디에 있어도 된다(끝난 뒤 인터프리터가 낸 경고가 뒤에 붙을 수 있다)
    if not any(SUMMARY.search(line) for line in output.splitlines()):
        return {}, "요약 줄이 없음"
    try:
        tree = ET.parse(report)
    except ET.ParseError:
        return {}, "결과 파일을 읽지 못함"
    results = {}
    for case in tree.iter("testcase"):
        if not case.get("name"):
            return {}, "이름 없는 testcase가 있음"
        name = f"{case.get('file', '').replace(chr(92), '/')}::{case.get('name')}"
        bad = [item for item in case if item.tag in ("failure", "error")]
        if any(item.tag == "skipped" for item in case):
            results[name] = ("skip", "")
        elif bad:
            text = " ".join((item.get("message") or "") + (item.text or "") for item in bad)
            logs = " ".join(item.text or "" for item in case if item.tag.startswith("system"))
            kind = "socket" if any(mark in text + logs for mark in SOCKET_MARKS) else "other"
            results[name] = (kind, (bad[0].get("message") or "").splitlines()[0][:200] if bad[0].get("message") else "")
        elif results.get(name, ("pass",))[0] == "pass":
            results[name] = ("pass", "")
    return results, None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("names", nargs="*")
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--timeout", type=int, default=240)
    options = parser.parse_args()
    files = sorted(p for p in Path("tests").glob("test_*.py")
                   if not options.names or any(name in p.name for name in options.names))
    history = defaultdict(list)
    crashes = []
    lock = threading.Lock()
    started = time.time()
    folder = Path(tempfile.mkdtemp(prefix="perfmanager-tests-"))

    completed = set()  # 한 번이라도 온전히 끝난 파일

    def lane(tag, paths):
        for path in paths:
            pending = [path.as_posix()]
            for number in range(options.rounds):
                results, crash = run_once(pending, folder, f"{tag}-{path.stem}-{number}", options.timeout)
                if crash:
                    # 끊긴 실행의 값은 버리고, 같은 파일 전체를 다음 차례에 다시 돌린다
                    with lock:
                        crashes.append((path.name, crash))
                    pending = [path.as_posix()]
                    continue
                with lock:
                    completed.add(path.name)
                    for name, result in results.items():
                        history[name].append(result)
                pending = [name for name, (kind, _) in results.items() if kind in ("socket", "other")]
                if not pending:
                    break

    linux = [p for p in files if "linux" in p.name or "ssh" in p.name]
    alone = [p for p in files if p.stem == SEQUENTIAL]
    rest = [p for p in files if p not in linux and p not in alone]
    lanes = [("linux", linux), ("a", rest[0::3]), ("b", rest[1::3]), ("c", rest[2::3])]
    threads = [threading.Thread(target=lane, args=item) for item in lanes]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    lane("alone", alone)

    never = [n for n, runs in history.items() if not any(k == "pass" for k, _ in runs) and runs[-1][0] != "skip"]
    skipped = [n for n, runs in history.items() if any(k == "skip" for k, _ in runs)]
    others = [(n, reason) for n, runs in history.items() for k, reason in runs if k == "other"]
    sockets = sum(k == "socket" for runs in history.values() for k, _ in runs)
    missing = [p.name for p in files if p.name not in completed]
    print(f"테스트 {len(history)}개, 첫 실행에서 통과 {sum(r[0][0] == 'pass' for r in history.values())}개, "
          f"소켓 오류 실패 {sockets}번, {time.time() - started:.0f}초")
    for title, rows in (("한 번도 통과하지 못함", never), ("건너뜀", skipped), ("실행되지 않은 파일", missing),
                        ("소켓 오류로 볼 수 없는 실패(직접 확인할 것)", [f"{n} | {r}" for n, r in others]),
                        ("비정상 종료", [f"{n} | {r}" for n, r in crashes])):
        print(f"\n[{title}] {len(rows)}개")
        for row in rows:
            print("  " + row)
    print(f"\n결과 파일: {folder}")
    return 1 if never or skipped or missing or others or crashes else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
