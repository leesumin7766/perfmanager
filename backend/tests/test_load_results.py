"""부하 결과 읽기와 계산 테스트. 손으로 계산한 값, 그리고 실제 k6 0.50 출력(k6-sample.csv)과 비교한다."""

import time
from pathlib import Path

import pytest

from perfmanager import load_results as lr
from perfmanager.load_results import (Aggregator, CsvTail, JMeterEvents, K6Events, LoadFormatError,
                                      RequestEvent, UsersEvent)

SAMPLE = Path(__file__).parent / "data" / "k6-sample.csv"
BASE_MS = 1_800_000_000_000  # 임의의 기준 시각(밀리초)
K6_HEADER = ["metric_name", "timestamp", "metric_value", "check", "error", "error_code", "expected_response",
             "group", "method", "name", "proto", "scenario", "service", "status", "subproto", "tls_version", "url",
             "extra_tags", "metadata"]
JMETER_HEADER = ["timeStamp", "elapsed", "label", "responseCode", "responseMessage", "threadName", "dataType",
                 "success", "failureMessage", "bytes", "sentBytes", "grpThreads", "allThreads", "URL", "Latency",
                 "IdleTime", "Connect"]


def _write(path: Path, text: str, mode: str = "w") -> None:
    with open(path, mode, encoding="utf-8", newline="") as handle:
        handle.write(text)


def _k6_row(name: str, moment: int, metric: str, value: float) -> list[str]:
    row = [""] * len(K6_HEADER)
    row[K6_HEADER.index("metric_name")] = metric
    row[K6_HEADER.index("timestamp")] = str(moment)
    row[K6_HEADER.index("metric_value")] = str(value)
    row[K6_HEADER.index("name")] = name
    return row


def _events(rows: list[list[str]]) -> list:
    events = K6Events(K6_HEADER)
    out = []
    for row in rows:
        out.extend(events.feed(row))
    return out


def _read_all(path: Path) -> list[list[str]]:
    tail = CsvTail(path)
    rows = tail.poll()
    return rows + tail.finish()


# ---- CSV 읽기 ----

def test_split_line_is_read_only_when_complete(tmp_path):
    path = tmp_path / "r.csv"
    _write(path, "a,b\n1,2\n3,")  # 마지막 줄은 아직 끝나지 않았다
    tail = CsvTail(path)
    assert tail.poll() == [["1", "2"]]
    _write(path, "4\n", mode="a")
    assert tail.poll() == [["3", "4"]]
    assert tail.header == ["a", "b"]


def test_quoted_comma_and_newline_are_kept(tmp_path):
    path = tmp_path / "r.csv"
    _write(path, 'name,v\n"첫, 줄\n둘째 ""줄""",9\n')
    assert CsvTail(path).poll() == [['첫, 줄\n둘째 "줄"', "9"]]


def test_quoted_newline_split_across_reads_waits_for_the_closing_quote(tmp_path):
    path = tmp_path / "r.csv"
    _write(path, 'name,v\n"열린 줄\n')
    tail = CsvTail(path)
    assert tail.poll() == []  # 따옴표가 닫히지 않아 레코드가 끝나지 않았다
    _write(path, '닫힘",1\n', mode="a")
    assert tail.poll() == [["열린 줄\n닫힘", "1"]]


def test_empty_and_missing_files_give_nothing(tmp_path):
    empty = tmp_path / "empty.csv"
    _write(empty, "")
    assert CsvTail(empty).poll() == []
    assert CsvTail(tmp_path / "없는.csv").poll() == []


def test_header_only_file_gives_no_rows_and_keeps_header(tmp_path):
    path = tmp_path / "r.csv"
    _write(path, "a,b\n")
    tail = CsvTail(path)
    assert tail.poll() == []
    assert tail.header == ["a", "b"]


def test_last_line_without_newline_is_read_at_finish(tmp_path):
    path = tmp_path / "r.csv"
    _write(path, "a,b\n1,2")
    tail = CsvTail(path)
    assert tail.poll() == []
    assert tail.finish() == [["1", "2"]]


def test_utf8_bytes_split_between_reads_are_kept(tmp_path):
    path = tmp_path / "r.csv"
    data = "a\n가나다\n".encode("utf-8")
    with open(path, "wb") as handle:
        handle.write(data[:-4])  # 마지막 글자의 중간에서 끊는다
    tail = CsvTail(path)
    rows = tail.poll()
    with open(path, "ab") as handle:
        handle.write(data[-4:])
    rows += tail.poll()
    assert rows == [["가나다"]]


