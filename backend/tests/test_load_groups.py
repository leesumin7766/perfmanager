"""JMeter 묶음(Transaction Controller) 구분, 실패 응답 코드, 묶음 결과, 옛 결과의 엑셀 테스트.

기대값은 tests/data/jmeter-transaction.csv(JMeter 5.6.3이 실제로 쓴 파일)를 보고 손으로 계산했다.
개별 요청 9개: GET /login 33, POST /login 42, GET /main 30, GET /dash 18, A 11, B 15, C 15(403, 실패), D 15, E 15.
묶음 5개(줄마다 1건): 1명 1회 123, 안쪽 11, 바깥 26, 실패 묶음 15(실패), 부모 방식 30.
백분위는 PERCENTILE.INC(선형 보간)다.
  개별 요청 정렬 [11, 15, 15, 15, 15, 18, 30, 33, 42]: 평균 194/9, 중앙값 15, 95백분위 33 + 0.6×9 = 38.4,
  99백분위 33 + 0.92×9 = 41.28, 최대 42. 실패율 1/9 × 100.
  개별 요청의 첫 끝 시각 1798551993955(GET /login), 마지막 1798551994120(E): 0.165초라 초당 요청 수는 없다.
"""

import io
import json
from pathlib import Path
from types import SimpleNamespace

import openpyxl
import pytest
import xlsxwriter

from perfmanager import export
from perfmanager import load_results as lr
from perfmanager.jobs.load import LoadJob
from perfmanager.load_results import (Aggregator, CsvTail, GroupEvent, JMeterEvents, K6Events, RequestEvent,
                                      UsersEvent, code_label, is_mixed_old_result)

TRANSACTION = Path(__file__).parent / "data" / "jmeter-transaction.csv"
BASE_MS = 1798551993922


def _read_transaction():
    tail = CsvTail(TRANSACTION)
    rows = tail.finish()
    return tail.header, rows


def _aggregate(header, rows, tool="jmeter"):
    events = JMeterEvents(header)
    aggregator = Aggregator()
    for row in rows:
        for event in events.feed(row):
            if isinstance(event, GroupEvent):
                aggregator.add_group(event)
            elif isinstance(event, RequestEvent):
                aggregator.add_request(event)
            elif isinstance(event, UsersEvent):
                aggregator.add_users(event)
    return aggregator, aggregator.result(tool, False, 0)


def _by_name(items):
    return {item["name"]: item for item in items}


# ---- 묶음 구분과 값 ----

def test_transaction_file_counts_only_individual_requests_in_overall():
    header, rows = _read_transaction()
    _, result = _aggregate(header, rows)
    overall = result["overall"]
    assert overall["count"] == 9
    assert overall["failed"] == 1
    assert overall["failure_percent"] == pytest.approx(100 / 9)
    assert overall["avg"] == pytest.approx(194 / 9)
    assert overall["median"] == 15
    assert overall["p95"] == pytest.approx(38.4)
    assert overall["p99"] == pytest.approx(41.28)
    assert overall["max"] == 42
    assert overall["rps"] is None  # 0.165초 동안이라 초당 요청 수를 내지 않는다


def test_transaction_file_groups_are_listed_by_name_with_their_own_values():
    header, rows = _read_transaction()
    _, result = _aggregate(header, rows)
    assert [group["name"] for group in result["groups"]] == ["1명 1회", "안쪽", "바깥", "실패 묶음", "부모 방식"]
    groups = _by_name(result["groups"])
    assert groups["1명 1회"]["count"] == 1 and groups["1명 1회"]["avg"] == 123
    assert groups["안쪽"]["avg"] == 11
    assert groups["바깥"]["avg"] == 26
    assert groups["부모 방식"]["avg"] == 30
    failing = groups["실패 묶음"]
    assert (failing["count"], failing["failed"], failing["failure_percent"]) == (1, 1, 100.0)
    assert all(group["rps"] is None for group in result["groups"])


def test_transaction_file_has_no_overall_group_average():
    header, rows = _read_transaction()
    _, result = _aggregate(header, rows)
    assert set(result["overall"]) == {"count", "failed", "failure_percent", "avg", "median", "p95", "p99", "max", "rps", "rate_seconds"}
    assert result["overall"]["count"] == 9  # 묶음 5개는 전체에 들어가지 않는다


def test_failing_request_gets_its_response_code():
    header, rows = _read_transaction()
    _, result = _aggregate(header, rows)
    names = _by_name(result["names"])
    assert names["C"]["codes"] == [{"code": "403", "count": 1}]
    assert names["A"]["codes"] == []
    assert names["GET /login"]["codes"] == []


def test_file_without_response_message_counts_every_line_as_request():
    header, rows = _read_transaction()
    keep = [i for i, name in enumerate(header) if name != "responseMessage"]
    header2 = [header[i] for i in keep]
    rows2 = [[row[i] for i in keep] for row in rows]
    _, result = _aggregate(header2, rows2)
    assert result["groups"] == []
    assert result["overall"]["count"] == 14  # 묶음 줄도 요청으로 센다(옛 동작과 같다)


