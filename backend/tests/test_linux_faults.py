"""연결이 도중에 끊기는 경우와 PC 쓰기 오류를 확인한다. 가짜 session도 쓴다."""

import builtins
import re
import time

import paramiko
import pytest

from linux_server import cleanup_remote_vmstat, key_target, remote_log_names, require_server, run_remote, trust_server
from perfmanager.collectors import linux
from perfmanager.collectors.base import CollectError
from perfmanager.collectors.linux import LinuxCollector
from perfmanager.ssh import ConnectionLost, Session, SshTarget


# ---- 가짜 연결 ----

class FakeChannel:
    """데이터가 종료 신호 뒤에야 보이는 채널. 마지막 데이터를 놓치는지 본다."""

    def __init__(self):
        self._buffer = [b"LAST"]
        self._ready_checks = 0

    def exec_command(self, command):
        pass

    def recv_ready(self):
        self._ready_checks += 1
        return self._ready_checks > 1 and bool(self._buffer)

    def recv(self, size):
        return self._buffer.pop(0)

    def recv_stderr_ready(self):
        return False

    def recv_stderr(self, size):
        return b""

    def exit_status_ready(self):
        return True

    @property
    def eof_received(self):
        return True

    @property
    def closed(self):
        return False

    def recv_exit_status(self):
        return 0

    def close(self):
        pass


class FakeTransport:
    def __init__(self, channel=None, error=None):
        self._channel = channel
        self._error = error

    def open_session(self, timeout=None):
        if self._error:
            raise self._error
        return self._channel


class FlakyChannel(FakeChannel):
    def __init__(self, recv_error=None):
        super().__init__()
        self._recv_error = recv_error

    def recv_ready(self):
        if self._recv_error:
            raise self._recv_error
        return False


class DeadSession:
    """이미 끊긴 연결 흉내."""

    def run(self, command, deadline):
        raise ConnectionLost("서버와의 연결이 끊겼습니다.")

    def stream(self, command, deadline, write):
        raise ConnectionLost("서버와의 연결이 끊겼습니다.")

    def close(self):
        pass


DEADLINE = 0.0


def _deadline():
    return time.monotonic() + 30


# ---- 1. 명령 실행 중 연결 끊김 ----

def test_session_run_turns_paramiko_error_into_korean_connection_error():
    session = Session(FakeTransport(error=paramiko.SSHException("SSH session not active")))
    with pytest.raises(ConnectionLost) as error:
        session.run("echo ok", _deadline())
    assert isinstance(error.value, CollectError)
    assert "연결이 끊겼습니다" in str(error.value)
    assert "SSHException" not in str(error.value) and "not active" not in str(error.value)


def test_socket_error_while_reading_is_connection_error():
    session = Session(FakeTransport(channel=FlakyChannel(recv_error=OSError(10054, "reset"))))
    with pytest.raises(ConnectionLost):
        session.run("echo ok", _deadline())


def test_write_callback_error_is_not_reported_as_connection_error():
    channel = FakeChannel()
    session = Session(FakeTransport(channel=channel))

    def disk_full(chunk):
        raise OSError(28, "No space left on device")

    with pytest.raises(OSError) as error:
        session.stream("cat x", _deadline(), disk_full)
    assert not isinstance(error.value, ConnectionLost)


# ---- 4. 마지막 데이터 ----

def test_stream_reads_data_that_arrives_with_the_exit_signal():
    got = []
    session = Session(FakeTransport(channel=FakeChannel()))
    assert session.stream("cat x", _deadline(), got.append) == 0
    assert got == [b"LAST"]


# ---- 서버 명령 흉내: %N 미지원, 원격 삭제 실패, PC 쓰기 실패 ----

class ScriptedSession:
    def __init__(self, replies):
        self._replies = list(replies)
        self.commands = []

    def run(self, command, deadline):
        self.commands.append(command)
        return self._replies.pop(0)

    def stream(self, command, deadline, write):
        self.commands.append(command)
        return 0

    def close(self):
        pass


