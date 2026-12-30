"""통계와 공백 계산. 저장된 값만 쓰고, 공백을 0이나 추정값으로 채우지 않는다."""

import math
from datetime import datetime

TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


def parse_time(text: str) -> datetime:
    return datetime.strptime(text, TIME_FORMAT)


def percentile(values, q: float) -> float:
    """PERCENTILE.INC와 같다. 위치 q × (개수 − 1)에서 앞뒤 값을 선형 보간한다. values는 정렬되어 있지 않아도 된다.
    이미 정렬된 목록이면 정렬이 거의 바로 끝난다(Timsort)."""
    ordered = sorted(values)
    position = q * (len(ordered) - 1)
    low = math.floor(position)
    high = math.ceil(position)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def percentile95(values: list[float]) -> float:
    return percentile(values, 0.95)


def metric_summary(values: list[float]) -> dict:
    return {
        "count": len(values),
        "avg": sum(values) / len(values),
        "max": max(values),
        "p95": percentile95(values),
    }


def _seconds(start: datetime, end: datetime):
    diff = (end - start).total_seconds()
    return int(diff) if diff == int(diff) else diff


def find_gaps(
    times: list[datetime],
    interval_sec: int,
    started: datetime | None,
    ended: datetime | None,
    running: bool,
) -> list[dict]:
    """공백 목록. times는 값이 있는 시각(정렬, 중복 없음)이다.

    - 이웃한 두 시각의 차이가 interval × 2 + 1초 이상이면 공백이다.
    - 시작부터 첫 값까지, 마지막 값부터 종료까지는 interval × 2 + 10초 이상일 때 공백이다.
    - 값이 하나도 없으면 측정 전체 구간이 하나의 공백이다(진행 중이면 아직 없다).
    """
    middle = interval_sec * 2 + 1
    edge = interval_sec * 2 + 10
    gaps: list[dict] = []
    if not times:
        if started and ended and not running:
            gaps.append({"start": started.strftime(TIME_FORMAT), "end": ended.strftime(TIME_FORMAT),
                         "seconds": _seconds(started, ended)})
        return gaps
    if started and (times[0] - started).total_seconds() >= edge:
        gaps.append({"start": started.strftime(TIME_FORMAT), "end": times[0].strftime(TIME_FORMAT),
                     "seconds": _seconds(started, times[0])})
    for before, after in zip(times, times[1:]):
        if (after - before).total_seconds() >= middle:
            gaps.append({"start": before.strftime(TIME_FORMAT), "end": after.strftime(TIME_FORMAT),
                         "seconds": _seconds(before, after)})
    if ended and not running and (ended - times[-1]).total_seconds() >= edge:
        gaps.append({"start": times[-1].strftime(TIME_FORMAT), "end": ended.strftime(TIME_FORMAT),
                     "seconds": _seconds(times[-1], ended)})
    return gaps


LATE_SLACK_SEC = 2  # 작업이 끝난 뒤 닫히기까지 늦게 온 값을 기다리는 여유(run_active.LATE_VALUE_GRACE_SEC와 같다)


def build_stats(run_id: int, interval_sec: int, started_at: str | None, ended_at: str | None,
                running: bool, targets: list[str], samples: list[tuple[str, str, str, float]],
                no_gap_targets: frozenset = frozenset(), interval_overrides: dict[str, int] | None = None,
                job_targets: frozenset = frozenset()) -> dict:
    """측정 통계. samples는 (대상, 지표, 시각, 값)이다. 저장된 값만 쓰고 반올림하지 않는다.
    no_gap_targets는 측정 공백을 계산하지 않을 대상이다(LLM 대상은 값이 띄엄띄엄 있는 것이 정상이다)."""
    values: dict[str, dict[str, list[float]]] = {}
    moments: dict[str, set[str]] = {}
    for target, metric, moment, value in samples:
        values.setdefault(target, {}).setdefault(metric, []).append(value)
        moments.setdefault(target, set()).add(moment)
    started = parse_time(started_at) if started_at else None
    ended = parse_time(ended_at) if ended_at else None
    result = []
    for name in targets:
        metrics = {metric: metric_summary(vals) for metric, vals in sorted(values.get(name, {}).items())}
        times = [parse_time(t) for t in sorted(moments.get(name, set()))]
        interval = (interval_overrides or {}).get(name, interval_sec)  # 부하 대상은 측정 간격과 관계없이 1초 기준이다
        gaps = [] if name in no_gap_targets else find_gaps(times, interval, started, ended, running)
        # 끊긴 장비(사이클 40): 마지막 값 시각과, 값이 측정 시간보다 짧으면 그 까지의 초. 없는 값은 0으로 채우지 않는다.
        last = max(moments[name]) if moments.get(name) else None
        covered = (parse_time(last) - started).total_seconds() if last and started else None
        measured = (ended - started).total_seconds() if started and ended else None
        # 측정은 작업이 끝난 뒤 한 간격 + 2초 안에 닫히므로, 그 여유만큼은 "짧음"이 아니다
        # 작업 대상(부하, LLM)은 기준이 작업이 끝난 시각인데 DB에 없으므로 "짧음"을 보지 않는다
        short = (name not in job_targets and covered is not None and measured is not None
                 and covered + interval + LATE_SLACK_SEC < measured)
        result.append({"name": name, "metrics": metrics, "gaps": gaps, "last_at": last,
                       "short_until_sec": round(covered) if short else None})
    return {"run_id": run_id, "targets": result}
