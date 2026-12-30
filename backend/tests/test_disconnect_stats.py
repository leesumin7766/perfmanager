"""끊긴 장비(사이클 40): 평균은 있는 값으로만 내고 0으로 채우지 않는다. 마지막 값 시각과 "까지" 초를 준다."""

from perfmanager.stats import build_stats

STARTED = "2026-01-01 10:00:00"
ENDED = "2026-01-01 10:05:00"


def _by_name(stats):
    return {item["name"]: item for item in stats["targets"]}


def test_average_uses_only_the_values_that_exist_and_the_short_device_says_until_when():
    samples = [
        ("PC", "cpu_percent", "2026-01-01 10:00:00", 10.0),
        ("PC", "cpu_percent", "2026-01-01 10:00:01", 20.0),
        ("PC", "cpu_percent", "2026-01-01 10:00:02", 30.0),  # 여기서 끊겼다
        ("DB", "cpu_percent", "2026-01-01 10:00:00", 5.0),
        ("DB", "cpu_percent", "2026-01-01 10:05:00", 7.0),  # 끝까지 왔다
    ]
    stats = build_stats(1, 1, STARTED, ENDED, False, ["PC", "DB"], samples)
    targets = _by_name(stats)
    assert targets["PC"]["metrics"]["cpu_percent"]["avg"] == 20.0  # 빈 시각을 0으로 채우지 않았다
    assert targets["PC"]["metrics"]["cpu_percent"]["count"] == 3
    assert targets["PC"]["last_at"] == "2026-01-01 10:00:02"
    assert targets["PC"]["short_until_sec"] == 2  # 2초까지만 값이 있다
    assert targets["DB"]["last_at"] == "2026-01-01 10:05:00"
    assert targets["DB"]["short_until_sec"] is None  # 끝까지 있으면 "까지"를 보이지 않는다


def test_a_device_without_values_has_no_last_time():
    stats = build_stats(1, 1, STARTED, ENDED, False, ["없음"], [])
    target = _by_name(stats)["없음"]
    assert target["last_at"] is None
    assert target["short_until_sec"] is None
    assert target["metrics"] == {}
