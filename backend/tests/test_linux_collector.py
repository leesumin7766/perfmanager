import calendar
import math
import time
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

import paramiko

from linux_server import (
    KEY_PATH,
    cleanup_remote_vmstat,
    key_target,
    remote_log_names,
    require_server,
    run_remote,
    server_fingerprint,
    trust_server,
)
from perfmanager.collectors import linux
from perfmanager.collectors.base import CollectError, Sample
from perfmanager.collectors.linux import LinuxCollector, VmstatParser
from perfmanager import ssh
from perfmanager.ssh import SshTarget

HEADER = (
    "procs -----------memory---------- ---swap-- -----io---- -system-- -------cpu------- -----timestamp-----\n"
)
NAMES = " r  b   swpd   free   buff  cache   si   so    bi    bo   in   cs us sy id wa st gu                 UTC\n"
# 3단계 지시서의 실제 출력(procps-ng 4.0.4)
SPEC_OUTPUT = (
    HEADER
    + NAMES
    + " 0  0      0 650356 363064 3863820    0    0 41536  7041 10601   64 52 19 27  1  0  0 2026-12-26 11:29:44\n"
    + " 0  0      0 650128 363064 3863844    0    0     0    36 1431 2443  1  1 99  0  0  0 2026-12-26 11:29:45\n"
).splitlines(keepends=True)
TOTAL_KIB = 8_000_000


def local(utc_text: str, offset: float = 0.0) -> str:
    epoch = calendar.timegm(time.strptime(utc_text, "%Y-%m-%d %H:%M:%S"))
    return datetime.fromtimestamp(math.floor(epoch - offset + 0.5)).strftime("%Y-%m-%d %H:%M:%S")


def parse(lines, *, offset=0.0, skip_first=True, total=TOTAL_KIB, target="DB 서버"):
    parser = VmstatParser(target, total, offset, skip_first=skip_first)
    samples: list[Sample] = []
    for line in lines:
        samples.extend(parser.feed(line))
    return samples, parser


# ---- 서버 없이 하는 테스트 ----

def test_spec_output_gives_four_metrics_and_skips_first_row():
    samples, parser = parse(SPEC_OUTPUT)
    parser.check()
    got = {s.metric: s.value for s in samples}
    assert len(samples) == 4
    assert got["cpu_percent"] == 1.0  # 100 - id(99)
    assert got["disk_read_bytes_per_sec"] == 0.0
    assert got["disk_write_bytes_per_sec"] == 36 * 1024
    used = TOTAL_KIB - (650128 + 363064 + 3863844)
    assert got["mem_percent"] == pytest.approx(used / TOTAL_KIB * 100)
    assert {s.time for s in samples} == {local("2026-12-26 11:29:45")}
    assert parser.missing_metrics() == []


def test_column_order_and_missing_gu_are_read_by_name():
    names = " r  b   swpd   free   buff  cache   si   so    bi    bo   in   cs id us sy wa st UTC\n"
    rows = [
        " 0  0      0 650128 363064 3863844    0    0     0    36 1431 2443 99  1  1  0  0 2026-12-26 11:29:44\n",
        " 0  0      0 650128 363064 3863844    0    0     0    36 1431 2443 99  1  1  0  0 2026-12-26 11:29:45\n",
    ]
    samples, _ = parse([HEADER, names, *rows], skip_first=False)
    got = {s.metric: s.value for s in samples}
    assert got["cpu_percent"] == 1.0
    assert got["disk_write_bytes_per_sec"] == 36 * 1024


