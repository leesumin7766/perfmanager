import builtins
import csv
import ctypes
import threading
from contextlib import closing
import io
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from perfmanager.routers import devices as devices_router
from perfmanager.collectors import windows
from perfmanager.collectors.base import Sample
from perfmanager.collectors.windows import (
    CollectError,
    TypeperfParser,
    WindowsCollector,
    lookup_counter_names,
)
from perfmanager.db import connect

BACKEND = Path(__file__).resolve().parents[1]
TOTAL = 16 * 1024**3  # 16 GiB
TARGET = "내 PC"
HEADER_TAIL = [
    r"\\PC\Processor(_Total)\% Processor Time",
    r"\\PC\Memory\Available MBytes",
    r"\\PC\PhysicalDisk(_Total)\Disk Read Bytes/sec",
    r"\\PC\PhysicalDisk(_Total)\Disk Write Bytes/sec",
    r"\\PC\Network Interface(Intel[R] Ethernet)\Bytes Received/sec",
    r"\\PC\Network Interface(Intel[R] Ethernet)\Bytes Sent/sec",
]
ROW = ["12/26/2026 19:57:26.670", "12.5", "8192.0", "1024.0", "2048.0", "3000.0", "500.0"]
KOREAN = {
    238: "프로세서", 6: "% 프로세서 시간", 4: "메모리", 1382: "사용 가능한 MBytes",
    234: "물리 디스크", 220: "디스크 읽기 바이트/초", 222: "디스크 쓰기 바이트/초",
    510: "네트워크 인터페이스", 264: "받은 바이트/초", 506: "보낸 바이트/초",
}


def csv_line(cells: list[str]) -> str:
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\r\n").writerow(cells)
    return buffer.getvalue()


def header(cells: list[str]) -> str:
    return csv_line(["(PDH-CSV 4.0)", *cells])


def parse_all(lines: list[str], names=None, total=TOTAL) -> tuple[list[Sample], TypeperfParser]:
    parser = TypeperfParser(TARGET, total, names)
    samples = []
    for line in lines:
        samples.extend(parser.feed(line))
    return samples, parser


def by_metric(samples: list[Sample]) -> dict[str, Sample]:
    return {s.metric: s for s in samples}


# ---- 1. 정상 출력 ----

def test_normal_output_gives_six_metrics():
    samples, parser = parse_all([
        "\r\n",
        header(HEADER_TAIL),
        csv_line(ROW),
        "명령을 완료했습니다.\r\n",
    ])
    got = by_metric(samples)
    assert len(samples) == 6
    assert got["cpu_percent"].value == 12.5
    assert got["mem_percent"].value == pytest.approx(50.0)
    assert got["disk_read_bytes_per_sec"].value == 1024.0
    assert got["disk_write_bytes_per_sec"].value == 2048.0
    assert got["net_recv_bytes_per_sec"].value == 3000.0
    assert got["net_sent_bytes_per_sec"].value == 500.0
    assert all(s.time == "2026-12-26 19:57:26" and s.target == TARGET for s in samples)
    assert parser.missing_metrics() == []


# ---- 2. 카운터 하나가 빠진 출력 ----

def test_missing_counter_does_not_shift_other_values():
    cells = [c for c in HEADER_TAIL if "Disk Write" not in c]
    row = [v for i, v in enumerate(ROW) if i != 4]
    samples, parser = parse_all([header(cells), csv_line(row)])
    got = by_metric(samples)
    assert "disk_write_bytes_per_sec" not in got
    assert got["disk_read_bytes_per_sec"].value == 1024.0
    assert got["net_recv_bytes_per_sec"].value == 3000.0
    assert got["net_sent_bytes_per_sec"].value == 500.0
    assert got["cpu_percent"].value == 12.5
    assert parser.missing_metrics() == ["disk_write_bytes_per_sec"]


# ---- 3. 한글 카운터 이름 ----

def test_korean_counter_names_are_parsed():
    korean_header = [
        r"\\PC\프로세서(_Total)\% 프로세서 시간",
        r"\\PC\메모리\사용 가능한 MBytes",
        r"\\PC\물리 디스크(_Total)\디스크 읽기 바이트/초",
        r"\\PC\물리 디스크(_Total)\디스크 쓰기 바이트/초",
        r"\\PC\네트워크 인터페이스(Intel[R] Ethernet)\받은 바이트/초",
        r"\\PC\네트워크 인터페이스(Intel[R] Ethernet)\보낸 바이트/초",
    ]
    samples, parser = parse_all(
        [header(korean_header), csv_line(ROW)], names=lookup_counter_names(lambda i: KOREAN[i])
    )
    assert len(samples) == 6
    assert by_metric(samples)["mem_percent"].value == pytest.approx(50.0)
    assert parser.missing_metrics() == []


