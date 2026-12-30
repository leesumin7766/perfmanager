"""엑셀 저장 서버 테스트(6-1). 파일은 openpyxl로 다시 읽어 기대값과 비교한다.

기대값은 여기에 직접 적었다. export.py의 함수로 기대값을 만들지 않는다.
"""

import glob
import io
import json
import os
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from datetime import datetime
from urllib.parse import unquote

import pytest
from openpyxl import load_workbook

from perfmanager import export
from perfmanager.db import connect, db_path

T0 = datetime(2026, 12, 26, 10, 0, 0)


def _dt(second: int) -> datetime:
    return datetime(2026, 12, 26, 10, 0, second)


def _stamp(second: int) -> str:
    return f"2026-12-26 10:00:{second:02d}"


def _project(client, name="시험"):
    return client.post("/api/projects", json={"name": name}).json()["id"]


def _device(client, project, name, kind):
    body = {"name": name, "kind": kind}
    if kind == "linux":
        body.update({"host": "127.0.0.1", "port": 2222, "username": "tester", "key_path": "/unused/key"})
    return client.post(f"/api/projects/{project}/devices", json=body).json()["id"]


def _run(project, targets, samples=(), *, status="completed", started="2026-12-26 10:00:00",
         ended="2026-12-26 10:00:05", name="측정", interval=1, errors=None, missing=None):
    """targets: (장비 id 또는 None, 이름, 종류). samples: (대상, 지표, 시각, 값)."""
    errors = errors or {}
    missing = missing or {}
    with closing(connect()) as conn, conn:
        cursor = conn.execute(
            "INSERT INTO runs (project_id, name, interval_sec, duration_sec, status, started_at, ended_at)"
            " VALUES (?, ?, ?, NULL, ?, ?, ?)",
            (project, name, interval, status, started, ended),
        )
        run_id = cursor.lastrowid
        for device_id, target_name, kind in targets:
            error = errors.get(target_name)
            conn.execute(
                "INSERT INTO run_targets (run_id, device_id, name, kind, status, error, missing_metrics)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (run_id, device_id, target_name, kind, "failed" if error else "completed", error,
                 json.dumps(missing.get(target_name, []))),
            )
        conn.executemany(
            "INSERT INTO samples (run_id, time, target, metric, value) VALUES (?, ?, ?, ?, ?)",
            [(run_id, moment, target, metric, value) for target, metric, moment, value in samples],
        )
    return run_id


def _export(client, run_id):
    return client.get(f"/api/runs/{run_id}/export")


def _book(response):
    return load_workbook(io.BytesIO(response.content), data_only=True)


def _rows(sheet):
    return [list(row) for row in sheet.iter_rows(values_only=True)]


def _has_prefix(rows, prefix):
    """행의 앞부분이 prefix와 같은 행이 있는지. 뒤쪽의 빈 칸은 보지 않는다."""
    return any(row[:len(prefix)] == prefix for row in rows)


def _basic(client):
    """장비 PC(Windows), DB(Linux), perfmanager. PC는 CPU 세 값과 메모리 한 값, DB는 메모리 한 값."""
    project = _project(client)
    pc = _device(client, project, "PC", "windows")
    db = _device(client, project, "DB", "linux")
    samples = [
        ("PC", "cpu_percent", _stamp(0), 10.0),
        ("PC", "cpu_percent", _stamp(1), 20.0),
        ("PC", "cpu_percent", _stamp(2), 30.0),
        ("PC", "mem_percent", _stamp(0), 50.0),
        ("DB", "cpu_percent", _stamp(0), 5.0),
        ("DB", "mem_percent", _stamp(0), 60.0),
        ("perfmanager", "cpu_percent", _stamp(0), 1.0),
        ("perfmanager", "mem_percent", _stamp(0), 2.0),
    ]
    run_id = _run(
        project,
        [(pc, "PC", "windows"), (db, "DB", "linux"), (None, "perfmanager", "self")],
        samples,
        ended="2026-12-26 10:00:05",
        errors={},
        missing={"DB": ["disk_write_bytes_per_sec"]},
    )
    return project, run_id


# ---- 시트 이름, 순서, 측정 정보 ----

