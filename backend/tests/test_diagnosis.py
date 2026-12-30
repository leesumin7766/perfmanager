"""CPU·메모리 진단(30단계 사이클 1). 기준의 경계, 구간이 끊기는 것, 값이 모자란 경우, 순서, 제외, 종류별 조치, API를 확인한다.
값은 손으로 만든 것이고, 기대값도 손으로 계산한 것이다."""

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

import pytest

from perfmanager.config import db_path
from perfmanager.db import init_db
from perfmanager.diagnosis import CPU_FIRST, MEM_FIRST, _segments, build_diagnosis, korean_duration
from perfmanager.stats import parse_time

START = datetime(2026, 12, 30, 10, 0, 0)


def _points(values, interval=1, offset=0):
    """interval초 간격의 (시각, 글자, 값) 목록. offset은 첫 값의 초 위치다."""
    out = []
    for index, value in enumerate(values):
        moment = START + timedelta(seconds=offset + index * interval)
        out.append((moment, moment.strftime("%Y-%m-%d %H:%M:%S"), float(value)))
    return out


def _samples(name, metric, values, interval=1, offset=0):
    return [(name, metric, text, value) for _, text, value in _points(values, interval, offset)]


def _run(interval=1):
    return {"id": 7, "interval_sec": interval}


def _target(name, kind="linux", start_result=None):
    return {"name": name, "kind": kind, "start_result": start_result}


def _by_code(result, code):
    return [finding for finding in result["findings"] if finding["code"] == code]


# ---- 시간 글자 ----

def test_korean_duration_reads_naturally():
    assert korean_duration(171) == "2분 51초"
    assert korean_duration(45) == "45초"
    assert korean_duration(120) == "2분"
    assert korean_duration(3720) == "1시간 2분"
    assert korean_duration(3600) == "1시간"


# ---- 구간 ----

def test_segments_break_at_a_gap_and_below_the_threshold():
    points = _points([95] * 10) + _points([95] * 5, offset=20)  # 10초 뒤 3초 공백(간격 1초: 기준 3초)
    runs = _segments(points, 90.0, 1)
    assert [round(run["seconds"]) for run in runs] == [10, 5]
    assert runs[0]["first"].endswith("00:00") and runs[0]["last"].endswith("00:09")


def test_a_low_value_between_two_high_ones_splits_the_segment():
    points = _points([95, 95, 10, 95, 95])
    runs = _segments(points, 90.0, 1)
    assert [round(run["seconds"]) for run in runs] == [2, 2]


# ---- 기준의 경계 ----

def test_memory_bad_at_exactly_ninety_and_not_at_89_9():
    at_90 = build_diagnosis(_run(), [_target("서버")], _samples("서버", "mem_percent", [90.0] * 6)
                            + _samples("서버", "cpu_percent", [10.0] * 6))
    assert _by_code(at_90, "mem_high")[0]["level"] == "bad"
    below = build_diagnosis(_run(), [_target("서버")], _samples("서버", "mem_percent", [89.9] * 6)
                            + _samples("서버", "cpu_percent", [10.0] * 6))
    assert _by_code(below, "mem_high")[0]["level"] == "warn"
    assert below["level"] == "warn"


def test_memory_warn_at_eighty_and_ok_at_79_9():
    warn = build_diagnosis(_run(), [_target("서버")], _samples("서버", "mem_percent", [80.0] * 6)
                           + _samples("서버", "cpu_percent", [10.0] * 6))
    assert _by_code(warn, "mem_high")[0]["title"] == "서버의 메모리 여유가 적습니다"
    ok = build_diagnosis(_run(), [_target("서버")], _samples("서버", "mem_percent", [79.9] * 6)
                         + _samples("서버", "cpu_percent", [10.0] * 6))
    assert ok["level"] == "ok"
    assert ok["findings"] == []


# ---- CPU: 한계와 여유 ----

