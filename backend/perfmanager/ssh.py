"""SSH 접속, 서버 키 확인, 명령 실행.

비밀번호와 키 내용은 메모리에만 두고, 로그나 오류 문구에 넣지 않는다.
서버 키가 확인되기 전에는 비밀번호를 보내지 않는다.
"""

import base64
import hashlib
import shlex
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import paramiko

from .collectors.base import CollectError
from .config import data_dir

KEEPALIVE_SEC = 15  # 측정 중 연결을 확인하는 간격(초)
FOLLOW_OPEN_SEC = 60  # 측정 명령의 채널을 여는 제한 시간
FOLLOW_SILENCE_SEC = 60.0  # 이 시간 동안 데이터가 없으면 끊긴 것으로 본다(측정 간격에 더해 쓴다)


class ConnectStepError(CollectError):
    """연결 단계의 실패(주소, 연결, 서버 키, 인증, 키 파일). 측정 시작에서는 '연결 안 됨'으로 센다.
    이 예외 종류로 구분하므로 오류 문장으로 구분하지 않는다."""


class HostKeyError(ConnectStepError):
    """서버 키를 확인하지 못했다. code와 fingerprint로 화면에 지문을 보여 준다."""

    def __init__(self, code: str, message: str, fingerprint: str | None = None):
        super().__init__(message)
        self.code = code
        self.fingerprint = fingerprint


@dataclass(frozen=True)
class SshTarget:
    host: str
    port: int
    username: str
    key_path: str | None = None
    # 키가 없으면 로그인 비밀번호, 키가 있으면 키의 암호로 쓴다. 출력에 나오지 않게 숨긴다.
    password: str | None = field(default=None, repr=False)
    accept_host_key: str | None = field(default=None, repr=False)


def known_hosts_path() -> Path:
    return data_dir() / "known_hosts"


def fingerprint(key: paramiko.PKey) -> str:
    # OpenSSH의 SHA256 지문과 같은 형식이다.
    digest = hashlib.sha256(key.asbytes()).digest()
    return "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")


def hostkey_name(host: str, port: int) -> str:
    return host if port == 22 else f"[{host}]:{port}"


def remaining(deadline: float) -> float:
    left = deadline - time.monotonic()
    if left <= 0:
        raise CollectError("제한 시간을 넘었습니다.")
    return left


class ConnectionLost(CollectError):
    """SSH 연결이 도중에 끊겼다."""


_NET_ERRORS = (paramiko.SSHException, OSError, EOFError)


def _lost(deadline: float | None = None) -> ConnectionLost:
    """연결이 끊겼다는 오류. 제한 시간이 이미 지났으면 서버가 제한 시간 안에 답하지 않은 것이므로 그렇게 알린다.
    예외 종류는 언제나 ConnectionLost다(측정 시작과 종료의 재시도와 정리가 이 종류로 갈린다)."""
    if deadline is not None and time.monotonic() >= deadline:
        return ConnectionLost("서버 응답이 제한 시간을 넘었습니다.")
    return ConnectionLost("서버와의 연결이 끊겼습니다.")


def _auth_lost(deadline: float) -> CollectError:
    """인증 중 연결 오류. 제한 시간이 지났으면 그 사실을 알린다. 예외 종류는 CollectError 그대로다."""
    if time.monotonic() >= deadline:
        return CollectError("서버 응답이 제한 시간을 넘었습니다.")
    return CollectError("인증 과정에서 연결이 끊겼습니다.")


def _pump(channel) -> tuple[bytes, bool]:
    """읽을 수 있는 만큼 읽는다. (표준 출력 데이터, 무언가 읽었는지)."""
    data = b""
    moved = False
    if channel.recv_ready():
        data = channel.recv(65536)
        moved = True
    if channel.recv_stderr_ready():
        channel.recv_stderr(65536)  # 오류 내용은 저장하지 않는다
        moved = True
    return data, moved


def _wrap(command: str, raw: bool) -> str:
    return command if raw else "sh -c " + shlex.quote(command)


