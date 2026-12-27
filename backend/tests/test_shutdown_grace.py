"""Ctrl+C 뒤 접속 정리가 끝나지 않을 때의 종료(8단계 1번).

서버는 자식 프로세스로 켠다. 테스트는 자식을 시간 제한과 함께 기다리므로, 끝나지 않으면 테스트가 멈추지 않고 실패한다.
- 접속 정리 중 소켓 호출이 한 번 실패하게 만든다(asyncio의 _call_connection_lost).
- 자식에서 실제 SIGINT를 보내 Ctrl+C와 같은 경로로 끝낸다.
- 측정 마무리(RunManager.shutdown)가 실행되었는지는 표식 파일로 확인한다.
- 제한 시간은 테스트에서만 3초로 줄인다. 실제 값(GRACEFUL_SHUTDOWN_SEC)은 바꾸지 않는다.
"""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
WAIT_LIMIT_SEC = 90  # 자식이 끝나지 않으면 이 시간 뒤에 강제로 끝내고 실패시킨다

CHILD = r'''
import signal, sys, threading, time, urllib.request
import asyncio.proactor_events as pe
from perfmanager import launcher
from perfmanager import runs as runs_module

port, marker, mode = int(sys.argv[1]), sys.argv[2], sys.argv[3]

if mode == "stuck":
    original = pe._ProactorBasePipeTransport._call_connection_lost
    failed = []

    def stuck_once(self, exc):
        if not failed:
            failed.append(True)
            raise OSError(10022, "잘못된 인수")  # 접속 정리 중 소켓 호출이 실패한 상황 흉내
        return original(self, exc)

    pe._ProactorBasePipeTransport._call_connection_lost = stuck_once
    launcher.GRACEFUL_SHUTDOWN_SEC = 3  # 테스트에서만 짧게

orig_shutdown = runs_module.RunManager.shutdown

def marked_shutdown(self, *args, **kwargs):
    with open(marker, "w", encoding="ascii") as handle:
        handle.write("shutdown ran")
    return orig_shutdown(self, *args, **kwargs)

runs_module.RunManager.shutdown = marked_shutdown

def probe_then_ctrl_c():
    url = "http://127.0.0.1:%d/api/health" % port
    for _ in range(300):
        try:
            urllib.request.urlopen(url, timeout=1).read()
            break
        except Exception:
            time.sleep(0.1)
    signal.raise_signal(signal.SIGINT)  # Ctrl+C와 같은 신호

threading.Thread(target=probe_then_ctrl_c, daemon=True).start()
raise SystemExit(launcher.run(port=port, interactive=False))
'''


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _run_child(tmp_path: Path, mode: str):
    port = _free_port()
    marker = tmp_path / "shutdown.marker"
    log = tmp_path / "child.log"
    started = time.monotonic()
    with open(log, "wb") as out:
        proc = subprocess.Popen(
            [sys.executable, "-c", CHILD, str(port), str(marker), mode],
            cwd=str(BACKEND), stdout=out, stderr=subprocess.STDOUT,
        )
        try:
            code = proc.wait(timeout=WAIT_LIMIT_SEC)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            code = None  # 끝나지 않았다
    return code, marker.exists(), time.monotonic() - started, log.read_bytes()


def test_ctrl_c_with_a_stuck_connection_still_finishes_and_exits_0(tmp_path):
    code, marked, elapsed, log = _run_child(tmp_path, "stuck")
    assert code == 0, f"자식이 끝나지 않았거나 종료 코드가 {code}입니다. 로그 끝: {log[-300:]!r}"
    assert marked, "측정 마무리(RunManager.shutdown)가 실행되지 않았습니다"
    assert elapsed < WAIT_LIMIT_SEC


def test_clean_ctrl_c_is_not_slowed_and_exits_0_without_traceback(tmp_path):
    code, marked, elapsed, log = _run_child(tmp_path, "clean")
    assert code == 0, f"종료 코드 {code}. 로그 끝: {log[-300:]!r}"
    assert marked
    assert b"Traceback" not in log
    assert elapsed < 20, f"정상 종료가 {elapsed:.1f}초 걸렸습니다"
