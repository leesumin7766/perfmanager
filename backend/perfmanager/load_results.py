"""부하 도구의 결과 파일 읽기와 계산. 도구가 쓰는 중인 파일을 이어서 읽고, 초별 값과 전체 결과를 만든다.

- CsvTail: 완성된 레코드만 돌려준다. 따옴표 안의 줄바꿈과 쉼표를 지키고, 끝나지 않은 줄은 다음에 읽는다.
- K6Events, JMeterEvents: 도구별 열 이름으로 요청과 동시 사용자 수를 뽑는다.
- Aggregator: 초별 값을 만들고(3초가 지난 초만 저장), 늦게 온 줄을 세고, 전체 결과를 모은다.
"""

import bisect
import codecs
import csv
import io
import re
from array import array
from collections import Counter, deque
from dataclasses import dataclass, field
from datetime import datetime

from .stats import percentile

MAX_NAMES = 200  # 요청 이름은 이만큼만 따로 나누고 나머지는 "그 밖"으로 합친다
OTHER_NAME = "그 밖"
LATE_SEC = 3  # 이만큼 지난 초만 저장한다(늦게 온 줄을 기다리는 시간)
ZERO_WINDOW_SEC = 60  # 앞뒤 이 시간 안에 결과가 있을 때만 요청 0건을 저장한다
MAX_CODES = 10  # 요청 이름마다 실패 코드는 많은 순으로 이만큼만 두고 나머지는 "그 밖"으로 합친다
CODE_MAX = 100  # 응답 코드는 앞에서 이만큼 글자만 쓴다
NO_CODE = "코드 없음"
# JMeter 묶음 줄의 responseMessage 전체 형식. 이 형식과 정확히 맞을 때만 묶음으로 본다.
GROUP_MESSAGE = re.compile(r"Number of samples in transaction : (\d+), number of failing samples : (\d+)")


class LoadFormatError(Exception):
    """결과 파일의 열이 맞지 않는다. 사용자에게 그대로 보여 준다."""


# ---- CSV 읽기 ----

READ_CHUNK = 8 * 1024 * 1024  # 한 번에 읽는 양의 상한. 큰 파일도 이 크기씩 나눠 읽는다


def _complete_end(text: str) -> int:
    """완성된 레코드가 끝나는 위치. 줄바꿈으로 끝나고 따옴표가 짝수인 곳 가운데 마지막이다.
    줄 단위로 한 번만 훑는다(입력 길이에 비례한다)."""
    end = 0
    quotes = 0
    position = 0
    while True:
        newline = text.find("\n", position)
        if newline < 0:
            return end
        quotes += text.count('"', position, newline)
        position = newline + 1
        if quotes % 2 == 0:
            end = position


def positions(header: list[str], required: tuple[str, ...], optional: tuple[str, ...] = ()) -> dict[str, int | None]:
    """열 이름의 위치. 필요한 열이 없으면 LoadFormatError다. 없어도 되는 열은 None이다."""
    missing = [name for name in required if name not in header]
    if missing:
        raise LoadFormatError(f"결과 파일의 열이 맞지 않습니다. 없는 열: {', '.join(missing)}")
    found: dict[str, int | None] = {name: header.index(name) for name in required}
    for name in optional:
        found[name] = header.index(name) if name in header else None
    return found


def _cell(row: list[str], index: int | None) -> str:
    if index is None or index >= len(row):
        return ""
    return row[index]