def test_sheet_names_order_and_info(client):
    project, run_id = _basic(client)
    response = _export(client, run_id)
    assert response.status_code == 200
    assert response.headers["content-type"] == export.EXPORT_MIME
    book = _book(response)
    assert book.sheetnames == ["측정 정보", "통계", "측정 공백", "1_PC", "2_DB", "3_perfmanager"]

    info = _rows(book["측정 정보"])
    assert _has_prefix(info, ["프로젝트", "시험"])
    assert _has_prefix(info, ["측정 이름", "측정"])
    assert _has_prefix(info, ["상태", "완료"])
    assert _has_prefix(info, ["걸린 시간", "5초"])
    assert _has_prefix(info, ["측정 간격(초)", 1])
    start_row = [row for row in info if row[0] == "시작 시각"][0]
    assert start_row[1] == T0
    end_row = [row for row in info if row[0] == "종료 시각"][0]
    assert end_row[1] == _dt(5)

    header = ["장비", "종류", "상태", "오류", "측정하지 못한 항목", "값 시트", "도구 출력 원문"]
    index = info.index(header)
    assert info[index + 1] == ["PC", "Windows", "완료", None, "없음", "1_PC", None]
    assert info[index + 2] == ["DB", "Linux", "완료", None, "디스크 쓰기", "2_DB", None]
    assert info[index + 3] == ["perfmanager", "perfmanager 자체 사용량", "완료", None, "없음", "3_perfmanager", None]


def test_info_notes_appear_only_when_they_apply(client):
    project = _project(client)
    pc = _device(client, project, "PC", "windows")
    run_id = _run(project, [(pc, "PC", "windows")], [("PC", "cpu_percent", _stamp(0), 1.0)])
    info = [row[0] for row in _rows(_book(_export(client, run_id))["측정 정보"])]
    text = " ".join(str(item) for item in info if item)
    assert "Linux는 네트워크를 측정하지 않습니다." not in text
    assert "메모리는 Windows와 Linux" not in text
    assert "perfmanager 자체 사용량은" not in text


def test_info_notes_for_linux_self_and_mixed_memory(client):
    project, run_id = _basic(client)
    info = [row[0] for row in _rows(_book(_export(client, run_id))["측정 정보"]) if row[0]]
    assert "Linux는 네트워크를 측정하지 않습니다." in info
    assert "메모리는 Windows와 Linux의 계산 기준이 달라 직접 비교할 때 주의하세요." in info
    assert any(item.startswith("perfmanager 자체 사용량은 perfmanager 프로세스만 센 값입니다.") for item in info)


# ---- 통계: stats.py 값을 그대로, 없는 칸은 비움 ----

def test_stats_sheet_matches_api_and_hand_values(client):
    project, run_id = _basic(client)
    book = _book(_export(client, run_id))
    rows = _rows(book["통계"])
    assert rows[0] == ["장비", "지표", "단위", "평균", "최대", "95백분위", "값 개수", "마지막 값"]

    cpu = [row for row in rows if row[0] == "PC (Windows)" and row[1] == "CPU 사용률"][0]
    assert cpu[2] == "%"
    assert cpu[3] == pytest.approx(20.0)  # (10 + 20 + 30) / 3
    assert cpu[4] == 30.0
    assert cpu[5] == pytest.approx(29.0)  # PERCENTILE.INC: 20 + 10 × 0.9
    assert cpu[6] == 3

    stats = client.get(f"/api/runs/{run_id}/stats").json()
    by_name = {target["name"]: target for target in stats["targets"]}
    for row in rows[1:]:
        label, metric_label = row[0], row[1]
        name = "perfmanager" if label == "perfmanager 자체 사용량" else label.split(" (")[0]
        metric = {
            "CPU 사용률": "cpu_percent", "메모리 사용률": "mem_percent",
            "디스크 읽기": "disk_read_bytes_per_sec", "디스크 쓰기": "disk_write_bytes_per_sec",
            "네트워크 수신": "net_recv_bytes_per_sec", "네트워크 송신": "net_sent_bytes_per_sec",
        }[metric_label]
        summary = by_name[name]["metrics"].get(metric)
        if summary is None:
            assert row[3:7] == [None, None, None, None]  # 값이 없는 칸은 비운다(0이 아니다)
        else:
            assert row[3] == summary["avg"]
            assert row[4] == summary["max"]
            assert row[5] == summary["p95"]
            assert row[6] == summary["count"]


def test_stats_sheet_lists_every_metric_even_without_values(client):
    project, run_id = _basic(client)
    rows = _rows(_book(_export(client, run_id))["통계"])
    db_rows = [row for row in rows if row[0] == "DB (Linux)"]
    assert [row[1] for row in db_rows] == ["CPU 사용률", "메모리 사용률", "디스크 읽기", "디스크 쓰기"]
    disk_write = [row for row in db_rows if row[1] == "디스크 쓰기"][0]
    assert disk_write[2] == "B/s"
    assert disk_write[3:7] == [None, None, None, None]


