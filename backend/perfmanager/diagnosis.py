"""측정 진단: 저장된 CPU와 메모리 값으로 문제와 근거와 조치를 말한다. 계산은 이 파일에서만 한다.

DB를 모른다. 호출하는 쪽이 측정 정보, 대상, 값을 넘기면 결과(dict)를 돌려준다.
값은 저장된 것만 쓴다. 값이 모자라면 문제없다고 말하지 않고 "판단할 값이 부족합니다"로 둔다.
"""

from datetime import datetime

from .rules import DEVICE_KINDS
from .stats import parse_time, percentile95

MIN_VALUES = 5  # 지표마다 판단에 필요한 최소 값 수
CPU_HIGH = 90.0
CPU_BUSY = 70.0
CPU_BAD_RATIO = 0.2  # 90% 이상인 값의 비율이 이 이상이면 bad
MEM_BAD = 90.0  # 95백분위가 이 이상이면 bad
MEM_WARN = 80.0  # 95백분위가 이 이상이면 warn
LONG_SEC = 10  # 이어진 구간이 이 초 이상이면 길다고 본다

RANK = {"bad": 0, "warn": 1, "unknown": 2}
TIME_KEYS = ("cpu_percent", "mem_percent")

CPU_FIRST = {
    "windows": "작업 관리자의 프로세스 탭을 CPU 순으로 정렬해 많이 쓰는 프로그램을 확인하세요.",
    "linux": "서버에서 `top`을 실행하고 Shift+P를 눌러 CPU를 많이 쓰는 프로세스를 확인하세요.",
    "mac": "활성 상태 보기의 CPU 탭에서 많이 쓰는 프로그램을 확인하세요.",
}
MEM_FIRST = {
    "windows": "작업 관리자의 프로세스 탭을 메모리 순으로 정렬해 많이 쓰는 프로그램을 확인하세요.",
    "linux": "서버에서 `top`을 실행하고 Shift+M을 눌러 메모리를 많이 쓰는 프로세스를 확인하세요.",
    "mac": "활성 상태 보기의 메모리 탭에서 많이 쓰는 프로그램을 확인하세요.",
}