class Session:
    """인증된 SSH 연결. 명령마다 제한 시간을 둔다.

    연결 쪽 오류는 ConnectionLost(CollectError)로 바꾼다. write 콜백의 오류는 그대로 올린다.
    """

    def __init__(self, transport: paramiko.Transport):
        self._transport = transport

    def run(self, command: str, deadline: float) -> tuple[int, bytes]:
        """sh로 명령을 실행하고 (종료 코드, 표준 출력)을 돌려준다."""
        chunks: list[bytes] = []
        status = self.stream(command, deadline, chunks.append)
        return status, b"".join(chunks)

    def run_raw(self, command: str, deadline: float) -> tuple[int, bytes]:
        """sh로 감싸지 않고 명령을 그대로 실행한다(Windows의 cmd나 PowerShell용). (종료 코드, 표준 출력)."""
        chunks: list[bytes] = []
        status = self.stream(command, deadline, chunks.append, raw=True)
        return status, b"".join(chunks)

    def follow(self, command: str, on_data: Callable[[bytes], None], stop_event: threading.Event,
               raw: bool = False, silence_sec: float = FOLLOW_SILENCE_SEC) -> int:
        """명령이 끝날 때까지 표준 출력을 받는 대로 on_data에 넘긴다. 전체 제한 시간은 없다.
        stop_event가 서면 채널을 닫고 -1을 돌려준다. 연결이 끊기거나 silence_sec 동안 아무 데이터도 없으면 ConnectionLost다.
        raw가 아니면 sh -c로 감싼다."""
        try:
            channel = self._transport.open_session(timeout=FOLLOW_OPEN_SEC)
        except _NET_ERRORS:
            raise _lost() from None
        try:
            try:
                channel.exec_command(_wrap(command, raw))
            except _NET_ERRORS:
                raise _lost() from None
            last_data = time.monotonic()
            while True:
                if stop_event.is_set():
                    return -1
                try:
                    data, moved = _pump(channel)
                    finished = not moved and channel.exit_status_ready() and (channel.eof_received or channel.closed)
                    alive = self._transport.is_active()
                except _NET_ERRORS:
                    raise _lost() from None
                if not alive:
                    raise _lost()
                if data:
                    last_data = time.monotonic()
                    on_data(data)
                if finished:
                    break
                if time.monotonic() - last_data > silence_sec:
                    raise ConnectionLost("서버가 응답하지 않아 연결이 끊긴 것으로 봅니다.")
                if not moved:
                    time.sleep(0.01)
            while True:  # 종료 신호 뒤에 남은 데이터
                try:
                    data, moved = _pump(channel)
                except _NET_ERRORS:
                    raise _lost() from None
                if not moved:
                    break
                if data:
                    on_data(data)
            try:
                return channel.recv_exit_status()
            except _NET_ERRORS:
                raise _lost() from None
        finally:
            try:
                channel.close()
            except _NET_ERRORS:
                pass

    def stream(self, command: str, deadline: float, write: Callable[[bytes], None], raw: bool = False) -> int:
        remaining(deadline)
        try:
            channel = self._transport.open_session(timeout=remaining(deadline))
        except _NET_ERRORS:
            raise _lost(deadline) from None
        try:
            return self._read(channel, command, deadline, write, raw)
        finally:
            try:
                channel.close()
            except _NET_ERRORS:
                pass

    def _read(self, channel, command, deadline, write, raw) -> int:
        try:
            channel.exec_command(_wrap(command, raw))
        except _NET_ERRORS:
            raise _lost(deadline) from None
        while True:
            remaining(deadline)
            try:
                data, moved = _pump(channel)
                finished = not moved and channel.exit_status_ready() and (channel.eof_received or channel.closed)
            except _NET_ERRORS:
                raise _lost(deadline) from None
            if data:
                write(data)
            if finished:
                break
            if not moved:
                time.sleep(0.01)
        # 종료 신호가 온 뒤에도 버퍼에 남은 데이터가 있을 수 있으니 모두 읽는다.
        while True:
            remaining(deadline)
            try:
                data, moved = _pump(channel)
            except _NET_ERRORS:
                raise _lost(deadline) from None
            if not moved:
                break
            if data:
                write(data)
        try:
            return channel.recv_exit_status()
        except _NET_ERRORS:
            raise _lost(deadline) from None

    def close(self) -> None:
        self._transport.close()


