"""실행 파일의 WinError 10014 다시 켜기와 검수 수정 2~4번(종료 질문 재진입, 메시지 상자 앞, 트레이 열기 1초 무시).

포트 8000은 쓰지 않는다. 새 프로세스는 relaunch로 바꿔 끼운 기록 함수가 받는다. 실제 자식 프로세스 시험은
잠금이 풀리는지만 본다. 메시지 상자와 브라우저는 conftest의 가짜를 쓰고, 기록이 필요한 시험은 따로 바꾼다.
"""

import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from perfmanager import config, desktop, instance, launcher


def _free_port() -> int:
    for _ in range(50):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                probe.bind(("127.0.0.1", 0))
                return probe.getsockname()[1]
        except OSError:
            time.sleep(0.05)
    raise RuntimeError("빈 포트를 고르지 못했습니다")


def _glitch(text: str = "잘못된 포인터 주소") -> OSError:
    return OSError(10014, text)


class _GlitchServer:
    """시작할 때마다 WinError 10014가 나는 서버. 서버가 요청을 받기 전에 멈춘다."""
    started = False
    should_exit = False

    def run(self, sockets=None):
        raise _glitch()


class _Recorder:
    def __init__(self):
        self.shown: list[str] = []
        self.launched: list[list[str]] = []

    def box(self, text, *args, **kwargs):
        self.shown.append(text)
        return 0

    def relaunch(self, args):
        self.launched.append(list(args))


@pytest.fixture
def recorder(monkeypatch):
    rec = _Recorder()
    monkeypatch.setattr(launcher, "message_box", rec.box)
    monkeypatch.setattr(desktop, "open_browser", lambda url: None)
    monkeypatch.setattr(desktop, "RESTART_DELAY_SEC", 0.0)
    return rec


def _lock_is_free() -> bool:
    """이 프로세스에서 잠금을 잡을 수 있으면 풀린 것이다. 잡았으면 바로 푼다."""
    data = config.data_dir()
    if not instance.acquire_instance_lock(data):
        return False
    instance.release_instance_lock()
    return True


# ---- 시작 중 10014: 잠금과 소켓을 정리하고 같은 인자로 새 프로세스를 켠다 ----

def test_glitch_while_starting_relaunches_with_next_attempt_and_frees_the_lock(recorder, monkeypatch):
    monkeypatch.setattr(launcher, "make_server", lambda app, port=8000, quiet=False: _GlitchServer())
    result = desktop.main(["--no-browser"], port=_free_port(), tray=False, relaunch=recorder.relaunch)
    assert result == 0
    assert recorder.launched == [["--no-browser", "--start-try", "2"]]
    assert recorder.shown == []  # 아직 메시지를 띄우지 않는다
    assert _lock_is_free()  # 새 프로세스가 잠금을 잡을 수 있어야 한다
    log_text = (config.data_dir() / desktop.LOG_NAME).read_text(encoding="utf-8")
    assert "1번째 → 2번째" in log_text
    assert log_text.count("다시 켭니다") == 1  # 다시 켤 때마다 한 줄


def test_glitch_while_binding_is_retried_and_the_lock_is_released(recorder, monkeypatch):
    def bad_bind(port, host=launcher.HOST):
        try:
            raise _glitch("바인드 중 오류")
        except OSError as error:
            raise launcher.StartError("포트를 열지 못했습니다.") from error

    monkeypatch.setattr(launcher, "bind_port", bad_bind)
    result = desktop.main([], port=_free_port(), tray=False, relaunch=recorder.relaunch)
    assert result == 0
    assert recorder.launched == [["--start-try", "2"]]
    assert _lock_is_free()  # 잠금을 쥔 채 실패하면 다음 실행이 '이미 실행 중'이 된다


def test_tenth_try_shows_the_final_korean_message_and_does_not_relaunch(recorder, monkeypatch):
    monkeypatch.setattr(launcher, "make_server", lambda app, port=8000, quiet=False: _GlitchServer())
    result = desktop.main(["--start-try", "10"], port=_free_port(), tray=False, relaunch=recorder.relaunch)
    assert result == 1
    assert recorder.launched == []
    assert len(recorder.shown) == 1
    text = recorder.shown[0]
    assert "perfmanager를 켜지 못했습니다." in text
    assert "WinError 10014" in text
    assert "PC를 다시 시작하세요" in text
    assert "자세한 내용:" in text and "perfmanager.log" in text


