"""엑셀 저장: 끝난 측정 하나를 .xlsx 파일 하나로 만든다.

- 값은 장비마다 짧게 읽고(읽기가 끝나면 연결을 닫는다), 그 뒤에 파일에 쓴다.
  파일을 쓰는 동안에는 DB 읽기 연결을 열어 두지 않는다.
- 통계와 측정 공백은 stats.py의 계산을 그대로 쓴다. 여기서 다시 계산하지 않는다.
- 파일은 메모리에 만들고, 임시 파일은 전용 임시 폴더에 두어 성공해도 실패해도 지운다.
"""

import io
import json
import re
import tempfile
import zipfile
from contextlib import closing
from urllib.parse import quote

import xlsxwriter

from .db import connect
from .rules import DEVICE_KINDS, STREAMING_KINDS
from .load_results import MIXED_NOTE, code_label, is_mixed_old_result
from .stats import build_stats, parse_time

EXPORT_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
NOT_FOUND = "측정을 찾을 수 없습니다."
RUNNING = "진행 중인 측정은 저장할 수 없습니다. 끝난 뒤에 다시 시도하세요."
FALLBACK_NAME = "perfmanager.xlsx"
NAME_LIMIT = 50  # 파일 이름에 쓰는 프로젝트와 측정 이름의 글자 수
SHEET_LIMIT = 31  # 엑셀 시트 이름의 최대 길이(UTF-16 기준)

METRIC_LABELS = {
    "cpu_percent": "CPU 사용률",
    "mem_percent": "메모리 사용률",
    "disk_read_bytes_per_sec": "디스크 읽기",
    "disk_write_bytes_per_sec": "디스크 쓰기",
    "net_recv_bytes_per_sec": "네트워크 수신",
    "net_sent_bytes_per_sec": "네트워크 송신",
    "llm_first_token_sec": "첫 글자까지",
    "llm_total_sec": "전체 응답 시간",
    "llm_output_tokens": "출력 토큰",
    "llm_input_tokens": "입력 토큰",
    "llm_tokens_per_sec": "생성 속도",
    "llm_load_sec": "모델 불러오기",
    "load_requests_per_sec": "초별 요청 수",  # 통계 시트의 값은 초마다 구한 값의 평균이다. 요약의 초당 요청 수와 다르다
    "load_response_avg_ms": "초별 평균 응답 시간",  # 통계 시트의 평균은 초별 평균들의 평균이다
    "load_response_p95_ms": "초별 95백분위 응답 시간",  # 통계 시트의 값은 초별 95백분위들의 평균이다
    "load_error_percent": "초별 실패율",  # 통계 시트의 값은 초마다 구한 값의 평균이다
    "load_users": "동시 사용자 수",
}
LOAD_METRICS = [
    "load_requests_per_sec", "load_response_avg_ms", "load_response_p95_ms", "load_error_percent", "load_users",
]
LOAD_P95_NOTE = "초마다 구한 값의 통계이며 전체 요청의 95백분위는 '부하 결과' 시트를 보세요."
LOAD_RESULT_HEADERS = ["구분", "요청 이름", "요청 수", "실패 수", "실패율 (%)", "평균 (ms)", "중앙값 (ms)",
                       "95백분위 (ms)", "99백분위 (ms)", "최대 (ms)", "초당 요청 수 (건/초)", "실패 코드"]


def _codes_text(codes: list[dict]) -> str:
    """실패 코드 칸: "403 × 12, 500 × 3". 없으면 빈 칸이다."""
    return ", ".join(f"{code_label(item['code'])} × {item['count']}" for item in codes)
LLM_METRICS = [
    "llm_first_token_sec", "llm_total_sec", "llm_output_tokens", "llm_input_tokens",
    "llm_tokens_per_sec", "llm_load_sec",
]
LLM_ANSWER_HEADERS = ["질문 번호", "반복", "모델", "상태", "첫 글자까지 (초)", "전체 응답 시간 (초)",
                      "출력 토큰 (개)", "입력 토큰 (개)", "생성 속도 (토큰/초)", "모델 불러오기 (초)",
                      "질문", "답변", "오류"]
CELL_LIMIT = 32767  # 엑셀 셀 하나의 글자 한도
CELL_CUT = "(이하 생략)"
WINDOWS_METRICS = [
    "cpu_percent", "mem_percent", "disk_read_bytes_per_sec", "disk_write_bytes_per_sec",
    "net_recv_bytes_per_sec", "net_sent_bytes_per_sec",
]
LINUX_METRICS = ["cpu_percent", "mem_percent", "disk_read_bytes_per_sec", "disk_write_bytes_per_sec"]
SELF_METRICS = ["cpu_percent", "mem_percent"]
STATUS_LABELS = {"running": "측정 중", "completed": "완료", "failed": "실패"}
ANSWER_STATUS_LABELS = {"completed": "완료", "failed": "실패", "cancelled": "중단"}
KIND_LABELS = {"windows": "Windows", "linux": "Linux", "windows_remote": "Windows", "mac": "Mac",
               "self": "perfmanager 자체 사용량", "llm": "LLM 모델", "load": "부하 도구"}
