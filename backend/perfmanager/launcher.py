"""perfmanager 시작 코드. python -m perfmanager와 실행 파일이 같이 쓴다.

순서가 중요하다: 데이터 폴더 확인 → 같은 폴더의 실행 잠금 → 포트 확보 → DB 만들기와 복구.
포트를 확보하기 전에는 DB를 건드리지 않는다. 포트를 확보한 소켓은 닫지 않고 uvicorn에 넘긴다.
SO_REUSEADDR는 쓰지 않는다. Windows에서는 쓰면 이미 사용 중인 포트도 열려 버린다.
"""

import ctypes
import errno
import socket
import sys
import traceback
from pathlib import Path

import uvicorn

from .config import data_dir, is_frozen
from .instance import acquire_instance_lock
from .main import create_app

PORT = 8000
HOST = "127.0.0.1"
ENTER_PROMPT = "Enter를 누르면 닫힙니다."
ALREADY_RUNNING = "같은 데이터 폴더로 perfmanager가 이미 실행 중입니다.\n실행 중인 창을 끈 뒤 다시 실행하세요."
MB_OK = 0x0
MB_YESNO = 0x4
MB_ICONERROR = 0x10
MB_ICONQUESTION = 0x20
MB_SETFOREGROUND = 0x10000
MB_TOPMOST = 0x40000
IDYES = 6
# Ctrl+C 뒤 접속 정리를 기다리는 최대 시간(초). 접속 하나의 정리가 소켓 오류로 끝나지 않아도 이 시간이 지나면
# 접속을 강제로 닫고 측정 마무리(RunManager.shutdown)까지 진행한다. 24시간 자료의 엑셀 저장은 약 18초 걸리므로
# 그보다 길게 둔다. 정상 종료는 접속이 바로 끝나므로 이 시간을 기다리지 않는다.
GRACEFUL_SHUTDOWN_SEC = 30


class StartError(Exception):
    """켜지 못한 이유. 메시지는 사용자에게 한국어로 그대로 보인다."""


class AlreadyRunning(StartError):
    """같은 데이터 폴더를 다른 perfmanager가 쥐고 있다(실행 파일은 이때 실행 중인 화면을 연다)."""


def _native_box(text: str, title: str, flags: int) -> int:
    """실제 Windows 메시지 상자. 시험은 이 자리를 바꿔 끼워 멈추지 않게 한다."""
    return ctypes.windll.user32.MessageBoxW(None, text, title, flags)


def message_box(text: str, title: str = "perfmanager", flags: int = MB_OK | MB_ICONERROR) -> int:
    """Windows 메시지 상자. 돌려주는 값은 누른 단추(예는 IDYES). 다른 창 뒤에 숨지 않도록 항상 앞으로 띄운다."""
    return _native_box(text, title, flags | MB_SETFOREGROUND | MB_TOPMOST)


def check_data_dir(path: Path) -> None:
    """데이터 폴더를 만들고 쓸 수 있는지 확인한다. DB는 만들지 않는다."""
    probe = path / "perfmanager.write-test"
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe.write_bytes(b"ok")
        probe.unlink()
    except OSError as error:
        raise StartError(f"데이터 폴더에 쓸 수 없습니다: {path}\n이유: {error}") from error


# Windows WSAEADDRINUSE(10048), POSIX EADDRINUSE: 이미 쓰고 있는 포트
_ADDRESS_IN_USE = {10048, errno.EADDRINUSE}


