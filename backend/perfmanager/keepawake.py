"""측정하는 동안 Windows가 저절로 절전에 들어가지 않게 한다(사이클 41). 화면은 꺼져도 된다.
SetThreadExecutionState는 부른 스레드에만 적용되므로, 켜기와 끄기를 모두 전용 스레드 하나가 한다.
측정이 끝나거나 실패하거나 서버가 꺼지면 되돌린다. 전원 설정은 바꾸지 않는다. Windows가 아니면 아무것도 하지 않는다."""

import ctypes
import os
import queue
import threading

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def _windows_setter(flags: int) -> None:
    ctypes.windll.kernel32.SetThreadExecutionState(flags)  # type: ignore[attr-defined]


class KeepAwake:
    def __init__(self, setter=None, enabled: bool | None = None):
        self._enabled = (os.name == "nt") if enabled is None else enabled
        self._setter = setter or _windows_setter
        self._lock = threading.Lock()
        self._holders: set = set()
        self._held = False
        self._closed = False  # 서버가 꺼진 뒤에는 다시 켜지 않는다
        self._requests: queue.Queue = queue.Queue()
        self._worker: threading.Thread | None = None

    def _run_worker(self) -> None:
        while True:
            item = self._requests.get()
            if item is None:
                return
            flags, done = item
            try:
                self._setter(flags)  # 이 스레드에서만 부른다
            finally:
                done.set()

    def _send(self, flags: int, wait: bool = False) -> None:
        """전용 스레드에 요청을 넣는다. 측정 시작을 늦추지 않도록 기본은 기다리지 않는다(순서는 큐가 지킨다)."""
        with self._lock:
            if self._worker is None:
                self._worker = threading.Thread(target=self._run_worker, name="keep-awake", daemon=True)
                self._worker.start()
        done = threading.Event()
        self._requests.put((flags, done))
        if wait:
            done.wait(5)

    def acquire(self, holder) -> None:
        if not self._enabled:
            return
        with self._lock:
            if self._closed:
                return  # 서버가 꺼지는 중이면 새로 켜지 않는다
            self._holders.add(holder)
            first = not self._held
            self._held = True
        if first:
            self._send(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)

    def release(self, holder) -> None:
        if not self._enabled:
            return
        with self._lock:
            self._holders.discard(holder)
            last = self._held and not self._holders
            if last:
                self._held = False
        if last:
            self._send(ES_CONTINUOUS)

    def shutdown(self) -> None:
        """서버가 꺼질 때: 아직 잡고 있으면 되돌린다(기다려서 확인한다). 전용 스레드도 멈춘다."""
        if not self._enabled:
            return
        with self._lock:
            self._closed = True
            was_held = self._held
            self._holders.clear()
            self._held = False
        if was_held:
            self._send(ES_CONTINUOUS, wait=True)
        if self._worker is not None:
            self._requests.put(None)


default = KeepAwake()  # 서버 하나가 쓴다. 시험은 이 값을 바꿔 끼운다.