def test_reads_are_cut_into_chunks_and_nothing_is_lost(tmp_path, monkeypatch):
    """한 번에 읽는 양을 아주 작게 해도 행과 따옴표 안의 줄바꿈이 그대로 나온다."""
    monkeypatch.setattr(lr, "READ_CHUNK", 7)
    path = tmp_path / "r.csv"
    text = "a,b\n" + "".join(f'"x\n{i}",{i}\n' for i in range(50))
    _write(path, text)
    rows = _read_all(path)
    assert rows == [[f"x\n{i}", str(i)] for i in range(50)]


def test_reading_time_grows_linearly_with_the_input(tmp_path):
    """입력이 8배일 때 걸린 시간이 8배 안팎이어야 한다. 제곱으로 느려지면 크게 넘는다(예전 구현은 이보다 훨씬 느렸다)."""
    def make(path: Path, lines: int) -> None:
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(",".join(K6_HEADER) + "\n")
            row = ",".join(["http_req_duration", "1800000000000", "12.5", "", "", "", "true", "", "GET",
                            '"첫 화면, ""메인"""', "HTTP/1.1", "default"] + [""] * 7) + "\n"
            handle.write(row * lines)

    small, large = tmp_path / "small.csv", tmp_path / "large.csv"
    make(small, 10_000)   # 약 1.6MB
    make(large, 80_000)   # 약 13MB

    def timed(path: Path) -> float:
        start = time.perf_counter()
        events = K6Events(K6_HEADER)
        tail = CsvTail(path)
        for row in tail.poll() + tail.finish():
            list(events.feed(row))
        return time.perf_counter() - start

    timed(small)  # 준비 실행
    t_small = max(timed(small), 0.01)
    t_large = timed(large)
    assert t_large < 12 * t_small + 0.5, (t_small, t_large)


def test_k6_sample_read_one_row_at_a_time_matches_all_at_once(tmp_path):
    all_at_once = _read_all(SAMPLE)
    tail = CsvTail(SAMPLE)
    rows = []
    for _ in range(3):
        rows += tail.poll()
    rows += tail.finish()
    assert rows == all_at_once
    assert tail.header == K6_HEADER


# ---- k6 해석 ----

def test_k6_pairs_failed_row_with_duration_across_other_metric_rows():
    rows = [
        _k6_row("A", BASE_MS, "http_reqs", 1),
        _k6_row("A", BASE_MS, "http_req_duration", 12.5),
        _k6_row("A", BASE_MS, "http_req_blocked", 1),
        _k6_row("A", BASE_MS, "http_req_failed", 1),
    ]
    assert _events(rows) == [RequestEvent("A", BASE_MS, 12.5, True)]


def test_k6_same_name_and_time_pairs_in_order():
    rows = [
        _k6_row("A", BASE_MS, "http_req_duration", 1),
        _k6_row("A", BASE_MS, "http_req_duration", 2),
        _k6_row("A", BASE_MS, "http_req_failed", 0),
        _k6_row("A", BASE_MS, "http_req_failed", 1),
    ]
    assert _events(rows) == [RequestEvent("A", BASE_MS, 1.0, False), RequestEvent("A", BASE_MS, 2.0, True)]


def test_k6_column_order_does_not_matter():
    shuffled = ["name", "metric_value", "timestamp", "metric_name"]
    events = K6Events(shuffled)
    assert list(events.feed(["X", "1", str(BASE_MS), "http_req_duration"])) == []
    assert list(events.feed(["X", "0", str(BASE_MS), "http_req_failed"])) == [
        RequestEvent("X", BASE_MS, 1.0, False)]


def test_k6_vus_rows_become_user_events():
    assert _events([_k6_row("", BASE_MS, "vus", 4)]) == [UsersEvent(BASE_MS, 4.0)]


def test_k6_missing_column_is_a_format_error():
    with pytest.raises(LoadFormatError) as info:
        K6Events(["metric_name", "timestamp"])  # metric_value가 없다
    assert "metric_value" in str(info.value)


