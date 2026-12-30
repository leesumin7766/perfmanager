"""Windows 성능 카운터 수집기. typeperf를 실행하고 출력을 Sample 목록으로 바꾼다."""

import argparse
import csv
import ctypes
import functools
import math
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable
from ctypes import wintypes
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .base import CollectError, Sample

CODEPAGE = "oem"  # typeperf 출력 인코딩(콘솔 코드 페이지). 이 PC에서는 cp949와 같다.
HEADER_MARK = "(PDH-CSV 4.0)"
MB = 1024 * 1024
CREATE_NO_WINDOW = 0x08000000
PROCESS_TERMINATE = 0x0001
PROCESS_SET_QUOTA = 0x0100
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS = 9
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
CHECK_TIMEOUT_SEC = 15
MAX_ATTEMPTS = 3  # 헤더가 잘못되면 typeperf를 다시 실행하는 최대 횟수

# 번호 -> 영어 이름. 실제 이름은 PdhLookupPerfNameByIndexW로 얻는다.
ENGLISH_NAMES = {
    238: "Processor",
    6: "% Processor Time",
    4: "Memory",
    1382: "Available MBytes",
    234: "PhysicalDisk",
    220: "Disk Read Bytes/sec",
    222: "Disk Write Bytes/sec",
    510: "Network Interface",
    264: "Bytes Received/sec",
    506: "Bytes Sent/sec",
}


@dataclass(frozen=True)
class CounterSpec:
    metric: str
    object_index: int
    counter_index: int
    # None: 인스턴스 없음, "*": 모든 인스턴스 합, 그 밖: 정확히 같은 이름
    instance: str | None


SPECS = (
    CounterSpec("cpu_percent", 238, 6, "_Total"),
    CounterSpec("mem_percent", 4, 1382, None),
    CounterSpec("disk_read_bytes_per_sec", 234, 220, "_Total"),
    CounterSpec("disk_write_bytes_per_sec", 234, 222, "_Total"),
    CounterSpec("net_recv_bytes_per_sec", 510, 264, "*"),
    CounterSpec("net_sent_bytes_per_sec", 510, 506, "*"),
)

# \\머신\객체(인스턴스)\카운터. 인스턴스는 마지막 ")"까지로 본다.
_PATH = re.compile(r"^\\\\[^\\]+\\([^\\(]+)(?:\((.*)\))?\\([^\\]+)$")


# ---- Windows API (지연 로드, argtypes/restype 지정) ----

class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


