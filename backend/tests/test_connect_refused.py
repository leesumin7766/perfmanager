"""연결 거절과 응답 없음을 구분한다(사이클 24). 거절은 포트를 확인하라는 문장, 비밀번호는 문장에 나오지 않는다."""

import socket
import time

import pytest

from perfmanager.ssh import ConnectStepError, SshTarget, open_session

SECRET = "PW-SECRET-4242"


def closed_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def test_refused_port_is_reported_as_refused(tmp_path):
    target = SshTarget(host="127.0.0.1", port=closed_port(), username="user", password=SECRET)
    with pytest.raises(ConnectStepError) as info:
        open_session(target, time.monotonic() + 5, tmp_path / "known_hosts")
    assert str(info.value) == "서버가 연결을 거절했습니다. 포트를 확인하세요."
    assert SECRET not in str(info.value)