class CsvTail:
    """파일 끝에 붙는 CSV를 이어서 읽는다. 완성된 레코드를 행(열 값 목록)으로 돌려준다.
    따옴표 안의 줄바꿈과 쉼표를 지키고, 끝나지 않은 줄은 다음에 읽는다. 한 번에 READ_CHUNK만큼만 읽는다."""

    def __init__(self, path):
        self._path = path
        self._offset = 0
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._pending = ""  # 아직 레코드가 끝나지 않은 글자
        self._header: list[str] | None = None

    @property
    def header(self) -> list[str] | None:
        return self._header

    def poll(self) -> list[list[str]]:
        """지금까지 쓰인 완성된 행을 모두 돌려준다. 큰 파일은 batches()로 나눠 읽는 것이 좋다."""
        return [row for batch in self.batches(final=False) for row in batch]

    def finish(self) -> list[list[str]]:
        """도구가 끝난 뒤 마지막으로 읽는다. 줄바꿈 없이 끝난 줄도 이때 읽는다."""
        return [row for batch in self.batches(final=True) for row in batch]

    def batches(self, final: bool = False):
        """READ_CHUNK만큼씩 읽어, 그 조각의 행을 차례로 돌려준다. 행은 조각 안에서 하나씩 만들어진다
        (파일 전체를 메모리에 올리지 않는다). 조각을 다 쓴 뒤에 다음 조각을 읽는다.
        final이면 마지막 조각 뒤에 줄바꿈 없이 끝난 줄까지 읽는다."""
        while True:
            data = self._read_bytes()
            if data:
                text = self._pending + self._decoder.decode(data)
                cut = _complete_end(text)
                self._pending = text[cut:]
                yield self._parse(text[:cut])
            if len(data) < READ_CHUNK:
                break
        if final:
            tail = self._pending + self._decoder.decode(b"", final=True)
            self._pending = ""
            yield self._parse(tail)

    def _read_bytes(self) -> bytes:
        try:
            with open(self._path, "rb") as handle:
                handle.seek(self._offset)
                data = handle.read(READ_CHUNK)
        except FileNotFoundError:
            return b""
        self._offset += len(data)
        return data

    def _parse(self, region: str):
        """행을 하나씩 만든다(생성기). 헤더 행은 첫 번째 행을 읽기 전에 정해진다."""
        for cells in csv.reader(io.StringIO(region, newline="")):
            if not cells:
                continue
            if self._header is None:
                self._header = cells
                continue
            yield cells


# ---- 도구별 해석 ----

@dataclass(frozen=True)
class RequestEvent:
    name: str
    end_ms: int
    duration_ms: float
    failed: bool
    code: str = ""  # 응답 코드(실패했을 때만 쓴다). 비면 "코드 없음"으로 센다


@dataclass(frozen=True)
class GroupEvent:
    """JMeter 묶음(Transaction Controller) 줄. 개별 요청 값에는 넣지 않고 묶음 값으로만 센다."""
    name: str
    end_ms: int
    duration_ms: float
    failed: bool


def _k6_code(status: str, error_code: str) -> str:
    """k6 상태 코드. 상태가 0이거나 비면 오류 코드를 "오류 <값>"으로 쓴다. 둘 다 없으면 ""(집계에서 "코드 없음")."""
    status = status.strip()
    if status not in ("", "0"):
        return status
    error_code = error_code.strip()
    return f"오류 {error_code}" if error_code else ""


@dataclass(frozen=True)
class UsersEvent:
    ms: int
    value: float


K6_METRICS = ("http_reqs", "http_req_duration", "http_req_failed", "vus")


class K6Events:
    """k6 CSV. 요청 하나는 http_req_duration 줄과 같은 요청의 http_req_failed 줄로 이뤄진다.
    두 줄은 이름과 시각이 같고, 사이에 다른 지표 줄이 끼어 있을 수 있다(실제 k6 0.50 출력).
    쓰지 않는 지표 줄은 바로 버린다."""

    REQUIRED = ("metric_name", "timestamp", "metric_value")

    def __init__(self, header: list[str]):
        at = positions(header, self.REQUIRED, optional=("name", "url", "status", "error_code"))
        self._metric_at = at["metric_name"]
        self._time_at = at["timestamp"]
        self._value_at = at["metric_value"]
        self._name_at = at["name"]
        self._url_at = at["url"]
        self._status_at = at["status"]
        self._error_code_at = at["error_code"]
        self._pending: dict[tuple[str, int], deque] = {}
        self.saw_http = False  # HTTP 지표가 하나라도 있었는지(없으면 HTTP 요청이 없는 시나리오다)

    def feed(self, row: list[str]):
        metric = _cell(row, self._metric_at)
        if metric not in K6_METRICS:
            return
        try:
            moment = int(float(_cell(row, self._time_at)))
            value = float(_cell(row, self._value_at))
        except ValueError:
            return
        if metric == "vus":
            yield UsersEvent(moment, value)
            return
        self.saw_http = True
        name = _cell(row, self._name_at) or _cell(row, self._url_at)
        key = (name, moment)
        if metric == "http_req_duration":
            self._pending.setdefault(key, deque()).append(value)
        elif metric == "http_req_failed":
            queue = self._pending.get(key)
            if queue:
                duration = queue.popleft()
                if not queue:
                    del self._pending[key]
                code = _k6_code(_cell(row, self._status_at), _cell(row, self._error_code_at))
                yield RequestEvent(name, moment, duration, value > 0.5, code)

    def unpaired(self) -> int:
        return sum(len(queue) for queue in self._pending.values())