def test_failed_name_lookup_falls_back_to_english():
    names = lookup_counter_names(lambda i: KOREAN[i] if i == 238 else None)
    assert names[238] == "프로세서"
    assert names[4] == "Memory"
    mixed_header = [r"\\PC\프로세서(_Total)\% Processor Time", *HEADER_TAIL[1:]]
    samples, _ = parse_all([header(mixed_header), csv_line(ROW)], names=names)
    assert len(samples) == 6


# ---- 4. 어댑터 여러 개 ----

def test_adapters_are_summed_and_names_with_commas_and_brackets_work():
    cells = [
        r"\\PC\Processor(_Total)\% Processor Time",
        r"\\PC\Memory\Available MBytes",
        r"\\PC\PhysicalDisk(_Total)\Disk Read Bytes/sec",
        r"\\PC\PhysicalDisk(_Total)\Disk Write Bytes/sec",
        r"\\PC\Network Interface(Intel(R) Wi-Fi 6, AX201 #2)\Bytes Received/sec",
        r"\\PC\Network Interface(Realtek PCIe GbE, #1)\Bytes Received/sec",
        r"\\PC\Network Interface(Intel(R) Wi-Fi 6, AX201 #2)\Bytes Sent/sec",
        r"\\PC\Network Interface(Realtek PCIe GbE, #1)\Bytes Sent/sec",
    ]
    base = ROW[:5]
    samples, _ = parse_all([header(cells), csv_line([*base, "100", "50", "10", "5"])])
    got = by_metric(samples)
    assert got["net_recv_bytes_per_sec"].value == 150.0
    assert got["net_sent_bytes_per_sec"].value == 15.0


def test_one_blank_adapter_drops_only_that_network_metric():
    cells = [
        r"\\PC\Processor(_Total)\% Processor Time",
        r"\\PC\Memory\Available MBytes",
        r"\\PC\PhysicalDisk(_Total)\Disk Read Bytes/sec",
        r"\\PC\PhysicalDisk(_Total)\Disk Write Bytes/sec",
        r"\\PC\Network Interface(A, #1)\Bytes Received/sec",
        r"\\PC\Network Interface(B, #2)\Bytes Received/sec",
        r"\\PC\Network Interface(A, #1)\Bytes Sent/sec",
        r"\\PC\Network Interface(B, #2)\Bytes Sent/sec",
    ]
    samples, _ = parse_all([header(cells), csv_line([*ROW[:5], "100", "", "10", "5"])])
    got = by_metric(samples)
    assert "net_recv_bytes_per_sec" not in got
    assert got["net_sent_bytes_per_sec"].value == 15.0
    assert len(samples) == 5


# ---- 5. 깨진 입력 ----

def test_bad_lines_are_skipped_without_zero_fill():
    cp949_message = "명령을 완료했습니다.\r\n".encode("cp949").decode("cp949", errors="replace")
    lines = [
        "안내 문장 전에 나오는 줄\r\n",
        "   \r\n",
        header(HEADER_TAIL),
        csv_line(["12/26/2026 19:57:27.000", "", "8192.0", "1", "2", "3", "4"]),  # 빈 값
        csv_line(["12/26/2026 19:57:28.000", "nan", "8192.0", "1", "2", "3", "4"]),
        csv_line(["12/26/2026 19:57:29.000", "inf", "8192.0", "1", "2", "3", "4"]),
        csv_line(["12/26/2026 19:57:30.000", "12.5"]),  # 잘린 줄
        csv_line(["13/45/2026 99:99:99.000", "1", "1", "1", "1", "1", "1"]),  # 시각 오류
        cp949_message,
        '"12/26/2026 19:57:31.000","1.0","8192.0","1","2","3","4\r\n',  # 따옴표가 닫히지 않음
        csv_line(ROW),
    ]
    samples, _ = parse_all(lines)
    # 빈 값·nan·inf 행은 cpu만 빠지고 나머지 5개는 남는다. 잘린 행, 시각 오류 행, 따옴표가 안 닫힌 행은 버린다.
    assert len(samples) == 3 * 5 + 6
    assert {s.time for s in samples} == {
        "2026-12-26 19:57:26", "2026-12-26 19:57:27", "2026-12-26 19:57:28", "2026-12-26 19:57:29"}
    assert [s.time for s in samples if s.metric == "cpu_percent"] == ["2026-12-26 19:57:26"]
    assert all(s.value != 0 for s in samples)


