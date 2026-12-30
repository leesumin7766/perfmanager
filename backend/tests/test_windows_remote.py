"""원격 Windows 수집. 단위 시험은 정보와 시각 변환을 손으로 계산한 값과 비교하고,
통합 시험은 시험용 SSH 서버(ssh_exec_server.py)에서 실제 typeperf를 돌린다.
"""

import datetime as dt
import json
import subprocess
import threading
import time

import pytest

from perfmanager.collectors.base import CollectError
from perfmanager.collectors.stream import CONNECTION_LOST_MESSAGE
from perfmanager.collectors.windows import SPECS, total_memory_bytes
from perfmanager.collectors.windows_remote import (NOT_WINDOWS, RemoteInfo, WindowsRemoteCollector, check_windows_remote,
                                                   parse_info, typeperf_command)
from perfmanager.ssh import ConnectionLost, HostKeyError, SshTarget, known_hosts_path, open_session
from ssh_exec_server import ExecServer

SIX = {spec.metric for spec in SPECS}
PASSWORD = "pw-7741"


# ---- 단위 시험 ----

INFO = {
    "names": {"238": "Processor", "6": "% Processor Time", "4": "Memory", "1382": "Available MBytes"},
    "mem": 17179869184,
    "oem": 949,
    "local": "2026-01-02 09:00:05.250",
    "utc": "2026-01-02 00:00:05.250",
}


def test_parse_info_reads_names_memory_and_clock():
    info = parse_info(json.dumps(INFO), pc_mid=1767312003.0)
    assert info.mem_total == 17179869184
    assert info.oem == 949
    assert info.tz_offset == 9 * 3600  # 지역 시각 - UTC
    # 상대 UTC(1767312005.25) - 이 PC 가운데 시각
    assert info.clock_offset == pytest.approx(2.25, abs=0.001)
    assert info.names[238] == "Processor"
    assert info.names[220] == "Disk Read Bytes/sec"  # 못 읽은 이름은 영어 이름을 쓴다


def test_parse_info_rejects_non_json_with_the_windows_sentence():
    with pytest.raises(CollectError) as error:
        parse_info("ERR 3", pc_mid=0.0)
    assert str(error.value) == NOT_WINDOWS


def test_parse_info_rejects_zero_memory():
    bad = {**INFO, "mem": 0}
    with pytest.raises(CollectError, match="전체 메모리"):
        parse_info(json.dumps(bad), pc_mid=0.0)


def test_typeperf_command_quotes_each_counter_and_sets_interval_and_count():
    names = {spec.object_index: "Obj" for spec in SPECS}
    names.update({spec.counter_index: "Cnt" for spec in SPECS})
    command = typeperf_command(names, 2, 9)
    assert command.startswith("typeperf ")
    assert command.count('"') == 2 * len(SPECS)
    assert command.endswith(" -si 2 -sc 9")


def test_remote_local_time_becomes_pc_time_with_zone_and_clock_removed():
    collector = WindowsRemoteCollector("r", SshTarget("127.0.0.1", 22, "u", password="x"), "unused.log",
                                       lambda s: None, 1)
    collector._info = RemoteInfo(INFO_NAMES := {}, 1, 949, tz_offset=9 * 3600, clock_offset=2.0)
    # 상대 지역 09:00:05 = 상대 UTC 00:00:05 → 시계 차이 2초를 빼면 00:00:03 UTC
    expected = dt.datetime.fromtimestamp(dt.datetime(2026, 1, 2, 0, 0, 3, tzinfo=dt.timezone.utc).timestamp())
    assert collector._pc_time("2026-01-02 09:00:05") == expected.strftime("%Y-%m-%d %H:%M:%S")
    assert INFO_NAMES == {}


# ---- 통합 시험: 실제 typeperf ----

@pytest.fixture(params=["cmd", "powershell"])
def exec_server(request):
    server = ExecServer(user="winuser", password=PASSWORD, shell=request.param)
    yield server
    server.close()


def _target(server, password=PASSWORD) -> SshTarget:
    return SshTarget("127.0.0.1", server.port, server.user, password=password)


def _trust(server) -> None:
    """이 시험의 known_hosts에 시험 서버 키를 저장한다(처음 보는 서버처럼 지문을 받아 수락)."""
    try:
        open_session(_target(server), time.monotonic() + 30, known_hosts_path()).close()
    except HostKeyError as error:
        open_session(SshTarget("127.0.0.1", server.port, server.user, password=PASSWORD,
                               accept_host_key=error.fingerprint),
                     time.monotonic() + 30, known_hosts_path()).close()