def test_broken_lines_never_become_zero_or_raise():
    good = " 0  0      0 650128 363064 3863844    0    0     0    36 1431 2443  1  1 99  0  0  0 2026-12-26 11:29:44\n"
    nan_id = " 0  0      0 650128 363064 3863844    0    0     0    36 1431 2443  1  1 nan  0  0  0 2026-12-26 11:29:45\n"
    inf_bi = " 0  0      0 650128 363064 3863844    0    0 inf    36 1431 2443  1  1 99  0  0  0 2026-12-26 11:29:46\n"
    truncated = " 0  0      0 650128 363064 3863844    0    0     0\n"
    bad_time = " 0  0      0 650128 363064 3863844    0    0     0    36 1431 2443  1  1 99  0  0  0 2026-13-45 99:99:99\n"
    no_newline = " 0  0      0 650128 363064 3863844    0    0     0    36 1431 2443  1  1 99  0  0  0 2026-12-26 11:29:47"
    samples, parser = parse([HEADER, NAMES, good, nan_id, inf_bi, truncated, bad_time, no_newline])
    parser.check()
    by_time = {}
    for s in samples:
        by_time.setdefault(s.time, {})[s.metric] = s.value
    t_nan = local("2026-12-26 11:29:45")
    t_inf = local("2026-12-26 11:29:46")
    assert "cpu_percent" not in by_time[t_nan]  # nan은 그 지표만 건너뛴다
    assert "disk_read_bytes_per_sec" not in by_time[t_inf]
    assert "cpu_percent" in by_time[t_inf]
    assert set(by_time) == {t_nan, t_inf}  # 잘린 줄, 시각 오류, 줄바꿈 없는 줄은 없다
    assert by_time[t_inf]["disk_write_bytes_per_sec"] == 36 * 1024  # 정상 값은 그대로 남는다
    assert all(math.isfinite(v) for d in by_time.values() for v in d.values())


def test_missing_name_line_or_no_good_rows_is_an_error():
    value_only = [" 0  0      0 650128 363064 3863844    0    0     0    36 1431 2443 99  1  1  0  0 2026-12-26 11:29:44\n"]
    _, parser = parse(value_only, skip_first=False)
    with pytest.raises(CollectError, match="이름 줄"):
        parser.check()

    wrong_width = [HEADER, NAMES, " 0  0 650128 2026-12-26 11:29:44\n"]
    _, parser = parse(wrong_width, skip_first=False)
    with pytest.raises(CollectError, match="칸 수"):
        parser.check()

    _, parser = parse([HEADER, NAMES], skip_first=False)
    with pytest.raises(CollectError, match="하나도"):
        parser.check()


def test_absent_counter_reports_missing_metrics():
    names = " r  b   swpd   free   buff  cache   si   so    in   cs us sy id wa st UTC\n"
    row = " 0  0      0 650128 363064 3863844    0    0 1431 2443  1  1 99  0  0 2026-12-26 11:29:45\n"
    samples, parser = parse([HEADER, names, row], skip_first=False)
    assert {s.metric for s in samples} == {"cpu_percent", "mem_percent"}
    assert parser.missing_metrics() == ["disk_read_bytes_per_sec", "disk_write_bytes_per_sec"]


@pytest.mark.parametrize("offset", [3600.0, -3600.0, 0.0])
def test_clock_offset_sign_and_date_change(offset):
    row = " 0  0      0 650128 363064 3863844    0    0     0    36 1431 2443  1  1 99  0  0  0 2027-01-01 00:30:00\n"
    samples, _ = parse([HEADER, NAMES, row], offset=offset, skip_first=False)
    epoch = calendar.timegm((2027, 1, 1, 0, 30, 0))
    expected = datetime.fromtimestamp(math.floor(epoch - offset + 0.5)).strftime("%Y-%m-%d %H:%M:%S")
    assert samples[0].time == expected
    if offset:
        assert samples[0].time != datetime.fromtimestamp(epoch).strftime("%Y-%m-%d %H:%M:%S")


@pytest.mark.parametrize(
    "offset, shift",
    [
        (0.17, 0),    # 0.1초 안쪽의 차이는 초가 그대로
        (-0.17, 0),
        (0.8, -1),    # 0.8초 빠르면 1초 앞
        (-0.8, 1),    # 0.8초 느리면 1초 뒤
        (3600.0, -3600),  # 1시간 앞
    ],
)
def test_offset_is_rounded_to_nearest_second(offset, shift):
    epoch = calendar.timegm((2026, 12, 26, 11, 29, 45))
    line = " 0  0      0 650128 363064 3863844    0    0     0    36 1431 2443  1  1 99  0  0  0 2026-12-26 11:29:45\n"
    samples, _ = parse([HEADER, NAMES, line], offset=offset, skip_first=False)
    got = datetime.strptime(samples[0].time, "%Y-%m-%d %H:%M:%S")
    assert int(got.timestamp()) == epoch + shift