def test_k6_sample_matches_k6_own_numbers():
    """k6 0.50이 직접 계산한 값: 평균 23.74, 중앙값 19.9, 95백분위 69.98, 최대 96.85(표시는 버림).
    값은 0.01ms 안에서 같아야 한다."""
    tail = CsvTail(SAMPLE)
    rows = tail.poll() + tail.finish()
    events = K6Events(tail.header)
    agg = Aggregator()
    for row in rows:
        for event in events.feed(row):
            if isinstance(event, RequestEvent):
                agg.add_request(event)
    overall = agg.result("k6", False, events.unpaired())["overall"]
    assert overall["count"] == 100
    assert overall["failed"] == 50
    assert overall["failure_percent"] == pytest.approx(50.0)
    assert overall["avg"] == pytest.approx(23.74, abs=0.01)
    assert overall["median"] == pytest.approx(19.9, abs=0.01)
    assert overall["p95"] == pytest.approx(69.98, abs=0.01)
    assert overall["max"] == pytest.approx(96.85, abs=0.01)


def test_k6_sample_names_are_split():
    tail = CsvTail(SAMPLE)
    rows = tail.poll() + tail.finish()
    events = K6Events(tail.header)
    agg = Aggregator()
    for row in rows:
        for event in events.feed(row):
            if isinstance(event, RequestEvent):
                agg.add_request(event)
    names = {item["name"]: item for item in agg.result("k6", False, 0)["names"]}
    assert names['첫 화면, "메인"']["count"] == 50
    assert names["http://host.docker.internal:8090/bad"]["failed"] == 50


# ---- JMeter 해석 ----

def _jmeter_row(start, elapsed, label, success, threads="") -> list[str]:
    row = [""] * len(JMETER_HEADER)
    for name, value in {"timeStamp": str(start), "elapsed": str(elapsed), "label": label,
                        "success": success, "allThreads": threads}.items():
        row[JMETER_HEADER.index(name)] = value
    return row


def test_jmeter_row_end_time_is_start_plus_elapsed():
    events = JMeterEvents(JMETER_HEADER)
    out = list(events.feed(_jmeter_row(BASE_MS, 250, "로그인", "true", "3")))
    assert out == [RequestEvent("로그인", BASE_MS + 250, 250.0, False), UsersEvent(BASE_MS + 250, 3.0)]


def test_jmeter_failed_when_success_is_not_true():
    events = JMeterEvents(JMETER_HEADER)
    out = list(events.feed(_jmeter_row(BASE_MS, 5, "x", "false")))
    assert out[0].failed is True


def test_jmeter_missing_column_is_a_format_error():
    with pytest.raises(LoadFormatError) as info:
        JMeterEvents(["timeStamp", "label", "success"])  # elapsed가 없다
    assert "elapsed" in str(info.value)


# ---- 초별 값 ----

def _agg_with(requests: list[tuple[int, float, bool]], users: list[tuple[int, float]] = ()):
    agg = Aggregator()
    for end_ms, duration, failed in requests:
        agg.add_request(RequestEvent("A", end_ms, duration, failed))
    for ms, value in users:
        agg.add_users(UsersEvent(ms, value))
    return agg


def test_second_values_are_computed_from_its_requests():
    sec = 1_800_000_010  # 초 단위 값
    agg = _agg_with([(sec * 1000 + 100, 10.0, False), (sec * 1000 + 500, 30.0, True)],
                    users=[(sec * 1000 + 900, 7.0)])
    rows = agg.flush(sec + 10, final=True)
    values = {metric: value for second, metric, value in rows if second == sec}
    assert values["load_requests_per_sec"] == 2
    assert values["load_response_avg_ms"] == pytest.approx(20.0)
    assert values["load_response_p95_ms"] == pytest.approx(29.0)
    assert values["load_error_percent"] == pytest.approx(50.0)
    assert values["load_users"] == 7.0


def test_second_is_saved_only_after_three_seconds_have_passed():
    sec = 1_800_000_010
    agg = _agg_with([(sec * 1000 + 100, 10.0, False)])
    assert agg.flush(sec + 3) == []  # 아직 3초가 지나지 않았다
    rows = agg.flush(sec + 4)
    assert any(metric == "load_requests_per_sec" and value == 1 for _, metric, value in rows)