# ---- 측정 공백 ----

def test_gap_sheet_lists_middle_gap(client):
    project = _project(client)
    pc = _device(client, project, "PC", "windows")
    samples = [
        ("PC", "cpu_percent", _stamp(0), 1.0),
        ("PC", "cpu_percent", _stamp(1), 2.0),
        ("PC", "cpu_percent", _stamp(10), 3.0),  # 1초 → 10초: 9초 차이, 기준 3초 이상
    ]
    run_id = _run(project, [(pc, "PC", "windows")], samples, ended="2026-12-26 10:00:10")
    rows = _rows(_book(_export(client, run_id))["측정 공백"])
    assert rows == [
        ["장비", "시작", "끝", "길이(초)"],
        ["PC (Windows)", _dt(1), _dt(10), 9],
    ]


def test_gap_sheet_says_none_when_no_gap(client):
    project = _project(client)
    pc = _device(client, project, "PC", "windows")
    samples = [("PC", "cpu_percent", _stamp(s), float(s)) for s in range(6)]
    run_id = _run(project, [(pc, "PC", "windows")], samples, ended="2026-12-26 10:00:05")
    rows = _rows(_book(_export(client, run_id))["측정 공백"])
    assert rows == [["장비", "시작", "끝", "길이(초)"], ["없음", None, None, None]]


# ---- 장비별 값: 전체 비교, 같은 시각 여러 값, 형식 ----

HEADER = ["시각", "CPU 사용률 (%)", "메모리 사용률 (%)", "디스크 읽기 (B/s)", "디스크 쓰기 (B/s)",
          "네트워크 수신 (B/s)", "네트워크 송신 (B/s)"]


def test_value_sheet_contents_exactly(client):
    project, run_id = _basic(client)
    rows = _rows(_book(_export(client, run_id))["1_PC"])
    assert rows == [
        HEADER,
        [_dt(0), 10.0, 50.0, None, None, None, None],
        [_dt(1), 20.0, None, None, None, None, None],
        [_dt(2), 30.0, None, None, None, None, None],
    ]


def test_same_second_values_split_into_rows_and_none_are_lost(client):
    project = _project(client)
    pc = _device(client, project, "PC", "windows")
    samples = [
        ("PC", "cpu_percent", _stamp(0), 10.0),
        ("PC", "cpu_percent", _stamp(0), 90.0),  # 같은 초의 두 번째 값
        ("PC", "cpu_percent", _stamp(0), 40.0),  # 세 번째 값
        ("PC", "mem_percent", _stamp(0), 50.0),
        ("PC", "cpu_percent", _stamp(1), 11.0),
        ("PC", "cpu_percent", _stamp(2), 12.0),  # 메모리가 없는 초
        ("PC", "cpu_percent", _stamp(2), 13.0),
        ("PC", "mem_percent", _stamp(2), 1.0),
        ("PC", "mem_percent", _stamp(2), 2.0),
        ("PC", "mem_percent", _stamp(2), 3.0),  # 메모리가 세 개일 때 행이 더 나뉜다
    ]
    run_id = _run(project, [(pc, "PC", "windows")], samples, ended="2026-12-26 10:00:02")
    rows = _rows(_book(_export(client, run_id))["1_PC"])
    assert rows == [
        HEADER,
        [_dt(0), 10.0, 50.0, None, None, None, None],
        [_dt(0), 90.0, None, None, None, None, None],
        [_dt(0), 40.0, None, None, None, None, None],
        [_dt(1), 11.0, None, None, None, None, None],
        [_dt(2), 12.0, 1.0, None, None, None, None],
        [_dt(2), 13.0, 2.0, None, None, None, None],
        [_dt(2), None, 3.0, None, None, None, None],
    ]


def test_numbers_are_not_rounded_and_formats_are_set(client):
    project = _project(client)
    pc = _device(client, project, "PC", "windows")
    samples = [
        ("PC", "cpu_percent", _stamp(0), 12.3456789),
        ("PC", "disk_read_bytes_per_sec", _stamp(0), 1234567.891),
    ]
    run_id = _run(project, [(pc, "PC", "windows")], samples)
    book = _book(_export(client, run_id))
    sheet = book["1_PC"]
    assert sheet["A2"].value == T0
    assert sheet["A2"].number_format == "yyyy-mm-dd hh:mm:ss"
    assert sheet["B2"].value == 12.3456789
    assert sheet["B2"].number_format == "0.0"
    assert sheet["D2"].value == 1234567.891
    assert sheet["D2"].number_format == "#,##0"