class _IoCounters(ctypes.Structure):
    _fields_ = [(name, ctypes.c_ulonglong) for name in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


class _BasicLimitInformation(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _ExtendedLimitInformation(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimitInformation),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


@functools.cache
def _kernel32():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(_MemoryStatusEx)]
    k.GlobalMemoryStatusEx.restype = wintypes.BOOL
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k.CreateJobObjectW.restype = ctypes.c_void_p
    k.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k.SetInformationJobObject.restype = wintypes.BOOL
    k.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    k.AssignProcessToJobObject.restype = wintypes.BOOL
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.OpenProcess.restype = ctypes.c_void_p
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    k.CloseHandle.restype = wintypes.BOOL
    return k


@functools.cache
def _pdh():
    p = ctypes.WinDLL("pdh")
    p.PdhLookupPerfNameByIndexW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
    p.PdhLookupPerfNameByIndexW.restype = ctypes.c_long  # PDH_STATUS
    return p


def total_memory_bytes() -> int:
    status = _MemoryStatusEx()
    status.dwLength = ctypes.sizeof(_MemoryStatusEx)
    if not _kernel32().GlobalMemoryStatusEx(ctypes.byref(status)):
        raise CollectError(f"전체 메모리 용량을 읽지 못했습니다. (오류 {ctypes.get_last_error()})")
    return int(status.ullTotalPhys)


def _pdh_lookup(index: int) -> str | None:
    buffer = ctypes.create_unicode_buffer(256)
    size = wintypes.DWORD(256)
    status = _pdh().PdhLookupPerfNameByIndexW(None, index, ctypes.cast(buffer, ctypes.c_void_p), ctypes.byref(size))
    if status != 0:
        return None
    return buffer.value or None


def lookup_counter_names(lookup: Callable[[int], str | None] = _pdh_lookup) -> dict[int, str]:
    """번호에 해당하는 현재 언어의 카운터 이름. 실패한 이름만 영어로 둔다."""
    names = {}
    for index, english in ENGLISH_NAMES.items():
        try:
            name = lookup(index)
        except OSError:
            name = None
        names[index] = name or english
    return names


def build_counter_paths(names: dict[int, str]) -> list[str]:
    paths = []
    for spec in SPECS:
        obj = names[spec.object_index]
        counter = names[spec.counter_index]
        if spec.instance is None:
            paths.append(f"\\{obj}\\{counter}")
        else:
            paths.append(f"\\{obj}({spec.instance})\\{counter}")
    return paths


# ---- 프로세스 실행과 Job Object ----

def _create_kill_on_close_job() -> int:
    k = _kernel32()
    job = k.CreateJobObjectW(None, None)
    if not job:
        raise OSError(f"Job Object를 만들지 못했습니다. (오류 {ctypes.get_last_error()})")
    info = _ExtendedLimitInformation()
    info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not k.SetInformationJobObject(job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
                                     ctypes.byref(info), ctypes.sizeof(info)):
        error = ctypes.get_last_error()
        k.CloseHandle(job)
        raise OSError(f"Job Object 설정에 실패했습니다. (오류 {error})")
    return job


def _assign_to_job(job: int, pid: int) -> None:
    k = _kernel32()
    handle = k.OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, pid)
    if not handle:
        raise OSError(f"Job Object에 넣을 프로세스를 열지 못했습니다. (오류 {ctypes.get_last_error()})")
    try:
        if not k.AssignProcessToJobObject(job, handle):
            raise OSError(f"Job Object에 프로세스를 넣지 못했습니다. (오류 {ctypes.get_last_error()})")
    finally:
        k.CloseHandle(handle)


def _close_handle(handle: int) -> None:
    _kernel32().CloseHandle(handle)


def _launch(args: list[str]) -> tuple[subprocess.Popen, int]:
    """typeperf를 실행하고 Job Object에 넣는다. Job 핸들은 호출한 쪽이 닫는다."""
    job = _create_kill_on_close_job()
    try:
        proc = subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=CREATE_NO_WINDOW,
        )
    except OSError:
        _close_handle(job)
        raise
    try:
        _assign_to_job(job, proc.pid)
    except OSError:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        _close_handle(job)
        raise
    return proc, job


def typeperf_args(names: dict[int, str], interval_sec: int, samples: int | None = None) -> list[str]:
    args = ["typeperf", *build_counter_paths(names), "-si", str(interval_sec)]
    if samples is not None:
        args += ["-sc", str(samples)]
    return args


# ---- 출력 해석 ----

def _parse_path(cell: str) -> tuple[str, str | None, str] | None:
    match = _PATH.match(cell.strip())
    if match is None:
        return None
    return match.group(1), match.group(2), match.group(3)


def _parse_time(cell: str) -> str | None:
    try:
        moment = datetime.strptime(cell.strip(), "%m/%d/%Y %H:%M:%S.%f")
    except ValueError:
        return None
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def _parse_value(cell: str) -> float | None:
    text = cell.strip()
    if not text:
        return None
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