def test_clock_offset_falls_back_to_whole_seconds_without_nanoseconds(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(linux.time, "time", lambda: clock[0])
    # 첫 명령의 %N 결과가 숫자가 아니면 초 단위로 바꿔 나머지도 잰다.
    session = ScriptedSession([(0, b"1000.%N")] + [(0, b"1000")] * 3)
    offset = linux.measure_clock_offset(session, time.monotonic() + 10)
    assert offset == pytest.approx(1000.0 - 1000.0, abs=1.0)
    assert session.commands[0] == "date +%s.%N"
    assert all(c == "date +%s" for c in session.commands[1:])


def test_pc_write_error_during_download_is_connection_free_collect_error(tmp_path):
    class ReplyWithData(ScriptedSession):
        def stream(self, command, deadline, write):
            write(b"data")
            return 0

    session = ReplyWithData([(0, b"")])
    with pytest.raises(CollectError) as error:
        linux.download_verified(session, "/home/tester/.perfmanager/vmstat-0123456789abcdef.log", tmp_path, _deadline())
    assert not isinstance(error.value, ConnectionLost)
    assert "PC에 로그 파일을 쓰지 못했습니다" in str(error.value)


def test_remote_removal_failure_is_reported_as_failed(tmp_path, monkeypatch):
    require_server()
    trust_server()
    try:
        samples = []
        collector = LinuxCollector("DB 서버", key_target(), tmp_path / "run.log", samples.append, 1, 60)
        collector.start()
        time.sleep(1.5)

        def refuse(session, path, deadline):
            raise CollectError("서버의 로그 파일을 지우지 못했습니다.")

        monkeypatch.setattr(linux, "remove_remote_log", refuse)
        collector.stop()
        assert collector.status == "failed"
        assert "지우지 못했습니다" in collector.error
        assert (tmp_path / "run.log").exists()  # PC에는 저장되어 있다
        assert len(samples) > 0  # 값은 그대로 넘어갔다
    finally:
        cleanup_remote_vmstat()


# ---- 2., 3. 서버를 쓰는 재현 테스트 ----

class DropAfter:
    """실제 session을 감싼다. 정해진 명령 뒤에 연결이 끊긴 것처럼 실패시킨다."""

    def __init__(self, real, *, after_calls=None, lose_marker=None, drop_after_marker=None, fail_stream=False):
        self._real = real
        self._fail_stream = fail_stream
        self._after_calls = after_calls
        self._lose_marker = lose_marker
        self._drop_after_marker = drop_after_marker
        self._calls = 0
        self._dead = False

    def _check(self, command):
        self._calls += 1
        if self._dead or (self._after_calls is not None and self._calls > self._after_calls):
            self._dead = True
            raise ConnectionLost("서버와의 연결이 끊겼습니다.")
        if self._lose_marker and self._lose_marker in command:
            self._dead = True
            self._real.run(command, _deadline())  # 서버에서는 실행됐지만 응답을 받지 못했다
            raise ConnectionLost("서버와의 연결이 끊겼습니다.")

    def run(self, command, deadline):
        self._check(command)
        result = self._real.run(command, deadline)
        if self._drop_after_marker and self._drop_after_marker in command:
            self._dead = True
        return result

    def stream(self, command, deadline, write):
        self._check(command)
        if self._fail_stream:
            raise ConnectionLost("서버와의 연결이 끊겼습니다.")
        return self._real.stream(command, deadline, write)

    def close(self):
        self._real.close()


def _install_first_session(monkeypatch, wrap):
    real_open = linux.open_session
    state = {"calls": 0}

    def factory(*args, **kwargs):
        state["calls"] += 1
        session = real_open(*args, **kwargs)
        return wrap(session, state["calls"]) if state["calls"] == 1 else session

    monkeypatch.setattr(linux, "open_session", factory)
    return real_open


def test_kill_response_lost_then_stop_again_is_stopped(tmp_path, monkeypatch):
    require_server()
    trust_server()
    try:
        samples = []
        collector = LinuxCollector("DB 서버", key_target(), tmp_path / "run.log", samples.append, 1, 60)
        collector.start()
        time.sleep(1.5)
        real_open = _install_first_session(monkeypatch, lambda s, n: DropAfter(s, lose_marker="kill -TERM"))
        with pytest.raises(ConnectionLost):
            collector.stop()
        assert collector.status == "running"
        monkeypatch.setattr(linux, "open_session", real_open)
        collector.stop()
        assert collector.status == "stopped"  # 정상 측정으로 끝난다
        assert len(samples) > 0
        assert remote_log_names() == []
    finally:
        cleanup_remote_vmstat()


def test_drop_after_kill_then_stop_again_is_stopped(tmp_path, monkeypatch):
    require_server()
    trust_server()
    try:
        samples = []
        collector = LinuxCollector("DB 서버", key_target(), tmp_path / "run.log", samples.append, 1, 60)
        collector.start()
        time.sleep(1.5)
        real_open = _install_first_session(monkeypatch, lambda s, n: DropAfter(s, drop_after_marker="kill -TERM"))
        with pytest.raises(ConnectionLost):
            collector.stop()  # kill 명령의 응답은 받았지만 그 뒤 연결이 끊긴다
        monkeypatch.setattr(linux, "open_session", real_open)
        collector.stop()
        assert collector.status == "stopped"
        assert len(samples) > 0
    finally:
        cleanup_remote_vmstat()


def test_stop_during_download_drop_keeps_running_and_retries(tmp_path, monkeypatch):
    require_server()
    trust_server()
    try:
        samples = []
        log = tmp_path / "run.log"
        collector = LinuxCollector("DB 서버", key_target(), log, samples.append, 1, 2)
        collector.start()
        time.sleep(2.5)
        real_open = _install_first_session(monkeypatch, lambda s, n: DropAfter(s, fail_stream=True))
        with pytest.raises(ConnectionLost):
            collector.stop()
        assert collector.status == "running"
        assert not log.exists() and not log.with_name(log.name + ".part").exists()
        monkeypatch.setattr(linux, "open_session", real_open)
        collector.stop()
        assert collector.status == "stopped"
        assert len(samples) > 0
    finally:
        cleanup_remote_vmstat()


def test_pc_file_error_in_stop_is_collect_error_and_retry_works(tmp_path, monkeypatch):
    require_server()
    trust_server()
    try:
        samples = []
        log = tmp_path / "run.log"
        collector = LinuxCollector("DB 서버", key_target(), log, samples.append, 1, 2)
        collector.start()
        time.sleep(2.5)
        real_open_builtin = builtins.open

        def disk_full(*args, **kwargs):
            if args and str(args[0]).endswith(".part"):
                raise OSError(28, "No space left on device")
            return real_open_builtin(*args, **kwargs)

        monkeypatch.setattr(builtins, "open", disk_full)
        with pytest.raises(CollectError) as error:
            collector.stop()
        assert "PC에 로그 파일을 쓰지 못했습니다" in str(error.value)
        assert collector.status == "running"
        assert not log.with_name(log.name + ".part").exists()
        monkeypatch.undo()
        collector.stop()
        assert collector.status == "stopped"
        assert len(samples) > 0
    finally:
        cleanup_remote_vmstat()


def test_start_cleans_up_when_connection_drops_after_launch(tmp_path, monkeypatch):
    require_server()
    trust_server()
    try:
        # 시작 명령 뒤(인증, 시각, 메모리, 실행까지 5번) 연결이 끊긴다. 새 연결은 정상이다.
        launched = []
        real_launch = linux.launch_vmstat

        def record(session, *args, **kwargs):
            result = real_launch(session, *args, **kwargs)
            launched.append(result)
            return result

        monkeypatch.setattr(linux, "launch_vmstat", record)
        _install_first_session(monkeypatch, lambda s, n: DropAfter(s, after_calls=5))
        collector = LinuxCollector("DB 서버", key_target(), tmp_path / "run.log", lambda s: None, 1, 60)
        with pytest.raises(ConnectionLost) as error:
            collector.start()
        assert "남아 있을 수 있습니다" not in str(error.value)  # 정리에 성공했다
        assert len(launched) == 1  # 이 시작에서 띄운 vmstat
        _, pid_path = launched[0]
        _, alive = run_remote(f"kill -0 {pid_path} 2>/dev/null && echo alive || echo gone")
        assert alive.strip() == b"gone"  # 우리가 띄운 vmstat은 남아 있지 않다
        assert remote_log_names() == []
        assert not (tmp_path / "run.log").exists()
    finally:
        cleanup_remote_vmstat()


def test_start_reports_leftover_pid_and_path_when_cleanup_also_fails(tmp_path, monkeypatch):
    require_server()
    trust_server()
    pid = path = None
    try:
        real_open = linux.open_session
        state = {"calls": 0}

        def factory(*args, **kwargs):
            state["calls"] += 1
            if state["calls"] == 1:
                return DropAfter(real_open(*args, **kwargs), after_calls=5)
            raise ConnectionLost("서버와의 연결이 끊겼습니다.")

        monkeypatch.setattr(linux, "open_session", factory)
        collector = LinuxCollector("DB 서버", key_target(), tmp_path / "run.log", lambda s: None, 1, 60)
        with pytest.raises(CollectError) as error:
            collector.start()
        message = str(error.value)
        assert "서버에 측정이 남아 있을 수 있습니다" in message
        match = re.search(r"PID (\d+), 로그 (\S+)", message)
        assert match, message
        pid, path = match.group(1), match.group(2)
        assert "비밀번호" not in message
    finally:
        monkeypatch.undo()
        if pid:
            run_remote(f"kill -TERM {pid} 2>/dev/null; rm -f -- {path}; true")
        cleanup_remote_vmstat()


def test_check_api_connection_drop_is_502_not_500(client, project_id, monkeypatch):
    device = client.post(
        f"/api/projects/{project_id}/devices",
        json={"name": "DB 서버", "kind": "linux", "host": "127.0.0.1", "port": 2222, "username": "tester",
              "key_path": "C:/unused/key"},
    ).json()["id"]
    monkeypatch.setattr(linux, "open_session", lambda *args, **kwargs: DeadSession())
    response = client.post(f"/api/devices/{device}/check", json={})
    assert response.status_code == 502
    assert "연결이 끊겼습니다" in response.json()["detail"]
