"""실행 파일 시작 테스트. 포트 8000은 쓰지 않는다. 포트는 테스트가 고르고 인자로 넘긴다."""

import hashlib
import io
import socket
import subprocess
import sqlite3
import sys
import time
import urllib.request
from pathlib import Path

import pytest

from perfmanager import config, launcher
from perfmanager.db import init_db
from perfmanager.instance import acquire_instance_lock


def _free_port() -> int:
    """빈 포트 하나를 고른다. 이 PC에서는 소켓 호출이 가끔 WinError 10013/10014로 실패해 다시 고른다."""
    for _ in range(50):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                probe.bind(("127.0.0.1", 0))
                return probe.getsockname()[1]
        except OSError:
            time.sleep(0.05)
    raise RuntimeError("빈 포트를 고르지 못했습니다")


def _hold_port() -> tuple[socket.socket, int]:
    """uvicorn처럼 SO_REUSEADDR를 켠 채 포트를 잡고 있는 소켓(다른 프로그램 흉내). 잡을 때까지 다시 고른다."""
    for _ in range(50):
        port = _free_port()
        holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            holder.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            holder.bind(("127.0.0.1", port))
            holder.listen(5)
            return holder, port
        except OSError:
            holder.close()
            time.sleep(0.05)
    raise RuntimeError("포트를 잡지 못했습니다")


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---- 경로: 소스 실행과 실행 파일 ----

def test_source_paths_use_project_root(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.delenv("PERFMANAGER_DATA_DIR", raising=False)
    assert config.is_frozen() is False
    assert config.app_root() == config.PROJECT_ROOT
    assert config.resource_root() == config.PROJECT_ROOT
    assert config.data_dir() == config.PROJECT_ROOT / "data"


def test_frozen_paths_use_exe_folder_and_bundle(monkeypatch, tmp_path):
    exe_dir = tmp_path / "app"
    bundle = tmp_path / "bundle"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe_dir / "perfmanager.exe"))
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
    monkeypatch.delenv("PERFMANAGER_DATA_DIR", raising=False)
    assert config.app_root() == exe_dir.resolve()
    assert config.resource_root() == bundle
    assert config.data_dir() == exe_dir.resolve() / "data"
    assert config.data_dir() != Path.cwd() / "data"  # 현재 작업 폴더가 아니다


def test_relative_and_absolute_data_dir_env_when_frozen(monkeypatch, tmp_path):
    exe_dir = tmp_path / "app"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe_dir / "perfmanager.exe"))
    monkeypatch.setenv("PERFMANAGER_DATA_DIR", "custom")
    assert config.data_dir() == exe_dir.resolve() / "custom"  # 상대 경로는 exe 폴더 기준
    absolute = tmp_path / "elsewhere"
    monkeypatch.setenv("PERFMANAGER_DATA_DIR", str(absolute))
    assert config.data_dir() == absolute  # 절대 경로는 그대로


