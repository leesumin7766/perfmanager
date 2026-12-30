"""초당 요청 수의 기준(사이클 43 정정): 주소 방식이 끝까지 돌면 고른 시간(또는 더 긴 실제 시간)으로 나눈다.
시나리오 파일, 멈춘 측정, 직접 종료는 첫 요청 시작부터 마지막 요청 끝까지로 나눈다. 기대값은 손으로 계산해 적는다."""

import math

from perfmanager.load_results import Aggregator, GroupEvent, RequestEvent


def _fifteen_requests():
    """3명이 5초 동안 응답 20ms, 1초 쉼으로 보낸 15건. 한 사람의 요청은 1.02초 간격, 첫 요청은 0초에 시작한다.
    마지막 요청은 4.08초에 시작해 4.10초에 끝난다. (첫 시작 0 ~ 마지막 끝 4.10초)"""
    events = []
    for _user in range(3):
        for step in range(5):
            start = step * 1020
            events.append(RequestEvent("page", start + 20, 20.0, False))
    return events


def _aggregate(events, tool="k6", planned=None):
    aggregator = Aggregator()
    for event in events:
        aggregator.add_request(event)
    return aggregator.result(tool, False, 0, planned_sec=planned)


def test_addresses_run_to_the_end_use_the_planned_five_seconds():
    # 손 계산: 15건 ÷ 5초 = 3.0 (첫 요청 끝~마지막 끝 4.1초보다 고른 5초가 길다)
    result = _aggregate(_fifteen_requests(), planned=5)
    assert result["overall"]["count"] == 15
    assert result["overall"]["rate_seconds"] == 5.0
    assert result["overall"]["rps"] == 3.0


def test_scenario_or_stopped_runs_use_first_start_to_last_end():
    # 손 계산: 첫 요청 시작 0초, 마지막 요청 끝 4.10초 → 15 ÷ 4.1 = 3.6585...
    result = _aggregate(_fifteen_requests(), planned=None)
    assert math.isclose(result["overall"]["rps"], 15 / 4.1, rel_tol=1e-9)
    assert result["overall"]["rate_seconds"] == 4.1


def test_a_single_request_still_gets_a_value_when_planned():
    single = [RequestEvent("page", 20, 20.0, False)]
    assert _aggregate(single, planned=5)["overall"]["rps"] == 0.2  # 1 ÷ 5
    # 계획 시간이 없으면 첫 요청의 시작(0)부터 끝(20ms)까지 0.02초 → 1초 미만이라 "-"
    assert _aggregate(single, planned=None)["overall"]["rps"] is None


def test_k6_names_use_the_overall_time_so_they_add_up():
    events = [RequestEvent("a", (i + 1) * 1000, 10.0, False) for i in range(10)]  # 1~10초
    events += [RequestEvent("b", (i + 1) * 1000, 10.0, False) for i in range(5)]  # 같은 시간 안의 다른 이름
    result = _aggregate(events, tool="k6", planned=None)
    overall_rate = result["overall"]["rate_seconds"]
    total = sum(item["rps"] for item in result["names"])
    assert math.isclose(total, result["overall"]["rps"], rel_tol=1e-9)  # 이름별 합이 전체와 같다
    assert all(item["rate_seconds"] == overall_rate for item in result["names"])


def test_jmeter_names_use_their_own_first_start_to_last_end():
    events = [RequestEvent("빠른 요청", (i + 1) * 300, 100.0, False) for i in range(6)]  # 끝나는 시각 0.3~1.8초
    events += [RequestEvent("느린 요청", (i + 1) * 1000, 100.0, False) for i in range(10)]  # 0.9~10초
    result = _aggregate(events, tool="jmeter", planned=None)
    by_name = {item["name"]: item for item in result["names"]}
    # 손 계산: 빠른 요청은 끝 0.3~1.8초, 걸린 시간 100ms → 시작 0.2초 ~ 마지막 끝 1.8초 = 1.6초
    assert by_name["빠른 요청"]["rate_seconds"] == 1.6
    # 손 계산: 느린 요청은 끝 1~10초, 걸린 시간 100ms → 시작 0.9초 ~ 마지막 끝 10초 = 9.1초
    assert by_name["느린 요청"]["rate_seconds"] == 9.1


