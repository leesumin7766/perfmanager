"""perfmanager 자체 사용량(CPU, 메모리)을 같은 간격으로 기록한다."""

import ctypes
import functools
import os
import threading
import time
from collections.abc import Callable
from ctypes import wintypes

from .collectors.base import Sample
from .collectors.windows import total_memory_bytes
from .db import now_text

SELF_NAME = "perfmanager"


def cpu_percent(cpu_delta: float, wall_delta: float, cpus: int) -> float:
    """CPU 시간 증가량 ÷ 지난 시간 ÷ 논리 CPU 수 × 100."""
    return cpu_delta / wall_delta / cpus * 100


class _ProcessMemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


@functools.cache
def _psapi():
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.argtypes = []
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    psapi.GetProcessMemoryInfo.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(_ProcessMemoryCounters), wintypes.DWORD]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    return kernel32, psapi


def working_set_bytes() -> int:
    kernel32, psapi = _psapi()
    counters = _ProcessMemoryCounters()
    counters.cb = ctypes.sizeof(_ProcessMemoryCounters)
    if not psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        raise OSError(f"프로세스 메모리를 읽지 못했습니다. (오류 {ctypes.get_last_error()})")
    return int(counters.WorkingSetSize)


class SelfSampler:
    """시작할 때 기준점을 잡고, 간격마다 값을 기록한다. 기준점은 값으로 기록하지 않는다."""

    def __init__(
        self,
        on_sample: Callable[[Sample], None],
        interval_sec: int,
        *,
        cpu_time: Callable[[], float] = time.process_time,
        clock: Callable[[], float] = time.perf_counter,
        memory: Callable[[], int] = working_set_bytes,
        total_memory: Callable[[], int] = total_memory_bytes,
        cpus: Callable[[], int] = lambda: os.cpu_count() or 1,
    ):
        self._on_sample = on_sample
        self._interval = interval_sec
        self._cpu_time = cpu_time
        self._clock = clock
        self._memory = memory
        self._total_memory = total_memory
        self._cpus = cpus
        self._closed = threading.Event()
        self._thread: threading.Thread | None = None
        self.status = "stopped"
        self.error: str | None = None

    def start(self) -> None:
        if self._thread is not None:
            raise RuntimeError("이미 시작한 자체 사용량 기록입니다.")
        self._prev_cpu = self._cpu_time()
        self._prev_wall = self._clock()
        self.status = "running"
        self._thread = threading.Thread(target=self._run, name="self-usage", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._thread is None:
            return
        self._closed.set()
        self._thread.join()

    def _run(self) -> None:
        try:
            while not self._closed.wait(self._interval):
                cpu_now = self._cpu_time()
                wall_now = self._clock()
                value_cpu = cpu_percent(cpu_now - self._prev_cpu, wall_now - self._prev_wall, self._cpus())
                value_mem = self._memory() / self._total_memory() * 100
                self._prev_cpu, self._prev_wall = cpu_now, wall_now
                moment = now_text()
                self._on_sample(Sample(moment, SELF_NAME, "cpu_percent", value_cpu))
                self._on_sample(Sample(moment, SELF_NAME, "mem_percent", value_mem))
        except Exception as error:
            self.error = f"자체 사용량을 기록하지 못했습니다: {error}"
            self.status = "failed"
            return
        self.status = "stopped"
