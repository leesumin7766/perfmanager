"""실행 파일(perfmanager.exe)의 시작 코드. 검은 창 대신 트레이 아이콘으로 켜고, 브라우저를 한 번 연다.

소스 실행(python -m perfmanager)은 launcher.run을 그대로 쓴다. 데이터 폴더, 실행 잠금, 포트, DB 준비는
launcher의 claim과 create_app을 함께 쓴다. 같은 코드를 여기에 복사하지 않는다.

스레드 구성(메인 스레드 선택 이유):
- 트레이(pystray)는 메인 스레드에서 돈다. Windows 메시지 루프는 창을 만든 스레드에서 돌아야 하고,
  메뉴의 종료 확인 메시지 상자도 이 스레드에서 뜬다.
- uvicorn은 작업 스레드에서 돈다. uvicorn은 메인 스레드가 아니면 신호 처리를 건너뛴다. 실행 파일에는
  콘솔이 없으므로 Ctrl+C가 오지 않아 잃는 것이 없다. 종료는 server.should_exit로 요청하고,
  uvicorn의 종료 순서(접속 정리 → 측정 마무리)를 소스 실행과 같게 거친다.

WinError 10014 재시작: 이 오류는 한 프로세스에서 시작되면 그 프로세스에서 계속 난다. 그래서 같은 프로세스에서
다시 시도하지 않고, 잠금과 소켓을 정리한 뒤 같은 인자로 새 프로세스를 켜고 끝난다(최대 RETRY_LIMIT번).
"""

import argparse
import ctypes
import http.client
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import launcher
from .config import data_dir, is_frozen, resource_root
from .instance import release_instance_lock
from .main import create_app

TITLE = "perfmanager"
ICON_NAME = "perfmanager.ico"  # 실행 파일, 설치 파일, 트레이가 같은 아이콘을 쓴다
MUTEX_NAME = "perfmanager.running.4c0e7b1a"  # 설치 파일의 AppMutex와 같아야 한다
LOG_NAME = "perfmanager.log"
LOG_MAX_BYTES = 1024 * 1024
LOG_BACKUPS = 2  # 이전 로그는 2개까지 둔다
HEALTH_WAIT_SEC = 10
MEASURING_QUESTION = "측정 중입니다. 측정을 끝내고 종료할까요?"
NOT_RESPONDING = "이미 실행 중인 perfmanager가 응답하지 않습니다.\n잠시 뒤 다시 실행하세요."
WSA_GLITCH = 10014  # WinError 10014: Windows 네트워크 기능의 일시적인 오류
RETRY_LIMIT = 10  # 처음을 포함한 최대 시도 횟수
RESTART_DELAY_SEC = 0.5
TRAY_OPEN_WINDOW_SEC = 1.0  # 트레이에서 여는 동작은 이 시간 안의 다시 누름을 무시한다
GLITCH_FINAL = ("perfmanager를 켜지 못했습니다.\n"
                "Windows 네트워크 기능에서 일시적인 오류가 났습니다(WinError 10014).\n"
                "잠시 뒤 다시 실행하세요. 계속되면 PC를 다시 시작하세요.")

log = logging.getLogger("perfmanager")
_mutex = None  # 이름 있는 뮤텍스. 프로세스가 끝나면 OS가 풀므로 붙잡고만 있는다.
_RESTART = object()  # 서버가 10014로 멈춰 새 프로세스로 다시 켜야 한다는 표식


class _Outcome:
    """서버 스레드의 결과. 오류가 나면 error에 남기고 트레이를 끝낸다."""

    def __init__(self):
        self.error: BaseException | None = None
        self.thread: threading.Thread | None = None


class _StreamToLog:
    """창이 없어 표준 출력이나 오류 출력이 None일 때 쓰는 자리. 줄 단위로 로그 파일에 남긴다."""

    def __init__(self, name: str):
        self._logger = logging.getLogger(name)
        self._pending = ""

    def write(self, text: str) -> int:
        self._pending += text
        *lines, self._pending = self._pending.split("\n")
        for line in lines:
            if line.strip():
                self._logger.info(line)
        return len(text)

    def flush(self) -> None:
        if self._pending.strip():
            self._logger.info(self._pending)
        self._pending = ""

    def isatty(self) -> bool:
        return False


