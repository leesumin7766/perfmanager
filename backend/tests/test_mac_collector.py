"""Mac 수집. 해석기는 손으로 계산한 값과 비교하고, 통합 시험은 시험 서버에서 스크립트를 끝까지 돌린다.
통합 시험의 명령(uname, top, vm_stat, ioreg, netstat, sysctl)은 tests/data/mac-bin의 흉내 낸 명령이다.
실제 Mac에서는 확인하지 못했다.
"""

import calendar
import datetime as dt
import os
import time
from pathlib import Path

import pytest

from perfmanager.collectors.base import CollectError
from perfmanager.collectors.mac import (EXIT_NO_PERL, MacCollector, MacParser, NOT_MAC, check_mac, mac_script,
                                        METRICS as MAC_METRICS)
from perfmanager.collectors.stream import CONNECTION_LOST_MESSAGE, local_text
from perfmanager.ssh import SshTarget, known_hosts_path, open_session, HostKeyError
from ssh_exec_server import ExecServer

MAC_BIN = Path(__file__).resolve().parent / "data" / "mac-bin"
SIX = set(MAC_METRICS)


def _utc(text: str) -> float:
    return float(calendar.timegm(dt.datetime.strptime(text, "%Y/%m/%d %H:%M:%S").timetuple()))


def _local(epoch: float) -> str:
    return local_text(epoch)


# ---- 해석기 단위 시험 ----

def test_header_sets_clock_offset_from_arrival_and_memory_total():
    parser = MacParser("맥")
    assert parser.feed("H 1767312005.000 17179869184\n", arrival=1767312003.0) == []
    assert parser.offset == pytest.approx(2.0)
    assert parser.total == 17179869184


def test_lines_before_the_header_are_ignored():
    parser = MacParser("맥")
    assert parser.feed("C 2026/01/02 00:00:05 90.0\n", arrival=0.0) == []
    assert parser.offset is None


def test_cpu_is_one_hundred_minus_idle_at_the_pc_time():
    parser = MacParser("맥")
    parser.feed("H 1767312005.000 17179869184\n", arrival=1767312003.0)
    samples = parser.feed("C 2026/01/02 00:00:05 88.5\n", arrival=0.0)
    assert len(samples) == 1
    sample = samples[0]
    assert (sample.metric, sample.target) == ("cpu_percent", "맥")
    assert sample.value == pytest.approx(11.5)
    assert sample.time == _local(_utc("2026/01/02 00:00:05") - 2.0)


def test_memory_is_used_over_total_and_disk_net_need_two_lines():
    total = 1000 * 1024 * 1024
    parser = MacParser("맥")
    parser.feed(f"H 100.000 {total}\n", arrival=98.0)  # offset 2
    first = parser.feed("M 102.000 524288000 1 100 200 1 300 400\n", arrival=0.0)
    assert [s.metric for s in first] == ["mem_percent"]
    assert first[0].value == pytest.approx(50.0)
    second = parser.feed("M 104.000 524288000 1 300 600 1 600 1000\n", arrival=0.0)
    rates = {s.metric: s.value for s in second}
    assert rates["disk_read_bytes_per_sec"] == pytest.approx(100.0)  # (300 - 100) / 2초
    assert rates["disk_write_bytes_per_sec"] == pytest.approx(200.0)  # (600 - 200) / 2초
    assert rates["net_recv_bytes_per_sec"] == pytest.approx(150.0)  # (600 - 300) / 2초
    assert rates["net_sent_bytes_per_sec"] == pytest.approx(300.0)  # (1000 - 400) / 2초


def test_counter_that_went_down_or_device_count_changed_gives_no_rate():
    parser = MacParser("맥")
    parser.feed("H 100.000 1000000\n", arrival=98.0)
    parser.feed("M 102.000 - 1 500 500 1 500 500\n", arrival=0.0)
    down = parser.feed("M 104.000 - 1 100 600 1 600 600\n", arrival=0.0)  # 읽은 합이 줄었다
    assert "disk_read_bytes_per_sec" not in {s.metric for s in down}
    changed = parser.feed("M 106.000 - 2 700 700 2 700 700\n", arrival=0.0)  # 디스크 수가 바뀌었다
    assert "disk_read_bytes_per_sec" not in {s.metric for s in changed}


def test_zero_devices_give_no_disk_values_and_unused_memory_is_not_a_value():
    parser = MacParser("맥")
    parser.feed("H 100.000 1000000\n", arrival=98.0)
    parser.feed("M 102.000 - 0 0 0 0 0 0\n", arrival=0.0)
    later = parser.feed("M 104.000 - 0 0 0 0 0 0\n", arrival=0.0)
    assert later == []  # 메모리 사용량이 - 이면 값이 없고, 장치가 0이면 디스크와 네트워크도 없다
    assert "disk_read_bytes_per_sec" in parser.missing_metrics()


