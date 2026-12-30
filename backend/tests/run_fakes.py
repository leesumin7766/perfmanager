"""측정 테스트용 가짜 수집기. 실제 장비 없이 시작, 실패, 종료 상황을 만든다."""

import threading
import time

from perfmanager.collectors.base import CollectError, Sample
from perfmanager.db import connect, now_text
from perfmanager.run_active import Factories


def latest_started_at() -> str:
    from contextlib import closing
    with closing(connect()) as conn:
        row = conn.execute("SELECT started_at FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    return row["started_at"] if row and row["started_at"] else now_text()


class FakeClock:
    def __init__(self, start: float = 1_000_000.0):
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeWindows:
    def __init__(self, name, log_path, on_sample, interval_sec, owner):
        self.name = name
        self.log_path = log_path
        self._on_sample = on_sample
        self._owner = owner
        self._halt = threading.Event()
        self._thread = None
        self.status = "stopped"
        self.error = None
        self.emitted = 0

    def start(self):
        if self._owner.start_errors.get(self.name):
            raise CollectError(self._owner.start_errors[self.name])
        self.log_path.write_text("fake\n", encoding="utf-8")
        self.status = "running"
        self._thread = threading.Thread(target=self._emit, daemon=True)
        self._thread.start()

    def _emit(self):
        while not self._halt.wait(0.02):
            self.emitted += 1
            self._on_sample(Sample(now_text(), self.name, "cpu_percent", float(self.emitted)))

    def fail_now(self, message="typeperf가 끝났습니다."):
        self.status = "failed"
        self.error = message
        self._halt.set()

    def stop(self):
        self._halt.set()
        if self._thread:
            self._thread.join()
        if self.status == "running":
            self.status = "stopped"

    def missing_metrics(self):
        return []

    def wait_ready(self, timeout_sec):
        return True  # 가짜 수집기는 바로 준비된다


class FakeRemote(FakeWindows):
    """원격 Windows와 Mac의 가짜: 이 PC와 같이 값을 바로 내되, CPU와 메모리를 함께 낸다(메모리 기준 안내를 시험하려고)."""

    def _emit(self):
        while not self._halt.wait(0.02):
            self.emitted += 1
            self._on_sample(Sample(now_text(), self.name, "cpu_percent", float(self.emitted)))
            self._on_sample(Sample(now_text(), self.name, "mem_percent", 50.0))


class FakeLinux:
    def __init__(self, name, ssh_target, log_path, on_sample, interval_sec, duration_sec, owner):
        self.name = name
        self.ssh_target = ssh_target
        self._on_sample = on_sample
        self._owner = owner
        self.status = "stopped"
        self.error = None
        self.stop_errors: list[Exception] = []  # 다음 stop 호출들이 차례로 낼 오류
        self.deliver = 3  # stop이 성공하면 넘길 값 수
        self.times = None  # 넘길 값의 시각(없으면 지금 시각)
        self.script = None  # (시각, 지표, 값) 목록. 있으면 mem_percent 대신 이것을 넘긴다
        self.delay = 0.0
        self.stops = 0
        self.remote_info = {"pid": 4242, "path": "/home/tester/.perfmanager/vmstat-0123456789abcdef.log"}
        self.clock_offset_sec = 0.25

    def start(self):
        if self._owner.block_start is not None:
            self._owner.block_start.wait(5)  # 테스트가 풀어 줄 때까지 시작을 붙잡는다
        if self._owner.start_errors.get(self.name):
            raise CollectError(self._owner.start_errors[self.name])
        self.status = "running"

    def stop(self):
        self.stops += 1
        if self.delay:
            time.sleep(self.delay)
        if self.stop_errors:
            raise self.stop_errors.pop(0)
        # 기본 시각은 이 측정의 started_at이다. 실제 vmstat 값은 시작 뒤, 종료 전에만 나온다.
        default = latest_started_at()
        if self.script is not None:
            for moment, metric, value in self.script:
                self._on_sample(Sample(moment, self.name, metric, value))
            self.status = "stopped"
            return
        for i in range(self.deliver):
            moment = self.times[i] if self.times else default
            self._on_sample(Sample(moment, self.name, "mem_percent", float(i)))
        self.status = "stopped"

    def missing_metrics(self):
        return []


class FakeSelf:
    def __init__(self, on_sample, interval_sec, owner):
        self._on_sample = on_sample
        self._owner = owner
        self._halt = threading.Event()
        self._thread = None
        self.status = "stopped"
        self.error = None

    def start(self):
        if self._owner.self_start_error:
            raise CollectError(self._owner.self_start_error)
        self.status = "running"
        self._thread = threading.Thread(target=self._emit, daemon=True)
        self._thread.start()

    def _emit(self):
        while not self._halt.wait(0.02):
            if self._owner.self_silent:
                continue
            moment = now_text()
            self._on_sample(Sample(moment, "perfmanager", "cpu_percent", 1.0))
            self._on_sample(Sample(moment, "perfmanager", "mem_percent", 2.0))

    def fail_now(self, message="자체 사용량 기록이 실패했습니다."):
        self.status = "failed"
        self.error = message
        self._halt.set()

    def stop(self):
        self._halt.set()
        if self._thread:
            self._thread.join()
        if self.status == "running":
            self.status = "stopped"


class FakeFactories(Factories):
    def __init__(self):
        self.start_errors: dict[str, str] = {}
        self.self_start_error: str | None = None
        self.self_silent = False  # True면 자체 사용량 값을 내지 않는다
        self.block_start = None  # threading.Event면 Linux 시작을 그 이벤트까지 붙잡는다
        self.created: list = []
        self.self_created: list = []

    def self_usage(self, on_sample, interval_sec):
        sampler = FakeSelf(on_sample, interval_sec, self)
        self.self_created.append(sampler)
        return sampler

    def windows(self, name, log_path, on_sample, interval_sec):
        collector = FakeWindows(name, log_path, on_sample, interval_sec, self)
        self.created.append(collector)
        return collector

    def linux(self, name, ssh_target, log_path, on_sample, interval_sec, duration_sec):
        collector = FakeLinux(name, ssh_target, log_path, on_sample, interval_sec, duration_sec, self)
        self.created.append(collector)
        return collector

    def remote(self, kind, name, ssh_target, log_path, on_sample, interval_sec, duration_sec):
        """원격 Windows와 Mac의 가짜. 이 PC와 같이 값을 바로 낸다."""
        collector = FakeRemote(name, log_path, on_sample, interval_sec, self)
        collector.kind = kind
        collector.remote_info = {"os": kind}  # 실제 수집기처럼 상대 정보와 시계 차이를 가진다
        collector.clock_offset_sec = 0.0
        self.created.append(collector)
        return collector

    def by_name(self, name):
        return [c for c in self.created if c.name == name]