def korean_duration(seconds: float) -> str:
    """2분 51초, 45초, 1시간 2분처럼 읽기 쉬운 길이."""
    total = int(round(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        text = f"{hours}시간"
        return f"{text} {minutes}분" if minutes else text
    if minutes:
        return f"{minutes}분 {secs}초" if secs else f"{minutes}분"
    return f"{secs}초"


def _os_key(kind: str) -> str:
    """windows와 windows_remote는 같은 조치를 쓴다."""
    if kind in ("linux", "mac"):
        return kind
    return "windows"


def _segments(points, threshold: float, interval: int) -> list[dict]:
    """기준 이상인 값이 이어진 구간. 이웃한 값의 시각 차이가 간격×2+1초 이상이거나 사이에 기준 미만 값이 있으면 끊는다.
    길이는 끝 − 시작 + 간격초다."""
    middle = interval * 2 + 1
    runs: list[dict] = []
    current: dict | None = None
    previous = None
    for moment, text, value in points:
        continues = previous is not None and (moment - previous).total_seconds() < middle
        previous = moment
        if value < threshold:
            current = None
            continue
        if current is not None and continues:
            current["last"] = text
            current["last_dt"] = moment
            continue
        current = {"first": text, "last": text, "first_dt": moment, "last_dt": moment}
        runs.append(current)
    for run in runs:
        run["seconds"] = (run["last_dt"] - run["first_dt"]).total_seconds() + interval
    return runs


def _longest(runs: list[dict]) -> dict | None:
    """가장 긴 구간. 길이가 같으면 먼저 나온 것."""
    best = None
    for run in runs:
        if best is None or run["seconds"] > best["seconds"]:
            best = run
    return best


def _finding(code, level, name, metric, title, evidence, actions, start, end) -> dict:
    return {"code": code, "level": level, "target": name, "metric": metric, "title": title,
            "evidence": evidence, "actions": actions, "start": start, "end": end}


def _cpu(name: str, osk: str, points: list, interval: int) -> list[dict]:
    values = [value for _, _, value in points]
    count = len(values)
    high = sum(1 for value in values if value >= CPU_HIGH)
    ratio = high / count
    average = sum(values) / count
    peak = max(values)
    longest_high = _longest(_segments(points, CPU_HIGH, interval))
    long_high = longest_high is not None and longest_high["seconds"] >= LONG_SEC

    if ratio >= CPU_BAD_RATIO and long_high:
        level, title = "bad", f"{name}의 CPU가 한계에 닿았습니다"
        start, end = longest_high["first"], longest_high["last"]
    elif average >= CPU_BUSY or long_high:
        level, title = "warn", f"{name}의 CPU 여유가 적습니다"
        if long_high:
            start, end = longest_high["first"], longest_high["last"]
        else:
            busy = _longest(_segments(points, CPU_BUSY, interval))
            start, end = (busy["first"], busy["last"]) if busy else (points[0][1], points[-1][1])
    else:
        return []

    parts = []
    if high:
        parts.append(f"전체의 {round(ratio * 100)}%에서 90%를 넘었고, 가장 길게는 "
                     f"{korean_duration(longest_high['seconds'])} 이어졌습니다.")
    parts.append(f"평균 {average:.1f}%, 최대 {peak:.1f}%입니다.")
    actions = [
        CPU_FIRST[osk],
        "그 프로그램의 동시 작업 수를 줄이거나, 필요 없으면 끄세요.",
        "꼭 필요한 작업이라면 CPU 코어를 늘리거나 다른 장비로 나누세요.",
    ]
    return [_finding("cpu_high", level, name, "cpu_percent", title, " ".join(parts), actions, start, end)]


def _mem(name: str, osk: str, points: list, interval: int) -> list[dict]:
    values = [value for _, _, value in points]
    p95 = percentile95(values)
    average = sum(values) / len(values)
    peak = max(values)
    if p95 >= MEM_BAD:
        level, threshold = "bad", MEM_BAD
        title = f"{name}의 메모리가 부족합니다"
    elif p95 >= MEM_WARN:
        level, threshold = "warn", MEM_WARN
        title = f"{name}의 메모리 여유가 적습니다"
    else:
        return []
    longest = _longest(_segments(points, threshold, interval))
    start, end = (longest["first"], longest["last"]) if longest else (points[0][1], points[-1][1])
    evidence = f"95백분위 {p95:.1f}%, 평균 {average:.1f}%, 최대 {peak:.1f}%입니다."
    actions = [
        MEM_FIRST[osk],
        "쓰지 않는 프로그램을 끄고, 서버 프로그램은 메모리 상한과 캐시 크기를 줄이세요.",
        "줄일 수 없으면 메모리를 늘리세요.",
    ]
    return [_finding("mem_high", level, name, "mem_percent", title, evidence, actions, start, end)]


def build_diagnosis(run: dict, targets: list[dict], samples: list[tuple[str, str, str, float]]) -> dict:
    """측정 진단. run은 id와 interval_sec을 가진다. targets는 name, kind, start_result를 가진다.
    samples는 (대상 이름, 지표, 시각 글자, 값) 목록이다.

    level: 항목 가운데 가장 나쁜 것(bad, warn). 항목이 없고 판단한 값이 있으면 ok.
    판단할 값이 하나도 없거나 값이 모자란 장비가 있으면 unknown(문제없다고 말하지 않는다)."""
    interval = int(run["interval_sec"])
    devices = [target for target in targets
               if target.get("kind") in DEVICE_KINDS and target.get("start_result") is None]
    grouped: dict[tuple[str, str], list] = {}
    for name, metric, time_text, value in samples:
        if metric in TIME_KEYS:
            grouped.setdefault((name, metric), []).append((parse_time(time_text), time_text, float(value)))
    for points in grouped.values():
        points.sort(key=lambda point: (point[0], point[1]))

    ranked: list[tuple[int, int, int, dict]] = []
    judged_any = False
    for index, target in enumerate(devices):
        name = target["name"]
        osk = _os_key(target["kind"])
        cpu = grouped.get((name, "cpu_percent"), [])
        mem = grouped.get((name, "mem_percent"), [])
        if len(cpu) >= MIN_VALUES:
            judged_any = True
            for finding in _cpu(name, osk, cpu, interval):
                ranked.append((RANK[finding["level"]], index, 0, finding))
        if len(mem) >= MIN_VALUES:
            judged_any = True
            for finding in _mem(name, osk, mem, interval):
                ranked.append((RANK[finding["level"]], index, 1, finding))
        if len(cpu) < MIN_VALUES or len(mem) < MIN_VALUES:
            finding = _finding(
                "insufficient", "unknown", name, None,
                f"{name}의 값이 부족해 판단하지 못했습니다",
                f"판단할 값이 부족합니다. CPU {len(cpu)}개, 메모리 {len(mem)}개입니다. "
                f"지표마다 {MIN_VALUES}개 이상이 필요합니다.",
                [f"측정 시간을 늘려 값이 {MIN_VALUES}개 이상 모이게 한 뒤 다시 보세요."],
                None, None)
            ranked.append((RANK["unknown"], index, 2, finding))

    findings = [item[3] for item in sorted(ranked, key=lambda item: item[:3])]
    levels = {finding["level"] for finding in findings}
    if "bad" in levels:
        level = "bad"
    elif "warn" in levels:
        level = "warn"
    elif not judged_any or "unknown" in levels:
        level = "unknown"
    else:
        level = "ok"
    return {"run_id": run["id"], "level": level, "findings": findings}