def test_k6_group_only_is_zero_requests_not_a_request():
    aggregator = Aggregator()
    aggregator.add_group(GroupEvent("묶음", 1000, 50.0, False))
    result = aggregator.result("k6", False, 0)
    assert result["overall"]["count"] == 0  # k6의 group은 요청이 아니다
    assert result["groups"][0]["count"] == 1


def test_jmeter_group_only_counts_each_transaction_once():
    aggregator = Aggregator()
    aggregator.add_group(GroupEvent("묶음", 1000, 50.0, False))
    aggregator.add_group(GroupEvent("묶음", 2000, 70.0, True))
    result = aggregator.result("jmeter", False, 0)
    assert result["overall"]["count"] == 2
    assert result["overall"]["failed"] == 1


def _per_second_total(aggregator):
    values = aggregator.flush(10_000.0, final=True)
    return sum(row[2] for row in values if row[1] == "load_requests_per_sec")


def test_group_only_jmeter_per_second_sum_equals_the_summary():
    aggregator = Aggregator(group_seconds=True)
    aggregator.add_group(GroupEvent("묶음", 1000, 50.0, False))
    aggregator.add_group(GroupEvent("묶음", 2000, 70.0, False))
    result = aggregator.result("jmeter", False, 0)
    assert result["overall"]["count"] == 2
    assert _per_second_total(aggregator) == 2  # 묶음 2개는 초별 값에도 요청 2개로 들어간다


def test_jmeter_with_sub_requests_per_second_sum_equals_the_summary_no_double_count():
    aggregator = Aggregator(group_seconds=True)
    for end, duration in ((1000, 100.0), (1100, 120.0), (1500, 140.0)):  # 하위 요청이 묶음 줄보다 먼저 온다
        aggregator.add_request(RequestEvent("하위", end, duration, False))
    aggregator.add_group(GroupEvent("묶음", 1500, 500.0, False))
    result = aggregator.result("jmeter", False, 0)
    assert result["overall"]["count"] == 3
    assert _per_second_total(aggregator) == 3  # 묶음은 초별 값에 들어가지 않는다


def test_k6_group_only_per_second_is_zero():
    aggregator = Aggregator(group_seconds=False)
    aggregator.add_group(GroupEvent("묶음", 1000, 50.0, False))
    assert _per_second_total(aggregator) == 0


def test_planned_time_is_used_only_for_a_normal_end(tmp_path):
    """오류로 2초째에 끝난 주소 방식(고른 시간 30초)은 실제 걸린 시간으로 나눈다. 끝까지 돌았을 때만 30초로 나눈다."""
    from types import SimpleNamespace
    from perfmanager.jobs.load import LoadJob

    def decided(code):
        job = LoadJob.__new__(LoadJob)
        job._spec = SimpleNamespace(tool="k6", planned_sec=30.0, secrets=set())
        job._aggregator = Aggregator()
        for index in range(1, 7):  # 6건, 끝 400ms~2400ms, 걸린 시간 100ms → 첫 시작 300ms ~ 마지막 끝 2400ms
            job._aggregator.add_request(RequestEvent("page", index * 400, 100.0, False))
        job._events = SimpleNamespace(unpaired=lambda: 0, saw_http=True)
        job._error = None
        job._stop_requested = False
        job._threshold_failed = False
        job._console_tail = ""
        job._status = None
        job._result = None
        job._decide(code)
        return job._result["overall"]

    failed_early = decided(1)
    assert failed_early["rate_seconds"] == 2.1  # 손 계산: 2400 − 300 = 2100ms
    assert math.isclose(failed_early["rps"], 6 / 2.1, rel_tol=1e-9)
    finished = decided(0)
    assert finished["rate_seconds"] == 30.0  # 끝까지 돌았으므로 고른 30초
    assert math.isclose(finished["rps"], 6 / 30, rel_tol=1e-9)
