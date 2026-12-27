"""제한 시간이 지난 뒤의 연결 오류 문구(8단계 2번). 가짜 전송 객체를 쓴다.

- 명령 실행: 제한 시간이 이미 지났으면 "서버 응답이 제한 시간을 넘었습니다.", 아니면 기존 문구.
- 인증: 제한 시간이 이미 지났으면 "서버 응답이 제한 시간을 넘었습니다.", 아니면 기존 문구.
- 예외 종류는 바뀌지 않는다: 명령 실행은 ConnectionLost, 인증은 CollectError 그대로.
"""

import time

import paramiko
import pytest

from perfmanager import ssh
from perfmanager.collectors.base import CollectError
from perfmanager.ssh import ConnectionLost, Session, SshTarget, _authenticate

TIMEOUT_TEXT = "서버 응답이 제한 시간을 넘었습니다."
LOST_TEXT = "서버와의 연결이 끊겼습니다."
AUTH_LOST_TEXT = "인증 과정에서 연결이 끊겼습니다."


def _slow_fail(seconds: float):
    """호출되면 seconds 동안 기다린 뒤 paramiko의 연결 오류를 낸다(제한 시간을 넘긴 뒤 실패하는 서버 흉내)."""
    def fail(*args, **kwargs):
        time.sleep(seconds)
        raise paramiko.SSHException("Timeout opening channel.")
    return fail


def _fail_now(*args, **kwargs):
    raise paramiko.SSHException("Timeout opening channel.")


class _Channel:
    def __init__(self, exec_command):
        self.exec_command = exec_command

    def close(self):
        pass  # Session.stream이 마지막에 채널을 닫는다


class _Transport:
    def __init__(self, open_session=None, auth_password=None):
        self._open_session = open_session
        self._auth_password = auth_password
        self.auth_timeout = None

    def open_session(self, timeout=None):
        return self._open_session(timeout=timeout)

    def auth_password(self, username, password):
        return self._auth_password(username, password)

    def is_authenticated(self):
        return False


def _channel_factory(exec_command):
    return lambda timeout=None: _Channel(exec_command)


# ---- 명령 실행 ----

def test_command_open_timeout_after_deadline_says_response_timed_out():
    transport = _Transport(open_session=lambda timeout=None: (time.sleep(0.3), _fail_now())[1])
    deadline = time.monotonic() + 0.1
    with pytest.raises(ConnectionLost) as info:
        Session(transport).run("true", deadline)
    assert type(info.value) is ConnectionLost
    assert str(info.value) == TIMEOUT_TEXT


def test_command_open_failure_before_deadline_keeps_connection_lost_text():
    transport = _Transport(open_session=_fail_now)
    with pytest.raises(ConnectionLost) as info:
        Session(transport).run("true", time.monotonic() + 30)
    assert type(info.value) is ConnectionLost
    assert str(info.value) == LOST_TEXT


def test_command_exec_failure_after_deadline_says_response_timed_out():
    channel = _Channel(_slow_fail(0.3))
    transport = _Transport(open_session=lambda timeout=None: channel)
    with pytest.raises(ConnectionLost) as info:
        Session(transport).run("true", time.monotonic() + 0.1)
    assert type(info.value) is ConnectionLost
    assert str(info.value) == TIMEOUT_TEXT


def test_command_exec_failure_before_deadline_keeps_connection_lost_text():
    channel = _Channel(_fail_now)
    transport = _Transport(open_session=lambda timeout=None: channel)
    with pytest.raises(ConnectionLost) as info:
        Session(transport).run("true", time.monotonic() + 30)
    assert type(info.value) is ConnectionLost
    assert str(info.value) == LOST_TEXT


# ---- 인증 ----

def _target():
    return SshTarget("127.0.0.1", 2222, "tester", password="비밀")


def test_auth_failure_after_deadline_says_response_timed_out():
    transport = _Transport(auth_password=_slow_fail(0.3))
    with pytest.raises(CollectError) as info:
        _authenticate(transport, _target(), time.monotonic() + 0.1)
    assert type(info.value) is CollectError
    assert str(info.value) == TIMEOUT_TEXT


def test_auth_failure_before_deadline_keeps_auth_text():
    transport = _Transport(auth_password=_fail_now)
    with pytest.raises(CollectError) as info:
        _authenticate(transport, _target(), time.monotonic() + 30)
    assert type(info.value) is CollectError
    assert str(info.value) == AUTH_LOST_TEXT


def test_messages_never_contain_the_password():
    transport = _Transport(auth_password=_fail_now)
    with pytest.raises(CollectError) as info:
        _authenticate(transport, _target(), time.monotonic() + 30)
    assert "비밀" not in str(info.value)