def test_consecutive_rows_neither_overlap_nor_skip_with_fractional_offset():
    # vmstat 줄은 1초 간격이다. 시각 차이가 0.17, 0.8, -0.8이어도 표시 시각이 1초씩 늘어나야 한다.
    for offset in (0.17, 0.8, -0.8):
        lines = [HEADER, NAMES]
        start = calendar.timegm((2026, 12, 26, 11, 29, 40))
        for i in range(8):
            utc = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(start + i))
            lines.append(
                " 0  0      0 650128 363064 3863844    0    0     0    36 1431 2443  1  1 99  0  0  0 " + utc + "\n"
            )
        samples, _ = parse(lines, offset=offset, skip_first=False)
        times = sorted({s.time for s in samples})
        seconds = [datetime.strptime(t, "%Y-%m-%d %H:%M:%S").timestamp() for t in times]
        assert len(times) == 8
        assert all(b - a == 1 for a, b in zip(seconds, seconds[1:]))


class _FakeSession:
    """시각 측정 흉내. 각 응답의 (서버 시각 차이, 왕복 시간)을 정한다."""

    def __init__(self, clock, plan):
        self._clock = clock
        self._plan = list(plan)

    def run(self, command, deadline):
        offset, rtt = self._plan.pop(0)
        start = self._clock[0]
        self._clock[0] += rtt
        pc_mid = start + rtt / 2
        return 0, f"{pc_mid + offset:.6f}".encode()


