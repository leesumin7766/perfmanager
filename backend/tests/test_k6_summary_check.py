"""사이클 43: k6 결과 파일의 요약을 테스트 안에서 따로 계산해 앱의 값과 맞춘다. 앱의 Aggregator와 백분위 함수는 부르지 않는다.
요청 12개, 응답 시간은 모두 다르게 두어 백분위 보간이 드러나게 한다. 백분위는 위치 q×(개수−1)에서 선형 보간한다(PERCENTILE.INC)."""

import math

from fake_load_tool import K6_HEADER
from perfmanager.load_results import read_partial_result

BASE_MS = 1_700_000_000_000
DURATIONS = [12.0, 47.5, 5.0, 90.0, 33.0, 21.0, 64.0, 8.0, 150.0, 27.0, 41.0, 19.0]
FAILED_AT = {3, 8}  # 실패한 요청의 번호(0부터)
STEP_MS = 500  # 요청 사이 0.5초


def _rows(durations, failed_at, step_ms):
    rows = []
    for index, duration in enumerate(durations):
        moment = BASE_MS + index * step_ms
        failed = 1.0 if index in failed_at else 0.0
        for metric, value in (("http_reqs", "1.000000"), ("http_req_duration", f"{duration:.6f}"),
                              ("http_req_failed", f"{failed:.6f}")):
            rows.append(f"{metric},{moment},{value},,,,true,,GET,\"page\",HTTP/1.1,default,,200,,,,,")
    return rows


def _write(path, rows):
    path.write_text("\n".join([K6_HEADER, *rows]) + "\n", encoding="utf-8")


def _expected(durations, failed_at, step_ms):
    """테스트 안의 손 계산. 앱 함수를 쓰지 않는다."""
    ordered = sorted(durations)
    count = len(durations)

    def pct(q):
        position = q * (count - 1)
        low = math.floor(position)
        high = math.ceil(position)
        return ordered[low] + (ordered[high] - ordered[low]) * (position - low)

    # 첫 요청의 시작 = 끝 − 걸린 시간. 마지막 요청의 끝까지의 시간으로 나눈다
    span_seconds = ((count - 1) * step_ms + durations[0]) / 1000
    return {
        "count": count,
        "failed": len(failed_at),
        "failure_percent": len(failed_at) / count * 100,
        "avg": sum(durations) / count,
        "median": pct(0.5),
        "p95": pct(0.95),
        "p99": pct(0.99),
        "max": max(durations),
        "rps": count / span_seconds,
    }


def test_k6_summary_matches_a_hand_calculation(tmp_path):
    path = tmp_path / "result.csv"
    _write(path, _rows(DURATIONS, FAILED_AT, STEP_MS))
    app = read_partial_result("k6", path)["overall"]
    expected = _expected(DURATIONS, FAILED_AT, STEP_MS)
    assert app["count"] == expected["count"] == 12
    assert app["failed"] == expected["failed"] == 2
    assert math.isclose(app["failure_percent"], expected["failure_percent"], rel_tol=1e-9)
    assert math.isclose(app["avg"], expected["avg"], rel_tol=1e-9)
    assert math.isclose(app["median"], expected["median"], rel_tol=1e-9)
    assert math.isclose(app["p95"], expected["p95"], rel_tol=1e-9)  # 선형 보간: 위치 10.45
    assert math.isclose(app["p99"], expected["p99"], rel_tol=1e-9)  # 선형 보간: 위치 10.89
    assert app["max"] == expected["max"] == 150.0
    assert math.isclose(app["rps"], expected["rps"], rel_tol=1e-9)  # 요청 수 ÷ 첫 요청부터 마지막 요청까지의 초


def test_rps_is_blank_when_there_is_nothing_to_divide_by(tmp_path):
    one = tmp_path / "one.csv"
    _write(one, _rows([10.0], set(), STEP_MS))
    assert read_partial_result("k6", one)["overall"]["rps"] is None  # 요청이 1개
    same = tmp_path / "same.csv"
    _write(same, _rows([10.0, 20.0, 30.0], set(), 0))
    assert read_partial_result("k6", same)["overall"]["rps"] is None  # 모두 같은 시각
    short = tmp_path / "short.csv"
    _write(short, _rows([10.0, 20.0], set(), 400))
    assert read_partial_result("k6", short)["overall"]["rps"] is None  # 1초 미만