# 메모리 계산 기준. 같은 기준이면 한 가지로 본다(이 PC와 원격 Windows는 같다).
MEMORY_BASIS = {"windows": "windows", "windows_remote": "windows", "linux": "linux", "mac": "mac"}
MEMORY_BASIS_LABELS = {"windows": "Windows", "linux": "Linux", "mac": "Mac"}
STATS_KEYS = ("avg", "max", "p95", "count")

_FORBIDDEN_FILE_CHARS = set('<>:"/\\|?*')
# XML 1.0에 쓸 수 없는 글자(제어 문자, U+FFFE, U+FFFF, 짝 없는 서로게이트). 들어가면 파일이 깨진다.
_XML_INVALID = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_FORBIDDEN_SHEET_CHARS = set("[]:*?/\\")


class ExportError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def metrics_for(kind: str) -> list[str]:
    if kind in STREAMING_KINDS:
        return WINDOWS_METRICS
    if kind == "llm":
        return LLM_METRICS
    if kind == "load":
        return LOAD_METRICS
    return LINUX_METRICS if kind == "linux" else SELF_METRICS


def metric_unit(metric: str) -> str:
    if metric.endswith("_percent"):
        return "%"
    if metric == "load_requests_per_sec":
        return "건/초"
    if metric in ("load_response_avg_ms", "load_response_p95_ms"):
        return "ms"
    if metric == "load_users":
        return "명"
    if metric == "llm_tokens_per_sec":
        return "토큰/초"
    if metric in ("llm_output_tokens", "llm_input_tokens"):
        return "개"
    if metric.startswith("llm_"):
        return "초"
    return "B/s"


def metric_title(metric: str) -> str:
    return f"{METRIC_LABELS.get(metric, metric)} ({metric_unit(metric)})"


def xml_safe(text: str) -> str:
    """셀과 시트 이름에 쓸 수 있는 글자만 남긴다. 쓸 수 없는 글자는 _로 바꾼다."""
    return _XML_INVALID.sub("_", text)


def target_label(name: str, kind: str) -> str:
    if kind == "self":
        return KIND_LABELS["self"]
    return f"{xml_safe(name)} ({KIND_LABELS.get(kind, kind)})"


def _utf16_length(text: str) -> int:
    return sum(2 if ord(char) > 0xFFFF else 1 for char in text)


def _cut_utf16(text: str, limit: int) -> str:
    """UTF-16 글자 수로 자른다. 글자(서로게이트 쌍) 중간에서는 자르지 않는다."""
    used = 0
    out = []
    for char in text:
        width = 2 if ord(char) > 0xFFFF else 1
        if used + width > limit:
            break
        used += width
        out.append(char)
    return "".join(out)


def sheet_name(index: int, name: str) -> str:
    """번호를 앞에 붙인 시트 이름. 금지 글자는 _로 바꾸고 31자까지 자른 뒤, 끝의 작은따옴표를 _로 바꾼다.
    자른 뒤에 바꿔야 끝이 작은따옴표로 잘린 이름도 막힌다."""
    cleaned = "".join(
        "_" if (char in _FORBIDDEN_SHEET_CHARS or ord(char) < 32 or ord(char) == 127) else char
        for char in xml_safe(name)
    )
    prefix = f"{index}_"
    cut = _cut_utf16(cleaned, SHEET_LIMIT - _utf16_length(prefix))
    if cut.endswith("'"):
        cut = cut[:-1] + "_"
    return prefix + cut


def _safe_part(text: str) -> str:
    cleaned = "".join(
        "_" if (char in _FORBIDDEN_FILE_CHARS or ord(char) < 32 or ord(char) == 127) else char
        for char in xml_safe(text)
    )
    return cleaned[:NAME_LIMIT]


def export_filename(project_name: str, run_name: str, started_at: str) -> str:
    stamp = parse_time(started_at).strftime("%Y%m%d-%H%M%S")
    return f"{_safe_part(project_name)}_{_safe_part(run_name)}_{stamp}.xlsx"


def content_disposition(filename: str) -> str:
    """한글 이름은 filename*=UTF-8''로 보낸다. 헤더는 한 줄이고 ASCII만 쓴다."""
    return f'attachment; filename="{FALLBACK_NAME}"; filename*=UTF-8\'\'{quote(filename, safe="")}'


def _duration_text(seconds: float) -> str:
    """화면의 formatDuration과 같은 형식: "1시간 2분 3초"."""
    total = max(0, int(seconds))
    hours, minutes, rest = total // 3600, (total % 3600) // 60, total % 60
    parts = []
    if hours > 0:
        parts.append(f"{hours}시간")
    if hours > 0 or minutes > 0:
        parts.append(f"{minutes}분")
    parts.append(f"{rest}초")
    return " ".join(parts)


def _rank(target: dict, devices: list[str]) -> tuple[int, int]:
    if target["kind"] == "self":
        return (2, 0)
    if target["name"] in devices:
        return (0, devices.index(target["name"]))
    return (1, 0)  # 삭제된 장비는 등록된 장비 뒤, perfmanager 앞