def test_missing_metric_is_reported_when_every_row_is_blank():
    samples, parser = parse_all([header(HEADER_TAIL), csv_line(["12/26/2026 19:57:26.000", "", *ROW[2:]])])
    assert "cpu_percent" not in by_metric(samples)
    assert parser.missing_metrics() == ["cpu_percent"]


@pytest.mark.parametrize("interval", [0, -1, 1.5, "1", True])
def test_invalid_interval_is_rejected(interval):
    with pytest.raises(ValueError):
        WindowsCollector(TARGET, "unused.csv", lambda s: None, interval)


# ---- 6. 연결 확인 API ----

@pytest.fixture
def windows_device(client, project_id):
    url = f"/api/projects/{project_id}/devices"
    device = client.post(url, json={"name": "내 PC", "kind": "windows"}).json()
    linux = client.post(url, json={"name": "DB 서버", "kind": "linux", "host": "192.0.2.10", "username": "t"}).json()
    return device["id"], linux["id"]


def test_check_ok_stores_memory_total(client, project_id, windows_device, monkeypatch):
    monkeypatch.setattr(devices_router, "read_once", lambda name, timeout: (TOTAL, []))
    device_id, _ = windows_device
    response = client.post(f"/api/devices/{device_id}/check")
    assert response.status_code == 200
    assert response.json() == {"ok": True, "mem_total_bytes": TOTAL, "missing_metrics": []}
    listed = client.get(f"/api/projects/{project_id}/devices").json()
    assert listed[0]["mem_total_bytes"] == TOTAL


def test_check_partial_is_200_with_missing(client, windows_device, monkeypatch):
    monkeypatch.setattr(devices_router, "read_once", lambda name, timeout: (TOTAL, ["disk_write_bytes_per_sec"]))
    device_id, _ = windows_device
    response = client.post(f"/api/devices/{device_id}/check")
    assert response.status_code == 200
    assert response.json()["missing_metrics"] == ["disk_write_bytes_per_sec"]


def test_check_failure_is_502_and_keeps_memory_total(client, windows_device, monkeypatch):
    device_id, _ = windows_device
    monkeypatch.setattr(devices_router, "read_once", lambda name, timeout: (TOTAL, []))
    assert client.post(f"/api/devices/{device_id}/check").status_code == 200

    def fail(name, timeout):
        raise CollectError("15초 안에 값을 읽지 못했습니다.")

    monkeypatch.setattr(devices_router, "read_once", fail)
    response = client.post(f"/api/devices/{device_id}/check")
    assert response.status_code == 502
    assert response.json() == {"detail": "15초 안에 값을 읽지 못했습니다."}
    with closing(connect()) as conn:
        value = conn.execute("SELECT mem_total_bytes FROM devices WHERE id = ?", (device_id,)).fetchone()[0]
    assert value == TOTAL


def test_check_linux_without_credentials_is_422_and_missing_is_404(client, windows_device):
    # Linux 연결 확인은 3단계에서 만들었다. 비밀번호와 키가 없으면 422다.
    _, linux_id = windows_device
    response = client.post(f"/api/devices/{linux_id}/check")
    assert response.status_code == 422
    assert client.post("/api/devices/999/check").status_code == 404


# ---- 실제 typeperf 테스트 ----

requires_windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows 전용 테스트")


