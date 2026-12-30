"""작업이 끝난 뒤의 마지막 값(사이클 38): 끝난 시각까지의 장비 값이 올 때까지 기다리고, 그 뒤의 값은 저장하지 않는다.
직접 종료와 장비 없음은 기다리지 않는다. 한 간격 늦게 오는 값을 가짜 수집기로 만든다."""

from pathlib import Path

from perfmanager.collectors.base import Sample
from perfmanager.run_active import ActiveRun, Target
from run_fakes import FakeClock, FakeFactories

BASE = "2026-01-01 10:00:"


class FakeJob:
    kind = "load"

    def __init__(self):
        self._done = False
        self.ended_at = None

    def target_names(self):
        return ["대상"]

    def start(self):
        pass

    @property
    def finished(self):
        return self._done

    def end(self, second: int):
        self.ended_at = f"{BASE}{second:02d}"
        self._done = True

    def stop(self, wait_sec):
        self._done = True
        return True

    def target_states(self):
        return {"대상": ("completed" if self._done else "running", None)}

    def result_json(self):
        return None


def _run(tmp_path: Path, clock: FakeClock):
    run = ActiveRun(1, tmp_path, FakeFactories(), 1, clock=clock, watch_sec=10_000, retry_sec=0.2, on_done=lambda *a: None)
    run.duration_sec = 60
    job = FakeJob()
    run._job = job
    run._add_target(Target(name="PC", device_id=1, kind="windows"))
    run.writer = Writes()
    run.begin(f"{BASE}00", clock.now + 60)
    calls = []
    run._auto_finish = lambda: calls.append(clock.now)
    return run, job, calls


def _value(run, second: int):
    target = run.targets["PC"]
    run._put_live(target, Sample(f"{BASE}{second:02d}", "PC", "cpu_percent", 1.0))


def test_late_device_values_are_waited_for_then_the_run_closes(tmp_path):
    clock = FakeClock(1000.0)
    run, job, calls = _run(tmp_path, clock)
    for second in range(0, 4):  # 장비 값은 한 간격 늦게 온다: 시각 s의 값은 s+1초에 받는다
        clock.now = 1000.0 + second + 1
        _value(run, second)
    clock.now = 1005.0
    job.end(5)  # 작업은 5초에 끝났다
    run._tick()
    assert calls == []  # 마지막 값(5초)이 아직 없다
    clock.now = 1006.0
    _value(run, 5)  # 끝난 시각의 값이 왔다. 같은 시각의 나머지 지표가 조용해질 때까지 한 번 더 본다
    run._tick()
    assert calls == []
    clock.now = 1007.0
    run._tick()
    assert len(calls) == 1


def test_grace_limit_closes_even_if_the_value_never_comes(tmp_path):
    clock = FakeClock(1000.0)
    run, job, calls = _run(tmp_path, clock)
    clock.now = 1005.0
    job.end(5)
    run._tick()
    assert calls == []
    clock.now = 1007.0  # 한 간격(1초) + 2초 안
    run._tick()
    assert calls == []
    clock.now = 1008.0  # 한도를 넘었다
    run._tick()
    assert len(calls) == 1


def test_values_after_the_job_end_are_not_stored(tmp_path):
    clock = FakeClock(1000.0)
    run, job, calls = _run(tmp_path, clock)
    clock.now = 1005.0
    job.end(5)
    run._tick()
    clock.now = 1006.0
    _value(run, 6)  # 작업이 끝난 뒤의 값
    assert [t for _x, t, _m in run.writer.rows if t == f"{BASE}06"] == []  # 끝난 뒤의 값은 저장하지 않는다


def test_user_stop_does_not_wait(tmp_path):
    clock = FakeClock(1000.0)
    run, job, calls = _run(tmp_path, clock)
    run.stopping = True
    clock.now = 1005.0
    job.end(5)
    run._tick()
    assert len(calls) == 1