class JMeterEvents:
    """JMeter CSV. 한 줄이 요청 하나다. 요청의 시각은 끝난 때(timeStamp + elapsed)다."""

    REQUIRED = ("timeStamp", "elapsed", "label", "success")

    def __init__(self, header: list[str]):
        at = positions(header, self.REQUIRED, optional=("allThreads", "responseCode", "responseMessage"))
        self._start_at = at["timeStamp"]
        self._elapsed_at = at["elapsed"]
        self._label_at = at["label"]
        self._success_at = at["success"]
        self._threads_at = at["allThreads"]
        self._code_at = at["responseCode"]
        self._message_at = at["responseMessage"]  # 없으면 묶음을 구분할 수 없어 모두 요청으로 센다
        self.saw_http = False

    def feed(self, row: list[str]):
        try:
            start = int(float(_cell(row, self._start_at)))
            elapsed = float(_cell(row, self._elapsed_at))
        except ValueError:
            return
        self.saw_http = True
        end = start + int(elapsed)
        success = _cell(row, self._success_at).strip().lower() == "true"
        label = _cell(row, self._label_at)
        if self._message_at is not None and GROUP_MESSAGE.fullmatch(_cell(row, self._message_at)):
            yield GroupEvent(label, end, elapsed, not success)
        else:
            yield RequestEvent(label, end, elapsed, not success, _cell(row, self._code_at).strip())
        threads = _cell(row, self._threads_at).strip()
        if threads:
            try:
                yield UsersEvent(end, float(threads))
            except ValueError:
                pass

    def unpaired(self) -> int:
        return 0


# ---- 초별 값과 전체 결과 ----

@dataclass
class _Second:
    count: int = 0
    failed: int = 0
    durations: list = field(default_factory=list)
    users: float | None = None
    users_ms: int = -1


RATE_MIN_SEC = 1  # 이보다 짧은 시간으로 나누면 값이 과장되므로 넣지 않는다

def _summary(durations: array, failed: int, rate_seconds: float | None) -> dict:
    """요약. 초당 요청 수는 요청 수 ÷ rate_seconds다. rate_seconds는 호출하는 쪽이 정한다(기준은 측정 결과의 rate_seconds 설명을 본다)."""
    count = len(durations)
    if count == 0:
        return {"count": 0, "failed": 0, "failure_percent": None, "avg": None, "median": None,
                "p95": None, "p99": None, "max": None, "rps": None, "rate_seconds": None}
    values = sorted(durations)
    usable = rate_seconds is not None and rate_seconds >= RATE_MIN_SEC
    return {
        "count": count,
        "failed": failed,
        "failure_percent": failed / count * 100,
        "avg": sum(values) / count,
        "median": percentile(values, 0.5),
        "p95": percentile(values, 0.95),
        "p99": percentile(values, 0.99),
        "max": values[-1],
        "rps": count / rate_seconds if usable else None,
        "rate_seconds": round(rate_seconds, 3) if usable else None,  # 초당 요청 수를 나눈 시간(초). 옛 결과에는 없다
    }


def _top_codes(counter: Counter) -> list[dict]:
    """실패 코드를 많은 순으로 MAX_CODES개까지 두고, 나머지는 "그 밖"으로 합친다."""
    ordered = sorted(counter.items(), key=lambda item: (-item[1], item[0]))
    out = [{"code": code, "count": count} for code, count in ordered[:MAX_CODES]]
    rest = sum(count for _, count in ordered[MAX_CODES:])
    if rest:
        out.append({"code": OTHER_NAME, "count": rest})
    return out