# ---- 이름: 수식, 링크, 숫자, 금지 글자, 길이, 이모지, 대소문자 ----

def test_names_are_text_and_sheet_names_are_safe(client):
    project = _project(client)
    names = ["=1+1", "http://a", "00123", "A/B:C", "😀측정", "pc", "PC", "ㄱ" * 40, "보고서'", "a[b]?"]
    targets = [(None, name, "windows") for name in names]
    samples = [(name, "cpu_percent", _stamp(0), float(index)) for index, name in enumerate(names)]
    run_id = _run(project, targets, samples)
    book = _book(_export(client, run_id))
    assert book.sheetnames[3:] == [
        "1_=1+1",
        "2_http___a",
        "3_00123",
        "4_A_B_C",
        "5_😀측정",
        "6_pc",
        "7_PC",
        "8_" + "ㄱ" * 29,
        "9_보고서_",
        "10_a_b__",
    ]
    for sheet_name in book.sheetnames:
        assert len(sheet_name.encode("utf-16-le")) // 2 <= 31

    info = book["측정 정보"]
    values = {cell.value: cell for row in info.iter_rows() for cell in row if isinstance(cell.value, str)}
    for name in ["=1+1", "http://a", "00123"]:
        assert values[name].data_type == "s"  # 수식이나 링크, 숫자가 아니라 글자
    assert values["=1+1"].data_type == "s"


def test_sheet_name_truncation_keeps_surrogate_pairs(client):
    name = export.sheet_name(1, "😀" * 20)
    assert name == "1_" + "😀" * 14  # 31자 안에서 글자 중간을 자르지 않는다
    name.encode("utf-16")  # 깨진 서로게이트가 있으면 여기서 실패한다


# ---- 파일 이름과 헤더 ----

def test_filename_rules():
    stamp = "2026-12-26 10:00:01"
    assert export.export_filename("프로젝트 A", "측정", stamp) == "프로젝트 A_측정_20261226-100001.xlsx"
    assert export.export_filename("a<b>c", 'x/y\\z|?*"', stamp) == \
        "a_b_c" + "_" + "x_y_z" + "____" + "_" + "20261226-100001" + ".xlsx"
    assert export.export_filename("a\nb", "c\r\nd", stamp) == "a_b_c__d_20261226-100001.xlsx"
    long_name = "가" * 60
    assert export.export_filename(long_name, "측정", stamp) == "가" * 50 + "_측정_20261226-100001.xlsx"


def test_content_disposition_is_one_line_and_decodes(client):
    value = export.content_disposition("프로젝트_측정_20261226-100001.xlsx")
    assert "\n" not in value and "\r" not in value
    assert value.startswith('attachment; filename="perfmanager.xlsx"; filename*=UTF-8\'\'')
    assert unquote(value.split("UTF-8''", 1)[1]) == "프로젝트_측정_20261226-100001.xlsx"


def test_response_headers_carry_korean_file_name(client):
    project = _project(client, "프로젝트")
    pc = _device(client, project, "PC", "windows")
    run_id = _run(project, [(pc, "PC", "windows")], [("PC", "cpu_percent", _stamp(0), 1.0)], name="측정")
    response = _export(client, run_id)
    disposition = response.headers["content-disposition"]
    assert "\n" not in disposition
    assert unquote(disposition.split("UTF-8''", 1)[1]) == "프로젝트_측정_20261226-100000.xlsx"


# ---- 404, 409, 실패한 측정, 값 없는 장비, 삭제된 장비, 프로젝트 삭제 ----

def test_missing_run_is_404(client):
    response = client.get("/api/runs/999999/export")
    assert response.status_code == 404
    assert response.json()["detail"] == "측정을 찾을 수 없습니다."


def test_running_run_is_409(client):
    project = _project(client)
    pc = _device(client, project, "PC", "windows")
    run_id = _run(project, [(pc, "PC", "windows")], status="running", ended=None)
    response = _export(client, run_id)
    assert response.status_code == 409
    assert response.json()["detail"] == "진행 중인 측정은 저장할 수 없습니다. 끝난 뒤에 다시 시도하세요."