def bind_port(port: int, host: str = HOST) -> socket.socket:
    """포트를 확보해 소켓을 돌려준다. 다른 프로그램이 쓰고 있으면 StartError다.
    다른 이유(권한, 소켓 오류)는 그 이유를 그대로 보인다. 사용 중으로 잘못 알리지 않는다."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind((host, port))
    except OSError as error:
        sock.close()
        if error.winerror in _ADDRESS_IN_USE or error.errno in _ADDRESS_IN_USE:
            raise StartError(
                f"포트 {port}을 다른 프로그램이 사용 중입니다.\n"
                f"그 프로그램을 끈 뒤 다시 실행하세요. 다른 주소로 바꾸어 열지 않습니다."
            ) from None
        raise StartError(f"포트 {port}을 열지 못했습니다.\n이유: {error}") from error
    return sock


def _interactive() -> bool:
    """실행 파일이고 콘솔 입력이 사람과 연결되어 있을 때만 참이다. 스크립트에서 실행하면 거짓."""
    if not is_frozen():
        return False
    stdin = sys.stdin
    return stdin is not None and stdin.isatty()


def _fail(message: str, interactive: bool) -> int:
    print(message)
    if interactive:
        try:
            input(ENTER_PROMPT)
        except EOFError:
            pass
    return 1


def claim(port: int = PORT) -> socket.socket:
    """데이터 폴더, 실행 잠금, 포트를 차례로 확인한다. 실패하면 StartError(같은 폴더를 쓰는 실행이 있으면 AlreadyRunning)다.
    성공하면 확보한 소켓을 돌려준다. DB는 아직 만들지 않는다. 소스 실행과 실행 파일이 함께 쓴다."""
    data = data_dir()
    check_data_dir(data)
    if not acquire_instance_lock(data):
        raise AlreadyRunning(ALREADY_RUNNING)
    return bind_port(port)


def make_server(app, port: int = PORT, *, quiet: bool = False) -> uvicorn.Server:
    """uvicorn 서버. quiet이면 uvicorn의 기본 로그 설정(표준 출력과 오류 출력을 쓴다)을 끄고 접속 기록도 끈다.
    창이 없는 실행 파일은 표준 출력이 없으므로 quiet로 만든다. 로그는 호출한 쪽이 root 로거로 받는다."""
    options = {"host": HOST, "port": port, "timeout_graceful_shutdown": GRACEFUL_SHUTDOWN_SEC}
    if quiet:
        options.update(log_config=None, access_log=False)
    return uvicorn.Server(uvicorn.Config(app, **options))


def run(port: int = PORT, *, interactive: bool | None = None) -> int:
    """perfmanager를 켠다. 켜지 못하면 한국어 이유를 보이고 1을 돌려준다."""
    if interactive is None:
        interactive = _interactive()
    try:
        sock = claim(port)
    except StartError as error:
        return _fail(str(error), interactive)

    # 여기부터 DB를 만들고 진행 중이던 측정을 복구한다. 여기서 나는 오류는 모두 한국어로 알린다.
    try:
        app = create_app()
    except Exception as error:  # noqa: BLE001 - 어떤 오류든 이유를 한국어로 보인다
        traceback.print_exc()
        return _fail(_cannot_start(error), interactive)
    server = make_server(app, port)
    print(f"브라우저에서 http://localhost:{port} 으로 접속하세요.")
    print("끝내려면 Ctrl+C를 누르세요.")
    try:
        server.run(sockets=[sock])
    except KeyboardInterrupt:
        pass  # Ctrl+C: 정리(진행 중인 측정 마무리)는 uvicorn의 종료 과정이 끝낸 뒤 여기로 온다
    except Exception as error:  # noqa: BLE001
        traceback.print_exc()
        return _fail(_cannot_start(error, started=server.started), interactive)
    if not server.started:
        # uvicorn은 시작에 실패해도 예외 없이 돌아올 수 있다(예: 수명 주기 오류). 그때는 실패로 끝낸다.
        return _fail(_cannot_start(None, started=False), interactive)
    return 0


def _cannot_start(error: BaseException | None, started: bool = False) -> str:
    """시작 중이나 실행 중에 난 오류를 한국어 문장으로 만든다. 이유를 찾을 수 있게 traceback은 따로 남긴다."""
    if error is None:
        return "perfmanager를 켜지 못했습니다.\n이유: 서버가 시작을 끝내지 못하고 멈췄습니다. 위에 나온 오류를 확인하세요."
    if started:
        return f"perfmanager가 실행 중 오류로 멈췄습니다.\n이유: {error}"
    return f"perfmanager를 켜지 못했습니다.\n이유: {error}"
