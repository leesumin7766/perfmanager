"""시험용 Linux(127.0.0.1:2222) 테스트 도우미. 비밀번호와 키 내용은 출력하지 않는다."""

import socket
import time
from pathlib import Path

import pytest

from perfmanager.collectors.linux import REMOTE_LOG_RE
from perfmanager.config import PROJECT_ROOT
from perfmanager.ssh import HostKeyError, SshTarget, known_hosts_path, open_session

HOST = "127.0.0.1"
PORT = 2222
KEY_PATH = PROJECT_ROOT / "data" / "test-linux" / "id_ed25519"
PASSWORD_FILE = PROJECT_ROOT / "data" / "test-linux" / "password"


def _reachable() -> bool:
    try:
        with socket.create_connection((HOST, PORT), timeout=1):
            return True
    except OSError:
        return False


def require_server() -> None:
    if not _reachable():
        pytest.skip(f"시험용 Linux({HOST}:{PORT})에 접속할 수 없어 건너뜁니다.")
    if not KEY_PATH.exists() or not PASSWORD_FILE.exists():
        pytest.skip("data/test-linux의 키나 비밀번호 파일이 없어 건너뜁니다.")


def password() -> str:
    return PASSWORD_FILE.read_text(encoding="utf-8").strip()


def key_target(**extra) -> SshTarget:
    return SshTarget(HOST, PORT, "tester", key_path=str(KEY_PATH), **extra)


def password_target(**extra) -> SshTarget:
    return SshTarget(HOST, PORT, "pwtester", password=password(), **extra)


def server_fingerprint() -> str:
    """처음 보는 서버처럼 확인해서 지문만 얻는다. known_hosts에는 저장하지 않는다."""
    try:
        open_session(key_target(), time.monotonic() + 30, known_hosts_path())
    except HostKeyError as error:
        return error.fingerprint
    raise AssertionError("known_hosts가 이미 있어 지문을 얻을 수 없습니다.")


def trust_server() -> None:
    """이 테스트의 known_hosts에 서버 키를 저장한다."""
    fp = server_fingerprint()
    open_session(key_target(accept_host_key=fp), time.monotonic() + 30, known_hosts_path()).close()


def run_remote(command: str) -> tuple[int, bytes]:
    session = open_session(key_target(), time.monotonic() + 30, known_hosts_path())
    try:
        return session.run(command, time.monotonic() + 30)
    finally:
        session.close()


def remote_log_names() -> list[str]:
    _, out = run_remote('ls -1 "$HOME/.perfmanager" 2>/dev/null || true')
    return [name for name in out.decode().split() if name]


def cleanup_remote_vmstat() -> None:
    """이 테스트가 남긴 vmstat과 로그를 정리한다. 다른 vmstat은 건드리지 않는다."""
    _, out = run_remote('ls -1 "$HOME/.perfmanager" 2>/dev/null || true')
    for name in out.decode().split():
        path = f"$HOME/.perfmanager/{name}"
        if name.startswith("vmstat-") and name.endswith(".log"):
            run_remote(f'rm -f -- "{path}"')