def test_frontend_dist_is_read_from_bundle_when_frozen(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert config.resource_root() / "frontend" / "dist" == tmp_path / "frontend" / "dist"


# ---- 켜지 못하는 세 경우: 문구와 종료 코드, DB 불변 ----

def test_port_in_use_exits_1_and_does_not_touch_database(tmp_path, capsys):
    data = tmp_path
    init_db()
    with sqlite3.connect(config.db_path()) as conn:
        conn.execute("INSERT INTO projects (id, name, created_at) VALUES (1, '진행', '2026-12-26 10:00:00')")
        conn.execute(
            "INSERT INTO runs (id, project_id, name, interval_sec, status, started_at)"
            " VALUES (1, 1, '진행 중', 1, 'running', '2026-12-26 10:00:00')")
    before = _digest(config.db_path())
    holder, port = _hold_port()
    try:
        assert launcher.run(port=port, interactive=False) == 1
    finally:
        holder.close()
    assert "사용 중" in capsys.readouterr().out
    assert _digest(config.db_path()) == before  # 진행 중 측정 기록도 그대로다
    with sqlite3.connect(config.db_path()) as conn:
        assert conn.execute("SELECT status FROM runs WHERE id = 1").fetchone()[0] == "running"


def test_port_in_use_does_not_create_database(tmp_path, capsys):
    holder, port = _hold_port()
    try:
        assert launcher.run(port=port, interactive=False) == 1
    finally:
        holder.close()
    assert not config.db_path().exists()


def test_already_running_in_same_data_folder_exits_1(tmp_path, capsys):
    assert acquire_instance_lock(tmp_path)  # 먼저 실행 중인 것처럼 잠근다
    assert launcher.run(port=_free_port(), interactive=False) == 1
    assert "같은 데이터 폴더로 perfmanager가 이미 실행 중입니다." in capsys.readouterr().out


def test_unwritable_data_folder_exits_1(tmp_path, monkeypatch, capsys):
    # 절대 경로를 준다. 상대 경로는 프로젝트 루트 기준이라 저장소 안에 폴더가 생긴다.
    blocked = tmp_path / "blocked"
    blocked.write_text("파일이라서 폴더를 만들 수 없다", encoding="utf-8")
    monkeypatch.setenv("PERFMANAGER_DATA_DIR", str(blocked))
    assert launcher.run(port=_free_port(), interactive=False) == 1
    assert "데이터 폴더에 쓸 수 없습니다" in capsys.readouterr().out
    assert not (config.PROJECT_ROOT / "blocked").exists()


# ---- Enter 기다림: 사람과 연결된 실행 파일에서만 ----

def test_script_run_does_not_wait_for_enter(tmp_path, monkeypatch, capsys):
    def no_input(*args, **kwargs):
        raise AssertionError("스크립트 실행에서 Enter를 기다리면 안 된다")

    monkeypatch.setattr("builtins.input", no_input)
    holder, port = _hold_port()
    try:
        assert launcher.run(port=port) == 1  # interactive를 주지 않아도 스크립트 실행으로 본다
    finally:
        holder.close()


def test_interactive_only_when_frozen_with_a_person_on_stdin(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert launcher._interactive() is False
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))  # 파이프나 빈 입력은 사람이 아니다
    assert launcher._interactive() is False

    class Terminal(io.StringIO):
        def isatty(self):
            return True

    monkeypatch.setattr(sys, "stdin", Terminal())
    assert launcher._interactive() is True


def test_frozen_error_waits_for_enter_when_a_person_is_connected(tmp_path, monkeypatch, capsys):
    asked = []
    monkeypatch.setattr("builtins.input", lambda prompt="": asked.append(prompt) or "")
    holder, port = _hold_port()
    try:
        assert launcher.run(port=port, interactive=True) == 1
    finally:
        holder.close()
    assert asked == [launcher.ENTER_PROMPT]


# ---- 성공: 확보한 소켓을 uvicorn에 그대로 넘긴다 ----

def test_success_passes_the_bound_socket_to_uvicorn(monkeypatch, capsys):
    seen = {}

    def fake_run(self, sockets=None):
        seen["sockets"] = sockets
        self.started = True  # uvicorn은 시작을 끝내면 started를 올린다

    monkeypatch.setattr(launcher.uvicorn.Server, "run", fake_run)
    port = _free_port()
    assert launcher.run(port=port, interactive=False) == 0
    sock = seen["sockets"][0]
    assert sock.getsockname() == ("127.0.0.1", port)
    assert sock.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR) == 0  # Windows에서 여는 포트를 잘못 공유하지 않는다
    sock.close()
    out = capsys.readouterr().out
    assert f"http://localhost:{port}" in out and "Ctrl+C" in out


def test_real_server_answers_on_the_given_port(tmp_path):
    port = _free_port()
    code = f"import sys; from perfmanager.launcher import run; raise SystemExit(run(port={port}, interactive=False))"
    proc = subprocess.Popen([sys.executable, "-c", code], cwd=str(config.PROJECT_ROOT / "backend"))
    try:
        body = None
        for _ in range(180):  # 45초
            if proc.poll() is not None:
                break  # 서버가 응답하기 전에 끝났다. 아래에서 바로 실패한다.
            try:
                body = urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1).read()
                break
            except OSError:
                time.sleep(0.25)
        assert proc.poll() is None, "서버 프로세스가 응답하기 전에 끝났습니다"
        assert body == b'{"status":"ok"}'
    finally:
        proc.terminate()
        proc.wait(timeout=20)