class TypeperfParser:
    """typeperf 출력 줄을 받아 Sample 목록을 돌려준다. 헤더 이름으로 열을 찾는다."""

    def __init__(self, target: str, total_mem_bytes: int, names: dict[int, str] | None = None):
        self._target = target
        self._total = total_mem_bytes
        names = names or lookup_counter_names()
        self._names = names
        self._counters = len(build_counter_paths(names))
        self._keys = {
            spec.metric: (names[spec.object_index].casefold(), names[spec.counter_index].casefold())
            for spec in SPECS
        }
        self._width: int | None = None
        self._layout: dict[str, list[int]] = {}
        self._seen: set[str] = set()
        self._valid_rows = 0
        self._header_broken = False
        self._header_seen = False

    def feed(self, line: str) -> list[Sample]:
        text = line.rstrip("\r\n")
        if not text.strip() or text.count('"') % 2:  # 따옴표가 짝수가 아니면 잘린 줄
            return []
        try:
            cells = next(csv.reader([text]))
        except (csv.Error, StopIteration):
            return []
        if cells and cells[0].strip() == HEADER_MARK:
            self._set_header(self._restore_first(cells))
            return []
        if self._width is None or not cells:
            return []
        time_text = _parse_time(cells[0])
        if time_text is None:
            return []
        if len(cells) != self._width:
            # 줄바꿈까지 온전하고 시각이 맞는 값 줄의 열 개수가 헤더와 다르고,
            # 정상 값 줄을 아직 하나도 받지 못했다면 헤더를 믿을 수 없다.
            if line.endswith("\n") and self._valid_rows == 0:
                self._header_broken = True
            return []
        self._valid_rows += 1
        samples = []
        for spec in SPECS:
            columns = self._layout.get(spec.metric)
            if not columns:
                continue
            values = [_parse_value(cells[col]) for col in columns]
            if any(v is None for v in values):
                continue
            if spec.metric == "mem_percent":
                if self._total <= 0:
                    continue
                used = self._total - values[0] * MB
                value = used / self._total * 100
            else:
                value = sum(values)
            self._seen.add(spec.metric)
            samples.append(Sample(time_text, self._target, spec.metric, value))
        return samples

    @property
    def header_broken(self) -> bool:
        return self._header_broken

    @property
    def header_ready(self) -> bool:
        """머리글을 받았고 열이 맞는다고 판정되지 않았다. 측정 시작을 기다리는 신호로 쓴다."""
        return self._header_seen and not self._header_broken

    def reset_broken(self) -> None:
        # 다시 실행한 typeperf의 줄을 읽기 전에, 이전 실행의 판정을 지운다.
        self._header_broken = False

    @property
    def valid_rows(self) -> int:
        """칸 수와 시각이 맞는 값 줄의 수."""
        return self._valid_rows

    def missing_metrics(self) -> list[str]:
        return [spec.metric for spec in SPECS if spec.metric not in self._seen]

    def _restore_first(self, cells: list[str]) -> list[str]:
        """typeperf는 가끔 첫 카운터(% Processor Time)의 이름을 머리글에서 뺍니다. 값 줄에는 그 값이 그대로 있고
        요청한 순서대로 나온다(실측: 머리글 6칸, 값 줄 7칸). 빠진 것이 첫 카운터 하나뿐일 때만 이름을 되돌린다.
        그 밖의 머리글은 그대로 둔다(열이 맞지 않으면 전처럼 다시 읽는다)."""
        if len(cells) != self._counters:
            return cells
        first = SPECS[0]
        for cell in cells[1:]:
            parsed = _parse_path(cell)
            if parsed is not None and self._matches(first, *parsed):
                return cells
        placeholder = "\\\\local" + build_counter_paths(self._names)[0]
        return [cells[0], placeholder, *cells[1:]]

    def _set_header(self, cells: list[str]) -> None:
        self._header_seen = True
        self._width = len(cells)
        self._layout = {}
        self._header_broken = False
        for column, cell in enumerate(cells[1:], start=1):
            parsed = _parse_path(cell)
            if parsed is None:
                continue
            obj, instance, counter = parsed
            for spec in SPECS:
                if self._matches(spec, obj, instance, counter):
                    self._layout.setdefault(spec.metric, []).append(column)

    def _matches(self, spec: CounterSpec, obj: str, instance: str | None, counter: str) -> bool:
        obj_key, counter_key = self._keys[spec.metric]
        if obj.casefold() != obj_key or counter.casefold() != counter_key:
            return False
        if spec.instance is None:
            return instance is None
        if instance is None:
            return False
        return spec.instance == "*" or instance.casefold() == spec.instance.casefold()


# ---- 수집기 ----

