"""부하 진단(30단계 사이클 3). 실패율, 응답 코드 묶음, 느린 요청, 기준 미달의 경계와 글자, 옛 결과의 안전함을 확인한다.
값은 손으로 만든 것이고 기대값도 손으로 계산한 것이다."""

import pytest

from perfmanager.diagnosis import _particle, build_diagnosis, failure_actions, response_time_text


def _summary(count, failed=0, p95=500.0, avg=200.0, codes=None, **extra):
    return {"count": count, "failed": failed, "failure_percent": failed / count * 100 if count else None,
            "avg": avg, "median": avg, "p95": p95, "p99": p95, "max": p95, "rps": 10.0, **extra}


def _name(name, count, failed=0, p95=500.0, avg=200.0, codes=None):
    return {"name": name, **_summary(count, failed, p95, avg), "codes": codes or []}


def _load(overall, names=None, threshold_failed=False, tool="k6"):
    result = {"tool": tool, "overall": overall, "threshold_failed": threshold_failed}
    if names is not None:
        result["names"] = names
    return result


RUN = {"id": 9, "interval_sec": 1}
LOAD_TARGET = {"name": "시나리오", "kind": "load", "start_result": None}


def _diagnose(load, targets=None):
    return build_diagnosis(RUN, [LOAD_TARGET] if targets is None else targets, [], load=load)


def _by_code(result, code):
    return [finding for finding in result["findings"] if finding["code"] == code]


# ---- 실패율의 경계와 글자 ----

def test_one_percent_failure_is_bad_and_just_below_is_warn():
    bad = _diagnose(_load(_summary(1000, failed=10)))
    assert _by_code(bad, "load_failed")[0]["level"] == "bad"
    warn = _diagnose(_load(_summary(1010, failed=10)))  # 0.99%
    assert _by_code(warn, "load_failed")[0]["level"] == "warn"
    assert warn["level"] == "warn"


def test_no_failure_gives_no_failure_finding():
    result = _diagnose(_load(_summary(500, failed=0)))
    assert _by_code(result, "load_failed") == []
    assert result["level"] == "ok"


def test_tiny_failure_rate_reads_as_less_than_point_one_percent():
    result = _diagnose(_load(_summary(10000, failed=5)))  # 0.05%
    assert _by_code(result, "load_failed")[0]["title"] == "요청의 0.1% 미만이 실패했습니다"


def test_failure_title_and_evidence_follow_the_spec_example():
    names = [
        _name("검색", 1500, failed=72, codes=[{"code": "503", "count": 72}]),
        _name("주문", 900, failed=27, codes=[{"code": "503", "count": 27}]),
        _name("로그인", 700, failed=0, codes=[]),
    ]
    result = _diagnose(_load(_summary(3100, failed=99), names))
    finding = _by_code(result, "load_failed")[0]
    assert finding["title"] == "요청의 3.2%가 실패했습니다"
    assert finding["evidence"] == ("3,100건 가운데 99건입니다. 실패가 많은 요청은 검색(72건), 주문(27건)이고, "
                                   "응답 코드는 503(99건)이 가장 많습니다.")
    assert finding["target"] == "시나리오"
    assert finding["metric"] is None and finding["start"] is None and finding["end"] is None


def test_code_sentence_is_dropped_when_there_are_no_codes():
    names = [_name("검색", 100, failed=5, codes=[])]
    finding = _by_code(_diagnose(_load(_summary(100, failed=5), names)), "load_failed")[0]
    assert finding["evidence"] == "100건 가운데 5건입니다. 실패가 많은 요청은 검색(5건)입니다."


# ---- 응답 코드 묶음마다 조치 ----

