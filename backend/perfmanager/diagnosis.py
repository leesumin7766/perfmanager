"""측정 진단: 저장된 CPU와 메모리 값으로 문제와 근거와 조치를 말한다. 계산은 이 파일에서만 한다.

DB를 모른다. 호출하는 쪽이 측정 정보, 대상, 값을 넘기면 결과(dict)를 돌려준다.
값은 저장된 것만 쓴다. 값이 모자라면 문제없다고 말하지 않고 "판단할 값이 부족합니다"로 둔다.
"""

import re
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


# ---- 부하 진단(사이클 3). 요청 단위 항목이라 metric은 null이고, start와 end도 null이다. ----

LOAD_FAIL_BAD = 1.0  # 실패율(%)이 이 이상이면 bad
LOAD_FAIL_TINY = 0.1  # 이보다 작은 실패율은 "0.1% 미만"으로 쓴다
SLOW_MIN_COUNT = 20  # 요청 이름의 건수가 이보다 많아야 느린지 본다
SLOW_BAD_MS = 3000
SLOW_WARN_MS = 1000
SLOW_LIST = 3  # 느린 요청은 느린 순서로 이만큼만 적는다
OTHER_CODE = "그 밖"  # load_results.OTHER_NAME과 같다(코드가 많을 때 묶은 이름)
CODE_LIST = 2  # 실패한 요청 이름은 많은 순으로 이만큼만 적는다
LOAD_ORDER = {"load_failed": 0, "load_slow": 1, "load_threshold": 2, "insufficient": 3}


def response_time_text(ms: float) -> str:
    """응답 시간 글자. 1000ms 이상이면 초(2.9초), 아니면 밀리초(420ms)."""
    if ms >= 1000:
        return f"{ms / 1000:.1f}초"
    return f"{round(ms)}ms"


def _percent_text(percent: float) -> str:
    if 0 < percent < LOAD_FAIL_TINY:
        return f"{LOAD_FAIL_TINY}% 미만"
    return f"{percent:.1f}%"


def _particle(name: str) -> str:
    """이름 뒤의 은/는. 한글 받침이 있으면 은이다."""
    last = name[-1:] if name else ""
    if "가" <= last <= "힣" and (ord(last) - 0xAC00) % 28 != 0:
        return "은"
    return "는"


def failure_actions(code: str, tool: str) -> list[str]:
    """실패 코드 묶음에 맞는 조치. tool은 k6인지 JMeter인지에 따라 같은 뜻의 코드를 알아본다."""
    if code.isdigit():
        number = int(code)
        if number in (500, 501):
            return ["서버 프로그램의 오류 로그에서 이 시각의 예외를 찾으세요."]
        if number in (502, 503, 504):
            return ["서버가 요청을 다 받지 못했습니다. 서버 프로그램이 살아 있는지와 앞단(nginx 등)의 오류 로그를 확인하세요.",
                    "동시 처리 수(스레드, 워커)와 DB 연결 수를 늘리거나 접속자 수를 줄여 다시 재세요."]
        if number == 429:
            return ["서버의 요청 수 제한에 걸렸습니다. 제한을 늘리거나 접속자 수를 줄이세요."]
        if number in (401, 403):
            return ["로그인이나 권한 문제입니다. 시나리오의 계정, 비밀번호, 토큰을 확인하세요."]
        if number == 404:
            return ["없는 주소를 불렀습니다. 시나리오의 주소를 확인하세요."]
        if 400 <= number < 500:
            return ["시나리오가 보내는 값이 서버가 받는 형식과 맞는지 확인하세요."]
        if 200 <= number < 400:
            return ["응답은 왔지만 시나리오의 확인 조건에 맞지 않았습니다. 시나리오의 확인 조건을 확인하세요."]
    if (tool == "k6" and code == "오류 1050") or (tool == "jmeter" and "Timeout" in code):
        return ["정해진 시간 안에 응답이 오지 않았습니다. 느린 요청부터 줄이세요."]
    if (tool == "k6" and re.fullmatch(r"오류 12\d\d", code)) or (
            tool == "jmeter" and any(name in code for name in ("ConnectException", "NoHttpResponse", "SocketException"))):
        return ["서버에 연결하지 못했습니다. 주소와 포트, 방화벽, 서버의 최대 연결 수를 확인하세요."]
    if (tool == "k6" and code == "오류 1101") or (tool == "jmeter" and "UnknownHost" in code):
        return ["주소의 이름을 찾지 못했습니다. 주소를 확인하세요."]
    return ["요청 탭에서 실패한 요청을 확인하고 서버 로그의 같은 시각을 보세요."]