def test_failed_run_exports_saved_values_and_error_text(client):
    project = _project(client)
    pc = _device(client, project, "PC", "windows")
    run_id = _run(
        project,
        [(pc, "PC", "windows")],
        [("PC", "cpu_percent", _stamp(0), 7.0)],
        status="failed",
        errors={"PC": "장비 'PC': 연결이 끊겼습니다."},
    )
    response = _export(client, run_id)
    assert response.status_code == 200
    book = _book(response)
    info = _rows(book["측정 정보"])
    assert _has_prefix(info, ["PC", "Windows", "실패", "장비 'PC': 연결이 끊겼습니다.", "없음", "1_PC"])
    assert _rows(book["1_PC"])[1] == [T0, 7.0, None, None, None, None, None]


def test_device_without_values_gets_header_only_sheet(client):
    project = _project(client)
    pc = _device(client, project, "PC", "windows")
    run_id = _run(project, [(pc, "PC", "windows")], [])
    book = _book(_export(client, run_id))
    assert _rows(book["1_PC"]) == [HEADER]


def test_deleted_device_is_listed_after_registered_devices(client):
    project = _project(client)
    pc = _device(client, project, "PC", "windows")
    gone = _device(client, project, "옛 서버", "linux")
    run_id = _run(
        project,
        [(gone, "옛 서버", "linux"), (pc, "PC", "windows"), (None, "perfmanager", "self")],
        [("옛 서버", "cpu_percent", _stamp(0), 3.0)],
    )
    assert client.delete(f"/api/devices/{gone}").status_code == 204
    response = _export(client, run_id)
    assert response.status_code == 200
    book = _book(response)
    assert book.sheetnames[3:] == ["1_PC", "2_옛 서버", "3_perfmanager"]
    assert _rows(book["2_옛 서버"])[1] == [T0, 3.0, None, None, None]  # Linux 시트는 지표 4개 열


def test_project_deleted_mid_export_is_404(client, monkeypatch):
    project, run_id = _basic(client)
    real = export._write_value_sheet

    def delete_project_then_write(sheet, formats, metrics, by_time):
        with closing(connect()) as other:
            other.execute("DELETE FROM projects WHERE id = ?", (project,))
            other.commit()
        return real(sheet, formats, metrics, by_time)

    monkeypatch.setattr(export, "_write_value_sheet", delete_project_then_write)
    response = _export(client, run_id)
    assert response.status_code == 404
    assert response.json()["detail"] == "측정을 찾을 수 없습니다."


# ---- 비밀 정보 ----

def test_host_user_and_key_path_are_not_in_the_file(client):
    project = _project(client)
    secret = client.post(f"/api/projects/{project}/devices", json={
        "name": "DB", "kind": "linux", "host": "10.9.8.7", "port": 2222,
        "username": "secretuser", "key_path": "/keys/secret-key.pem",
    }).json()["id"]
    run_id = _run(project, [(secret, "DB", "linux")], [("DB", "cpu_percent", _stamp(0), 5.0)])
    response = _export(client, run_id)
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        for name in archive.namelist():
            text = archive.read(name).decode("utf-8", errors="replace")
            for secret_text in ["10.9.8.7", "secretuser", "secret-key.pem", "/keys/", "2222"]:
                assert secret_text not in text, f"{secret_text} 가 {name}에 있습니다"


# ---- 임시 파일과 쓰기 중 DB 접근 ----

def test_failure_leaves_no_temp_files_and_no_file(client, monkeypatch):
    project, run_id = _basic(client)
    scratch_before = set(glob.glob(os.path.join(tempfile.gettempdir(), "perfmanager-xlsx-*")))
    data_before = set(os.listdir(os.path.dirname(db_path())))

    def disk_full(*args, **kwargs):
        raise OSError(28, "디스크가 가득 찼습니다")

    monkeypatch.setattr(export, "_write_value_sheet", disk_full)
    response = _export(client, run_id)
    assert response.status_code == 500
    detail = response.json()["detail"]
    assert detail.startswith("엑셀 파일을 만들지 못했습니다: ")
    assert "디스크가 가득 찼습니다" in detail  # 원래 오류가 그대로 나온다
    assert "WinError 32" not in detail  # 임시 폴더를 지우다 난 오류로 바뀌지 않는다
    assert set(glob.glob(os.path.join(tempfile.gettempdir(), "perfmanager-xlsx-*"))) == scratch_before
    assert set(os.listdir(os.path.dirname(db_path()))) == data_before