def test_no_running_device_does_not_wait(tmp_path):
    clock = FakeClock(1000.0)
    run, job, calls = _run(tmp_path, clock)
    run.targets["PC"].status = "failed"
    clock.now = 1005.0
    job.end(5)
    run._tick()
    assert len(calls) == 1


# ---- 38 보완(peer 검수): 간격이 긴 측정은 헛되이 기다리지 않는다, 늦은 값은 기다림을 푼다, 끝난 시각의 지표는 모두 저장된다 ----


class Writes:
    def __init__(self):
        self.rows = []

    def put(self, target, sample):
        self.rows.append((target, sample.time, sample.metric))


def _run_iv(tmp_path: Path, clock: FakeClock, interval: int):
    run = ActiveRun(2, tmp_path, FakeFactories(), interval, clock=clock, watch_sec=10_000, retry_sec=0.2, on_done=lambda *a: None)
    run.duration_sec = 60
    job = FakeJob()
    run._job = job
    run._add_target(Target(name="PC", device_id=1, kind="windows"))
    run.writer = Writes()
    run.begin(f"{BASE}00", clock.now + 60)
    calls = []
    run._auto_finish = lambda: calls.append(clock.now)
    return run, job, calls


def _emit(run, second: int, metric: str = "cpu_percent"):
    run._put_live(run.targets["PC"], Sample(f"{BASE}{second:02d}", "PC", metric, 1.0))


def test_long_interval_closes_at_once_when_no_value_is_due_before_the_end(tmp_path):
    clock = FakeClock(1000.0)
    run, job, calls = _run_iv(tmp_path, clock, interval=5)
    _emit(run, 0)  # 값은 0초에 한 번
    clock.now = 1003.0
    job.end(3)  # 작업은 3초에 끝났다. 다음 값은 5초라 끝난 뒤다
    run._tick()
    assert len(calls) == 1  # 헛되이 기다리지 않는다


def test_late_value_releases_the_wait_at_interval_one(tmp_path):
    clock = FakeClock(1000.0)
    run, job, calls = _run_iv(tmp_path, clock, interval=1)
    for second in range(0, 4):
        _emit(run, second)
    clock.now = 1005.0
    job.end(5)
    run._tick()
    assert calls == []  # 4초와 5초의 값이 아직 없다
    _emit(run, 4)
    clock.now = 1005.5
    run._tick()
    assert calls == []
    clock.now = 1006.0
    _emit(run, 5)  # 끝난 시각의 첫 지표
    run._tick()
    assert calls == []  # 같은 시각의 나머지 지표를 기다린다(조용해질 때까지)
    clock.now = 1007.0
    run._tick()
    assert len(calls) == 1


def test_all_six_metrics_of_the_end_second_are_stored(tmp_path):
    clock = FakeClock(1000.0)
    run, job, calls = _run_iv(tmp_path, clock, interval=1)
    clock.now = 1005.0
    job.end(5)
    metrics = ["cpu_percent", "mem_percent", "disk_read_bytes_per_sec", "disk_write_bytes_per_sec",
               "net_recv_bytes_per_sec", "net_sent_bytes_per_sec"]
    for metric in metrics:
        _emit(run, 5, metric)
    stored = [m for _t, time, m in run.writer.rows if time == f"{BASE}05"]
    assert sorted(stored) == sorted(metrics)


def test_a_value_after_the_end_is_dropped_but_still_counts(tmp_path):
    clock = FakeClock(1000.0)
    run, job, calls = _run_iv(tmp_path, clock, interval=1)
    _emit(run, 4)
    clock.now = 1005.0
    job.end(5)
    run._tick()
    assert calls == []  # 5초의 값을 기다린다
    clock.now = 1006.0
    _emit(run, 6)  # 끝난 뒤의 값: 저장하지 않지만 센다
    assert [t for _x, t, _m in run.writer.rows if t == f"{BASE}06"] == []
    run._tick()
    assert len(calls) == 1  # 끝난 시각 이후의 값이 왔으므로 더 올 값은 없다