def open_session(target: SshTarget, deadline: float, known_hosts: Path | None = None) -> Session:
    known_hosts = known_hosts or known_hosts_path()
    try:
        sock = socket.create_connection((target.host, target.port), timeout=remaining(deadline))
    except socket.timeout:
        raise ConnectStepError("서버 응답이 제한 시간을 넘었습니다.") from None
    except ConnectionRefusedError:  # 주소는 닿지만 그 포트에서 듣는 곳이 없다
        raise ConnectStepError("서버가 연결을 거절했습니다. 포트를 확인하세요.") from None
    except OSError:
        raise ConnectStepError("서버에 연결하지 못했습니다.") from None
    transport = paramiko.Transport(sock)
    transport.set_keepalive(KEEPALIVE_SEC)  # 측정 중 연결이 끊겼는지 빨리 알아채려고 켠다
    try:
        transport.start_client(timeout=remaining(deadline))
        # 서버 키를 확인하기 전에는 아무 인증도 하지 않는다.
        _verify_host_key(transport.get_remote_server_key(), target, known_hosts)
        _authenticate(transport, target, deadline)
    except HostKeyError:
        transport.close()
        raise
    except CollectError as error:  # 인증, 키 파일, 제한 시간 등 연결 단계의 오류
        transport.close()
        if isinstance(error, ConnectStepError):
            raise
        raise ConnectStepError(str(error)) from None
    except (paramiko.SSHException, OSError):
        transport.close()
        raise ConnectStepError("SSH 연결을 완료하지 못했습니다.") from None
    return Session(transport)


def _verify_host_key(key: paramiko.PKey, target: SshTarget, path: Path) -> None:
    stored = paramiko.HostKeys()
    if path.exists():
        stored.load(str(path))
    name = hostkey_name(target.host, target.port)
    entries = stored.lookup(name) or {}
    actual = fingerprint(key)
    same_type = entries.get(key.get_name())
    if same_type is not None:
        if same_type.asbytes() == key.asbytes():
            return
        raise HostKeyError("changed_host_key", "저장된 서버 키와 다릅니다. 서버가 바뀌었는지 확인하세요.", actual)
    if entries:
        raise HostKeyError("changed_host_key", "저장된 서버 키와 다릅니다. 서버가 바뀌었는지 확인하세요.", actual)
    if target.accept_host_key is None:
        raise HostKeyError("unknown_host_key", "처음 접속하는 서버입니다. 지문을 확인하세요.", actual)
    if target.accept_host_key != actual:
        raise HostKeyError("unknown_host_key", "입력한 지문과 서버의 지문이 다릅니다.", actual)
    stored.add(name, key.get_name(), key)
    path.parent.mkdir(parents=True, exist_ok=True)
    stored.save(str(path))


def _authenticate(transport: paramiko.Transport, target: SshTarget, deadline: float) -> None:
    transport.auth_timeout = remaining(deadline)
    try:
        if target.key_path:
            key = _load_key(target)
            transport.auth_publickey(target.username, key)
        else:
            transport.auth_password(target.username, target.password or "")
    except paramiko.AuthenticationException:
        raise CollectError("인증에 실패했습니다. 사용자 이름, 비밀번호 또는 키를 확인하세요.") from None
    except (paramiko.SSHException, OSError):
        raise _auth_lost(deadline) from None
    if not transport.is_authenticated():
        raise CollectError("인증에 실패했습니다. 사용자 이름, 비밀번호 또는 키를 확인하세요.")


ENCRYPTED_KEY_MESSAGE = "키에 암호가 걸려 있습니다. 암호가 없는 키를 쓰세요."


def _load_key(target: SshTarget) -> paramiko.PKey:
    try:
        return paramiko.PKey.from_path(target.key_path, password=target.password)
    except paramiko.PasswordRequiredException:
        raise CollectError(ENCRYPTED_KEY_MESSAGE) from None
    except TypeError:
        # 암호 없이 암호가 걸린 키를 읽으면 cryptography가 TypeError를 낸다(paramiko 5.1). 암호가 있는데 나면 다른 실패다.
        if target.password is None:
            raise CollectError(ENCRYPTED_KEY_MESSAGE) from None
        raise CollectError("키 파일을 읽지 못했습니다.") from None
    except (paramiko.SSHException, OSError, ValueError):
        raise CollectError("키 파일을 읽지 못했습니다.") from None