def _alive(pid: int) -> bool:
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = ctypes.c_void_p
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    handle = k.OpenProcess(windows.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return False
    try:
        code = wintypes.DWORD()
        k.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
        k.GetExitCodeProcess.restype = wintypes.BOOL
        k.GetExitCodeProcess(handle, ctypes.byref(code))
        return code.value == 259  # STILL_ACTIVE
    finally:
        k.CloseHandle(handle)


def _wait_until(predicate, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.1)
    return predicate()


@requires_windows
def test_real_collection_matches_log(tmp_path):
    names = lookup_counter_names()
    got: list[Sample] = []
    log = tmp_path / "logs" / "run.csv"
    collector = WindowsCollector(TARGET, log, got.append, 1)
    assert collector.missing_metrics() == []  # 시작 전
    collector.start()
    # 헤더 문제로 다시 실행하면 첫 값까지 5초 넘게 걸릴 수 있다. 값이 들어올 때까지 최대 15초 기다린다.
    assert _wait_until(lambda: len(got) >= 6, 15)
    collector.stop()
    assert collector.status == "stopped"
    assert collector.missing_metrics() == []
    assert len(got) > 0
    assert {s.metric for s in got} == {"cpu_percent", "mem_percent", "disk_read_bytes_per_sec",
                                       "disk_write_bytes_per_sec", "net_recv_bytes_per_sec",
                                       "net_sent_bytes_per_sec"}

    reparsed = TypeperfParser(TARGET, windows.total_memory_bytes(), names)
    again: list[Sample] = []
    with open(log, "rb") as f:
        for raw in f:
            again.extend(reparsed.feed(raw.decode(windows.CODEPAGE, errors="replace")))
    assert again == got
    assert reparsed.missing_metrics() == []


@requires_windows
def test_stop_kills_own_process_and_is_repeatable(tmp_path):
    collector = WindowsCollector(TARGET, tmp_path / "run.csv", lambda s: None, 1)
    collector.start()
    pid = collector.pid
    time.sleep(1.5)
    collector.stop()
    assert not _alive(pid)
    collector.stop()
    assert collector.status == "stopped"
    assert collector.error is None


@requires_windows
def test_external_kill_fails_only_that_collector(tmp_path):
    victim = WindowsCollector(TARGET, tmp_path / "a.csv", lambda s: None, 1)
    other = WindowsCollector(TARGET, tmp_path / "b.csv", lambda s: None, 1)
    other.start()
    victim.start()
    time.sleep(1.5)
    subprocess.run(["taskkill", "/PID", str(victim.pid), "/F"], check=True, capture_output=True)
    assert _wait_until(lambda: victim.status != "running", 5)
    assert victim.status == "failed"
    assert "예기치 않게" in victim.error
    assert not _alive(victim.pid)
    # 다른 수집기의 typeperf는 그대로 살아 있어야 한다.
    assert other.status == "running"
    assert _alive(other.pid)
    other.stop()
    assert not _alive(other.pid)
    victim.stop()


@requires_windows
def test_callback_exception_fails_and_cleans_up(tmp_path):
    def boom(sample):
        raise RuntimeError("콜백 실패")

    collector = WindowsCollector(TARGET, tmp_path / "run.csv", boom, 1)
    collector.start()
    pid = collector.pid
    assert _wait_until(lambda: collector.status != "running", 5)
    assert collector.status == "failed"
    assert "콜백 실패" in collector.error
    assert _wait_until(lambda: not _alive(pid), 5)
    collector.stop()


class _FlakyFile:
    """write 또는 close가 디스크 가득 참(OSError 28) 오류를 내는 로그 파일 래퍼."""

    def __init__(self, real, fail_write: bool, fail_close: bool):
        self._real = real
        self._fail_write = fail_write
        self._fail_close = fail_close

    def write(self, data):
        if self._fail_write:
            raise OSError(28, "No space left on device")
        return self._real.write(data)

    def flush(self):
        self._real.flush()

    def close(self):
        self._real.close()
        if self._fail_close:
            raise OSError(28, "No space left on device")


def _flaky_open(monkeypatch, fail_write: bool, fail_close: bool) -> None:
    def factory(path, mode="r", *args, **kwargs):
        return _FlakyFile(builtins.open(path, mode, *args, **kwargs), fail_write, fail_close)

    monkeypatch.setattr(windows, "open", factory, raising=False)


@requires_windows
def test_write_and_close_failure_fails_collector_and_kills_typeperf(tmp_path, monkeypatch):
    hook_errors = []
    monkeypatch.setattr(threading, "excepthook", hook_errors.append)
    _flaky_open(monkeypatch, fail_write=True, fail_close=True)
    collector = WindowsCollector(TARGET, tmp_path / "run.csv", lambda s: None, 1)
    collector.start()
    pid = collector.pid
    assert _wait_until(lambda: collector.status != "running", 5)
    assert collector.status == "failed"
    assert "수집 중 오류" in collector.error  # 먼저 난 오류를 유지
    assert _wait_until(lambda: not _alive(pid), 5)
    assert hook_errors == []  # 스레드 밖으로 예외가 나가지 않는다
    collector.stop()  # 여러 번 불러도 예외가 없어야 한다
    assert collector.status == "failed"


@requires_windows
def test_close_failure_after_stop_fails_collector(tmp_path, monkeypatch):
    hook_errors = []
    monkeypatch.setattr(threading, "excepthook", hook_errors.append)
    _flaky_open(monkeypatch, fail_write=False, fail_close=True)
    collector = WindowsCollector(TARGET, tmp_path / "run.csv", lambda s: None, 1)
    collector.start()
    pid = collector.pid
    time.sleep(1.5)
    collector.stop()
    assert collector.status == "failed"
    assert "로그 파일을 닫지 못했습니다" in collector.error
    assert not _alive(pid)
    assert hook_errors == []


@requires_windows
def test_killing_python_process_takes_typeperf_with_it(tmp_path):
    child_code = (
        "import sys, time\n"
        "from pathlib import Path\n"
        "from perfmanager.collectors.windows import WindowsCollector\n"
        "c = WindowsCollector('내 PC', Path(sys.argv[1]), lambda s: None, 1)\n"
        "c.start()\n"
        "print(c.pid, flush=True)\n"
        "time.sleep(60)\n"
    )
    child = subprocess.Popen(
        [sys.executable, "-c", child_code, str(tmp_path / "run.csv")],
        cwd=BACKEND, stdout=subprocess.PIPE, text=True,
    )
    try:
        typeperf_pid = int(child.stdout.readline())
        time.sleep(1.5)
        assert _alive(typeperf_pid)
    finally:
        child.kill()  # 강제 종료
        child.wait()
    assert _wait_until(lambda: not _alive(typeperf_pid), 5)


def test_existing_log_is_not_overwritten_and_typeperf_not_started(tmp_path, monkeypatch):
    log = tmp_path / "run.csv"
    log.write_bytes(b"old content")
    calls = []

    def record(args):
        calls.append(args)
        raise AssertionError("typeperf를 실행하면 안 됩니다")

    monkeypatch.setattr(windows, "_launch", record)
    collector = WindowsCollector(TARGET, log, lambda s: None, 1)
    with pytest.raises(FileExistsError):
        collector.start()
    assert calls == []
    assert log.read_bytes() == b"old content"
    assert collector.status == "stopped"


# ---- 헤더와 값의 열 개수가 다를 때 다시 실행 ----

def test_header_broken_only_before_first_valid_row():
    _, parser = parse_all([header(HEADER_TAIL[:1] + HEADER_TAIL[2:]), csv_line(ROW)])
    assert parser.header_broken
    _, parser = parse_all([header(HEADER_TAIL), csv_line(ROW), csv_line(ROW[:3])])
    assert not parser.header_broken
    _, parser = parse_all([header(HEADER_TAIL[:1] + HEADER_TAIL[2:]), csv_line(ROW)[:-2]])  # 줄바꿈이 없으면 믿지 않는다
    assert not parser.header_broken


def test_missing_first_counter_name_is_restored_and_values_map_in_order():
    # typeperf가 % Processor Time 이름만 머리글에서 뺀 경우: 값 줄은 7칸 그대로이고 cpu가 맨 앞 값이다
    samples, parser = parse_all([header(HEADER_TAIL[1:]), csv_line(ROW)])
    assert not parser.header_broken
    got = by_metric(samples)
    assert got["cpu_percent"].value == 12.5
    assert got["disk_read_bytes_per_sec"].value == 1024.0
    assert got["disk_write_bytes_per_sec"].value == 2048.0
    assert got["net_recv_bytes_per_sec"].value == 3000.0
    assert got["net_sent_bytes_per_sec"].value == 500.0
    assert got["mem_percent"].value == pytest.approx((TOTAL - 8192 * 1024 * 1024) / TOTAL * 100)
    assert parser.missing_metrics() == []


def test_missing_first_counter_with_six_cell_rows_is_still_bad():
    # 머리글에서 첫 이름이 빠졌어도 값 줄이 6칸이면 열이 맞지 않는 것이므로 다시 읽는다
    _, parser = parse_all([header(HEADER_TAIL[1:]), csv_line(ROW[:-1])])
    assert parser.header_broken


def test_new_header_resets_parser_state():
    samples, parser = parse_all([
        header(HEADER_TAIL[:1] + HEADER_TAIL[2:]), csv_line(ROW), header(HEADER_TAIL), csv_line(ROW),
    ])
    assert not parser.header_broken
    assert len(samples) == 6
    assert parser.missing_metrics() == []


ROW_2 = ["12/26/2026 19:57:27.670", "20.0", "8000.0", "2000.0", "4000.0", "6000.0", "700.0"]
GOOD_HEADER = header(HEADER_TAIL)
BAD_HEADER = header(HEADER_TAIL[:1] + HEADER_TAIL[2:])  # Memory 이름이 빠진 6칸 헤더(첫 카운터가 아니므로 되돌리지 않는다)
NO_CPU_HEADER = header(HEADER_TAIL[1:])  # % Processor Time 이름만 빠진 6칸 머리글(값 줄은 7칸)

FAKE_TYPEPERF = """
import sys, time
path, mode = sys.argv[1], sys.argv[2]
with open(path, "rb") as f:
    sys.stdout.buffer.write(f.read())
sys.stdout.buffer.flush()
if mode == "sleep":
    time.sleep(60)
"""

REAL_LAUNCH = windows._launch


@pytest.fixture
def fake_typeperf(monkeypatch, tmp_path):
    """typeperf 대신 가짜 프로세스를 실행한다. 실행할 때마다 attempts의 순서대로 (출력 줄, 모드)를 쓴다."""
    (tmp_path / "fake.py").write_text(FAKE_TYPEPERF, encoding="utf-8")
    launched = []

    def install(attempts):
        def launch(args):
            lines, mode = attempts[min(len(launched), len(attempts) - 1)]
            out = tmp_path / f"attempt{len(launched) + 1}.txt"
            out.write_bytes("".join(lines).encode(windows.CODEPAGE))
            proc, job = REAL_LAUNCH([sys.executable, str(tmp_path / "fake.py"), str(out), mode])
            launched.append(proc)
            return proc, job

        monkeypatch.setattr(windows, "_launch", launch)
        return launched

    return install


@requires_windows
def test_retry_after_bad_header_collects_and_matches_log(tmp_path, fake_typeperf):
    launched = fake_typeperf([
        ([BAD_HEADER, csv_line(ROW)], "exit"),
        ([GOOD_HEADER, csv_line(ROW), csv_line(ROW_2)], "sleep"),
    ])
    got: list[Sample] = []
    log = tmp_path / "run.csv"
    collector = WindowsCollector(TARGET, log, got.append, 1)
    collector.start()
    assert _wait_until(lambda: len(got) >= 12, 10)
    collector.stop()
    assert collector.status == "stopped"
    assert collector.error is None
    assert len(launched) == 2
    assert collector.missing_metrics() == []

    reparsed = TypeperfParser(TARGET, windows.total_memory_bytes(), windows.lookup_counter_names())
    again: list[Sample] = []
    with open(log, "rb") as f:
        for raw in f:
            again.extend(reparsed.feed(raw.decode(windows.CODEPAGE, errors="replace")))
    assert again == got
    assert not any(_alive(p.pid) for p in launched)


@requires_windows
def test_missing_first_counter_name_needs_no_relaunch(tmp_path, fake_typeperf):
    launched = fake_typeperf([
        ([NO_CPU_HEADER, csv_line(ROW), csv_line(ROW_2)], "sleep"),
    ])
    got: list[Sample] = []
    log = tmp_path / "run.csv"
    collector = WindowsCollector(TARGET, log, got.append, 1)
    collector.start()
    assert _wait_until(lambda: len(got) >= 12, 10)
    collector.stop()
    assert collector.error is None
    assert len(launched) == 1
    assert collector.missing_metrics() == []
    reparsed = TypeperfParser(TARGET, windows.total_memory_bytes(), windows.lookup_counter_names())
    again: list[Sample] = []
    with open(log, "rb") as f:
        for raw in f:
            again.extend(reparsed.feed(raw.decode(windows.CODEPAGE, errors="replace")))
    assert again == got


@requires_windows
def test_three_bad_headers_fail_and_leave_no_process(tmp_path, fake_typeperf):
    launched = fake_typeperf([([BAD_HEADER, csv_line(ROW)], "sleep")])
    collector = WindowsCollector(TARGET, tmp_path / "run.csv", lambda s: None, 1)
    collector.start()
    assert _wait_until(lambda: collector.status != "running", 15)
    assert collector.status == "failed"
    assert "열 개수" in collector.error
    assert len(launched) == 3
    assert _wait_until(lambda: not any(_alive(p.pid) for p in launched), 5)
    collector.stop()
    assert collector.status == "failed"


@requires_windows
def test_retry_is_not_fooled_by_previous_bad_header(tmp_path, fake_typeperf):
    # 두 번째 실행은 빈 줄로 시작한다. 이전 실행의 판정이 남아 있으면 바로 끊기고 실패한다.
    launched = fake_typeperf([
        ([BAD_HEADER, csv_line(ROW)], "exit"),
        (["\r\n", GOOD_HEADER, csv_line(ROW)], "sleep"),
    ])
    got: list[Sample] = []
    collector = WindowsCollector(TARGET, tmp_path / "run.csv", got.append, 1)
    collector.start()
    assert _wait_until(lambda: len(got) >= 6, 10)
    collector.stop()
    assert collector.status == "stopped"
    assert collector.error is None
    assert len(launched) == 2


@requires_windows
def test_stop_during_retry_leaves_no_process(tmp_path, fake_typeperf):
    launched = fake_typeperf([([BAD_HEADER, csv_line(ROW)], "exit"), ([], "sleep")])
    collector = WindowsCollector(TARGET, tmp_path / "run.csv", lambda s: None, 1)
    collector.start()
    assert _wait_until(lambda: len(launched) == 2, 10)
    collector.stop()
    assert collector.status == "stopped"
    assert collector.error is None
    assert len(launched) == 2  # 멈춘 뒤에는 새로 실행하지 않는다
    assert not any(_alive(p.pid) for p in launched)


@requires_windows
def test_read_once_retries_after_bad_header(fake_typeperf):
    launched = fake_typeperf([
        ([BAD_HEADER, csv_line(ROW)], "exit"),
        ([GOOD_HEADER, csv_line(ROW)], "exit"),
    ])
    total, missing = windows.read_once(TARGET)
    assert total > 0
    assert missing == []
    assert len(launched) == 2
    assert not any(_alive(p.pid) for p in launched)


@requires_windows
def test_read_once_three_bad_headers_raise(fake_typeperf):
    launched = fake_typeperf([([BAD_HEADER, csv_line(ROW)], "exit")])
    with pytest.raises(CollectError, match="열 개수"):
        windows.read_once(TARGET)
    assert len(launched) == 3
    assert not any(_alive(p.pid) for p in launched)


@requires_windows
def test_read_once_time_limit_covers_all_attempts(fake_typeperf):
    launched = fake_typeperf([([BAD_HEADER, csv_line(ROW)], "exit"), ([], "sleep")])
    started = time.monotonic()
    with pytest.raises(CollectError, match="2초"):
        windows.read_once(TARGET, timeout_sec=2)
    assert time.monotonic() - started < 4
    assert len(launched) == 2
    assert not any(_alive(p.pid) for p in launched)


@requires_windows
def test_wait_ready_returns_when_the_header_arrives(tmp_path, fake_typeperf):
    fake_typeperf([([GOOD_HEADER, csv_line(ROW)], "sleep")])
    collector = WindowsCollector(TARGET, tmp_path / "run.csv", lambda s: None, 1)
    collector.start()
    try:
        assert collector.wait_ready(10) is True
    finally:
        collector.stop()


@requires_windows
def test_wait_ready_gives_up_after_the_time_limit_without_a_header(tmp_path, fake_typeperf):
    fake_typeperf([([], "sleep")])
    collector = WindowsCollector(TARGET, tmp_path / "run.csv", lambda s: None, 1)
    collector.start()
    try:
        started = time.monotonic()
        assert collector.wait_ready(0.5) is False
        assert time.monotonic() - started < 3
        assert collector.status == "running"
    finally:
        collector.stop()


@requires_windows
def test_wait_ready_does_not_wait_when_the_collector_fails(tmp_path, fake_typeperf):
    fake_typeperf([([], "exit")])
    collector = WindowsCollector(TARGET, tmp_path / "run.csv", lambda s: None, 1)
    collector.start()
    started = time.monotonic()
    assert collector.wait_ready(10) is False
    assert time.monotonic() - started < 5