@pytest.mark.parametrize("value", ["abc", "0", "11", "-1", "²", ""])
def test_bad_attempt_numbers_never_loop(recorder, monkeypatch, value):
    monkeypatch.setattr(launcher, "make_server", lambda app, port=8000, quiet=False: _GlitchServer())
    result = desktop.main(["--start-try", value], port=_free_port(), tray=False, relaunch=recorder.relaunch)
    assert result == 1
    assert recorder.launched == []  # 숫자가 아니거나 범위를 벗어나면 마지막 시도로 보고 다시 켜지 않는다
    assert len(recorder.shown) == 1


def test_other_os_error_is_not_retried(recorder, monkeypatch):
    class OtherServer(_GlitchServer):
        def run(self, sockets=None):
            raise OSError(5, "다른 오류 시험")

    monkeypatch.setattr(launcher, "make_server", lambda app, port=8000, quiet=False: OtherServer())
    result = desktop.main([], port=_free_port(), tray=False, relaunch=recorder.relaunch)
    assert result == 1
    assert recorder.launched == []
    assert recorder.shown and "다른 오류 시험" in recorder.shown[0]
    assert "WinError 10014" not in recorder.shown[0]


def test_after_the_server_started_a_glitch_is_not_retried(recorder, monkeypatch):
    class StartedThenGlitch(_GlitchServer):
        def run(self, sockets=None):
            self.started = True
            raise _glitch("시작 뒤 오류")

    monkeypatch.setattr(launcher, "make_server", lambda app, port=8000, quiet=False: StartedThenGlitch())
    result = desktop.main([], port=_free_port(), tray=False, relaunch=recorder.relaunch)
    assert result == 1
    assert recorder.launched == []


def test_three_tries_then_the_server_starts(recorder, monkeypatch):
    """처음 두 번만 10014가 나게 하고 세 번째에 켜지는 흐름. 각 번호가 다음 인자로 넘어가는지 본다."""
    real_make_server = launcher.make_server
    calls = {"n": 0}
    stop_later: list = []

    def make_server(app, port=8000, quiet=False):
        calls["n"] += 1
        if calls["n"] <= 2:
            return _GlitchServer()
        return real_make_server(app, port, quiet=quiet)

    monkeypatch.setattr(launcher, "make_server", make_server)
    port = _free_port()
    launched: list[list[str]] = []

    def relaunch(args):
        launched.append(list(args))

    assert desktop.main(["--no-browser"], port=port, tray=False, relaunch=relaunch) == 0
    assert launched[-1] == ["--no-browser", "--start-try", "2"]
    assert desktop.main(launched[-1][:-2] + ["--start-try", "2"], port=port, tray=False, relaunch=relaunch) == 0
    assert launched[-1] == ["--no-browser", "--start-try", "3"]

    def hook(server):
        stop_later.append(server)

    thread = threading.Thread(target=desktop.main, args=(["--no-browser", "--start-try", "3"],),
                              kwargs={"port": port, "tray": False, "server_hook": hook,
                                      "relaunch": relaunch}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 60
    while thread.is_alive() and not (stop_later and stop_later[0].started):
        assert time.monotonic() < deadline, "세 번째 시도가 끝나지 않았습니다"
        time.sleep(0.05)
    if stop_later and stop_later[0].started:
        stop_later[0].should_exit = True
        thread.join(60)
        assert not thread.is_alive()
        assert len(launched) == 2  # 세 번째에 켜졌으면 더 다시 켜지 않았다
    else:
        # 이 PC에서는 세 번째 실제 서버도 소켓 쌍 만들기에서 10014를 맞을 수 있다. 그때는 네 번째로 넘긴다.
        thread.join(60)
        assert launched[-1] == ["--no-browser", "--start-try", "4"]


def test_child_args_replace_the_old_attempt_and_keep_no_browser():
    assert desktop._child_args(["--no-browser", "--start-try", "4"], 5) == ["--no-browser", "--start-try", "5"]
    assert desktop._child_args(["--start-try=2"], 3) == ["--start-try", "3"]
    assert desktop._child_args([], 2) == ["--start-try", "2"]


# ---- 이미 실행 중일 때 두 번째 실행의 10014: 10초 기다리지 말고 바로 다시 켠다 ----

def test_second_start_glitch_relaunches_at_once_without_waiting(recorder, monkeypatch):
    data = config.data_dir()
    assert instance.acquire_instance_lock(data)  # 첫 실행이 잠금을 쥐고 있는 상황
    try:
        monkeypatch.setattr(desktop, "_probe", lambda port: (False, _glitch("두 번째 실행")))

        def no_wait(port, limit_sec=None):
            raise AssertionError("10014에서는 기다리지 않아야 합니다")

        monkeypatch.setattr(desktop, "wait_for_server", no_wait)
        result = desktop.main(["--no-browser"], port=_free_port(), tray=False, relaunch=recorder.relaunch)
    finally:
        instance.release_instance_lock()
    assert result == 0
    assert recorder.launched == [["--no-browser", "--start-try", "2"]]
    assert recorder.shown == []  # '응답하지 않습니다'라고 하지 않는다


def test_second_start_glitch_on_last_try_shows_the_final_message(recorder, monkeypatch):
    data = config.data_dir()
    assert instance.acquire_instance_lock(data)
    try:
        monkeypatch.setattr(desktop, "_probe", lambda port: (False, _glitch()))
        result = desktop.main(["--start-try", "10"], port=_free_port(), tray=False, relaunch=recorder.relaunch)
    finally:
        instance.release_instance_lock()
    assert result == 1
    assert recorder.launched == []
    assert "WinError 10014" in recorder.shown[0]


# ---- 실제 자식 프로세스: 부모가 잠금을 풀면 새 프로세스가 잡을 수 있다 ----

def test_real_child_process_can_take_the_lock_only_after_release(tmp_path):
    data = tmp_path / "data"
    assert instance.acquire_instance_lock(data)  # 부모가 쥔 상태
    code = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]);"
            "from perfmanager.instance import acquire_instance_lock as a;"
            "print('TAKEN' if a(Path(sys.argv[2])) else 'BUSY')")
    backend = str(Path(__file__).resolve().parents[1])
    before = subprocess.run([sys.executable, "-c", code, backend, str(data)], capture_output=True, text=True,
                            timeout=120)
    assert before.stdout.strip() == "BUSY", before.stderr
    instance.release_instance_lock()
    after = subprocess.run([sys.executable, "-c", code, backend, str(data)], capture_output=True, text=True,
                           timeout=120)
    assert after.stdout.strip() == "TAKEN", after.stderr