@pytest.mark.parametrize(("code", "tool", "expected_start"), [
    ("500", "k6", "서버 프로그램의 오류 로그에서"),
    ("501", "jmeter", "서버 프로그램의 오류 로그에서"),
    ("503", "k6", "서버가 요청을 다 받지 못했습니다"),
    ("504", "jmeter", "서버가 요청을 다 받지 못했습니다"),
    ("429", "k6", "서버의 요청 수 제한에"),
    ("401", "k6", "로그인이나 권한 문제입니다"),
    ("403", "jmeter", "로그인이나 권한 문제입니다"),
    ("404", "k6", "없는 주소를 불렀습니다"),
    ("422", "k6", "시나리오가 보내는 값이"),
    ("200", "k6", "응답은 왔지만"),
    ("302", "jmeter", "응답은 왔지만"),
    ("오류 1050", "k6", "정해진 시간 안에 응답이 오지 않았습니다"),
    ("Timeout", "jmeter", "정해진 시간 안에 응답이 오지 않았습니다"),
    ("오류 1201", "k6", "서버에 연결하지 못했습니다"),
    ("ConnectException", "jmeter", "서버에 연결하지 못했습니다"),
    ("NoHttpResponse", "jmeter", "서버에 연결하지 못했습니다"),
    ("SocketException", "jmeter", "서버에 연결하지 못했습니다"),
    ("오류 1101", "k6", "주소의 이름을 찾지 못했습니다"),
    ("UnknownHost", "jmeter", "주소의 이름을 찾지 못했습니다"),
    ("뭔지 모를 코드", "k6", "요청 탭에서 실패한 요청을 확인하고"),
])
def test_each_code_bundle_has_its_action(code, tool, expected_start):
    actions = failure_actions(code, tool)
    assert 1 <= len(actions) <= 3
    assert actions[0].startswith(expected_start)


def test_k6_timeout_code_is_not_a_timeout_for_jmeter():
    # k6의 오류 코드는 JMeter에서 같은 뜻이 아니다
    assert failure_actions("오류 1050", "jmeter")[0].startswith("요청 탭에서")


def test_the_top_code_decides_the_action():
    names = [_name("검색", 100, failed=30, codes=[{"code": "404", "count": 30}]),
             _name("주문", 100, failed=20, codes=[{"code": "503", "count": 20}])]
    finding = _by_code(_diagnose(_load(_summary(200, failed=50), names)), "load_failed")[0]
    assert finding["actions"][0].startswith("없는 주소를 불렀습니다")


def test_other_bucket_is_not_chosen_as_the_top_code():
    names = [_name("검색", 100, failed=30, codes=[{"code": "그 밖", "count": 30}, {"code": "503", "count": 2}])]
    finding = _by_code(_diagnose(_load(_summary(100, failed=30), names)), "load_failed")[0]
    assert "응답 코드는 503(2건)" in finding["evidence"]


# ---- 느린 요청 ----

def test_slow_boundary_at_three_thousand_is_bad_and_just_below_is_warn():
    bad = _diagnose(_load(_summary(30, p95=3000.0), [_name("검색", 20, p95=3000.0, avg=1000.0)]))
    assert _by_code(bad, "load_slow")[0]["level"] == "bad"
    warn = _diagnose(_load(_summary(30, p95=2999.0), [_name("검색", 20, p95=2999.0, avg=1000.0)]))
    assert _by_code(warn, "load_slow")[0]["level"] == "warn"


def test_slow_boundary_at_one_thousand_is_warn_and_just_below_is_nothing():
    warn = _diagnose(_load(_summary(30, p95=1000.0), [_name("검색", 20, p95=1000.0)]))
    assert _by_code(warn, "load_slow")[0]["level"] == "warn"
    nothing = _diagnose(_load(_summary(30, p95=999.0), [_name("검색", 20, p95=999.0)]))
    assert _by_code(nothing, "load_slow") == []


def test_nineteen_requests_are_not_judged_slow_and_twenty_are():
    nineteen = _diagnose(_load(_summary(19, p95=5000.0), [_name("검색", 19, p95=5000.0)]))
    assert _by_code(nineteen, "load_slow") == []
    twenty = _diagnose(_load(_summary(20, p95=5000.0), [_name("검색", 20, p95=5000.0)]))
    assert _by_code(twenty, "load_slow")[0]["level"] == "bad"