class WindowsCollector:
    """typeperf를 실행해 값을 콜백으로 넘기고, 받은 원본 바이트를 로그 파일에 남긴다."""

    def __init__(
        self,
        target: str,
        log_path: str | Path,
        on_sample: Callable[[Sample], None],
        interval_sec: int = 1,
    ):
        if isinstance(interval_sec, bool) or not isinstance(interval_sec, int) or interval_sec < 1:
            raise ValueError("측정 간격은 1 이상의 정수여야 합니다.")
        self._target = target
        self._log_path = Path(log_path)
        self._on_sample = on_sample
        self._interval = interval_sec
        self._args: list[str] = []
        self._lock = threading.Lock()  # _proc와 _stop_requested를 stop()과 나눠 쓴다
        self._status = "stopped"
        self._error: str | None = None
        self._stop_requested = False
        self._thread: threading.Thread | None = None
        self._proc: subprocess.Popen | None = None
        self._log = None
        self._parser: TypeperfParser | None = None
        self._ready = threading.Event()  # typeperf가 머리글을 내보냈다(측정 시작을 기다리는 신호)

    @property
    def status(self) -> str:
        return self._status

    @property
    def error(self) -> str | None:
        return self._error

    @property
    def pid(self) -> int | None:
        return self._proc.pid if self._proc else None

    def missing_metrics(self) -> list[str]:
        """지금까지 값을 한 번도 읽지 못한 지표. 시작 전에는 빈 목록이다."""
        return self._parser.missing_metrics() if self._parser else []

    def start(self) -> None:
        if self._thread is not None:
            raise RuntimeError("이미 시작한 수집기입니다.")
        self._log_path.parent.mkdir(parents=True, exist_ok=True)
        # "xb"는 같은 이름의 파일이 있으면 실패한다. 이때 typeperf는 실행하지 않는다.
        log = open(self._log_path, "xb")
        try:
            total = total_memory_bytes()
            names = lookup_counter_names()
            self._args = typeperf_args(names, self._interval)
            parser = TypeperfParser(self._target, total, names)
            proc, job = _launch(self._args)
        except BaseException:
            log.close()
            self._log_path.unlink(missing_ok=True)
            raise
        self._log, self._parser = log, parser
        with self._lock:
            self._proc = proc
        self._status = "running"
        self._error = None
        self._stop_requested = False
        self._thread = threading.Thread(
            target=self._run, args=(proc, job), name="typeperf-reader", daemon=True)
        self._thread.start()

    def wait_ready(self, timeout_sec: float) -> bool:
        """머리글이 나올 때까지 기다린다. 나오면 True, 시간이 지나거나 수집이 끝나면 False다."""
        deadline = time.monotonic() + timeout_sec
        while not self._ready.is_set():
            if self._status != "running" or time.monotonic() >= deadline:
                break
            self._ready.wait(0.05)
        return self._ready.is_set()

    def stop(self) -> None:
        if self._thread is None:
            return
        with self._lock:
            self._stop_requested = True
            proc = self._proc
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
        self._thread.join()

    def _run(self, proc: subprocess.Popen, job: int) -> None:
        attempt = 1
        try:
            while True:
                outcome = self._run_once(proc, job)
                if outcome != "bad_header" or self._stop_requested:
                    break
                if attempt >= MAX_ATTEMPTS:
                    self._set_error(
                        f"성능 카운터 헤더와 값의 열 개수가 맞지 않아 {MAX_ATTEMPTS}번 실행했지만 실패했습니다.")
                    break
                attempt += 1
                relaunched = self._relaunch()
                if relaunched is None:  # stop()이 먼저 불렸다
                    break
                proc, job = relaunched
        except Exception as error:
            if not self._stop_requested:
                self._set_error(f"수집 중 오류가 났습니다: {error}")
        finally:
            self._finish()
            self._status = "failed" if self._error else "stopped"

    def _run_once(self, proc: subprocess.Popen, job: int) -> str:
        """typeperf 한 번을 읽는다. 결과는 "done", "stopped", "bad_header" 중 하나."""
        self._parser.reset_broken()
        try:
            for raw in proc.stdout:
                self._log.write(raw)
                self._log.flush()
                for sample in self._parser.feed(raw.decode(CODEPAGE, errors="replace")):
                    self._on_sample(sample)
                if self._parser.header_ready:
                    self._ready.set()
                if self._parser.header_broken:
                    return "bad_header"
            if self._stop_requested:
                return "stopped"
            code = proc.wait()
            self._set_error(f"typeperf가 예기치 않게 끝났습니다. (종료 코드 {code})")
            return "done"
        finally:
            self._end_process(proc, job)

    def _relaunch(self):
        with self._lock:
            if self._stop_requested:
                return None
            proc, job = _launch(self._args)
            self._proc = proc
            return proc, job

    def _end_process(self, proc: subprocess.Popen, job: int) -> None:
        def kill_and_wait() -> None:
            if proc.poll() is None:
                proc.kill()
            proc.wait()

        self._run_steps((
            ("프로세스를 종료하지 못했습니다", kill_and_wait),
            ("출력 파이프를 닫지 못했습니다", proc.stdout.close),
            ("Job Object 핸들을 닫지 못했습니다", lambda: _close_handle(job)),
        ))

    def _finish(self) -> None:
        self._run_steps((("로그 파일을 닫지 못했습니다", self._log.close),))

    def _run_steps(self, steps) -> None:
        # 한 단계가 실패해도 나머지 정리는 모두 시도한다. 먼저 난 오류를 유지한다.
        for message, step in steps:
            try:
                step()
            except Exception as error:
                self._set_error(f"{message}: {error}")

    def _set_error(self, message: str) -> None:
        if self._error is None:
            self._error = message