# ---- 검수 2: 종료 질문 중 다시 누르면 멈추지 않는다 ----

class _FakeServer:
    should_exit = False


class _FakeRuns:
    def active_runs(self):
        return [object()]


def test_quit_pressed_again_while_asking_returns_at_once_and_does_not_hang():
    server = _FakeServer()
    seen: list = []

    def ask(text):
        seen.append(text)
        seen.append(("inner", shutdown.request()))  # 같은 스레드에서 다시 누른 것과 같다
        return True

    shutdown = desktop.Shutdown(server, _FakeRuns(), ask=ask)
    outcome: list = []
    worker = threading.Thread(target=lambda: outcome.append(shutdown.request()), daemon=True)
    worker.start()
    worker.join(10)
    assert not worker.is_alive(), "종료 질문 중 다시 눌렀을 때 멈추었습니다"
    assert seen == [desktop.MEASURING_QUESTION, ("inner", False)]
    assert outcome == [True]
    assert server.should_exit is True


def test_after_a_no_the_quit_can_be_asked_again():
    server = _FakeServer()
    answers = iter([False, True])
    asked: list = []
    shutdown = desktop.Shutdown(server, _FakeRuns(), ask=lambda text: asked.append(text) or next(answers))
    assert shutdown.request() is False
    assert shutdown.request() is True
    assert len(asked) == 2


# ---- 검수 3: 메시지 상자는 항상 앞으로 ----

def test_message_box_always_comes_to_the_front(monkeypatch):
    seen = {}

    def fake_native(text, title, flags):
        seen["flags"] = flags
        return 6

    monkeypatch.setattr(launcher, "_native_box", fake_native)  # 실제 상자 대신 flags만 기록한다
    assert launcher.message_box("시험", "perfmanager", launcher.MB_OK) == 6
    assert seen["flags"] & launcher.MB_SETFOREGROUND
    assert seen["flags"] & launcher.MB_TOPMOST


# ---- 검수 4: 트레이에서 여는 동작은 1초 안의 다시 누름을 무시한다 ----

def test_tray_open_ignores_a_repeat_within_one_second(monkeypatch):
    opened: list[str] = []
    monkeypatch.setattr(desktop, "open_browser", opened.append)
    now = {"t": 100.0}
    opener = desktop._TrayOpen("http://localhost:8000", clock=lambda: now["t"])
    assert opener(None, None) is True
    now["t"] = 100.5
    assert opener(None, None) is False
    now["t"] = 101.1
    assert opener(None, None) is True
    assert opened == ["http://localhost:8000", "http://localhost:8000"]