def count_typeperf_under(process_table: str, roots: list[int]) -> int:
    """process_table은 "pid,부모pid,이름" 줄들이다. roots(이 시험이 띄운 명령)와 그 자손 가운데
    typeperf.exe만 센다. 같은 PC의 다른 typeperf는 세지 않는다. 부모가 먼저 끝났어도 자식은 부모 번호로 찾는다."""
    children: dict[int, list[tuple[int, str]]] = {}
    for line in process_table.splitlines():
        parts = line.strip().split(",", 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
            children.setdefault(int(parts[1]), []).append((int(parts[0]), parts[2].lower()))
    seen: set[int] = set()
    stack = list(roots)
    count = 0
    while stack:
        for pid, name in children.get(stack.pop(), []):
            if pid in seen:
                continue
            seen.add(pid)
            stack.append(pid)
            if name == "typeperf.exe":
                count += 1
    return count


def _typeperf_under(roots: list[int]) -> int:
    if not roots:
        return 0
    listing = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "Get-CimInstance Win32_Process | ForEach-Object { \"$($_.ProcessId),$($_.ParentProcessId),$($_.Name)\" }"],
        capture_output=True, text=True, check=False)
    return count_typeperf_under(listing.stdout, roots)


def _alive(pid: int) -> bool:
    done = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                          capture_output=True, text=True, check=False)
    return f'"{pid}"' in done.stdout


def test_check_reads_real_counters(temp_data_dir, exec_server):
    _trust(exec_server)
    result = check_windows_remote(_target(exec_server), known_hosts_path())
    assert result.mem_total_bytes == total_memory_bytes()
    assert result.missing_metrics == []
    assert abs(result.clock_offset_sec) < 5  # 같은 PC이므로 시계 차이는 작다


def test_wrong_password_is_refused_and_the_password_is_not_in_the_error(temp_data_dir, exec_server):
    _trust(exec_server)
    with pytest.raises(CollectError) as error:
        check_windows_remote(_target(exec_server, password="wrong-9Z"), known_hosts_path())
    assert "wrong-9Z" not in str(error.value)
    assert "인증" in str(error.value)


def test_unknown_host_key_is_reported_with_fingerprint_not_connected(temp_data_dir, exec_server):
    with pytest.raises(HostKeyError) as error:
        open_session(_target(exec_server), time.monotonic() + 30, known_hosts_path())
    assert error.value.code == "unknown_host_key"
    assert error.value.fingerprint == exec_server.fingerprint


def test_collects_six_metrics_then_stops_and_leaves_no_process(temp_data_dir, exec_server, tmp_path):
    _trust(exec_server)
    before = _typeperf_under(exec_server.children)
    samples = []
    collector = WindowsRemoteCollector("원격 PC", _target(exec_server), tmp_path / "w.log",
                                       samples.append, 1, duration_sec=4, known_hosts=known_hosts_path())
    collector.start()
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and {s.metric for s in samples} < SIX:
        time.sleep(0.2)
    collector.stop()
    assert collector.status == "stopped", collector.error
    assert {s.metric for s in samples} == SIX
    assert all(s.target == "원격 PC" for s in samples)
    assert collector.missing_metrics() == []
    assert collector.clock_offset_sec is not None
    assert (tmp_path / "w.log").stat().st_size > 0  # 원본 줄은 로그에 남는다
    # 채널을 닫은 뒤 시험 서버가 프로세스 트리를 끝낸다. 15초 안에 남지 않아야 한다.
    end = time.monotonic() + 15
    while time.monotonic() < end and (_typeperf_under(exec_server.children) > before or any(_alive(p) for p in exec_server.children)):
        time.sleep(0.3)
    assert _typeperf_under(exec_server.children) <= before  # 이 시험이 남긴 typeperf는 없다
    assert not any(_alive(pid) for pid in exec_server.children)  # 명령의 프로세스도 남지 않는다


def test_connection_drop_marks_failed_and_keeps_received_values(temp_data_dir, exec_server, tmp_path):
    _trust(exec_server)
    exec_server.drop_after = 8
    samples = []
    collector = WindowsRemoteCollector("끊김", _target(exec_server), tmp_path / "d.log",
                                       samples.append, 1, duration_sec=60, known_hosts=known_hosts_path())
    collector.start()
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and collector.status == "running":
        time.sleep(0.2)
    collector.stop()
    assert collector.status == "failed"
    assert collector.error == CONNECTION_LOST_MESSAGE
    assert samples  # 끊기기 전에 받은 값은 지우지 않는다


def test_long_interval_starts_without_waiting_for_the_first_value(temp_data_dir, exec_server, tmp_path):
    """typeperf의 첫 값은 간격이 한 번 지나야 나온다. 간격이 60초여도 시작 제한 시간에 걸리지 않아야 한다."""
    _trust(exec_server)
    collector = WindowsRemoteCollector("긴 간격", _target(exec_server), tmp_path / "l.log",
                                       lambda s: None, 60, known_hosts=known_hosts_path())
    started = time.monotonic()
    collector.start()
    assert time.monotonic() - started < 40
    assert collector.status == "running"
    collector.stop()
    assert collector.status == "stopped", collector.error