def _start_log(path: Path) -> tuple[RotatingFileHandler, int]:
    """로그 파일을 붙인다. 표준 출력이 없으면 그것도 로그로 보낸다. 돌려주는 값은 끝낼 때 되돌릴 것들이다."""
    handler = RotatingFileHandler(path, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    previous_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    if sys.stdout is None:
        sys.stdout = _StreamToLog("perfmanager.stdout")
    if sys.stderr is None:
        sys.stderr = _StreamToLog("perfmanager.stderr")
    return handler, previous_level


def _end_log(handler: RotatingFileHandler, previous_level: int) -> None:
    root = logging.getLogger()
    root.removeHandler(handler)
    handler.close()
    root.setLevel(previous_level)


def _hold_running_mutex() -> None:
    global _mutex
    _mutex = ctypes.windll.kernel32.CreateMutexW(None, False, MUTEX_NAME)


def open_browser(url: str) -> None:
    webbrowser.open(url)


_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # 시스템 프록시를 거치지 않는다


def _probe(port: int) -> tuple[bool, BaseException | None]:
    """이 PC의 perfmanager가 /api/health에 {"status":"ok"}로 답하는지. 실패하면 그 오류를 함께 돌려준다."""
    try:
        with _DIRECT.open(f"http://127.0.0.1:{port}/api/health", timeout=1) as response:
            ok = response.status == 200 and json.loads(response.read().decode("utf-8")) == {"status": "ok"}
            return ok, None
    except (OSError, ValueError, http.client.HTTPException) as error:
        return False, error


def server_healthy(port: int) -> bool:
    return _probe(port)[0]


def wait_for_server(port: int, limit_sec: float = HEALTH_WAIT_SEC) -> bool:
    """켜지는 중일 수 있으므로 limit_sec까지 기다린다."""
    deadline = time.monotonic() + limit_sec
    while True:
        if server_healthy(port):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.5)


def _is_socket_glitch(error) -> bool:
    """WinError 10014인지. 원래 오류(__cause__)와 URL 오류의 이유(reason)도 본다. 글자로는 찾지 않는다."""
    seen = []
    current = error
    while current is not None and len(seen) < 4:
        seen.append(current)
        current = getattr(current, "__cause__", None) or getattr(current, "reason", None)
    for item in seen:
        if isinstance(item, OSError) and (getattr(item, "winerror", None) == WSA_GLITCH or item.errno == WSA_GLITCH):
            return True
    return False


def _attempt_number(text: str | None) -> int:
    """--start-try 값. 없으면 1이다. 숫자가 아니거나 범위를 벗어나면 마지막 시도로 본다(다시 켜지 않는다)."""
    if text is None:
        return 1
    if re.fullmatch(r"[0-9]+", text) is None:
        return RETRY_LIMIT
    number = int(text)
    if not 1 <= number <= RETRY_LIMIT:
        return RETRY_LIMIT
    return number


def _child_args(args: list[str], next_attempt: int) -> list[str]:
    """새 프로세스의 인자. 이전 --start-try는 빼고 새 번호를 붙인다. 나머지(--no-browser)는 그대로 넘긴다."""
    kept, skip = [], False
    for arg in args:
        if skip:
            skip = False
            continue
        if arg == "--start-try":
            skip = True
            continue
        if arg.startswith("--start-try="):
            continue
        kept.append(arg)
    return kept + ["--start-try", str(next_attempt)]


def _spawn_self(args: list[str]) -> None:
    """같은 실행 파일을 새 프로세스로 켠다. PyInstaller onedir에서는 PYINSTALLER_RESET_ENVIRONMENT=1이 필요하다."""
    command = [sys.executable, *args] if is_frozen() else [sys.executable, "-m", "perfmanager", *args]
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    subprocess.Popen(command, env=env, close_fds=True)


def _note_restart(log_path: Path, attempt: int, next_attempt: int) -> None:
    """다시 켤 때마다 로그에 한 줄만 남긴다. 로그를 쓸 수 없어도 다시 켜는 일은 막지 않는다."""
    line = (f"{time.strftime('%Y-%m-%d %H:%M:%S')} WARNING perfmanager: WinError 10014로 켜지 못해 "
            f"새 프로세스로 다시 켭니다 ({attempt}번째 → {next_attempt}번째, 최대 {RETRY_LIMIT}번).\n")
    try:
        with open(log_path, "a", encoding="utf-8") as handle:
            handle.write(line)
    except OSError:
        pass