def test_cpu_bad_evidence_uses_the_share_the_longest_run_and_the_averages():
    high = [95.0] * 171  # 2분 51초 이어진 구간
    low = [20.0] * 129
    values = high + low  # 300개 중 171개가 90% 이상: 57%
    result = build_diagnosis(_run(), [_target("서버")], _samples("서버", "cpu_percent", values)
                             + _samples("서버", "mem_percent", [10.0] * 300))
    finding = _by_code(result, "cpu_high")[0]
    assert finding["level"] == "bad"
    assert finding["title"] == "서버의 CPU가 한계에 닿았습니다"
    average = (171 * 95 + 129 * 20) / 300
    assert finding["evidence"] == (f"전체의 57%에서 90%를 넘었고, 가장 길게는 2분 51초 이어졌습니다. "
                                   f"평균 {average:.1f}%, 최대 95.0%입니다.")
    assert finding["start"] == _points(values)[0][1]
    assert finding["end"] == _points(values)[170][1]


def test_cpu_warn_from_average_only_uses_the_busy_run_and_no_ninety_sentence():
    values = [75.0] * 8
    result = build_diagnosis(_run(), [_target("서버")], _samples("서버", "cpu_percent", values)
                             + _samples("서버", "mem_percent", [10.0] * 8))
    finding = _by_code(result, "cpu_high")[0]
    assert finding["level"] == "warn"
    assert finding["title"] == "서버의 CPU 여유가 적습니다"
    assert finding["evidence"] == "평균 75.0%, 최대 75.0%입니다."
    assert finding["start"] == _points(values)[0][1] and finding["end"] == _points(values)[7][1]


def test_cpu_bad_needs_both_the_ratio_and_a_long_run():
    # 90% 이상이 많지만 이어진 구간은 짧다: bad가 아니다(평균이 낮아 warn도 아니다)
    values = [95.0, 20.0] * 10
    result = build_diagnosis(_run(), [_target("서버")], _samples("서버", "cpu_percent", values)
                             + _samples("서버", "mem_percent", [10.0] * 20))
    assert _by_code(result, "cpu_high") == []
    assert result["level"] == "ok"


# ---- 값이 모자람 ----

def test_four_values_are_unknown_not_ok():
    result = build_diagnosis(_run(), [_target("서버")], _samples("서버", "cpu_percent", [95.0] * 4)
                             + _samples("서버", "mem_percent", [95.0] * 4))
    assert result["level"] == "unknown"
    assert [finding["code"] for finding in result["findings"]] == ["insufficient"]
    assert "판단할 값이 부족합니다" in result["findings"][0]["evidence"]


def test_no_values_at_all_is_unknown():
    result = build_diagnosis(_run(), [_target("서버")], [])
    assert result["level"] == "unknown"


def test_five_values_are_enough_to_judge():
    result = build_diagnosis(_run(), [_target("서버")], _samples("서버", "cpu_percent", [10.0] * 5)
                             + _samples("서버", "mem_percent", [10.0] * 5))
    assert result["level"] == "ok"
    assert result["findings"] == []


def test_a_device_with_too_few_values_is_not_called_fine_even_if_another_is_bad():
    targets = [_target("가"), _target("나")]
    samples = (_samples("가", "cpu_percent", [10.0] * 6) + _samples("가", "mem_percent", [10.0] * 6)
               + _samples("나", "cpu_percent", [10.0] * 2) + _samples("나", "mem_percent", [10.0] * 2))
    result = build_diagnosis(_run(), targets, samples)
    assert result["level"] == "unknown"
    assert [finding["target"] for finding in _by_code(result, "insufficient")] == ["나"]


# ---- 순서와 제외 ----

def test_bad_comes_first_then_the_target_order_then_cpu_before_memory():
    targets = [_target("가"), _target("나")]
    samples = (_samples("가", "mem_percent", [85.0] * 6) + _samples("가", "cpu_percent", [75.0] * 6)
               + _samples("나", "mem_percent", [95.0] * 6) + _samples("나", "cpu_percent", [10.0] * 6))
    result = build_diagnosis(_run(), targets, samples)
    order = [(finding["target"], finding["code"]) for finding in result["findings"]]
    assert order == [("나", "mem_high"), ("가", "cpu_high"), ("가", "mem_high")]
    assert result["level"] == "bad"