def test_command_reaches_the_server_as_utf8(temp_data_dir, exec_server):
    """Windows의 OpenSSH 서버는 명령을 UTF-8로 읽는다. 한글 카운터 이름이 그대로 가야 한다."""
    _trust(exec_server)
    names = {spec.object_index: "프로세서" for spec in SPECS} | {spec.counter_index: "읽은 바이트" for spec in SPECS}
    command = typeperf_command(names, 1, 1)
    session = open_session(_target(exec_server), time.monotonic() + 30, known_hosts_path())
    try:
        session.run_raw(command, time.monotonic() + 30)
    finally:
        session.close()
    assert exec_server.commands[-1] == command


def test_silent_server_is_seen_as_lost(temp_data_dir, exec_server):
    _trust(exec_server)
    session = open_session(_target(exec_server), time.monotonic() + 30, known_hosts_path())
    try:
        with pytest.raises(ConnectionLost):
            session.follow("ping -n 20 127.0.0.1 >nul" if exec_server.shell == "cmd" else "Start-Sleep 20",
                           lambda data: None, threading.Event(), raw=True, silence_sec=1.5)
    finally:
        session.close()


# ---- 헤더가 잘못된 출력: 정해 둔 줄을 돌려주는 세션 ----

class ScriptedSession:
    """follow를 부를 때마다 정해 둔 출력을 하나씩 보낸다."""

    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.follows = 0

    def run_raw(self, command, deadline):
        return 0, (json.dumps(INFO).encode() if command.startswith("powershell") else GOOD.encode())

    def follow(self, command, on_data, stop_event, raw=False, silence_sec=60.0):
        on_data(self.outputs[self.follows].encode())
        self.follows += 1
        assert stop_event.wait(20), "멈추라는 신호가 오지 않았다"  # 실제 typeperf처럼 멈출 때까지 끝나지 않는다
        return -1

    def close(self):
        pass


COLUMNS = (r"\\PC\Processor(_Total)\% Processor Time", r"\\PC\Memory\Available MBytes")
HEADER = '"(PDH-CSV 4.0)",' + ",".join(f'"{column}"' for column in COLUMNS) + "\r\n"
GOOD = HEADER + '"01/02/2026 09:00:06.000","12.5","8192"\r\n'
BROKEN = HEADER + '"01/02/2026 09:00:06.000","12.5","8192","1"\r\n'
# typeperf가 실제로 내는 잘못된 헤더: CPU 열이 빠지고 값 줄은 온전하다
CPU_MISSING = '"(PDH-CSV 4.0)","' + COLUMNS[1] + '"\r\n' + '"01/02/2026 09:00:06.000","12.5","8192"\r\n'


@pytest.mark.parametrize("outputs, follows, status", [([BROKEN, GOOD], 2, "stopped"), ([BROKEN] * 3, 3, "failed")])
def test_broken_header_runs_the_command_again(monkeypatch, tmp_path, outputs, follows, status):
    session = ScriptedSession(outputs)
    monkeypatch.setattr("perfmanager.collectors.stream.open_session", lambda *args: session)
    samples = []
    collector = WindowsRemoteCollector("헤더", SshTarget("127.0.0.1", 22, "u", password="x"), tmp_path / "h.log",
                                       samples.append, 1)
    if status == "failed":
        with pytest.raises(CollectError, match="여러 번"):
            collector.start()
        assert not samples
    else:
        collector.start()
        collector.stop()
        assert {s.metric for s in samples} == {"cpu_percent", "mem_percent"}
    assert session.follows == follows
    assert collector.status == status


def test_header_without_the_cpu_column_uses_the_checked_header(monkeypatch, tmp_path):
    session = ScriptedSession([CPU_MISSING])
    monkeypatch.setattr("perfmanager.collectors.stream.open_session", lambda *args: session)
    samples = []
    collector = WindowsRemoteCollector("헤더", SshTarget("127.0.0.1", 22, "u", password="x"), tmp_path / "h.log",
                                       samples.append, 1)
    collector.start()
    collector.stop()
    assert session.follows == 1  # 다시 실행하지 않는다
    assert {s.metric: s.value for s in samples} == {"cpu_percent": 12.5, "mem_percent": 50.0}


def test_count_only_counts_typeperf_under_this_tests_commands():
    table = "\n".join([
        "100,1,cmd.exe",          # 이 시험이 띄운 명령
        "200,100,typeperf.exe",   # 그 자손: 센다
        "300,1,typeperf.exe",     # 관계없는 typeperf: 세지 않는다
        "400,200,conhost.exe",
        "500,100,typeperf.exe",   # 그 자손: 센다
        "600,999,typeperf.exe",   # 명령(999)은 이미 끝났지만 자식은 남았다: 센다
    ])
    assert count_typeperf_under(table, [100, 999]) == 3
    assert count_typeperf_under(table, [100]) == 2
    assert count_typeperf_under(table, []) == 0
    assert count_typeperf_under("garbage line\n300,1,typeperf.exe", [1]) == 1