def _restart(args: list[str], attempt: int, spawn, log_path: Path) -> int:
    """호출하기 전에 잠금과 소켓은 이미 정리되어 있어야 한다. 잠시 쉬고 같은 인자로 다음 번호의 새 프로세스를 켠다."""
    next_attempt = attempt + 1
    _note_restart(log_path, attempt, next_attempt)
    time.sleep(RESTART_DELAY_SEC)
    spawn(_child_args(args, next_attempt))
    return 0


def _ask_yes_no(text: str) -> bool:
    return launcher.message_box(text, TITLE, launcher.MB_YESNO | launcher.MB_ICONQUESTION) == launcher.IDYES


class Shutdown:
    """트레이의 '종료'. 측정 중이면 물어보고, 끝내기로 정했을 때만 서버에 종료를 요청한다.
    여러 번 눌러도 한 번만 처리한다. 묻는 중에 다시 눌리면(같은 스레드의 메시지 처리) 기다리지 않고 False다."""

    def __init__(self, server, runs, ask=_ask_yes_no):
        self._server = server
        self._runs = runs
        self._ask = ask
        self._lock = threading.Lock()
        self._requested = False

    def request(self) -> bool:
        """끝내기를 요청했으면 True. 아니요를 골랐거나 이미 묻는 중이거나 끝내는 중이면 False."""
        if not self._lock.acquire(blocking=False):
            return False  # 묻는 중에 다시 들어왔다. 기다리면 같은 스레드가 영원히 멈춘다
        try:
            if self._requested:
                return False
            if self._runs.active_runs() and not self._ask(MEASURING_QUESTION):
                return False
            self._requested = True
            log.info("트레이에서 종료를 요청했습니다.")
            self._server.should_exit = True
            return True
        finally:
            self._lock.release()


class _TrayOpen:
    """트레이에서 화면을 여는 동작. 1초 안에 다시 오면 무시해 브라우저가 두 번 열리지 않게 한다."""

    def __init__(self, url: str, clock=time.monotonic):
        self._url = url
        self._clock = clock
        self._last: float | None = None
        self._lock = threading.Lock()

    def __call__(self, *_args) -> bool:
        now = self._clock()
        with self._lock:
            if self._last is not None and now - self._last < TRAY_OPEN_WINDOW_SEC:
                return False
            self._last = now
        open_browser(self._url)
        return True


def _run_server(server, sock, outcome: _Outcome, on_end) -> None:
    try:
        server.run(sockets=[sock])
    except Exception as error:  # noqa: BLE001 - 어떤 오류든 알리고 트레이를 끝낸다
        outcome.error = error
        log.exception("서버가 실행 중 오류로 멈췄습니다.")
    finally:
        if on_end is not None:
            on_end()


def _open_when_started(server, thread: threading.Thread, url: str) -> None:
    """서버가 요청을 받을 준비가 된 뒤(server.started) 한 번만 연다."""
    while not server.started and thread.is_alive():
        time.sleep(0.1)
    if server.started:
        open_browser(url)


def _tray_icon(url: str, shutdown: Shutdown, icon_path: Path):
    import pystray
    from PIL import Image

    image = Image.open(icon_path)
    opener = _TrayOpen(url)
    menu = pystray.Menu(
        pystray.MenuItem("perfmanager 열기", opener, default=True),
        pystray.MenuItem("종료", lambda icon, item: shutdown.request()),
    )
    return pystray.Icon("perfmanager", image, "perfmanager", menu)


def _report(text: str, log_path: Path) -> None:
    """창이 없으므로 이유는 메시지 상자로, 자세한 내용은 로그 파일 위치로 알린다."""
    launcher.message_box(f"{text}\n\n자세한 내용: {log_path}")