def test_other_bind_error_is_not_reported_as_in_use(monkeypatch, capsys, tmp_path):
    import errno as errno_module

    port = _free_port()  # 가로채기 전에 고른다
    monkeypatch.setenv("PERFMANAGER_DATA_DIR", str(tmp_path / "data"))

    class Denied(socket.socket):
        def bind(self, address):
            raise OSError(errno_module.EACCES, "접근이 거부되었습니다")

    monkeypatch.setattr(launcher.socket, "socket", lambda *args, **kwargs: Denied(*args, **kwargs))
    assert launcher.run(port=port, interactive=False) == 1
    out = capsys.readouterr().out
    assert "열지 못했습니다" in out
    assert "사용 중" not in out


# ---- 시작 실패와 Ctrl+C: 한국어 한 줄, 종료 코드, traceback 처리 ----

def _fake_server(monkeypatch, behaviour):
    """uvicorn.Server.run을 가짜로 바꾼다. behaviour(self)가 started를 정하거나 예외를 낸다."""
    def fake_run(self, sockets=None):
        behaviour(self)

    monkeypatch.setattr(launcher.uvicorn.Server, "run", fake_run)


def test_listen_failure_after_bind_is_korean_and_exit_1(monkeypatch, capsys):
    def boom(server):
        raise OSError(10014, "잘못된 포인터 주소")

    _fake_server(monkeypatch, boom)
    assert launcher.run(port=_free_port(), interactive=False) == 1
    out, err = capsys.readouterr()
    assert "perfmanager를 켜지 못했습니다." in out
    assert "이유: " in out and "잘못된 포인터" in out
    assert "Traceback" in err  # 이유를 찾을 수 있도록 traceback은 남긴다


def test_listen_failure_waits_for_enter_when_a_person_is_connected(monkeypatch, capsys):
    def boom(server):
        raise OSError(10014, "잘못된 포인터 주소")

    _fake_server(monkeypatch, boom)
    asked = []
    monkeypatch.setattr("builtins.input", lambda prompt="": asked.append(prompt) or "")
    assert launcher.run(port=_free_port(), interactive=True) == 1
    assert asked == [launcher.ENTER_PROMPT]


def test_create_app_failure_is_korean_and_exit_1(monkeypatch, capsys):
    def broken_app(*args, **kwargs):
        raise RuntimeError("DB 파일을 열 수 없습니다")

    monkeypatch.setattr(launcher, "create_app", broken_app)
    assert launcher.run(port=_free_port(), interactive=False) == 1
    out, err = capsys.readouterr()
    assert "perfmanager를 켜지 못했습니다." in out
    assert "DB 파일을 열 수 없습니다" in out
    assert "Traceback" in err


def test_startup_that_returns_without_started_exits_1(monkeypatch, capsys):
    # 수명 주기 시작이 실패해도 uvicorn은 예외 없이 돌아올 수 있다. 그때도 0으로 끝나면 안 된다.
    _fake_server(monkeypatch, lambda server: None)
    assert launcher.run(port=_free_port(), interactive=False) == 1
    assert "서버가 시작을 끝내지 못하고 멈췄습니다" in capsys.readouterr().out


def test_error_after_start_is_reported_as_running_error(monkeypatch, capsys):
    def crash_later(server):
        server.started = True
        raise RuntimeError("요청 처리 중 오류")

    _fake_server(monkeypatch, crash_later)
    assert launcher.run(port=_free_port(), interactive=False) == 1
    assert "perfmanager가 실행 중 오류로 멈췄습니다." in capsys.readouterr().out


def test_ctrl_c_after_clean_run_exits_0_without_traceback_or_prompt(monkeypatch, capsys):
    def ctrl_c(server):
        server.started = True  # 정상으로 켜진 뒤 Ctrl+C
        raise KeyboardInterrupt

    _fake_server(monkeypatch, ctrl_c)

    def no_input(*args, **kwargs):
        raise AssertionError("Ctrl+C로 끝낼 때 Enter를 기다리면 안 된다")

    monkeypatch.setattr("builtins.input", no_input)
    assert launcher.run(port=_free_port(), interactive=True) == 0
    err = capsys.readouterr().err
    assert "Traceback" not in err and "KeyboardInterrupt" not in err