def read_once(target: str, timeout_sec: float = CHECK_TIMEOUT_SEC) -> tuple[int, list[str]]:
    """typeperf로 한 번 읽는다. 헤더가 잘못되면 다시 읽는다. 제한 시간은 모든 시도를 합한 시간이다.

    (전체 메모리 바이트, 읽지 못한 지표 목록)을 돌려준다. 원본 로그는 남기지 않는다.
    """
    deadline = time.monotonic() + timeout_sec
    total = total_memory_bytes()
    names = lookup_counter_names()
    for _ in range(MAX_ATTEMPTS):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise CollectError(f"{timeout_sec:g}초 안에 값을 읽지 못했습니다.")
        missing = _read_attempt(target, names, total, remaining, timeout_sec)
        if missing is not None:
            return total, missing
    raise CollectError(f"성능 카운터 헤더와 값의 열 개수가 맞지 않아 {MAX_ATTEMPTS}번 읽었지만 실패했습니다.")


def _read_attempt(target: str, names: dict[int, str], total: int, remaining: float,
                  timeout_sec: float) -> list[str] | None:
    """한 번 읽는다. 헤더가 잘못됐으면 None을 돌려준다."""
    parser = TypeperfParser(target, total, names)
    try:
        proc, job = _launch(typeperf_args(names, 1, samples=1))
    except OSError as error:
        raise CollectError(f"측정을 시작하지 못했습니다: {error}") from None
    try:
        try:
            output, _ = proc.communicate(timeout=remaining)
        except subprocess.TimeoutExpired:
            raise CollectError(f"{timeout_sec:g}초 안에 값을 읽지 못했습니다.") from None
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        _close_handle(job)
    samples: list[Sample] = []
    for line in output.decode(CODEPAGE, errors="replace").splitlines(keepends=True):
        samples.extend(parser.feed(line))
    if parser.header_broken:
        return None
    if not samples:
        raise CollectError("성능 카운터 값을 하나도 읽지 못했습니다. 성능 카운터 상태를 확인하세요.")
    return parser.missing_metrics()


# ---- 직접 확인용 명령 ----

def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Windows 성능 카운터를 지정한 시간만큼 수집합니다.")
    parser.add_argument("--seconds", type=float, required=True)
    parser.add_argument("--out", required=True, help="원본 로그 경로(없는 파일이어야 함)")
    parser.add_argument("--target", default="내 PC")
    parser.add_argument("--interval", type=int, default=1)
    args = parser.parse_args(None if argv is None else list(argv))

    collector = WindowsCollector(
        args.target,
        args.out,
        lambda s: print(f"{s.time}  {s.metric}={s.value}", flush=True),
        args.interval,
    )
    try:
        collector.start()
    except (OSError, ValueError, CollectError) as error:
        print(f"시작하지 못했습니다: {error}", file=sys.stderr)
        return 1
    try:
        time.sleep(args.seconds)
    finally:
        collector.stop()
    print(f"원본 로그: {args.out}", flush=True)
    if collector.status == "failed":
        print(f"실패: {collector.error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