def _already_running(port: int, open_it: bool, args: list[str], attempt: int, spawn) -> int:
    """같은 데이터 폴더를 쓰는 perfmanager가 이미 있다. 그 화면을 열고 끝낸다.
    이 프로세스는 잠금을 쥐고 있지 않으므로 10014가 나면 바로 새 프로세스로 다시 확인한다."""
    ok, error = _probe(port)
    if not ok and _is_socket_glitch(error):
        log_path = data_dir() / LOG_NAME
        if attempt < RETRY_LIMIT:
            return _restart(args, attempt, spawn, log_path)
        _report(GLITCH_FINAL, log_path)
        return 1
    if not ok and not wait_for_server(port):
        launcher.message_box(NOT_RESPONDING, TITLE)
        return 1
    if open_it:
        open_browser(f"http://localhost:{port}")
    return 0


def _serve(sock, port: int, open_it: bool, tray: bool, server_hook, log_path: Path, attempt: int):
    """서버를 켜고 끝날 때까지 기다린다. 0, 1 또는 10014로 다시 켜야 할 때 _RESTART를 돌려준다."""
    url = f"http://localhost:{port}"
    try:
        app = create_app()
    except Exception as error:  # noqa: BLE001
        log.exception("DB를 준비하지 못했습니다.")
        _report(launcher._cannot_start(error), log_path)
        return 1
    server = launcher.make_server(app, port, quiet=True)
    if server_hook is not None:
        server_hook(server)
    outcome = _Outcome()

    def start(on_end):
        thread = threading.Thread(target=_run_server, args=(server, sock, outcome, on_end), name="uvicorn")
        outcome.thread = thread
        thread.start()
        if open_it:
            threading.Thread(target=_open_when_started, args=(server, thread, url), daemon=True).start()
        return thread

    if tray:
        shutdown = Shutdown(server, app.state.runs)
        icon = _tray_icon(url, shutdown, Path(resource_root()) / ICON_NAME)
        # 설정 함수는 트레이가 준비된 뒤 다른 스레드에서 실행된다. 그래서 서버는 여기서 시작한다.
        icon.run(setup=lambda ready: (setattr(ready, "visible", True), start(on_end=ready.stop)))
    else:
        start(on_end=None)
    outcome.thread.join()
    if outcome.error is not None:
        if _is_socket_glitch(outcome.error) and not server.started:
            if attempt < RETRY_LIMIT:
                return _RESTART
            _report(GLITCH_FINAL, log_path)
            return 1
        _report(launcher._cannot_start(outcome.error, started=server.started), log_path)
        return 1
    if not server.started:
        _report("perfmanager를 켜지 못했습니다.\n이유: 서버가 시작을 끝내지 못하고 멈췄습니다.", log_path)
        return 1
    log.info("perfmanager를 끝냈습니다.")
    return 0


def main(argv=None, *, port: int = launcher.PORT, tray: bool = True, server_hook=None, relaunch=None) -> int:
    """실행 파일의 시작. argv는 명령줄 인자(--no-browser, --start-try N을 안다).
    시험은 port, tray, server_hook을 바꾸고, relaunch로 새 프로세스 대신 기록 함수를 받는다.
    server_hook은 시험이 uvicorn 서버 객체를 받아 끝낼 수 있게 하는 자리다."""
    args = list(argv or [])
    parser = argparse.ArgumentParser(add_help=False)  # 모르는 인자는 무시한다(창이 없어 오류 출력이 없다)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--start-try", default=None)
    options, _unknown = parser.parse_known_args(args)
    attempt = _attempt_number(options.start_try)
    open_it = not options.no_browser
    spawn = relaunch or _spawn_self
    log_path = data_dir() / LOG_NAME
    _hold_running_mutex()
    try:
        sock = launcher.claim(port)
    except launcher.AlreadyRunning:
        return _already_running(port, open_it, args, attempt, spawn)
    except launcher.StartError as error:
        release_instance_lock()  # 잠금을 쥔 채 실패하면 다음 실행이 '이미 실행 중'으로 잘못 판단한다
        if _is_socket_glitch(error):
            if attempt < RETRY_LIMIT:
                return _restart(args, attempt, spawn, log_path)
            _report(GLITCH_FINAL, log_path)
            return 1
        launcher.message_box(str(error))
        return 1
    handler, previous_level = _start_log(log_path)
    try:
        log.info("perfmanager를 시작합니다. (시도 %d번째)", attempt)
        result = _serve(sock, port, open_it, tray, server_hook, log_path, attempt)
    finally:
        sock.close()
        release_instance_lock()
        _end_log(handler, previous_level)
    if result is _RESTART:
        return _restart(args, attempt, spawn, log_path)
    return result