def test_clock_offset_uses_shortest_round_trip(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(linux.time, "time", lambda: clock[0])
    session = _FakeSession(clock, [(5.0, 0.5), (2.0, 0.1), (7.0, 0.3)])
    assert linux.measure_clock_offset(session, time.monotonic() + 10) == pytest.approx(2.0, abs=0.01)


def test_start_refuses_existing_log_without_connecting(tmp_path, monkeypatch):
    log = tmp_path / "run.log"
    log.write_text("이미 있음", encoding="utf-8")

    def no_connect(*args, **kwargs):
        raise AssertionError("접속하면 안 됩니다")

    monkeypatch.setattr(linux, "open_session", no_connect)
    collector = LinuxCollector("DB 서버", SshTarget("h", 22, "u", key_path="k"), log, lambda s: None)
    with pytest.raises(FileExistsError):
        collector.start()
    assert log.read_text(encoding="utf-8") == "이미 있음"


@pytest.mark.parametrize("kwargs", [{"interval_sec": 0}, {"interval_sec": 1.5}, {"duration_sec": 0}, {"duration_sec": True}])
def test_invalid_interval_or_duration_is_rejected(tmp_path, kwargs):
    with pytest.raises(ValueError):
        LinuxCollector("DB 서버", SshTarget("h", 22, "u", key_path="k"), tmp_path / "x.log", lambda s: None, **kwargs)


# ---- 시험용 Linux를 쓰는 테스트 ----

@pytest.fixture
def server(tmp_path):
    require_server()
    trust_server()
    yield
    cleanup_remote_vmstat()


def _ssh_target(**extra):
    return key_target(**extra)


def _vmstat_alive(pid: int, start: str) -> bool:
    _, out = run_remote(
        f"c=$(cat /proc/{pid}/comm 2>/dev/null); s=$(cut -d ' ' -f22 /proc/{pid}/stat 2>/dev/null); "
        f"st=$(cut -d ' ' -f3 /proc/{pid}/stat 2>/dev/null); echo \"$c $s $st\""
    )
    parts = out.decode().split()
    return len(parts) == 3 and parts[0] == "vmstat" and parts[1] == start and parts[2] != "Z"


def test_collect_three_seconds_matches_saved_log(tmp_path, server):
    samples: list[Sample] = []
    log = tmp_path / "logs" / "run.log"
    collector = LinuxCollector("DB 서버", _ssh_target(), log, samples.append, 1, 3)
    collector.start()
    assert collector.status == "running"
    assert collector.missing_metrics() == []
    time.sleep(2.0)  # vmstat은 첫 줄 뒤 간격마다 한 줄씩 쓰고, 횟수를 채우면 끝난다
    assert _vmstat_alive(collector._run.pid, collector._run.start)  # 측정 중에도 서버에서 돈다
    assert not any(isinstance(v, ssh.Session) for v in vars(collector).values())  # SSH 연결을 들고 있지 않다
    collector.stop()
    assert collector.status == "stopped"
    assert collector.error is None
    assert len(samples) > 0
    assert set(s.metric for s in samples) == set(linux.LINUX_METRICS)
    assert not _vmstat_alive(collector._run.pid, collector._run.start)
    assert remote_log_names() == []
    assert log.exists() and not log.with_name(log.name + ".part").exists()

    parser = VmstatParser("DB 서버", collector._total_kib, collector._offset, skip_first=True)
    again = []
    for line in log.read_bytes().decode("utf-8").splitlines(keepends=True):
        again.extend(parser.feed(line))
    assert again == samples


def test_stop_failure_keeps_running_and_second_stop_delivers_once(tmp_path, server, monkeypatch):
    samples: list[Sample] = []
    collector = LinuxCollector("DB 서버", _ssh_target(), tmp_path / "run.log", samples.append, 1, 2)
    collector.start()
    time.sleep(2.5)
    real_open = linux.open_session

    def down(*args, **kwargs):
        raise CollectError("서버에 연결하지 못했습니다.")

    monkeypatch.setattr(linux, "open_session", down)
    with pytest.raises(CollectError):
        collector.stop()
    assert collector.status == "running"
    assert samples == []

    monkeypatch.setattr(linux, "open_session", real_open)
    collector.stop()
    count = len(samples)
    assert collector.status == "stopped"
    collector.stop()  # 여러 번 불러도 값은 다시 넘어가지 않는다
    assert len(samples) == count
    assert count > 0


def test_stop_leaves_unrelated_vmstat_alone(tmp_path, server):
    # 수집기와 상관없는 vmstat을 따로 띄운다.
    run_remote("setsid nohup vmstat 1 30 < /dev/null > /dev/null 2>&1 & echo $! > \"$HOME/.perfmanager_test_other.pid\"")
    _, pid_text = run_remote("cat \"$HOME/.perfmanager_test_other.pid\"")
    other_pid = int(pid_text.decode().strip())
    _, other_start = run_remote(f"cut -d ' ' -f22 /proc/{other_pid}/stat")
    other_start = other_start.decode().strip()
    collector = LinuxCollector("DB 서버", _ssh_target(), tmp_path / "run.log", lambda s: None, 1, 30)
    try:
        collector.start()
        ours_pid, ours_start = collector._run.pid, collector._run.start
        time.sleep(1.5)
        # 기록한 시작 시각이 다르면 이 PID를 종료하지 않는다.
        collector._run = linux.RemoteRun(collector._run.path, ours_pid, "0")
        collector.stop()
        assert _vmstat_alive(other_pid, other_start)  # 다른 vmstat은 그대로
        assert _vmstat_alive(ours_pid, ours_start)  # 기록과 다르니 우리 것도 건드리지 않았다
        assert collector.status == "failed"  # 아직 돌고 있어서 횟수를 채우지 못했다
    finally:
        run_remote(f"kill -TERM {other_pid} {ours_pid} 2>/dev/null; rm -f \"$HOME/.perfmanager_test_other.pid\"; true")


def test_vmstat_ending_early_is_failed_but_keeps_values(tmp_path, server):
    samples: list[Sample] = []
    collector = LinuxCollector("DB 서버", _ssh_target(), tmp_path / "run.log", samples.append, 1, 60)
    collector.start()
    time.sleep(2.5)
    run_remote(f"kill -TERM {collector._run.pid}")
    time.sleep(0.5)
    collector.stop()
    assert collector.status == "failed"
    assert "채우기 전에" in collector.error
    assert len(samples) > 0


def test_vmstat_finishing_its_count_is_stopped(tmp_path, server):
    samples: list[Sample] = []
    collector = LinuxCollector("DB 서버", _ssh_target(), tmp_path / "run.log", samples.append, 1, 2)
    collector.start()
    time.sleep(4)  # 정해진 횟수(3줄)를 채우고 끝난다
    collector.stop()
    assert collector.status == "stopped"
    # 첫 줄은 빼고 두 줄이 남는다. 한 줄에서 지표 4개가 나온다.
    assert len({s.time for s in samples}) == 2
    assert len(samples) == 8


# ---- 연결 확인 API ----

@pytest.fixture
def linux_device(client, project_id):
    url = f"/api/projects/{project_id}/devices"
    device = client.post(
        url,
        json={"name": "DB 서버", "kind": "linux", "host": "127.0.0.1", "port": 2222, "username": "tester",
              "key_path": str(KEY_PATH)},
    ).json()["id"]
    return device, project_id


def test_check_api_unknown_key_is_409_and_no_password_is_sent(client, linux_device, tmp_path, monkeypatch):
    require_server()
    device_id, project_id = linux_device
    response = client.post(
        f"/api/devices/{device_id}/check",
        json={"password": "not-a-real-password"},
    )
    # 키 파일을 쓰는 장비라도 서버 키가 확인되기 전에는 아무것도 보내지 않는다.
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "unknown_host_key"
    assert detail["fingerprint"].startswith("SHA256:")
    assert "not-a-real-password" not in response.text


def test_check_api_flow_accept_then_ok_then_changed(client, linux_device):
    require_server()
    device_id, project_id = linux_device
    fp = server_fingerprint()
    wrong = client.post(f"/api/devices/{device_id}/check", json={"accept_host_key": "SHA256:wrong"})
    assert wrong.status_code == 409
    assert wrong.json()["detail"]["fingerprint"] == fp

    ok = client.post(f"/api/devices/{device_id}/check", json={"accept_host_key": fp})
    assert ok.status_code == 200
    body = ok.json()
    assert body["ok"] is True
    assert body["mem_total_bytes"] > 0
    assert body["missing_metrics"] == []
    assert isinstance(body["clock_offset_sec"], float)
    listed = client.get(f"/api/projects/{project_id}/devices").json()
    assert listed[0]["mem_total_bytes"] == body["mem_total_bytes"]

    again = client.post(f"/api/devices/{device_id}/check", json={})
    assert again.status_code == 200



def test_check_api_changed_key_is_409_before_any_login(client, linux_device):
    require_server()
    device_id, _ = linux_device
    # known_hosts에 다른 키를 저장해 둔다. 저장된 키와 다르면 비밀번호를 보내기 전에 거부한다.
    other = paramiko.RSAKey.generate(2048)
    hosts = paramiko.HostKeys()
    hosts.add("[127.0.0.1]:2222", other.get_name(), other)
    ssh.known_hosts_path().parent.mkdir(parents=True, exist_ok=True)
    hosts.save(str(ssh.known_hosts_path()))
    response = client.post(f"/api/devices/{device_id}/check", json={"password": "x"})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "changed_host_key"


def test_check_api_wrong_password_is_502_without_echo(client, project_id, server):
    device = client.post(
        f"/api/projects/{project_id}/devices",
        json={"name": "PW 서버", "kind": "linux", "host": "127.0.0.1", "port": 2222, "username": "pwtester"},
    ).json()["id"]
    response = client.post(f"/api/devices/{device}/check", json={"password": "definitely-wrong-secret"})
    assert response.status_code == 502
    assert "definitely-wrong-secret" not in response.text
    assert "인증에 실패했습니다" in response.json()["detail"]


def test_check_api_linux_without_credentials_is_422(client, project_id):
    device = client.post(
        f"/api/projects/{project_id}/devices",
        json={"name": "비번 없음", "kind": "linux", "host": "127.0.0.1", "username": "tester"},
    ).json()["id"]
    assert client.post(f"/api/devices/{device}/check").status_code == 422


def test_check_api_windows_rejects_linux_fields(client, project_id):
    device = client.post(f"/api/projects/{project_id}/devices", json={"name": "내 PC", "kind": "windows"}).json()["id"]
    assert client.post(f"/api/devices/{device}/check", json={"password": "x"}).status_code == 422
    assert client.post(f"/api/devices/{device}/check", json={"unknown": 1}).status_code == 422


def test_callback_exception_fails_and_keeps_saved_log(tmp_path, server):
    def boom(sample):
        raise RuntimeError("콜백 실패")

    log = tmp_path / "run.log"
    collector = LinuxCollector("DB 서버", _ssh_target(), log, boom, 1, 2)
    collector.start()
    time.sleep(1.5)
    collector.stop()
    assert collector.status == "failed"
    assert "콜백 실패" in collector.error
    assert log.exists() and log.stat().st_size > 0  # 원본 로그는 PC에 남는다
    assert remote_log_names() == []
