"""실행 파일 시작(14단계): 데이터 위치 세 경우, 이미 실행 중일 때, 측정 중 종료 질문, 창 없는 시작, 로그의 비밀값.

포트 8000은 쓰지 않는다(사용자의 서버가 켜져 있을 수 있다). 포트는 테스트가 고른다.
창 없는 시작은 pythonw.exe로 띄운 자식 프로세스에서 한다. pythonw.exe는 표준 출력과 오류 출력이 None이다.
메시지 상자는 시험에서 바꿔 끼워 멈추지 않게 한다.
"""

import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import json
from pathlib import Path

import pytest

from perfmanager import config, desktop, launcher
from perfmanager.instance import acquire_instance_lock

BACKEND = Path(__file__).resolve().parents[1]
HARNESS = Path(__file__).parent / "desktop_child.py"
SECRET = "비밀-시험값-4821-zQ"  # 로그와 응답 어디에도 남으면 안 되는 값


def _free_port() -> int:
    for _ in range(50):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                probe.bind(("127.0.0.1", 0))
                return probe.getsockname()[1]
        except OSError:
            time.sleep(0.05)
    raise RuntimeError("빈 포트를 고르지 못했습니다")


def _frozen(monkeypatch, tmp_path) -> Path:
    """실행 파일처럼 보이게 한다. 설치 위치와 %LOCALAPPDATA%는 임시 폴더다."""
    exe_dir = tmp_path / "app"
    exe_dir.mkdir()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe_dir / "perfmanager.exe"))
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.delenv("PERFMANAGER_DATA_DIR", raising=False)
    return exe_dir


# ---- 데이터 위치: 플래그 있음, 없음, 환경 변수 ----

def test_installed_flag_puts_data_under_localappdata(monkeypatch, tmp_path):
    exe_dir = _frozen(monkeypatch, tmp_path)
    (exe_dir / config.INSTALLED_FLAG).write_text("installed", encoding="utf-8")
    assert config.data_dir() == tmp_path / "local" / "perfmanager" / "data"


def test_without_flag_data_stays_next_to_the_exe(monkeypatch, tmp_path):
    exe_dir = _frozen(monkeypatch, tmp_path)  # 압축을 풀어 쓰는 경우: 플래그가 없다
    assert config.data_dir() == exe_dir.resolve() / "data"


def test_env_var_wins_over_the_flag(monkeypatch, tmp_path):
    exe_dir = _frozen(monkeypatch, tmp_path)
    (exe_dir / config.INSTALLED_FLAG).write_text("installed", encoding="utf-8")
    monkeypatch.setenv("PERFMANAGER_DATA_DIR", "custom")
    assert config.data_dir() == exe_dir.resolve() / "custom"  # 상대 경로는 exe 폴더 기준
    absolute = tmp_path / "elsewhere"
    monkeypatch.setenv("PERFMANAGER_DATA_DIR", str(absolute))
    assert config.data_dir() == absolute


def test_flag_is_ignored_for_source_runs(monkeypatch, tmp_path):
    root = tmp_path / "project"  # 실제 프로젝트 폴더에는 파일을 만들지 않는다
    root.mkdir()
    (root / config.INSTALLED_FLAG).write_text("x", encoding="utf-8")
    monkeypatch.setattr(config, "PROJECT_ROOT", root)
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.delenv("PERFMANAGER_DATA_DIR", raising=False)
    assert config.data_dir() == root / "data"


# ---- 이미 실행 중일 때 ----