def test_writes_from_other_connections_succeed_during_export(client, monkeypatch):
    """읽기가 끝난 뒤 파일을 쓰는 동안 다른 연결이 DB에 쓸 수 있어야 한다.
    읽기 연결이 열려 있었다면 이 쓰기는 database is locked로 실패한다."""
    project, run_id = _basic(client)
    running = _run(project, [], status="running", ended=None, name="진행 중")
    real = export._write_value_sheet
    outcomes = []

    def write_from_another_connection(sheet, formats, metrics, by_time):
        other = sqlite3.connect(db_path(), timeout=0)
        try:
            other.execute(
                "INSERT INTO samples (run_id, time, target, metric, value) VALUES (?, ?, ?, ?, ?)",
                (running, _stamp(0), "PC", "cpu_percent", 1.0),
            )
            other.commit()
            outcomes.append("saved")
        finally:
            other.close()
        return real(sheet, formats, metrics, by_time)

    monkeypatch.setattr(export, "_write_value_sheet", write_from_another_connection)
    response = _export(client, run_id)
    assert response.status_code == 200
    # 값을 쓰는 단계는 장비마다 한 번씩 불린다: PC, DB, perfmanager
    assert outcomes == ["saved", "saved", "saved"]
    with closing(connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM samples WHERE run_id = ?", (running,)).fetchone()[0] == 3


# ---- 시트 이름 규칙 단위 확인 ----

def test_sheet_name_rules():
    assert export.sheet_name(3, "perfmanager") == "3_perfmanager"
    assert export.sheet_name(1, "보고서'") == "1_보고서_"
    assert export.sheet_name(2, "a:b") == "2_a_b"
    assert export.sheet_name(10, "가" * 40) == "10_" + "가" * 28  # 번호 3자 포함 31자


# ---- 6-1 검수 수정 ----

def test_apostrophe_created_by_truncation_is_replaced(client):
    """이름을 자른 뒤 끝이 작은따옴표가 되어도 시트 이름이 거부되지 않는다."""
    name = "a" * 28 + "'bcd"
    assert export.sheet_name(1, name) == "1_" + "a" * 28 + "_"
    project = _project(client)
    run_id = _run(project, [(None, name, "windows")], [(name, "cpu_percent", _stamp(0), 1.0)])
    response = _export(client, run_id)
    assert response.status_code == 200
    book = _book(response)
    assert book.sheetnames[3] == "1_" + "a" * 28 + "_"


def test_close_time_failure_leaves_no_temp_and_keeps_original_error(client, monkeypatch):
    """zip을 쓰는 단계(close)에서 실패해도 임시 폴더가 남지 않고 원래 오류가 나온다.
    XlsxWriter가 열어 둔 파일을 닫지 않으면 Windows가 임시 폴더를 지우지 못해 오류가 바뀐다."""
    project, run_id = _basic(client)
    scratch_before = set(glob.glob(os.path.join(tempfile.gettempdir(), "perfmanager-xlsx-*")))
    data_before = set(os.listdir(os.path.dirname(db_path())))
    real_write = zipfile.ZipFile.write
    calls = {"n": 0}

    def fail_fourth(self, *args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 4:
            raise OSError(28, "디스크가 가득 찼습니다")
        return real_write(self, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "write", fail_fourth)
    response = _export(client, run_id)
    assert calls["n"] >= 4  # 실패가 실제로 zip을 쓰는 단계에서 났다
    assert response.status_code == 500
    detail = response.json()["detail"]
    assert detail.startswith("엑셀 파일을 만들지 못했습니다: ")
    assert "디스크가 가득 찼습니다" in detail
    assert "WinError 32" not in detail
    assert set(glob.glob(os.path.join(tempfile.gettempdir(), "perfmanager-xlsx-*"))) == scratch_before
    assert set(os.listdir(os.path.dirname(db_path()))) == data_before


def test_xml_invalid_characters_are_replaced_everywhere(client):
    bad = "x\ufffeq\uffff"
    project = client.post("/api/projects", json={"name": "프" + "\ufffe" + "로"}).json()["id"]
    pc = _device(client, project, "PC", "windows")
    run_id = _run(
        project,
        [(pc, bad, "windows")],
        [(bad, "cpu_percent", _stamp(0), 2.0)],
        name="측\uffff정",
        errors={bad: "오류\ufffe문장"},
        status="failed",
    )
    response = _export(client, run_id)
    assert response.status_code == 200
    book = _book(response)
    info = _rows(book["측정 정보"])
    assert _has_prefix(info, ["프로젝트", "프_로"])
    assert _has_prefix(info, ["측정 이름", "측_정"])
    assert _has_prefix(info, [bad.replace("\ufffe", "_").replace("\uffff", "_"), "Windows", "실패", "오류_문장"])
    assert book.sheetnames[3] == "1_x_q_"
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        for name in archive.namelist():
            raw = archive.read(name)
            assert "\ufffe".encode("utf-8") not in raw
            assert "\uffff".encode("utf-8") not in raw


def test_filename_replaces_xml_invalid_characters():
    assert export.export_filename("a\ufffeb", "c\uffff", "2026-12-26 10:00:01") == "a_b_c__20261226-100001.xlsx"


# ---- 장비마다 파일 나누기 (16단계) ----



def _zip_of(response):
    return zipfile.ZipFile(io.BytesIO(response.content))


def _xml_text(xlsx_bytes):
    """xlsx 안의 XML 글자를 모두 모은다. 셀, 시트 이름, 문서 속성을 함께 본다."""
    archive = zipfile.ZipFile(io.BytesIO(xlsx_bytes))
    return "\n".join(
        archive.read(name).decode("utf-8", "replace")
        for name in archive.namelist()
        if name.endswith((".xml", ".rels"))
    )


def test_default_export_is_still_one_workbook(client):
    project, run_id = _basic(client)
    response = _export(client, run_id)
    assert response.status_code == 200
    assert response.headers["content-type"] == export.EXPORT_MIME
    assert any(name.endswith("PC") for name in _book(response).sheetnames)


def test_split_gives_one_file_per_device_in_a_zip(client):
    project, run_id = _basic(client)
    response = client.get(f"/api/runs/{run_id}/export?split=device")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    assert set(_zip_of(response).namelist()) == {"PC.xlsx", "DB.xlsx", "perfmanager 자체 사용량.xlsx"}
    assert ".zip" in unquote(response.headers["content-disposition"])


def test_device_file_has_no_other_device_name_value_or_error(client):
    project = _project(client)
    mine = _device(client, project, "가장자리PC", "windows")
    other = _device(client, project, "옆서버시험", "linux")
    samples = [
        ("가장자리PC", "cpu_percent", _stamp(0), 11.25),
        ("옆서버시험", "cpu_percent", _stamp(0), 987.654),
    ]
    run_id = _run(
        project,
        [(mine, "가장자리PC", "windows"), (other, "옆서버시험", "linux")],
        samples,
        errors={"옆서버시험": "옆서버오류문구"},
    )
    archive = _zip_of(client.get(f"/api/runs/{run_id}/export?split=device"))
    mine_text = _xml_text(archive.read("가장자리PC.xlsx"))
    assert "11.25" in mine_text
    assert "옆서버" not in mine_text
    assert "옆서버오류문구" not in mine_text
    assert "987.654" not in mine_text
    other_text = _xml_text(archive.read("옆서버시험.xlsx"))
    assert "987.654" in other_text
    assert "옆서버오류문구" in other_text
    assert "11.25" not in other_text


def test_unconnected_device_gets_a_file_with_reason_and_a_header_only_value_sheet(client):
    project = _project(client)
    pc = _device(client, project, "PC", "windows")
    lost = _device(client, project, "꺼진 서버", "linux")
    run_id = _run(project, [(pc, "PC", "windows"), (lost, "꺼진 서버", "linux")],
                  [("PC", "cpu_percent", _stamp(0), 10.0)])
    with closing(connect()) as conn, conn:
        conn.execute(
            "UPDATE run_targets SET start_result = 'not_connected', status = 'failed', error = ?"
            " WHERE run_id = ? AND name = ?",
            ("서버에 연결하지 못했습니다.", run_id, "꺼진 서버"),
        )
    archive = _zip_of(client.get(f"/api/runs/{run_id}/export?split=device"))
    assert "꺼진 서버.xlsx" in archive.namelist()
    book = load_workbook(io.BytesIO(archive.read("꺼진 서버.xlsx")), data_only=True)
    info = _rows(book["측정 정보"])
    assert any("연결 안 됨" in [str(cell) for cell in row] for row in info)
    assert not any("PC" in str(cell) for row in info for cell in row)  # 다른 장비 행은 없다
    stats = book["통계"]
    assert stats.max_row == 1  # 통계는 제목 줄만 있다. 0으로 채우지 않는다.
    value_sheet = book.worksheets[-1]
    assert value_sheet.max_row == 1
    assert value_sheet.title == "1_꺼진 서버"  # 파일마다 1부터 매긴다(전체의 두 번째여도)
    gaps = book["측정 공백"]
    assert _rows(gaps)[1][0] == "측정하지 않았습니다."  # 잘 잰 것처럼 '없음'으로 읽히지 않게
    assert _rows(value_sheet)[0][0] == "시각"


def test_file_names_follow_the_rules():
    cases = {
        'a/b:c*?"<>|': None,  # 금지 글자는 모두 _로 바뀐다(아래에서 확인)
        "끝의 점. ": "끝의 점",
        "  앞뒤 공백  ": "앞뒤 공백",
        "CON": "CON_",
        "nul": "nul_",
        "CON.로그": "CON_.로그",  # 첫 점 앞이 예약 이름이어도 막는다
        "lpt3.txt": "lpt3_.txt",
        "COM¹": "COM¹_",  # 위 첨자 숫자도 예약 이름이다
        "LPT²": "LPT²_",
        "COM¹x": "COM¹x",  # 예약 이름이 아니면 그대로 둔다
        "com1": "com1_",
        "   ": "장비",
        "": "장비",
        "한글 장비 이름": "한글 장비 이름",
    }
    for raw, expected in cases.items():
        stem = export.file_stem(raw)
        if expected is None:
            assert not any(char in stem for char in '<>:"/\\|?*')
            assert stem.startswith("a_b_c")
        else:
            assert stem == expected, raw
    long = export.file_stem("가" * 200)
    assert len(long) == export.PART_NAME_LIMIT


def test_names_do_not_collide_case_insensitively_and_fixed_names_are_protected():
    targets = [
        {"name": "PC", "kind": "windows"},
        {"name": "pc", "kind": "linux"},
        {"name": "부하 결과", "kind": "linux"},
        {"name": "시험 부하", "kind": "load"},
        {"name": "perfmanager", "kind": "self"},
    ]
    names = export.part_names(export.split_parts(targets))
    assert names == ["PC", "pc (2)", "부하 결과 (2)", "부하 결과", "perfmanager 자체 사용량"]


def test_load_and_llm_runs_get_their_own_fixed_files(client):
    project = _project(client)
    load_run = _run(project, [(None, "로그인 시나리오", "load")],
                    [("로그인 시나리오", "load_response_p95_ms", _stamp(0), 120.0)])
    archive = _zip_of(client.get(f"/api/runs/{load_run}/export?split=device"))
    assert archive.namelist() == ["부하 결과.xlsx"]
    book = load_workbook(io.BytesIO(archive.read("부하 결과.xlsx")), data_only=True)
    assert "부하 결과" in book.sheetnames

    llm_run = _run(project, [(None, "모델A", "llm"), (None, "모델B", "llm")], [])
    archive = _zip_of(client.get(f"/api/runs/{llm_run}/export?split=device"))
    assert archive.namelist() == ["LLM 응답.xlsx"]  # 모델은 나누지 않는다


def test_bad_split_values_are_422(client):
    project, run_id = _basic(client)
    assert client.get(f"/api/runs/{run_id}/export?split=zip").status_code == 422
    assert client.get(f"/api/runs/{run_id}/export?split=").status_code == 422


def test_split_failure_leaves_no_temp_files_and_no_file(client, monkeypatch):
    project, run_id = _basic(client)
    scratch_before = set(glob.glob(os.path.join(tempfile.gettempdir(), "perfmanager-xlsx-*")))
    calls = {"n": 0}
    real = export._render

    def fail_second(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError(28, "디스크가 가득 찼습니다")
        return real(*args, **kwargs)

    monkeypatch.setattr(export, "_render", fail_second)
    response = client.get(f"/api/runs/{run_id}/export?split=device")
    assert response.status_code == 500
    assert "디스크가 가득 찼습니다" in response.json()["detail"]
    assert set(glob.glob(os.path.join(tempfile.gettempdir(), "perfmanager-xlsx-*"))) == scratch_before


def test_split_run_deleted_mid_export_is_404(client, monkeypatch):
    project, run_id = _basic(client)
    monkeypatch.setattr(export, "_run_still_exists", lambda run_id: False)
    response = client.get(f"/api/runs/{run_id}/export?split=device")
    assert response.status_code == 404