class _NameTotals:
    def __init__(self):
        self.durations = array("d")
        self.failed = 0
        self.first_ms: int | None = None
        self.last_ms: int | None = None
        self.first_start_ms: float | None = None  # 가장 이른 요청의 시작(끝 − 걸린 시간)
        self.last_end_ms: int | None = None  # 가장 늦은 요청의 끝
        self.codes: Counter = Counter()  # 실패한 요청의 응답 코드별 건수(요청에만 쓴다)

    @property
    def count(self) -> int:
        return len(self.durations)

    def add(self, event) -> None:
        self.durations.append(event.duration_ms)
        self.failed += 1 if event.failed else 0
        self.first_ms = event.end_ms if self.first_ms is None else min(self.first_ms, event.end_ms)
        self.last_ms = event.end_ms if self.last_ms is None else max(self.last_ms, event.end_ms)
        start = event.end_ms - event.duration_ms
        self.first_start_ms = start if self.first_start_ms is None else min(self.first_start_ms, start)
        self.last_end_ms = event.end_ms if self.last_end_ms is None else max(self.last_end_ms, event.end_ms)

    def span_seconds(self) -> float | None:
        """첫 요청의 시작부터 마지막 요청의 끝까지(초). 요청이 없으면 None."""
        if self.first_start_ms is None or self.last_end_ms is None:
            return None
        return (self.last_end_ms - self.first_start_ms) / 1000