def test_similar_sentences_are_not_groups():
    header = ["timeStamp", "elapsed", "label", "responseCode", "responseMessage", "success"]
    events = JMeterEvents(header)
    texts = [
        "Number of samples in transaction : 4, number of failing samples : 0.",
        "number of samples in transaction : 2, number of failing samples : 0",
        "Number of samples in transaction : 4, number of failing samples : 0 extra",
        "Number of samples in transaction : 4",
    ]
    for text in texts:
        out = list(events.feed([str(BASE_MS), "5", "X", "200", text, "true"]))
        assert len(out) == 1 and isinstance(out[0], RequestEvent), text


def test_group_only_file_is_a_result_with_no_individual_requests():
    header = ["timeStamp", "elapsed", "label", "responseCode", "responseMessage", "success"]
    rows = [[str(BASE_MS), "40", "묶음만", "", "Number of samples in transaction : 2, number of failing samples : 0", "true"]]
    aggregator, result = _aggregate(header, rows)
    assert aggregator.has_groups is True
    assert result["overall"]["count"] == 1  # 하위 요청 없이 묶음만 저장된 JMeter: 묶음 하나가 샘플 하나다(사이클 44)
    assert result["groups"][0]["name"] == "묶음만" and result["groups"][0]["avg"] == 40


def test_group_and_request_with_the_same_name_stay_apart():
    header = ["timeStamp", "elapsed", "label", "responseCode", "responseMessage", "success"]
    rows = [
        [str(BASE_MS), "10", "X", "200", "OK", "true"],
        [str(BASE_MS + 20), "500", "X", "500", "OK", "false"],
        [str(BASE_MS), "70", "X", "", "Number of samples in transaction : 2, number of failing samples : 1", "false"],
    ]
    _, result = _aggregate(header, rows)
    request = _by_name(result["names"])["X"]
    assert (request["count"], request["failed"]) == (2, 1)
    assert request["codes"] == [{"code": "500", "count": 1}]
    group = _by_name(result["groups"])["X"]
    assert (group["count"], group["failed"], group["avg"]) == (1, 1, 70)


def test_nested_group_is_counted_under_its_own_name():
    header = ["timeStamp", "elapsed", "label", "responseCode", "responseMessage", "success"]
    rows = [
        [str(BASE_MS), "9", "안", "200", "OK", "true"],
        [str(BASE_MS), "10", "안쪽 묶음", "", "Number of samples in transaction : 1, number of failing samples : 0", "true"],
        [str(BASE_MS), "20", "바깥 묶음", "", "Number of samples in transaction : 2, number of failing samples : 0", "true"],
    ]
    _, result = _aggregate(header, rows)
    assert [group["name"] for group in result["groups"]] == ["안쪽 묶음", "바깥 묶음"]
    assert result["overall"]["count"] == 1


# ---- 실패 코드와 이름 한도 ----

def test_codes_keep_ten_most_common_and_merge_the_rest():
    aggregator = Aggregator()
    codes = ["500"] * 5 + ["403"] * 3 + [f"x{i:02d}" for i in range(1, 11)]
    for i, code in enumerate(codes):
        aggregator.add_request(RequestEvent("A", BASE_MS + i, 10.0, True, code))
    names = _by_name(aggregator.result("jmeter", False, 0)["names"])
    assert names["A"]["codes"] == (
        [{"code": "500", "count": 5}, {"code": "403", "count": 3}]
        + [{"code": f"x{i:02d}", "count": 1} for i in range(1, 9)]
        + [{"code": "그 밖", "count": 2}]
    )


def test_missing_code_counts_as_no_code():
    aggregator = Aggregator()
    aggregator.add_request(RequestEvent("A", BASE_MS, 10.0, True, ""))
    names = _by_name(aggregator.result("jmeter", False, 0)["names"])
    assert names["A"]["codes"] == [{"code": "코드 없음", "count": 1}]


def test_long_code_is_cut_to_100_characters():
    aggregator = Aggregator()
    aggregator.add_request(RequestEvent("A", BASE_MS, 10.0, True, "a" * 150))
    code = _by_name(aggregator.result("jmeter", False, 0)["names"])["A"]["codes"][0]["code"]
    assert len(code) == 100


def test_group_and_request_name_limits_are_counted_separately(monkeypatch):
    monkeypatch.setattr(lr, "MAX_NAMES", 2)
    aggregator = Aggregator()
    for name in ("A", "B", "C"):
        aggregator.add_request(RequestEvent(name, BASE_MS, 10.0, False))
    for name in ("G1", "G2", "G3"):
        aggregator.add_group(GroupEvent(name, BASE_MS, 10.0, False))
    result = aggregator.result("jmeter", False, 0)
    assert [item["name"] for item in result["names"]] == ["A", "B", "그 밖"]
    assert [item["name"] for item in result["groups"]] == ["G1", "G2", "그 밖"]


# ---- k6 ----

K6_HEADER = ["metric_name", "timestamp", "metric_value", "name", "status", "error_code"]