def test_targets_that_did_not_start_and_non_devices_are_left_out():
    targets = [_target("시작 못 함", start_result="not_connected"), _target("자체", kind="self"),
               _target("LLM", kind="llm"), _target("이 PC", kind="windows")]
    samples = (_samples("시작 못 함", "mem_percent", [95.0] * 6) + _samples("자체", "cpu_percent", [99.0] * 6)
               + _samples("이 PC", "mem_percent", [95.0] * 6))
    result = build_diagnosis(_run(), targets, samples)
    assert {finding["target"] for finding in result["findings"]} == {"이 PC"}  # 이 PC는 CPU 값이 없어 부족하다고만 한다
    assert _by_code(result, "mem_high")


# ---- 종류별 조치 ----

@pytest.mark.parametrize(("kind", "expected"), [
    ("windows", CPU_FIRST["windows"]),
    ("windows_remote", CPU_FIRST["windows"]),
    ("linux", CPU_FIRST["linux"]),
    ("mac", CPU_FIRST["mac"]),
])
def test_cpu_first_action_depends_on_the_os(kind, expected):
    result = build_diagnosis(_run(), [_target("서버", kind=kind)], _samples("서버", "cpu_percent", [95.0] * 30)
                             + _samples("서버", "mem_percent", [10.0] * 30))
    assert _by_code(result, "cpu_high")[0]["actions"][0] == expected


def test_memory_actions_are_three_and_depend_on_the_os():
    result = build_diagnosis(_run(), [_target("맥", kind="mac")], _samples("맥", "mem_percent", [95.0] * 6)
                             + _samples("맥", "cpu_percent", [10.0] * 6))
    actions = _by_code(result, "mem_high")[0]["actions"]
    assert actions[0] == MEM_FIRST["mac"]
    assert len(actions) == 3


def test_diagnosis_uses_the_run_interval_for_segment_length():
    # 간격 2초: 값 사이가 4초 이하면 이어진다. 길이는 끝 − 시작 + 간격.
    values = [95.0] * 6
    result = build_diagnosis(_run(interval=2), [_target("서버")], _samples("서버", "cpu_percent", values, interval=2)
                             + _samples("서버", "mem_percent", [10.0] * 6, interval=2))
    assert "12초 이어졌습니다" in _by_code(result, "cpu_high")[0]["evidence"]  # 10개 간격 2초: 10 + 간격 2


# ---- API ----

def _insert_run(path, values):
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("INSERT INTO projects (id, name, created_at) VALUES (1, '진단', '2026-12-30 10:00:00')")
        conn.execute("INSERT INTO devices (id, project_id, name, kind, host, port, username, created_at)"
                     " VALUES (1, 1, '서버', 'linux', '10.0.0.5', 22, 'me', '2026-12-30 10:00:00')")
        conn.execute("INSERT INTO runs (id, project_id, name, interval_sec, status, started_at, ended_at)"
                     " VALUES (1, 1, '측정', 1, 'completed', '2026-12-30 10:00:00', '2026-12-30 10:01:00')")
        conn.execute("INSERT INTO run_targets (run_id, device_id, name, kind, status) VALUES (1, 1, '서버', 'linux', 'completed')")
        for _, text, value in _points(values):
            conn.execute("INSERT INTO samples (run_id, time, target, metric, value) VALUES (1, ?, '서버', 'cpu_percent', ?)",
                         (text, value))
            conn.execute("INSERT INTO samples (run_id, time, target, metric, value) VALUES (1, ?, '서버', 'mem_percent', ?)",
                         (text, 10.0))
        conn.commit()


def test_api_returns_the_diagnosis_for_a_run(temp_data_dir, client):
    init_db()
    _insert_run(db_path(), [95.0] * 30)
    response = client.get("/api/runs/1/diagnosis")
    assert response.status_code == 200
    body = response.json()
    assert body["run_id"] == 1
    assert body["level"] == "bad"
    assert body["findings"][0]["code"] == "cpu_high"
    assert body["findings"][0]["target"] == "서버"


def test_api_missing_run_is_404(temp_data_dir, client):
    assert client.get("/api/runs/999/diagnosis").status_code == 404