def _load(run_id: int) -> tuple[dict, str, list[str], list[dict]]:
    """읽기는 짧게 끝낸다. 이 함수가 끝나면 DB 연결을 닫는다."""
    with closing(connect()) as conn:
        run = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if run is None:
            raise ExportError(404, NOT_FOUND)
        if run["status"] == "running":
            raise ExportError(409, RUNNING)
        project = conn.execute("SELECT name FROM projects WHERE id = ?", (run["project_id"],)).fetchone()
        if project is None:
            raise ExportError(404, NOT_FOUND)
        devices = [row["name"] for row in conn.execute(
            "SELECT name FROM devices WHERE project_id = ? ORDER BY id", (run["project_id"],))]
        targets = [dict(row) for row in conn.execute(
            "SELECT name, kind, status, error, missing_metrics, start_result FROM run_targets WHERE run_id = ?"
            " ORDER BY rowid",
            (run_id,))]
    targets.sort(key=lambda target: _rank(target, devices))  # 같은 순위는 저장된 순서를 지킨다
    return dict(run), project["name"], devices, targets


def _read_samples(run_id: int, name: str) -> list[tuple]:
    """장비 하나의 값을 한 번에 읽고 연결을 닫는다. 파일을 쓰는 동안에는 연결이 없다."""
    with closing(connect()) as conn:
        rows = conn.execute(
            "SELECT target, metric, time, value FROM samples WHERE run_id = ? AND target = ?"
            " ORDER BY time, rowid",
            (run_id, name),
        ).fetchall()
    return [tuple(row) for row in rows]


def _run_still_exists(run_id: int) -> bool:
    with closing(connect()) as conn:
        return conn.execute("SELECT 1 FROM runs WHERE id = ?", (run_id,)).fetchone() is not None


def _group_by_time(rows: list[tuple]) -> dict[str, dict[str, list[float]]]:
    """같은 시각, 같은 지표의 값은 모두 리스트로 모은다(덮어쓰지 않는다)."""
    by_time: dict[str, dict[str, list[float]]] = {}
    for _target, metric, moment, value in rows:
        by_time.setdefault(moment, {}).setdefault(metric, []).append(value)
    return by_time


def _write_value_sheet(sheet, formats: dict, metrics: list[str], by_time: dict) -> None:
    """시각마다 행을 만든다. 같은 시각에 값이 여러 개면 행을 나눈다. 값이 없는 칸은 비운다."""
    row = 1
    for moment in sorted(by_time):
        per_metric = by_time[moment]
        count = max(len(values) for values in per_metric.values())
        for index in range(count):
            sheet.write_datetime(row, 0, parse_time(moment), formats["time"])
            for column, metric in enumerate(metrics, start=1):
                values = per_metric.get(metric, [])
                if index < len(values):
                    sheet.write_number(row, column, values[index], formats[metric_format(metric)])
            row += 1


def metric_format(metric: str) -> str:
    if metric.endswith("_percent"):
        return "percent"
    if metric in ("load_requests_per_sec", "load_response_avg_ms", "load_response_p95_ms"):
        return "rate"
    if metric == "load_users":
        return "count"
    if metric == "llm_tokens_per_sec":
        return "rate"
    if metric in ("llm_output_tokens", "llm_input_tokens"):
        return "count"
    if metric.startswith("llm_"):
        return "seconds"
    return "bytes"


def _release_workbook(workbook) -> None:
    """실패했을 때 XlsxWriter가 열어 둔 행 데이터 임시 파일을 닫는다.
    close()를 다시 부르지 않는다(zip을 다시 쓰다 또 실패할 수 있고, 원래 오류를 가린다).
    닫히지 않은 파일이 있으면 임시 폴더를 지울 때 Windows가 막는다."""
    for sheet in workbook.worksheets():
        try:
            sheet._opt_close()  # XlsxWriter의 constant_memory 파일 닫기
        except Exception:  # noqa: BLE001 - 정리 중 오류가 원래 오류를 가리지 않게 한다
            pass


def build_workbook(run_id: int) -> tuple[bytes, str]:
    try:
        return _build(run_id)
    except ExportError:
        raise
    except Exception as error:  # noqa: BLE001 - 디스크 부족 등은 500으로 알린다
        raise ExportError(500, f"엑셀 파일을 만들지 못했습니다: {error}") from None


def _build(run_id: int) -> tuple[bytes, str]:
    run, project_name, devices, targets = _load(run_id)
    filename = export_filename(project_name, run["name"], run["started_at"])
    sheet_names = {target["name"]: sheet_name(index + 1, target["name"]) for index, target in enumerate(targets)}
    data = _render(run_id, run, project_name, targets, sheet_names, unstarted_sheets=False)
    if not _run_still_exists(run_id):  # 만드는 도중 프로젝트가 삭제되었다
        raise ExportError(404, NOT_FOUND)
    return data, filename


def _render(run_id: int, run: dict, project_name: str, targets: list[dict], sheet_names: dict,
            unstarted_sheets: bool) -> bytes:
    """엑셀 파일 하나를 바이트로 만든다. 한 파일 모으기와 장비별 파일이 같은 시트 코드를 쓴다."""
    with tempfile.TemporaryDirectory(prefix="perfmanager-xlsx-") as scratch:
        buffer = io.BytesIO()
        workbook = xlsxwriter.Workbook(buffer, {
            "constant_memory": True,
            "tmpdir": scratch,
            "strings_to_formulas": False,
            "strings_to_urls": False,
            "strings_to_numbers": False,
        })
        try:
            _fill(workbook, run_id, run["interval_sec"], run["started_at"], run["ended_at"], targets, sheet_names,
                  project_name, run, unstarted_sheets=unstarted_sheets)
            workbook.close()
            return buffer.getvalue()
        except BaseException:
            _release_workbook(workbook)
            raise