def test_broken_and_unknown_lines_are_skipped():
    parser = MacParser("맥")
    parser.feed("H 100.000 1000000\n", arrival=98.0)
    assert parser.feed("C 2026/01/02 00:00:05\n", arrival=0.0) == []
    assert parser.feed("X whatever\n", arrival=0.0) == []
    assert parser.feed("M 102.000 - 1 1 1\n", arrival=0.0) == []


def test_memory_dash_in_header_is_an_error():
    parser = MacParser("맥")
    with pytest.raises(CollectError, match="전체 메모리"):
        parser.feed("H 100.000 -\n", arrival=98.0)


def test_script_placeholders_are_all_filled():
    script = mac_script(2, 5)
    assert "@I@" not in script and "@C@" not in script and "@C1@" not in script
    assert "top -l 6 -s 2 -n 0" in script
    assert script.count("exit 5") == 1  # 종료 코드 자체는 그대로다


# ---- 통합 시험: 흉내 낸 명령으로 스크립트를 끝까지 ----

@pytest.fixture
def mac_server():
    server = ExecServer(user="mac", password="pw-7741", env={"PATH": str(MAC_BIN) + os.pathsep + os.environ["PATH"]})
    yield server
    server.close()


def _target(server) -> SshTarget:
    return SshTarget("127.0.0.1", server.port, server.user, password="pw-7741")


def _trust(server) -> None:
    try:
        open_session(_target(server), time.monotonic() + 30, known_hosts_path()).close()
    except HostKeyError as error:
        open_session(SshTarget("127.0.0.1", server.port, server.user, password="pw-7741",
                               accept_host_key=error.fingerprint),
                     time.monotonic() + 30, known_hosts_path()).close()


@pytest.mark.skipif(not MAC_BIN.exists(), reason="흉내 낸 Mac 명령이 없다")
def test_check_reads_all_six_metrics_through_the_fake_mac(temp_data_dir, mac_server):
    _trust(mac_server)
    result = check_mac(_target(mac_server), known_hosts_path())
    assert result.mem_total_bytes == 17179869184
    assert result.missing_metrics == []
    assert abs(result.clock_offset_sec) < 5


@pytest.mark.skipif(not MAC_BIN.exists(), reason="흉내 낸 Mac 명령이 없다")
def test_collector_streams_six_metrics_and_stops_without_leftovers(temp_data_dir, mac_server, tmp_path):
    _trust(mac_server)
    samples = []
    collector = MacCollector("맥", _target(mac_server), tmp_path / "m.log", samples.append, 1,
                             duration_sec=4, known_hosts=known_hosts_path())
    collector.start()
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and {s.metric for s in samples} < SIX and collector.status == "running":
        time.sleep(0.2)
    collector.stop()
    assert collector.status == "stopped", collector.error
    assert {s.metric for s in samples} == SIX
    assert collector.missing_metrics() == []
    assert (tmp_path / "m.log").stat().st_size > 0
    assert collector.remote_info == {"os": "mac"}


@pytest.mark.skipif(not MAC_BIN.exists(), reason="흉내 낸 Mac 명령이 없다")
def test_not_mac_exit_is_reported_in_korean(temp_data_dir, tmp_path):
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "uname").write_text("#!/bin/sh\necho Linux\n", encoding="utf-8")
    server = ExecServer(user="mac", password="pw-7741", env={"PATH": str(fake) + os.pathsep + os.environ["PATH"]})
    try:
        _trust(server)
        with pytest.raises(CollectError) as error:
            check_mac(_target(server), known_hosts_path())
        assert str(error.value) == NOT_MAC
    finally:
        server.close()


@pytest.mark.skipif(not MAC_BIN.exists(), reason="흉내 낸 Mac 명령이 없다")
def test_missing_perl_exit_is_reported_in_korean(temp_data_dir, tmp_path):
    server = ExecServer(user="mac", password="pw-7741", env={"PATH": str(MAC_BIN)})
    try:
        _trust(server)
        with pytest.raises(CollectError) as error:
            check_mac(_target(server), known_hosts_path())
        assert "perl" in str(error.value)
        assert EXIT_NO_PERL == 4
    finally:
        server.close()


def test_connection_drop_sentence_is_the_shared_one():
    assert CONNECTION_LOST_MESSAGE == "서버와의 연결이 끊겨 이후 값을 받지 못했습니다."
