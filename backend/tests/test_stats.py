"""통계와 공백 규칙(지시서 4단계 테스트 1, 2번). 기대값은 손으로 계산해 적었다."""

import pytest

from perfmanager.stats import build_stats, find_gaps, metric_summary, parse_time, percentile95


def T(text):
    return parse_time(text)


# ---- 1. 평균, 최대, 95백분위 ----

def test_one_value():
    assert metric_summary([7.0]) == {"count": 1, "avg": 7.0, "max": 7.0, "p95": 7.0}


def test_two_values_unsorted_p95_by_hand():
    # 정렬하면 [2, 10]. 위치 0.95 × 1 = 0.95. 2 + (10 − 2) × 0.95 = 9.6
    summary = metric_summary([10.0, 2.0])
    assert summary["count"] == 2
    assert summary["avg"] == 6.0
    assert summary["max"] == 10.0
    assert summary["p95"] == pytest.approx(9.6)


def test_five_values_unsorted_by_hand():
    # 정렬하면 [1, 2, 3, 4, 5]. 위치 0.95 × 4 = 3.8. v[3] = 4, v[4] = 5 → 4 + 0.8 = 4.8
    summary = metric_summary([3.0, 1.0, 5.0, 2.0, 4.0])
    assert summary["avg"] == 3.0
    assert summary["max"] == 5.0
    assert summary["p95"] == pytest.approx(4.8)


def test_one_to_hundred_p95_is_95_05():
    values = list(range(1, 101))
    assert percentile95([float(v) for v in reversed(values)]) == pytest.approx(95.05)
    assert metric_summary([float(v) for v in values])["avg"] == pytest.approx(50.5)


def test_values_are_not_rounded():
    summary = metric_summary([1.0, 2.0, 2.0])
    assert summary["avg"] == pytest.approx(5.0 / 3.0)
    assert summary["avg"] != round(summary["avg"], 2)


# ---- 2. 공백 ----

def test_two_seconds_is_not_a_gap_three_is_at_interval_1():
    # 간격 1초: 이웃한 차이가 1 × 2 + 1 = 3초 이상이면 공백이다.
    times = [T("2026-12-26 10:00:00"), T("2026-12-26 10:00:01"), T("2026-12-26 10:00:03"),
             T("2026-12-26 10:00:06")]
    gaps = find_gaps(times, 1, None, None, False)
    assert gaps == [{"start": "2026-12-26 10:00:03", "end": "2026-12-26 10:00:06", "seconds": 3}]


def test_interval_5_boundary_is_11_seconds():
    # 간격 5초: 공백 기준은 5 × 2 + 1 = 11초.
    ok = find_gaps([T("2026-12-26 10:00:00"), T("2026-12-26 10:00:10")], 5, None, None, False)
    assert ok == []
    gap = find_gaps([T("2026-12-26 10:00:00"), T("2026-12-26 10:00:11")], 5, None, None, False)
    assert gap == [{"start": "2026-12-26 10:00:00", "end": "2026-12-26 10:00:11", "seconds": 11}]


def _dense(first, last):
    """1초 간격으로 빈틈없이 값이 있는 시각 목록. 중간 공백이 생기지 않게 한다."""
    return [T(f"2026-12-26 10:00:{second:02d}") for second in range(first, last + 1)] if last < 60 else [
        T("2026-12-26 10:00:00")]


def test_start_and_end_edges_use_interval_times_2_plus_10():
    # 간격 1초: 시작·끝 기준은 1 × 2 + 10 = 12초. 값은 1초 간격으로 빈틈없이 둔다.
    started, ended = T("2026-12-26 10:00:00"), T("2026-12-26 10:01:00")
    # 첫 값 11초, 마지막 값 59초: 시작·끝 모두 12초 미만 → 공백 없음
    assert find_gaps(_dense(11, 59), 1, started, ended, False) == []
    # 첫 값 12초, 마지막 값 48초: 시작 12초 → 공백, 끝 12초 → 공백
    assert find_gaps(_dense(12, 48), 1, started, ended, False) == [
        {"start": "2026-12-26 10:00:00", "end": "2026-12-26 10:00:12", "seconds": 12},
        {"start": "2026-12-26 10:00:48", "end": "2026-12-26 10:01:00", "seconds": 12},
    ]


def test_edges_with_interval_5_are_20_seconds_and_middle_is_11():
    # 간격 5초: 시작·끝 기준은 5 × 2 + 10 = 20초, 중간 기준은 11초.
    started, ended = T("2026-12-26 10:00:00"), T("2026-12-26 10:01:00")
    assert find_gaps(_dense(19, 40), 5, started, ended, False) == [
        {"start": "2026-12-26 10:00:40", "end": "2026-12-26 10:01:00", "seconds": 20}]
    assert find_gaps(_dense(20, 59), 5, started, ended, False) == [
        {"start": "2026-12-26 10:00:00", "end": "2026-12-26 10:00:20", "seconds": 20}]


def test_device_without_values_is_one_gap_for_the_whole_run():
    started, ended = T("2026-12-26 10:00:00"), T("2026-12-26 10:01:00")
    assert find_gaps([], 1, started, ended, False) == [
        {"start": "2026-12-26 10:00:00", "end": "2026-12-26 10:01:00", "seconds": 60}]


def test_running_run_has_no_trailing_gap_and_no_whole_run_gap():
    started = T("2026-12-26 10:00:00")
    # 첫 값이 12초 뒤면 시작 공백. 진행 중이므로 마지막 값 뒤는 계산하지 않는다.
    assert find_gaps([T("2026-12-26 10:00:12")], 1, started, None, True) == [
        {"start": "2026-12-26 10:00:00", "end": "2026-12-26 10:00:12", "seconds": 12}]
    assert find_gaps([T("2026-12-26 10:00:05")], 1, started, None, True) == []  # 5초는 기준 미만
    assert find_gaps([], 1, started, None, True) == []  # 진행 중이면 아직 없다


def test_gap_across_midnight():
    gaps = find_gaps([T("2026-12-31 23:59:58"), T("2027-01-01 00:00:01")], 1, None, None, False)
    assert gaps == [{"start": "2026-12-31 23:59:58", "end": "2027-01-01 00:00:01", "seconds": 3}]


# ---- 통계 조립: 값이 없는 지표는 넣지 않고, 0으로 채우지 않는다 ----

def test_build_stats_orders_targets_and_skips_empty_metrics():
    samples = [
        ("내 PC", "cpu_percent", "2026-12-26 10:00:00", 10.0),
        ("내 PC", "cpu_percent", "2026-12-26 10:00:01", 30.0),
        ("perfmanager", "mem_percent", "2026-12-26 10:00:00", 2.0),
    ]
    result = build_stats(1, 1, "2026-12-26 10:00:00", "2026-12-26 10:00:01", False,
                         ["내 PC", "DB 서버", "perfmanager"], samples)
    assert [t["name"] for t in result["targets"]] == ["내 PC", "DB 서버", "perfmanager"]
    pc = result["targets"][0]
    assert set(pc["metrics"]) == {"cpu_percent"}
    assert pc["metrics"]["cpu_percent"] == {"count": 2, "avg": 20.0, "max": 30.0, "p95": pytest.approx(29.0)}
    assert result["targets"][1]["metrics"] == {}  # 값이 없는 장비는 지표가 없다
    assert result["targets"][1]["gaps"] == [
        {"start": "2026-12-26 10:00:00", "end": "2026-12-26 10:00:01", "seconds": 1}]  # 끝난 측정, 값 없음
