"""깨어난 뒤(사이클 41-2): 시계가 크게 뛰어 고른 시간이 이미 지났으면 바로 끝낸다. 빈 구간은 공백으로만 보이고 0으로 채우지 않는다."""

from pathlib import Path

from perfmanager.collectors.base import Sample
from perfmanager.run_active import ActiveRun, Target
from perfmanager.stats import build_stats
from run_fakes import FakeClock, FakeFactories

BASE = "2026-01-01 10:00:"


class Writes:
    def __init__(self):
        self.rows = []

    def put(self, target, sample):
        self.rows.append(sample)


def test_clock_jump_past_the_end_finishes_at_once(tmp_path: Path):
    clock = FakeClock(1000.0)
    run = ActiveRun(3, tmp_path, FakeFactories(), 1, clock=clock, watch_sec=10_000, retry_sec=0.2, on_done=lambda *a: None)
    run.duration_sec = 60
    run._add_target(Target(name="PC", device_id=1, kind="windows"))
    run.writer = Writes()
    run.begin(f"{BASE}00", clock.now + 60)
    calls = []
    run._auto_finish = lambda: calls.append(clock.now)
    for second in range(0, 5):
        run._put_live(run.targets["PC"], Sample(f"{BASE}{second:02d}", "PC", "cpu_percent", 1.0))
    clock.now = 1000.0 + 10_000  # 잠든 사이에 시계가 크게 뛰었다
    run._tick()
    assert len(calls) == 1  # 고른 시간이 이미 지났으므로 바로 끝낸다


def test_the_sleep_gap_is_a_gap_not_zeros():
    samples = [("PC", "cpu_percent", f"{BASE}{second:02d}", 1.0) for second in range(0, 5)]
    samples += [("PC", "cpu_percent", f"{BASE}30", 2.0)]  # 잠든 뒤 다시 깬 값
    stats = build_stats(1, 1, f"{BASE}00", f"{BASE}30", False, ["PC"], samples)
    target = stats["targets"][0]
    assert target["metrics"]["cpu_percent"]["count"] == 6  # 빈 초를 0으로 채우지 않았다
    assert target["metrics"]["cpu_percent"]["avg"] == (5 * 1.0 + 2.0) / 6
    assert target["gaps"] and target["gaps"][0]["seconds"] > 0  # 빈 구간은 공백으로 보인다