def _load_failed(name: str, tool: str, load: dict) -> list[dict]:
    overall = load["overall"]
    count = int(overall.get("count") or 0)
    failed = int(overall.get("failed") or 0)
    if count == 0 or failed == 0:
        return []
    percent = failed / count * 100
    level = "bad" if percent >= LOAD_FAIL_BAD else "warn"
    names = [item for item in load.get("names") or [] if int(item.get("failed") or 0) > 0]
    names.sort(key=lambda item: (-int(item["failed"]), item["name"]))
    codes: dict[str, int] = {}
    for item in load.get("names") or []:
        for entry in item.get("codes") or []:
            code = entry.get("code") or ""
            if code and code != OTHER_CODE:
                codes[code] = codes.get(code, 0) + int(entry.get("count") or 0)
    top = sorted(codes.items(), key=lambda pair: (-pair[1], pair[0]))[:1]
    parts = [f"{count:,}건 가운데 {failed:,}건입니다."]
    name_text = ", ".join(f"{item['name']}({int(item['failed']):,}건)" for item in names[:CODE_LIST])
    code_text = f"{top[0][0]}({top[0][1]:,}건)" if top else None
    if name_text and code_text:
        parts.append(f"실패가 많은 요청은 {name_text}이고, 응답 코드는 {code_text}이 가장 많습니다.")
    elif name_text:
        parts.append(f"실패가 많은 요청은 {name_text}입니다.")
    elif code_text:
        parts.append(f"응답 코드는 {code_text}이 가장 많습니다.")
    actions = failure_actions(top[0][0], tool) if top else ["요청 탭에서 실패한 요청을 확인하고 서버 로그의 같은 시각을 보세요."]
    return [_finding("load_failed", level, name, None,
                     f"요청의 {_percent_text(percent)}{'이' if percent < LOAD_FAIL_TINY else '가'} 실패했습니다",
                     " ".join(parts), actions, None, None)]


def _load_slow(name: str, load: dict) -> list[dict]:
    slow = [item for item in load.get("names") or []
            if int(item.get("count") or 0) >= SLOW_MIN_COUNT and item.get("p95") is not None
            and float(item["p95"]) >= SLOW_WARN_MS]
    if not slow:
        return []
    slow.sort(key=lambda item: (-float(item["p95"]), item["name"]))
    level = "bad" if any(float(item["p95"]) >= SLOW_BAD_MS for item in slow) else "warn"
    worst = slow[0]["name"]
    evidence = " ".join(
        f"{item['name']}{_particle(item['name'])} 느린 5%가 {response_time_text(float(item['p95']))}를 넘습니다"
        f"(평균 {response_time_text(float(item['avg']))})."
        for item in slow[:SLOW_LIST])
    actions = [
        f"가장 느린 '{worst}'부터 서버에서 걸리는 시간을 나눠 재세요(DB 조회, 외부 호출).",
        "DB 조회가 느리면 느린 쿼리 로그를 켜고 인덱스를 확인하세요.",
    ]
    return [_finding("load_slow", level, name, None, f"느린 요청이 있습니다: {worst}", evidence, actions, None, None)]


def _load_threshold(name: str, load: dict) -> list[dict]:
    if not load.get("threshold_failed"):
        return []
    return [_finding("load_threshold", "warn", name, None, "시나리오에 정한 기준을 넘지 못했습니다",
                     "기준은 시나리오 파일에 적혀 있습니다. 측정 실패는 아닙니다.",
                     ["k6 시나리오의 thresholds에 적힌 기준과 요청 탭의 값을 견주세요."], None, None)]


def _load(name: str, load: dict) -> tuple[bool, list[dict]]:
    """부하 결과의 항목. 요청이 5건 이상이면 판단한다(장비가 없어도). 옛 결과에 names나 codes가 없어도 오류가 나지 않는다."""
    overall = load.get("overall") or {}
    count = int(overall.get("count") or 0)
    if count < MIN_VALUES:
        return False, [_finding("insufficient", "unknown", name, None, f"{name}의 값이 부족해 판단하지 못했습니다",
                                f"판단할 값이 부족합니다. 요청 {count}건입니다. 요청이 {MIN_VALUES}건 이상 필요합니다.",
                                [f"측정 시간을 늘려 요청이 {MIN_VALUES}건 이상 모이게 한 뒤 다시 보세요."], None, None)]
    tool = str(load.get("tool") or "")
    return True, (_load_failed(name, tool, load) + _load_slow(name, load) + _load_threshold(name, load))


def build_diagnosis(run: dict, targets: list[dict], samples: list[tuple[str, str, str, float]],
                     load: dict | None = None) -> dict:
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

    load_targets = [target for target in targets if target.get("kind") == "load" and target.get("start_result") is None]
    if isinstance(load, dict) and "overall" in load:
        load_name = load_targets[0]["name"] if load_targets else "부하"
        judged, load_findings = _load(load_name, load)
        judged_any = judged_any or judged
        for finding in load_findings:
            ranked.append((RANK[finding["level"]], -1, LOAD_ORDER[finding["code"]], finding))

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