def test_k6_status_and_error_code_give_the_failure_code():
    events = K6Events(K6_HEADER)
    out = []
    out += list(events.feed(["http_req_duration", "1000", "5", "A", "", ""]))
    out += list(events.feed(["http_req_failed", "1000", "1", "A", "0", "1000"]))
    out += list(events.feed(["http_req_duration", "2000", "5", "B", "", ""]))
    out += list(events.feed(["http_req_failed", "2000", "1", "B", "403", ""]))
    out += list(events.feed(["http_req_duration", "3000", "5", "C", "", ""]))
    out += list(events.feed(["http_req_failed", "3000", "1", "C", "0", ""]))
    assert [event.code for event in out] == ["오류 1000", "403", ""]
    assert all(event.failed for event in out)


def test_k6_without_status_columns_still_reads_and_counts_no_code():
    events = K6Events(["metric_name", "timestamp", "metric_value", "name"])
    assert list(events.feed(["http_req_duration", "1000", "5", "A"])) == []
    out = list(events.feed(["http_req_failed", "1000", "1", "A"]))
    assert out == [RequestEvent("A", 1000, 5.0, True, "")]
    aggregator = Aggregator()
    aggregator.add_request(out[0])
    assert _by_name(aggregator.result("k6", False, 0)["names"])["A"]["codes"] == [{"code": "코드 없음", "count": 1}]


# ---- 값 가리기 ----

def test_secret_in_group_name_and_code_is_masked():
    job = LoadJob.__new__(LoadJob)
    job._spec = SimpleNamespace(secrets={"s3cret"})
    job._aggregator = Aggregator()
    job._add(GroupEvent("묶음 s3cret", BASE_MS, 10.0, False))
    job._add(RequestEvent("A", BASE_MS, 10.0, True, "403 s3cret"))
    result = job._aggregator.result("jmeter", False, 0)
    assert result["groups"][0]["name"] == "묶음 ***"
    assert _by_name(result["names"])["A"]["codes"] == [{"code": "403 ***", "count": 1}]
    assert "s3cret" not in json.dumps(result, ensure_ascii=False)


# ---- 옛 결과와 엑셀 ----

def test_old_jmeter_result_gets_the_mixed_note_and_new_one_does_not():
    old = {"tool": "jmeter", "overall": {"count": 5}, "names": []}
    assert is_mixed_old_result("jmeter", False, old) is True
    assert is_mixed_old_result("jmeter", False, {**old, "groups": []}) is False
    assert is_mixed_old_result("jmeter", True, old) is False  # 주소만 넣기는 묶음이 없다
    assert is_mixed_old_result("k6", False, old) is False


def test_code_label_marks_success_codes_that_failed():
    assert code_label("200") == "200(실패로 판정)"
    assert code_label("301") == "301(실패로 판정)"
    assert code_label("403") == "403"
    assert code_label("오류 1000") == "오류 1000"


def _sheet_rows(run):
    buffer = io.BytesIO()
    workbook = xlsxwriter.Workbook(buffer, {"in_memory": True})
    sheet = workbook.add_worksheet("부하 결과")
    export._write_load_results(sheet, export._formats(workbook), run)
    workbook.close()
    return [[cell for cell in row] for row in openpyxl.load_workbook(io.BytesIO(buffer.getvalue())).active.iter_rows(values_only=True)]


def _summary(count, failed=0, avg=10.0):
    return {"count": count, "failed": failed, "failure_percent": failed / count * 100 if count else None,
            "avg": avg, "median": avg, "p95": avg, "p99": avg, "max": avg, "rps": None}


def test_excel_old_result_has_no_group_rows_and_gets_the_note():
    old = {"tool": "jmeter", "overall": _summary(5), "names": [{"name": "A", **_summary(5), }]}
    rows = _sheet_rows({"job_result": json.dumps(old), "job": json.dumps({"tool": "jmeter"})})
    assert [row[0] for row in rows[1:3]] == ["전체", "요청 이름"]
    assert rows[0][11] == "실패 코드"
    assert any(cell and "묶음과 개별 요청을 함께 센 값일 수 있습니다" in str(cell) for row in rows for cell in row)


def test_excel_new_result_lists_groups_first_with_codes_last():
    result = {"tool": "jmeter", "overall": _summary(9, 1),
              "groups": [{"name": "1명 1회", **_summary(1, 0, 123.0)}],
              "names": [{"name": "C", **_summary(1, 1, 15.0), "codes": [{"code": "403", "count": 12},
                                                                      {"code": "200", "count": 3}]}]}
    rows = _sheet_rows({"job_result": json.dumps(result), "job": json.dumps({"tool": "jmeter"})})
    assert [row[0] for row in rows[1:4]] == ["묶음", "전체", "요청 이름"]
    assert rows[1][1] == "1명 1회" and rows[1][11] is None  # 묶음 줄의 실패 코드는 비운다
    assert rows[3][11] == "403 × 12, 200(실패로 판정) × 3"
    assert not any(cell and "함께 센 값" in str(cell) for row in rows for cell in row)