def _start_first(port: int, monkeypatch):
    """첫 실행을 같은 프로세스의 스레드에서 켠다. 서버 객체를 받아 끝낼 수 있게 한다."""
    servers = []
    thread = threading.Thread(
        target=desktop.main, kwargs={"argv": ["--no-browser"], "port": port, "tray": False,
                                     "server_hook": servers.append}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 60
    while not (servers and servers[0].started):
        if not thread.is_alive() or time.monotonic() >= deadline:
            log_file = config.data_dir() / desktop.LOG_NAME
            tail = log_file.read_text(encoding="utf-8")[-800:] if log_file.exists() else "(로그 없음)"
            raise AssertionError(f"첫 실행이 켜지지 않았습니다. 로그 끝: {tail}")
        time.sleep(0.05)
    return servers[0], thread


def test_second_start_opens_the_running_screen_and_returns_0(tmp_path, monkeypatch):
    port = _free_port()
    opened = []
    monkeypatch.setattr(desktop, "open_browser", opened.append)
    server, thread = _start_first(port, monkeypatch)
    try:
        assert desktop.main([], port=port, tray=False) == 0
        assert opened == [f"http://localhost:{port}"]  # 실행 중인 화면만 연다
    finally:
        server.should_exit = True
        thread.join(60)


def test_second_start_with_no_browser_opens_nothing(tmp_path, monkeypatch):
    port = _free_port()
    opened = []
    monkeypatch.setattr(desktop, "open_browser", opened.append)
    server, thread = _start_first(port, monkeypatch)
    try:
        assert desktop.main(["--no-browser"], port=port, tray=False) == 0
        assert opened == []
    finally:
        server.should_exit = True
        thread.join(60)


def test_already_running_but_no_answer_shows_a_message_and_exits_1(tmp_path, monkeypatch):
    port = _free_port()
    shown = []
    monkeypatch.setattr(launcher, "message_box", lambda text, *a, **k: shown.append(text) or 0)
    monkeypatch.setattr(desktop, "wait_for_server", lambda port, limit_sec=None: False)
    holder = acquire_instance_lock(config.data_dir())  # 같은 데이터 폴더를 다른 실행이 쥐고 있는 상황
    assert holder
    assert desktop.main([], port=port, tray=False) == 1
    assert shown and "응답하지 않습니다" in shown[0]


def test_port_in_use_by_another_program_is_a_message_box_not_a_new_port(tmp_path, monkeypatch):
    holder_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    holder_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    shown = []
    monkeypatch.setattr(launcher, "message_box", lambda text, *a, **k: shown.append(text) or 0)
    try:
        holder_sock.bind(("127.0.0.1", 0))
        holder_sock.listen(1)
        port = holder_sock.getsockname()[1]
        assert desktop.main([], port=port, tray=False) == 1
    finally:
        holder_sock.close()
    assert shown and "사용 중" in shown[0]
    assert str(port) in shown[0]  # 다른 포트로 바꾸지 않는다


def test_server_that_fails_after_start_is_reported_and_exits_1(tmp_path, monkeypatch):
    class BrokenServer:
        started = False
        should_exit = False

        def run(self, sockets=None):
            raise RuntimeError("실행 중 오류 시험")

    shown = []
    monkeypatch.setattr(launcher, "message_box", lambda text, *a, **k: shown.append(text) or 0)
    monkeypatch.setattr(launcher, "make_server", lambda app, port=8000, quiet=False: BrokenServer())
    assert desktop.main([], port=_free_port(), tray=False) == 1
    assert shown and "실행 중 오류 시험" in shown[0]


# ---- 측정 중 종료 질문 ----

class _FakeServer:
    should_exit = False


class _FakeRuns:
    def __init__(self, active: int):
        self._active = active

    def active_runs(self):
        return [object()] * self._active


def test_quit_while_measuring_yes_ends_the_server(monkeypatch):
    server, asked = _FakeServer(), []
    shutdown = desktop.Shutdown(server, _FakeRuns(1), ask=lambda text: asked.append(text) or True)
    assert shutdown.request() is True
    assert asked == [desktop.MEASURING_QUESTION]
    assert server.should_exit is True


def test_quit_while_measuring_no_does_nothing(monkeypatch):
    server, asked = _FakeServer(), []
    shutdown = desktop.Shutdown(server, _FakeRuns(1), ask=lambda text: asked.append(text) or False)
    assert shutdown.request() is False
    assert asked == [desktop.MEASURING_QUESTION]
    assert server.should_exit is False
    assert shutdown.request() is False  # 아니요 뒤에는 다시 누를 수 있고, 그때 다시 묻는다
    assert len(asked) == 2
    assert server.should_exit is False


def test_quit_without_measurement_ends_without_asking():
    server, asked = _FakeServer(), []
    shutdown = desktop.Shutdown(server, _FakeRuns(0), ask=lambda text: asked.append(text) or False)
    assert shutdown.request() is True
    assert asked == []
    assert server.should_exit is True


def test_repeated_quit_is_handled_once():
    server, asked = _FakeServer(), []
    shutdown = desktop.Shutdown(server, _FakeRuns(0), ask=lambda text: asked.append(text) or True)
    assert shutdown.request() is True
    assert shutdown.request() is False
    assert asked == []


# ---- 창 없는 시작: 표준 출력이 None, 로그에 비밀값이 없음 ----

def _http(method: str, url: str, body: dict | None = None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(url, data=data, method=method,
                                     headers={"Content-Type": "application/json"} if body is not None else {})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=30) as response:
            return response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8")


def test_windowless_start_runs_with_no_stdout_and_keeps_secrets_out_of_the_log(tmp_path):
    port = _free_port()
    marks = tmp_path / "marks"
    marks.mkdir()
    data = tmp_path / "data"
    env = dict(os.environ, PERFMANAGER_DATA_DIR=str(data))
    windowed = Path(sys.executable).with_name("pythonw.exe")
    child = None
    for _ in range(4):  # 이 PC의 10014로 자식이 다시 켜기를 요청하고 끝나면 표식을 지우고 다시 띄운다
        child = subprocess.Popen([str(windowed), str(HARNESS), str(port), str(marks)], env=env, cwd=str(BACKEND))
        deadline = time.monotonic() + 90
        while not (marks / "ready").exists() and child.poll() is None and time.monotonic() < deadline:
            time.sleep(0.2)
        if (marks / "ready").exists():
            break
        child.wait(timeout=30)
        dialogs = (marks / "dialogs.txt").read_text(encoding="utf-8") if (marks / "dialogs.txt").exists() else ""
        assert (marks / "relaunch.txt").exists(), f"창 없는 시작이 켜지지 않았습니다. 메시지 상자: {dialogs}"
        (marks / "relaunch.txt").unlink()
        if (marks / "dialogs.txt").exists():
            (marks / "dialogs.txt").unlink()
    assert (marks / "ready").exists(), "창 없는 시작이 네 번 모두 다시 켜기를 요청했습니다"
    try:
        base = f"http://127.0.0.1:{port}"
        assert desktop.server_healthy(port)
        status, text = _http("POST", f"{base}/api/projects", {"name": "시험"})
        assert status == 201, text
        project_id = json.loads(text)["id"]
        status, text = _http("POST", f"{base}/api/projects/{project_id}/devices",
                             {"name": "리눅스 시험", "kind": "linux", "host": "127.0.0.1", "port": 1,
                              "username": "tester"})
        assert status == 201, text
        device_id = json.loads(text)["id"]
        # 비밀번호를 보낸다. 연결은 실패하지만, 값은 응답과 로그 어디에도 남으면 안 된다.
        status, text = _http("POST", f"{base}/api/devices/{device_id}/check", {"password": SECRET})
        assert SECRET not in text
        (marks / "stop").write_text("stop", encoding="utf-8")  # 시험용 끝내기 표식
        assert child.wait(timeout=90) == 0
        assert not (marks / "dialogs.txt").exists(), (marks / "dialogs.txt").read_text(encoding="utf-8")
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
    log_text = (data / "perfmanager.log").read_text(encoding="utf-8")
    assert "perfmanager를 시작합니다." in log_text
    assert "perfmanager를 끝냈습니다." in log_text
    assert SECRET not in log_text
    # 이 PC의 10014로 앞선 시도가 다시 켜기를 요청했다면 그 시도의 오류 기록이 남는다. 마지막 시작 뒤만 본다.
    last_start = log_text.rfind("perfmanager를 시작합니다.")
    assert "Traceback" not in log_text[last_start:]
    assert "password" not in log_text.lower()