def test_late_line_for_a_saved_second_is_counted_not_saved_again():
    sec = 1_800_000_010
    agg = _agg_with([(sec * 1000 + 100, 10.0, False)])
    agg.flush(sec + 10)  # 저장했다
    agg.add_request(RequestEvent("A", sec * 1000 + 200, 12.0, False))
    assert agg.late == 1
    assert agg.flush(sec + 20, final=True) == []  # 초별 값에는 새 행이 없다
    assert agg.result("k6", False, 0)["overall"]["count"] == 2  # 전체 결과에는 들어 있다
    assert agg.result("k6", False, 0)["late_samples"] == 1


def test_zero_requests_between_activity_are_saved_as_zero_only():
    base = 1_800_000_000
    agg = _agg_with([(base * 1000 + 100, 5.0, False), (base * 1000 + 30_100, 5.0, False)])
    rows = agg.flush(base + 100, final=True)
    zero_seconds = sorted({second for second, metric, value in rows
                           if metric == "load_requests_per_sec" and value == 0})
    assert zero_seconds == list(range(base + 1, base + 30))  # 사이의 빈 초는 0
    for second, metric, value in rows:
        if second in zero_seconds:
            assert metric == "load_requests_per_sec"  # 응답 시간과 실패율은 저장하지 않는다


def test_no_zero_before_the_first_or_after_the_last_result():
    base = 1_800_000_000
    agg = _agg_with([(base * 1000 + 500, 5.0, False)])
    rows = agg.flush(base + 100, final=True)
    assert [second for second, metric, value in rows if metric == "load_requests_per_sec" and value == 0] == []


def test_zero_needs_a_result_within_sixty_seconds_on_both_sides():
    """결과가 0초와 100초에 있다. 앞에도 뒤에도 60초 안에 결과가 있는 초(40~60초)만 0이다."""
    base = 1_800_000_000
    agg = _agg_with([(base * 1000 + 100, 5.0, False), (base * 1000 + 100_000, 5.0, False)])
    rows = agg.flush(base + 200, final=True)
    zeros = sorted(s for s, m, v in rows if m == "load_requests_per_sec" and v == 0)
    assert zeros == list(range(base + 40, base + 61))  # 60초 떨어진 것까지 든다

def test_zero_waits_for_a_later_result_when_not_final():
    base = 1_800_000_000
    agg = _agg_with([(base * 1000 + 100, 5.0, False)])
    early = agg.flush(base + 10)
    assert [s for s, m, v in early if m == "load_requests_per_sec" and v == 0] == []  # 뒤의 결과를 아직 모른다
    agg.add_request(RequestEvent("A", (base + 25) * 1000 + 100, 5.0, False))
    later = agg.flush(base + 40)
    assert [s for s, m, v in later if m == "load_requests_per_sec" and v == 0] != []  # 뒤에 결과가 왔으므로 0을 저장한다

def test_names_are_split_up_to_the_limit_and_the_rest_are_other(monkeypatch):
    monkeypatch.setattr(lr, "MAX_NAMES", 2)
    agg = Aggregator()
    for index, name in enumerate(["a", "b", "c", "d"]):
        agg.add_request(RequestEvent(name, BASE_MS + index, 1.0, False))
    names = [item["name"] for item in agg.result("k6", False, 0)["names"]]
    assert names == ["a", "b", lr.OTHER_NAME]
    assert agg.result("k6", False, 0)["names"][2]["count"] == 2


def test_rps_is_left_out_when_the_span_is_under_one_second():
    agg = Aggregator()
    agg.add_request(RequestEvent("a", BASE_MS, 1.0, False))
    agg.add_request(RequestEvent("a", BASE_MS + 500, 1.0, False))
    assert agg.result("k6", False, 0)["overall"]["rps"] is None


def test_rps_uses_first_to_last_completion():
    agg = Aggregator()
    for index in range(11):
        agg.add_request(RequestEvent("a", BASE_MS + index * 100, 1.0, False))  # 1.0초 동안 11건
    # 손 계산: 첫 요청은 끝 BASE, 걸린 시간 1ms라 시작 BASE-1ms. 마지막 끝 BASE+1000ms → 1.001초. 11 ÷ 1.001
    assert agg.result("k6", False, 0)["overall"]["rps"] == pytest.approx(11 / 1.001)


def test_empty_result_has_no_numbers():
    result = Aggregator().result("k6", False, 0)
    assert result["overall"]["count"] == 0
    assert result["overall"]["avg"] is None
    assert result["names"] == []