SPLIT_VALUES = ("device",)  # split 값. 이 밖의 값은 422다.
FIXED_PART_NAMES = {"load": "부하 결과", "llm": "LLM 응답", "self": "perfmanager 자체 사용량"}
RESERVED_FILE_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10)),
    *(f"COM{sup}" for sup in "¹²³"), *(f"LPT{sup}" for sup in "¹²³"),  # 위 첨자 숫자도 예약 이름이다
}
PART_NAME_LIMIT = 60  # 장비 이름으로 만드는 파일 이름의 글자 수


def file_stem(name: str) -> str:
    """Windows에서 쓸 수 있는 파일 이름. 금지 글자와 제어 글자는 _로 바꾸고, 끝의 점과 공백을 지우고,
    글자 수를 제한한다. 예약 이름(CON, NUL 등)이면 뒤에 _를 붙인다. 빈 이름이면 '장비'다."""
    cleaned = "".join(
        "_" if (char in _FORBIDDEN_FILE_CHARS or ord(char) < 32 or ord(char) == 127) else char
        for char in xml_safe(name)
    ).strip()
    cleaned = cleaned[:PART_NAME_LIMIT].rstrip(". ")
    if cleaned == "":
        return "장비"
    # Windows는 첫 점 앞부분이 예약 이름이면 막는다(CON.로그.xlsx도 안 된다). 그 부분 뒤에 _를 붙인다.
    base = cleaned.split(".", 1)[0]
    if base.upper() in RESERVED_FILE_NAMES:
        cleaned = base + "_" + cleaned[len(base):]
    return cleaned


def unique_name(stem: str, used: set[str]) -> str:
    """대소문자를 무시하고 겹치지 않는 이름. 겹치면 ' (2)'처럼 번호를 붙인다. 쓴 이름을 used에 넣는다."""
    candidate = stem
    number = 2
    while candidate.casefold() in used:
        candidate = f"{stem} ({number})"
        number += 1
    used.add(candidate.casefold())
    return candidate


class _Part:
    """zip 안의 엑셀 파일 하나: 어떤 대상을 넣는지와 파일 이름의 바탕."""

    def __init__(self, targets: list[dict], fixed: str | None, source: str | None):
        self.targets = targets
        self.fixed = fixed  # 고정 이름(부하 결과, LLM 응답, perfmanager 자체 사용량)
        self.source = source  # 장비 이름(장비 파일)


def split_parts(targets: list[dict]) -> list[_Part]:
    """장비마다 파일 하나, 부하 결과와 LLM 응답은 각각 하나(모델은 나누지 않는다), 자체 사용량은 따로 하나.
    순서는 장비 순서를 따르고, 자체 사용량은 맨 뒤다."""
    parts: list[_Part] = []
    for target in targets:
        if target["kind"] in DEVICE_KINDS:
            parts.append(_Part([target], None, target["name"]))
    loads = [target for target in targets if target["kind"] == "load"]
    if loads:
        parts.append(_Part(loads, FIXED_PART_NAMES["load"], None))
    llms = [target for target in targets if target["kind"] == "llm"]
    if llms:
        parts.append(_Part(llms, FIXED_PART_NAMES["llm"], None))
    for target in targets:
        if target["kind"] == "self":
            parts.append(_Part([target], FIXED_PART_NAMES["self"], None))
    return parts


def part_names(parts: list[_Part]) -> list[str]:
    """파일 이름. 고정 이름을 먼저 막아 두어, 같은 이름의 장비는 번호를 받는다."""
    used = {name.casefold() for name in FIXED_PART_NAMES.values()}
    names = []
    for part in parts:
        if part.fixed is not None:
            names.append(part.fixed)
        else:
            names.append(unique_name(file_stem(part.source or ""), used))
    return names


def build_split(run_id: int) -> tuple[bytes, str]:
    try:
        return _build_split(run_id)
    except ExportError:
        raise
    except Exception as error:  # noqa: BLE001 - 디스크 부족 등은 500으로 알린다
        raise ExportError(500, f"엑셀 파일을 만들지 못했습니다: {error}") from None