def test_slow_title_names_the_slowest_and_evidence_lists_three_in_order():
    names = [_name("목록", 50, p95=1500.0, avg=800.0), _name("검색", 50, p95=6800.0, avg=2900.0),
             _name("주문", 50, p95=2000.0, avg=900.0), _name("로그인", 50, p95=1200.0, avg=600.0)]
    finding = _by_code(_diagnose(_load(_summary(200), names)), "load_slow")[0]
    assert finding["title"] == "느린 요청이 있습니다: 검색"
    assert finding["evidence"] == ("검색은 느린 5%가 6.8초를 넘습니다(평균 2.9초). "
                                   "주문은 느린 5%가 2.0초를 넘습니다(평균 900ms). "
                                   "목록은 느린 5%가 1.5초를 넘습니다(평균 800ms).")
    assert finding["actions"][0] == "가장 느린 '검색'부터 서버에서 걸리는 시간을 나눠 재세요(DB 조회, 외부 호출)."


def test_response_time_text_boundaries():
    assert response_time_text(999) == "999ms"
    assert response_time_text(1000) == "1.0초"
    assert response_time_text(2900) == "2.9초"
    assert response_time_text(420) == "420ms"


def test_particle_follows_the_last_syllable():
    assert _particle("검색") == "은"
    assert _particle("카드") == "는"


# ---- 기준 미달 ----

def test_threshold_failure_is_warn_and_only_when_flagged():
    warn = _diagnose(_load(_summary(50), threshold_failed=True))
    finding = _by_code(warn, "load_threshold")[0]
    assert finding["level"] == "warn"
    assert finding["title"] == "시나리오에 정한 기준을 넘지 못했습니다"
    assert finding["actions"] == ["k6 시나리오의 thresholds에 적힌 기준과 요청 탭의 값을 견주세요."]
    assert _by_code(_diagnose(_load(_summary(50), threshold_failed=False)), "load_threshold") == []


# ---- 판단할 값, 순서, 옛 결과 ----

def test_four_requests_are_unknown_and_five_are_judged():
    four = _diagnose(_load(_summary(4, failed=0)))
    assert four["level"] == "unknown"
    assert _by_code(four, "insufficient")[0]["target"] == "시나리오"
    five = _diagnose(_load(_summary(5, failed=0)))
    assert five["level"] == "ok"


def test_load_without_devices_is_judged_and_load_comes_before_devices_at_the_same_level():
    device = {"name": "서버", "kind": "linux", "start_result": None}
    samples = [("서버", "mem_percent", f"2026-12-30 10:00:0{i}", 95.0) for i in range(6)]
    samples += [("서버", "cpu_percent", f"2026-12-30 10:00:0{i}", 10.0) for i in range(6)]
    names = [_name("검색", 100, failed=10, codes=[{"code": "503", "count": 10}])]
    result = build_diagnosis(RUN, [LOAD_TARGET, device], samples, load=_load(_summary(100, failed=10), names))
    assert [finding["code"] for finding in result["findings"]][:2] == ["load_failed", "mem_high"]
    assert result["level"] == "bad"


def test_old_result_without_names_or_codes_does_not_fail():
    result = _diagnose(_load(_summary(100, failed=5)))  # names와 codes가 없다
    finding = _by_code(result, "load_failed")[0]
    assert finding["evidence"] == "100건 가운데 5건입니다."
    assert finding["actions"][0].startswith("요청 탭에서")


def test_old_names_without_codes_and_missing_threshold_flag_do_not_fail():
    names = [{"name": "검색", "count": 30, "failed": 3, "p95": 500.0, "avg": 200.0}]  # codes 없음
    result = _diagnose({"tool": "jmeter", "overall": _summary(30, failed=3), "names": names})
    assert _by_code(result, "load_failed")[0]["evidence"] == "30건 가운데 3건입니다. 실패가 많은 요청은 검색(3건)입니다."


def test_missing_overall_means_no_load_judgement():
    result = build_diagnosis(RUN, [LOAD_TARGET], [], load={"tool": "k6"})
    assert result["findings"] == []
    assert result["level"] == "unknown"


def test_load_name_falls_back_when_no_load_target_row():
    result = build_diagnosis(RUN, [], [], load=_load(_summary(100, failed=5)))
    assert _by_code(result, "load_failed")[0]["target"] == "부하"