class Aggregator:
    def __init__(self, group_seconds: bool = False):
        # JMeter: 그 측정에서 개별 요청을 하나도 못 봤으면 묶음 줄을 초별 값에 요청처럼 넣는다.
        # 하위 요청이 있는 측정에서는 묶음이 초별 값에 들어가지 않으므로 두 번 세지 않는다(하위 요청 줄이 묶음보다 먼저 온다).
        self._group_seconds = group_seconds
        self._request_seen = False
        self._seconds: dict[int, _Second] = {}
        self._activity: list[int] = []  # 결과(요청이나 vus)가 있는 초, 정렬된 목록
        self._activity_set: set[int] = set()
        self._cursor: int | None = None  # 다음에 닫을 초
        self._closed_upto: int | None = None  # 마지막으로 저장한 초
        self._zero_candidates: list[int] = []  # 앞에는 결과가 있고 뒤는 아직 모르는 빈 초
        self.late = 0  # 저장한 뒤에 온 줄 수
        self.overall = _NameTotals()
        self._names: dict[str, _NameTotals] = {}
        self._groups: dict[str, _NameTotals] = {}  # 묶음 이름별. 요청 이름과 따로 센다
        self._group_events = 0
        self._overall_failed = 0
        self.first_ms: int | None = None
        self.last_ms: int | None = None

    # ---- 받은 값 ----

    def add_request(self, event: RequestEvent) -> None:
        self.overall.add(event)
        self._overall_failed += 1 if event.failed else 0
        self.first_ms = event.end_ms if self.first_ms is None else min(self.first_ms, event.end_ms)
        self.last_ms = event.end_ms if self.last_ms is None else max(self.last_ms, event.end_ms)
        key = event.name
        if key not in self._names:
            key = key if len(self._names) < MAX_NAMES else OTHER_NAME
            self._names.setdefault(key, _NameTotals())
        totals = self._names[key]
        totals.add(event)
        if event.failed:
            totals.codes[event.code[:CODE_MAX] or NO_CODE] += 1
        self._request_seen = True
        self._add_second(event.end_ms, event.failed, event.duration_ms)

    def _add_second(self, end_ms: int, failed: bool, duration_ms: float) -> None:
        second = end_ms // 1000
        if self._closed(second):
            self.late += 1
            return
        bucket = self._seconds.setdefault(second, _Second())
        bucket.count += 1
        bucket.failed += 1 if failed else 0
        bucket.durations.append(duration_ms)
        self._mark(second)

    def add_group(self, event: GroupEvent) -> None:
        """묶음 줄. 이름별 묶음 값에 센다. 개별 요청을 아직 못 봤고 JMeter이면 초별 값에도 하나의 요청으로 넣는다."""
        self._group_events += 1
        key = event.name
        if key not in self._groups:
            key = key if len(self._groups) < MAX_NAMES else OTHER_NAME
            self._groups.setdefault(key, _NameTotals())
        self._groups[key].add(event)
        if self._group_seconds and not self._request_seen:
            self._add_second(event.end_ms, event.failed, event.duration_ms)

    @property
    def has_groups(self) -> bool:
        return self._group_events > 0

    def add_users(self, event: UsersEvent) -> None:
        second = event.ms // 1000
        if self._closed(second):
            self.late += 1
            return
        bucket = self._seconds.setdefault(second, _Second())
        if event.ms >= bucket.users_ms:  # 그 초의 마지막 값
            bucket.users = event.value
            bucket.users_ms = event.ms
        self._mark(second)

    def _closed(self, second: int) -> bool:
        return self._closed_upto is not None and second <= self._closed_upto

    def _mark(self, second: int) -> None:
        if second not in self._activity_set:
            self._activity_set.add(second)
            bisect.insort(self._activity, second)
        if self._cursor is None:
            self._cursor = second  # 첫 결과가 있는 초부터 닫기 시작한다

    def _has_before(self, second: int) -> bool:
        i = bisect.bisect_left(self._activity, second)
        return i > 0 and self._activity[i - 1] >= second - ZERO_WINDOW_SEC

    def _has_after(self, second: int) -> bool:
        i = bisect.bisect_right(self._activity, second)
        return i < len(self._activity) and self._activity[i] <= second + ZERO_WINDOW_SEC

    # ---- 저장할 값 ----

    def flush(self, now: float, final: bool = False) -> list[tuple[int, str, float]]:
        """저장할 (초, 지표, 값)을 돌려준다. 3초가 지난 초만 닫는다. final이면 모두 닫는다."""
        out: list[tuple[int, str, float]] = []
        if self._cursor is None:
            return out
        if final:
            stop = (self._activity[-1] + 1) if self._activity else self._cursor
        else:
            stop = int(now) - LATE_SEC  # 초 S는 S + 1 + LATE_SEC 이 지나면 닫힌다
        for second in range(self._cursor, stop):
            bucket = self._seconds.pop(second, None)
            if bucket is not None:
                out.extend(self._bucket_values(second, bucket))
            elif self._has_before(second):
                if self._has_after(second):
                    out.append((second, "load_requests_per_sec", 0.0))  # 앞뒤에 결과가 있다
                elif not final:
                    self._zero_candidates.append(second)  # 뒤의 결과를 기다린다. 마지막이면 뒤에 결과가 없다
            self._closed_upto = second
        if stop > self._cursor:
            self._cursor = stop
        remaining = []
        for second in self._zero_candidates:
            if self._has_after(second):
                out.append((second, "load_requests_per_sec", 0.0))
            elif not final and now < second + 1 + LATE_SEC + ZERO_WINDOW_SEC:
                remaining.append(second)  # 뒤의 결과를 아직 기다린다
        self._zero_candidates = remaining
        return out

    @staticmethod
    def _bucket_values(second: int, bucket: _Second) -> list[tuple[int, str, float]]:
        values = [(second, "load_requests_per_sec", float(bucket.count))]
        if bucket.count:
            durations = sorted(bucket.durations)
            values.append((second, "load_response_avg_ms", sum(durations) / bucket.count))
            values.append((second, "load_response_p95_ms", percentile(durations, 0.95)))
            values.append((second, "load_error_percent", bucket.failed / bucket.count * 100))
        if bucket.users is not None:
            values.append((second, "load_users", bucket.users))
        return values

    # ---- 전체 결과 ----

    def result(self, tool: str, threshold_failed: bool, unpaired: int, planned_sec: float | None = None) -> dict:
        """결과 요약. 초당 요청 수의 기준(rate_seconds):
        - planned_sec이 있으면(주소 방식이 끝까지 돌았다): 고른 부하 시간과 (첫 요청 시작 ~ 마지막 요청 끝) 가운데 긴 쪽.
        - 없으면(시나리오 파일, 멈춘 측정, 직접 종료): 첫 요청 시작부터 마지막 요청 끝까지.
        k6의 이름별 값은 전체와 같은 시간으로 나눈다(이름별 합이 전체와 같게). JMeter의 이름과 묶음은 자기 첫 시작 ~ 마지막 끝이다."""
        total = self.overall
        groups_items = list(self._groups.items())
        overall_durations, overall_failed, overall_span = total.durations, self._overall_failed, total.span_seconds()
        if tool == "jmeter" and total.count == 0 and groups_items:
            # 하위 요청 없이 묶음(트랜잭션)만 저장된 JMeter 결과: 묶음 하나를 샘플 하나로 센다
            overall_durations, overall_failed, overall_span = _merge([t for _n, t in groups_items])
        overall_rate = _rate(overall_span, planned_sec)
        names = []
        for name, totals in self._names.items():
            rate = totals.span_seconds() if tool == "jmeter" else overall_rate
            names.append({"name": name, **_summary(totals.durations, totals.failed, rate),
                          "codes": _top_codes(totals.codes)})
        groups = [{"name": name, **_summary(totals.durations, totals.failed, totals.span_seconds())}
                  for name, totals in groups_items]
        return {
            "tool": tool,
            "overall": _summary(overall_durations, overall_failed, overall_rate),
            "names": names,
            "groups": groups,
            "late_samples": self.late,
            "unpaired_requests": unpaired,
            "threshold_failed": threshold_failed,
        }