def _build_split(run_id: int) -> tuple[bytes, str]:
    """파일을 하나씩 만들어 zip에 넣는다. 한꺼번에 여러 엑셀 파일을 들고 있지 않는다."""
    run, project_name, devices, targets = _load(run_id)
    zip_name = export_filename(project_name, run["name"], run["started_at"])[: -len(".xlsx")] + ".zip"
    sheet_names = {target["name"]: sheet_name(index + 1, target["name"]) for index, target in enumerate(targets)}
    parts = split_parts(targets)
    names = part_names(parts)
    archive_buffer = io.BytesIO()
    with zipfile.ZipFile(archive_buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for part, name in zip(parts, names):
            # 시트 이름의 번호는 파일마다 1부터 다시 매긴다(다른 장비가 몇 대인지 드러나지 않게)
            part_sheets = {target["name"]: sheet_name(index + 1, target["name"]) for index, target in enumerate(part.targets)}
            data = _render(run_id, run, project_name, part.targets, part_sheets, unstarted_sheets=True)
            archive.writestr(f"{name}.xlsx", data)
            del data
            if not _run_still_exists(run_id):  # 만드는 도중 프로젝트가 삭제되었다
                raise ExportError(404, NOT_FOUND)
    return archive_buffer.getvalue(), zip_name


def _formats(workbook) -> dict:
    return {
        "title": workbook.add_format({"bold": True}),
        "header": workbook.add_format({"bold": True, "bottom": 1}),
        "time": workbook.add_format({"num_format": "yyyy-mm-dd hh:mm:ss"}),
        "percent": workbook.add_format({"num_format": "0.0"}),
        "bytes": workbook.add_format({"num_format": "#,##0"}),
        "count": workbook.add_format({"num_format": "#,##0"}),
        "number": workbook.add_format({"num_format": "#,##0"}),
        "seconds": workbook.add_format({"num_format": "0.000"}),
        "rate": workbook.add_format({"num_format": "0.0"}),
    }


def _value_header(sheet, formats: dict, metrics: list[str]) -> None:
    sheet.write_string(0, 0, "시각", formats["header"])
    for column, metric in enumerate(metrics, start=1):
        sheet.write_string(0, column, metric_title(metric), formats["header"])
    sheet.set_column(0, 0, 22)
    sheet.set_column(1, len(metrics), 20)
    sheet.freeze_panes(1, 0)


def _fill(workbook, run_id, interval, started, ended, targets, sheet_names, project_name, run,
          unstarted_sheets: bool = False) -> None:
    """시트를 채운다. unstarted_sheets이면 시작하지 못한 장비도 제목 줄만 있는 값 시트를 만든다(장비별 파일).
    아니면 한 파일 모으기와 같게 그 장비의 시트를 만들지 않는다."""
    formats = _formats(workbook)
    info = workbook.add_worksheet("측정 정보")
    stats_sheet = workbook.add_worksheet("통계")
    gaps_sheet = workbook.add_worksheet("측정 공백")
    load_sheet = workbook.add_worksheet("부하 결과") if any(t["kind"] == "load" for t in targets) else None
    llm_sheet = workbook.add_worksheet("LLM 응답") if any(t["kind"] == "llm" for t in targets) else None
    value_sheets = {
        target["name"]: workbook.add_worksheet(sheet_names[target["name"]])
        for target in targets
        if unstarted_sheets or target.get("start_result") is None
    }

    stats_sheet.write_string(0, 0, "장비", formats["header"])
    for column, title in enumerate(["지표", "단위", "평균", "최대", "95백분위", "값 개수", "마지막 값"], start=1):
        stats_sheet.write_string(0, column, title, formats["header"])
    stats_sheet.set_column(0, 0, 28)
    stats_sheet.set_column(1, 1, 22)
    stats_sheet.set_column(2, 6, 16)
    stats_row = 1

    gaps_sheet.write_string(0, 0, "장비", formats["header"])
    for column, title in enumerate(["시작", "끝", "길이(초)"], start=1):
        gaps_sheet.write_string(0, column, title, formats["header"])
    gaps_sheet.set_column(0, 0, 28)
    gaps_sheet.set_column(1, 2, 22)
    gaps_sheet.set_column(3, 3, 14)
    gaps_row = 1
    gap_count = 0

    memory_bases: set[str] = set()
    for target in targets:
        name, kind = target["name"], target["kind"]
        if target.get("start_result") is not None:
            # 시작하지 못한 장비: 통계와 공백은 없다. 장비별 파일에서만 제목 줄만 있는 값 시트를 만든다.
            if unstarted_sheets:
                _value_header(value_sheets[name], formats, metrics_for(kind))
            continue
        rows = _read_samples(run_id, name)  # 읽기 끝, 연결 닫힘
        no_gap = frozenset([name]) if kind == "llm" else frozenset()  # LLM 대상은 측정 공백을 계산하지 않는다
        # 부하 대상은 측정 간격과 관계없이 1초 기준으로 공백을 본다
        interval_for = 1 if kind == "load" else interval
        result = build_stats(run_id, interval_for, started, ended, False, [name], rows,
                             no_gap_targets=no_gap)["targets"][0]
        basis = MEMORY_BASIS.get(kind)
        if basis is not None and "mem_percent" in result["metrics"]:
            memory_bases.add(basis)

        label = target_label(name, kind)
        metrics = metrics_for(kind)
        for metric in metrics:
            stats_sheet.write_string(stats_row, 0, label)
            stats_sheet.write_string(stats_row, 1, METRIC_LABELS.get(metric, metric))
            stats_sheet.write_string(stats_row, 2, metric_unit(metric))
            summary = result["metrics"].get(metric)
            if summary is not None:
                stats_sheet.write_number(stats_row, 3, summary["avg"], formats[metric_format(metric)])
                stats_sheet.write_number(stats_row, 4, summary["max"], formats[metric_format(metric)])
                stats_sheet.write_number(stats_row, 5, summary["p95"], formats[metric_format(metric)])
                stats_sheet.write_number(stats_row, 6, summary["count"], formats["count"])
            if result.get("last_at"):
                stats_sheet.write_datetime(stats_row, 7, parse_time(result["last_at"]), formats["time"])  # 장비의 마지막 값 시각
            if kind == "load" and metric == "load_requests_per_sec":
                stats_sheet.write_string(stats_row, 8, LOAD_P95_NOTE)  # 부하 도구의 첫 줄에 한 번만 쓴다(네 줄 모두에 해당)
            stats_row += 1

        for gap in result["gaps"]:
            gaps_sheet.write_string(gaps_row, 0, label)
            gaps_sheet.write_datetime(gaps_row, 1, parse_time(gap["start"]), formats["time"])
            gaps_sheet.write_datetime(gaps_row, 2, parse_time(gap["end"]), formats["time"])
            gaps_sheet.write_number(gaps_row, 3, gap["seconds"], formats["number"])
            gaps_row += 1
            gap_count += 1

        value_sheet = value_sheets[name]
        value_sheet.write_string(0, 0, "시각", formats["header"])
        for column, metric in enumerate(metrics, start=1):
            value_sheet.write_string(0, column, metric_title(metric), formats["header"])
        value_sheet.set_column(0, 0, 22)
        value_sheet.set_column(1, len(metrics), 20)
        value_sheet.freeze_panes(1, 0)
        _write_value_sheet(value_sheet, formats, metrics, _group_by_time(rows))

    if gap_count == 0:
        # 시작하지 못한 장비만 있는 파일은 잘 잰 것처럼 읽히지 않게 따로 쓴다
        all_unstarted = bool(targets) and all(t.get("start_result") is not None for t in targets)
        gaps_sheet.write_string(gaps_row, 0, "측정하지 않았습니다." if all_unstarted else "없음")
    if load_sheet is not None:
        _write_load_results(load_sheet, formats, run)
    if llm_sheet is not None:
        _write_llm_answers(llm_sheet, formats, run_id, run)

    _write_info(info, formats, run, project_name, targets, sheet_names, memory_bases, set(value_sheets))


def _cell(text) -> str:
    """셀 글자: 금지 글자를 바꾸고 엑셀 한도를 넘으면 자른 뒤 안내를 붙인다.
    엑셀의 한도는 UTF-16 단위로 센다. 이모지는 두 칸이고, 글자 하나를 반으로 자르지 않는다."""
    text = xml_safe("" if text is None else str(text))
    if _utf16_length(text) > CELL_LIMIT:
        text = _cut_utf16(text, CELL_LIMIT - _utf16_length(CELL_CUT)) + CELL_CUT
    return text


def _write_load_results(sheet, formats, run) -> None:
    """부하 결과 시트: 전체와 요청 이름별 결과. 값이 없는 칸은 비운다(0으로 채우지 않는다)."""
    result = json.loads(run["job_result"]) if run["job_result"] else None
    for column, title in enumerate(LOAD_RESULT_HEADERS):
        sheet.write_string(0, column, title, formats["header"])
    sheet.set_column(0, 0, 10)
    sheet.set_column(1, 1, 40)
    sheet.set_column(2, 10, 16)
    sheet.set_column(11, 11, 30)
    sheet.freeze_panes(1, 0)
    if result is None:
        sheet.write_string(1, 0, "결과가 없습니다.")
        return
    # 묶음 줄, 개별 요청 전체 줄, 요청 이름 줄 순서. 묶음 줄의 실패 코드는 비운다.
    rows = ([("묶음", item["name"], item, "") for item in result.get("groups", [])]
            + [("전체", "전체", result["overall"], "")]
            + [("요청 이름", item["name"], item, _codes_text(item.get("codes", []))) for item in result["names"]])
    for index, (group, name, summary, codes) in enumerate(rows, start=1):
        sheet.write_string(index, 0, group)
        sheet.write_string(index, 1, _cell(name))
        sheet.write_number(index, 2, summary["count"], formats["count"])
        sheet.write_number(index, 3, summary["failed"], formats["count"])
        for column, key in enumerate(["failure_percent", "avg", "median", "p95", "p99", "max", "rps"], start=4):
            if summary[key] is not None:
                sheet.write_number(index, column, summary[key], formats["rate"])
        if codes:
            sheet.write_string(index, len(LOAD_RESULT_HEADERS) - 1, codes)
    note_row = len(rows) + 2
    notes = []
    job = json.loads(run["job"]) if run["job"] else {}
    if is_mixed_old_result(result.get("tool", ""), bool(job.get("simple")), result):
        notes.append(MIXED_NOTE)
    if result.get("late_samples"):
        notes.append(f"저장한 뒤에 늦게 온 결과 {result['late_samples']}개는 초별 값에는 들어가지 않았고, 이 표에는 포함했습니다.")
    if result.get("unpaired_requests"):
        notes.append(f"짝이 맞지 않아 세지 못한 요청 {result['unpaired_requests']}개가 있습니다.")
    if result.get("threshold_failed"):
        notes.append("k6의 설정한 기준(thresholds)을 만족하지 못했습니다. 측정은 실패가 아닙니다.")
    for note in notes:
        sheet.write_string(note_row, 0, note)
        note_row += 1


def _write_llm_answers(sheet, formats, run_id: int, run) -> None:
    """LLM 응답 시트. 답변을 모두 한 번에 읽은 뒤 쓴다(읽는 연결은 쓰기 전에 닫힌다).
    질문 번호, 반복, 모델 순서로 정렬한다. 질문 글은 측정을 시작할 때 저장한 질문이다."""
    job = json.loads(run["job"]) if run["job"] else {}
    prompts = job.get("prompts", [])
    with closing(connect()) as conn:
        rows = [dict(row) for row in conn.execute(
            "SELECT a.target, a.prompt_index, a.repeat_index, a.status, a.error, a.text, a.metrics"
            " FROM llm_answers a LEFT JOIN run_targets t ON t.run_id = a.run_id AND t.name = a.target"
            " WHERE a.run_id = ? ORDER BY a.prompt_index, a.repeat_index, t.rowid, a.target", (run_id,))]
    for column, title in enumerate(LLM_ANSWER_HEADERS):
        sheet.write_string(0, column, title, formats["header"])
    sheet.set_column(0, 3, 12)
    sheet.set_column(4, 9, 16)
    sheet.set_column(10, 10, 40)
    sheet.set_column(11, 11, 60)
    sheet.set_column(12, 12, 40)
    sheet.freeze_panes(1, 0)
    for index, row in enumerate(rows, start=1):
        metrics = json.loads(row["metrics"]) if row["metrics"] else {}
        prompt = prompts[row["prompt_index"] - 1] if 0 < row["prompt_index"] <= len(prompts) else ""
        sheet.write_number(index, 0, row["prompt_index"], formats["number"])
        sheet.write_number(index, 1, row["repeat_index"], formats["number"])
        sheet.write_string(index, 2, _cell(row["target"]))
        sheet.write_string(index, 3, ANSWER_STATUS_LABELS.get(row["status"], row["status"]))
        for column, metric in enumerate(["llm_first_token_sec", "llm_total_sec", "llm_output_tokens",
                                         "llm_input_tokens", "llm_tokens_per_sec", "llm_load_sec"], start=4):
            if metric in metrics:
                sheet.write_number(index, column, metrics[metric], formats[metric_format(metric)])
        sheet.write_string(index, 10, _cell(prompt))
        sheet.write_string(index, 11, _cell(row["text"]))
        sheet.write_string(index, 12, _cell(row["error"]))


# 시작하지 못한 장비의 상태 칸 글자(화면과 같은 말)
NOT_STARTED_LABELS = {"not_connected": "연결 안 됨", "start_failed": "시작하지 못함"}


def split_failure(text: str) -> tuple[str, str | None]:
    """실패 문장을 이유와 원문으로 나눈다. 서버가 "이유 + 빈 줄 + 원문"으로 보낸 것만 나뉜다(화면의 splitFailure와 같은 규칙)."""
    at = text.find("\n\n")
    if at < 0:
        return text, None
    raw = text[at + 2:]
    return text[:at], (raw or None)


def simple_condition_text(simple: dict) -> str:
    """주소 방식 조건의 글자. 화면(load.ts simpleText)과 같은 모양이다. POST만 요청 방식과 본문 종류를 붙인다. 본문 내용은 없다."""
    url = simple.get("url", "")
    if simple.get("method") == "POST":
        kind = {"json": "JSON", "form": "폼"}.get(simple.get("body_kind"))
        request = f"POST {url} · {kind} 본문" if kind else f"POST {url} · 본문"
    else:
        request = url
    think = simple.get("think_sec", 0)
    think_text = format(float(think), "g") if think is not None else "0"
    return f"{request} · 동시 접속자 {simple.get('users', '')}명 · {simple.get('duration_sec', '')}초 · 요청 사이 {think_text}초 쉼"


def _seconds_between(start: str, end: str) -> float:
    return (parse_time(end) - parse_time(start)).total_seconds()


def _idle_rows(run) -> list[tuple[str, str, str, float]]:
    """측정 정보의 유휴 표 줄: (구간, 시작, 끝, 길이). 쓸 줄이 없으면 빈 목록이다.
    앞 측정과의 간격은 차례로 잰 두 번째 측정부터, 1초 이상일 때만 쓴다. 앞 측정이 없으면(삭제됨) 쓰지 않는다."""
    job = json.loads(run["job"]) if run["job"] else {}
    idle = job.get("idle") or {}
    rows: list[tuple[str, str, str, float]] = []
    series = job.get("series") or {}
    if series.get("first") is not None and series.get("order", 1) >= 2:
        with closing(connect()) as conn:
            prev = conn.execute(
                "SELECT ended_at, job FROM runs WHERE project_id = ?"
                " AND json_extract(job, '$.series.first') = ? AND json_extract(job, '$.series.order') = ?",
                (run["project_id"], series["first"], series["order"] - 1)).fetchone()
        if prev is not None:
            prev_idle = (json.loads(prev["job"]).get("idle") or {}) if prev["job"] else {}
            prev_end = (prev_idle.get("after") or {}).get("end") or prev["ended_at"]
            first = (idle.get("before") or {}).get("start") or run["started_at"]
            if prev_end is not None and _seconds_between(prev_end, first) >= 1:
                rows.append(("앞 측정과의 간격", prev_end, first, _seconds_between(prev_end, first)))
    before = idle.get("before") or {}
    if before.get("start") and before.get("end"):
        rows.append(("시작 전 유휴", before["start"], before["end"], _seconds_between(before["start"], before["end"])))
    after = idle.get("after") or {}
    if after.get("start") and after.get("end"):
        rows.append(("종료 전 유휴", after["start"], after["end"], _seconds_between(after["start"], after["end"])))
    return rows


def _write_info(info, formats, run, project_name, targets, sheet_names, memory_bases, with_sheet) -> None:
    info.write_string(0, 0, "측정 정보", formats["title"])
    info.set_column(0, 0, 18)
    info.set_column(1, 1, 30)
    info.set_column(2, 2, 12)
    info.set_column(3, 3, 40)
    info.set_column(4, 4, 36)
    info.set_column(5, 5, 22)

    ended = run["ended_at"]
    duration = ""
    if ended is not None:
        duration = _duration_text((parse_time(ended) - parse_time(run["started_at"])).total_seconds())
    pairs = [
        ("프로젝트", project_name),
        ("측정 이름", run["name"]),
        ("상태", STATUS_LABELS.get(run["status"], run["status"])),
    ]
    simple = (json.loads(run["job"] or "{}").get("simple") if run["job"] else None)
    if isinstance(simple, dict):
        pairs.append(("시험 조건", simple_condition_text(simple)))  # 화면의 시험 조건과 같은 글자
    row = 1
    for label, value in pairs:
        info.write_string(row, 0, label, formats["title"])
        info.write_string(row, 1, xml_safe(value))
        row += 1
    info.write_string(row, 0, "시작 시각", formats["title"])
    info.write_datetime(row, 1, parse_time(run["started_at"]), formats["time"])
    row += 1
    info.write_string(row, 0, "종료 시각", formats["title"])
    if ended is not None:
        info.write_datetime(row, 1, parse_time(ended), formats["time"])
    row += 1
    info.write_string(row, 0, "걸린 시간", formats["title"])
    if duration:
        info.write_string(row, 1, duration)
    row += 1
    info.write_string(row, 0, "측정 간격(초)", formats["title"])
    info.write_number(row, 1, run["interval_sec"], formats["number"])
    row += 1
    idle = _idle_rows(run)
    if idle:  # 작업 전후 유휴와 앞 측정과의 간격. 한 줄도 없으면 제목 줄도 쓰지 않는다
        for column, title in enumerate(["구간", "시작", "끝", "길이(초)"]):
            info.write_string(row, column, title, formats["header"])
        row += 1
        for label, start, end, length in idle:
            info.write_string(row, 0, label, formats["title"])
            info.write_datetime(row, 1, parse_time(start), formats["time"])
            info.write_datetime(row, 2, parse_time(end), formats["time"])
            info.write_number(row, 3, length, formats["number"])
            row += 1
    row += 1

    headers = ["장비", "종류", "상태", "오류", "측정하지 못한 항목", "값 시트", "도구 출력 원문"]
    for column, title in enumerate(headers):
        info.write_string(row, column, title, formats["header"])
    row += 1
    for target in targets:
        not_started = target.get("start_result") is not None
        missing = json.loads(target["missing_metrics"] or "[]")
        info.write_string(row, 0, xml_safe(target["name"]))
        info.write_string(row, 1, KIND_LABELS.get(target["kind"], target["kind"]))
        if not_started:
            info.write_string(row, 2, NOT_STARTED_LABELS.get(target["start_result"], "시작하지 못함"))
        else:
            info.write_string(row, 2, STATUS_LABELS.get(target["status"], target["status"]))
        reason, raw = split_failure(target["error"]) if target["error"] else (None, None)
        if reason is not None:
            info.write_string(row, 3, xml_safe(reason))  # 이유 한 줄
        if raw is not None:
            info.write_string(row, 6, xml_safe(raw))  # 도구 출력 원문(화면에서는 접어 둔다)
        info.write_string(row, 4, "-" if not_started else (", ".join(METRIC_LABELS.get(item, item) for item in missing) or "없음"))
        info.write_string(row, 5, sheet_names[target["name"]] if target["name"] in with_sheet else "-")
        row += 1
    row += 1

    kinds = {target["kind"] for target in targets}
    notes = []
    if "self" in kinds:
        notes.append("perfmanager 자체 사용량은 perfmanager 프로세스만 센 값입니다. typeperf의 사용량은 포함하지 않습니다.")
    labels = [label for basis, label in MEMORY_BASIS_LABELS.items() if basis in memory_bases]
    if len(labels) == 2:  # 계산 기준이 다른 장비가 둘 이상일 때만 주의 문장을 쓴다
        notes.append(f"메모리는 {labels[0]}와 {labels[1]}의 계산 기준이 달라 직접 비교할 때 주의하세요.")
    elif len(labels) > 2:
        notes.append(f"메모리는 {' · '.join(labels)}의 계산 기준이 달라 직접 비교할 때 주의하세요.")
    if "linux" in kinds:
        notes.append("Linux는 네트워크를 측정하지 않습니다.")
    for note in notes:
        info.write_string(row, 0, note)
        row += 1