def _rate(span: float | None, planned_sec: float | None) -> float | None:
    if planned_sec is not None:
        return planned_sec if span is None else max(planned_sec, span)
    return span


def _merge(parts: list) -> tuple[array, int, float | None]:
    durations = array("d")
    failed = 0
    starts = []
    ends = []
    for part in parts:
        durations.extend(part.durations)
        failed += part.failed
        if part.first_start_ms is not None:
            starts.append(part.first_start_ms)
        if part.last_end_ms is not None:
            ends.append(part.last_end_ms)
    span = (max(ends) - min(starts)) / 1000 if starts and ends else None
    return durations, failed, span


MIXED_NOTE = "이 측정은 묶음과 개별 요청을 함께 센 값일 수 있습니다. 묶음 이름의 줄을 보세요."


def is_mixed_old_result(tool: str, simple: bool, result: dict) -> bool:
    """JMeter 시나리오 파일 결과인데 묶음 정보(groups)가 없는 옛 결과다. 묶음과 요청이 섞였을 수 있다."""
    return tool == "jmeter" and not simple and "groups" not in result


def code_label(code: str) -> str:
    """2xx나 3xx 응답 코드인데 실패로 센 요청은 그 사실을 적는다."""
    return f"{code}(실패로 판정)" if re.fullmatch(r"[23]\d\d", code) else code


def local_time_text(second: int) -> str:
    return datetime.fromtimestamp(second).strftime("%Y-%m-%d %H:%M:%S")


def read_partial_result(tool: str, path) -> dict | None:
    """멈춘 측정의 결과 파일을 한 번 읽어 요청 결과를 만든다(사이클 39).
    CsvTail.poll()은 끝난 줄만 주므로, 잘린 마지막 줄은 버린다. 읽지 못하면 None이다. 0으로 채우지 않는다."""
    from pathlib import Path

    path = Path(path)
    if not path.is_file():
        return None
    reader = CsvTail(path)
    events = None
    aggregator = Aggregator(group_seconds=(tool == "jmeter"))
    try:
        for batch in reader.batches(final=False):
            for row in batch:
                if events is None:
                    events = K6Events(reader.header) if tool == "k6" else JMeterEvents(reader.header)
                for event in events.feed(row):
                    if isinstance(event, RequestEvent):
                        aggregator.add_request(event)
                    elif isinstance(event, GroupEvent):
                        aggregator.add_group(event)
                    elif isinstance(event, UsersEvent):
                        aggregator.add_users(event)
    except (LoadFormatError, OSError):
        return None
    if events is None or (aggregator.overall.count == 0 and not aggregator.has_groups):
        return None
    result = aggregator.result(tool, False, events.unpaired())
    result["partial"] = True  # 끝까지 읽지 못한 결과: 화면은 "중간에 멈춤"으로 말해야 한다
    return result
