"""부하 도구 작업(k6, JMeter). 준비된 시나리오를 도구로 실행하고, 결과 파일을 1초마다 읽어 측정값으로 남긴다.

안전 규칙:
- 도구와 그 자식 프로세스는 Job Object에 넣는다. perfmanager가 죽어도, 끝난 뒤에도 남지 않는다.
- k6는 새 프로세스 그룹으로 띄우고 CTRL_BREAK를 그 그룹에만 보낸다(같은 콘솔의 perfmanager나 typeperf에는 가지 않는다).
- 변수 값은 DB, 응답, 콘솔 기록, 오류 문구 어디에도 남지 않는다. 콘솔 출력은 도구가 직접 출력한 값도 가린다.
"""

import codecs
import ctypes
import json
import locale
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from urllib.parse import quote, quote_plus

from ..collectors.base import Sample
from ..db import now_text
from ..collectors.windows import CREATE_NO_WINDOW, _assign_to_job, _close_handle, _create_kill_on_close_job
from ..load_results import (Aggregator, CsvTail, GroupEvent, JMeterEvents, K6Events, LoadFormatError, RequestEvent,
                            UsersEvent, local_time_text)
from ..load_errors import reason_text
from ..load_tools import find_java
from .base import Job
from .simple_plan import BODY_ENV, split_url, write_k6_plan, write_plan

CREATE_NEW_PROCESS_GROUP = 0x00000200
CTRL_BREAK_EVENT = 1
CONSOLE_LIMIT_BYTES = 10 * 1024 * 1024  # 콘솔 기록은 이만큼만 남긴다. 나머지는 버리되 계속 읽는다
TAIL_CHARS = 500  # 실패 이유로 보이는 콘솔 출력의 마지막 부분
K6_GRACE_SEC = 10.0  # CTRL_BREAK 뒤 도구가 끝날 때까지 기다리는 시간
CHECK_TIMEOUT_SEC = 15
MAX_VARIABLES = 50
MAX_VALUE_CHARS = 1000
K6_EXTENSIONS = (".js", ".ts", ".mjs")
JMETER_EXTENSION = ".jmx"
VARIABLE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*")
JMETER_PROPERTIES = (
    "jmeter.save.saveservice.output_format=csv",
    "jmeter.save.saveservice.print_field_names=true",
    "jmeter.save.saveservice.autoflush=true",
    "jmeter.save.saveservice.timestamp_format=ms",
    "jmeter.save.saveservice.successful=true",
    "jmeter.save.saveservice.label=true",
    "jmeter.save.saveservice.time=true",
    "jmeter.save.saveservice.timestamp=true",
    "jmeter.save.saveservice.response_code=true",
    "jmeter.save.saveservice.thread_counts=true",
    "jmeter.save.saveservice.response_message=true",  # 묶음 줄을 구분하려고 항상 적는다
)


class LoadError(Exception):
    """사용자에게 그대로 보여 줄 수 있는 오류. status는 HTTP 상태 코드다."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


# ---- 검사 ----

def is_network_path(text: str) -> bool:
    """시작 글자와 상관없이 Windows가 네트워크 경로로 여기는 값인지 본다. 파일 시스템에 닿기 전에 쓴다."""
    if text.startswith(("\\\\", "//")):
        return True
    return PureWindowsPath(text).drive.startswith("\\\\")


def _check_local_absolute(path: str, label: str) -> None:
    if is_network_path(path):
        raise LoadError(422, f"{label}에 네트워크 경로는 쓸 수 없습니다. 이 PC의 절대 경로를 입력하세요.")
    windows = PureWindowsPath(path)
    if not windows.is_absolute() or not windows.drive:
        raise LoadError(422, f"{label}은(는) 절대 경로여야 합니다.")


def validate_tool_path(tool: str, tool_path: str) -> Path:
    _check_local_absolute(tool_path, "도구 경로")
    path = Path(tool_path)
    if tool == "k6":
        if path.name.casefold() != "k6.exe" or not path.is_file():
            raise LoadError(422, "k6는 k6.exe 파일의 경로를 입력하세요.")
    else:
        if not path.is_dir() or not (path / "bin" / "ApacheJMeter.jar").is_file():
            raise LoadError(422, "JMeter는 bin\\ApacheJMeter.jar가 있는 폴더의 경로를 입력하세요.")
    return path


def validate_script_path(tool: str, script_path: str) -> Path:
    _check_local_absolute(script_path, "시나리오 경로")
    suffix = PureWindowsPath(script_path).suffix.lower()
    if tool == "k6":
        if suffix not in K6_EXTENSIONS:
            raise LoadError(422, "k6 시나리오는 .js, .ts, .mjs 파일이어야 합니다.")
    elif suffix != JMETER_EXTENSION:
        raise LoadError(422, "JMeter 시나리오는 .jmx 파일이어야 합니다.")
    path = Path(script_path)
    if not path.is_file():
        raise LoadError(422, "시나리오 파일을 찾을 수 없습니다.")
    return path


def validate_variables(variables: dict[str, str]) -> None:
    """값은 오류 문구에 넣지 않는다. 이름도 필요한 만큼만 쓴다."""
    if len(variables) > MAX_VARIABLES:
        raise LoadError(422, f"변수는 {MAX_VARIABLES}개까지 넣을 수 있습니다.")
    for name, value in variables.items():
        if VARIABLE_NAME.fullmatch(name) is None:
            raise LoadError(422, "변수 이름은 영문이나 밑줄로 시작하고 영문, 숫자, 밑줄, 점만 쓸 수 있습니다.")
        if len(value) > MAX_VALUE_CHARS:
            raise LoadError(422, f"변수 값은 {MAX_VALUE_CHARS}자까지 입력할 수 있습니다.")
        if "\n" in value or "\r" in value or "\0" in value:
            raise LoadError(422, "변수 값에는 줄바꿈이나 NUL 문자를 넣을 수 없습니다.")


# ---- 시나리오 변수 이름 찾기(사이클 28) ----

SCENARIO_READ_LIMIT = 1024 * 1024  # 이 크기까지만 읽는다
MAX_FOUND_NAMES = 100
K6_VARIABLE_REFS = (
    re.compile(r"__ENV\.([A-Za-z_][A-Za-z0-9_]*)"),
    re.compile(r"__ENV\[\s*['\"]([A-Za-z_][A-Za-z0-9_]*)['\"]\s*\]"),
)
JMETER_VARIABLE_REFS = (re.compile(r"\$\{__(?:P|property)\(\s*([A-Za-z_][A-Za-z0-9_.]*)"),)


def scenario_variable_names(tool: str, script_path: str) -> list[str]:
    """시나리오가 읽는 변수 이름만 돌려준다. 기본값과 파일 내용은 돌려주지 않는다."""
    path = validate_script_path(tool, script_path)
    try:
        with path.open("rb") as handle:
            raw = handle.read(SCENARIO_READ_LIMIT)
    except OSError:
        raise LoadError(422, "시나리오 파일을 읽지 못했습니다.") from None
    text = raw.decode("utf-8", errors="replace")
    refs = K6_VARIABLE_REFS if tool == "k6" else JMETER_VARIABLE_REFS
    names: set[str] = set()
    for pattern in refs:
        names.update(match.group(1) for match in pattern.finditer(text))
    valid = sorted(name for name in names if VARIABLE_NAME.fullmatch(name))
    return valid[:MAX_FOUND_NAMES]


# ---- 명령 ----

def k6_args(script: str, out_csv: str, variables: dict[str, str]) -> list[str]:
    args = ["run", "--quiet", "--no-color", "--no-usage-report", "--out", f"csv={out_csv}"]
    for name, value in variables.items():
        args += ["-e", f"{name}={value}"]
    return args + [script]


def jmeter_args(jar: str, script: str, out_csv: str, log_path: str, variables: dict[str, str]) -> list[str]:
    args = ["-jar", jar, "-n", "-t", script, "-l", out_csv, "-j", log_path]
    for prop in JMETER_PROPERTIES:
        args.append(f"-J{prop}")
    for name, value in variables.items():
        args.append(f"-J{name}={value}")
    return args


@dataclass(frozen=True)
class LoadSpec:
    tool: str  # k6 또는 jmeter
    target: str  # 측정 대상 이름
    argv: list[str]  # 실행 명령(목록이다. 셸을 거치지 않는다)
    workdir: str  # 시나리오가 있는 폴더
    result_path: str  # 결과 CSV
    console_path: str  # 콘솔 기록
    secrets: tuple[str, ...] = ()  # 가릴 값의 모든 꼴. 어디에도 그대로 남지 않는다
    env: dict | None = field(default=None, repr=False)  # None이면 perfmanager의 환경을 그대로 물려준다
    log_path: str | None = None  # 도구가 쓰는 로그(JMeter jmeter.log). 끝난 뒤 값을 가린다
    scratch: tuple[str, ...] = ()  # 측정이 끝나면 지울 파일(본문이 들어간 JMeter 시나리오)
    planned_sec: float | None = None  # 주소 방식의 고른 부하 시간(초). 끝까지 돌면 초당 요청 수를 이 시간으로 나눈다


def secret_forms(value: str) -> set[str]:
    """값이 로그와 주소에 들어갈 때의 꼴들. 원래 값, 역슬래시와 따옴표를 이스케이프한 꼴(k6 로그),
    JSON 문자열 꼴(\\uXXXX 포함), URL 인코딩 꼴(%XX, 공백은 %20 또는 +, 소문자 16진수도)."""
    forms = {value,
             value.replace("\\", "\\\\"),
             value.replace('"', '\\"'),
             value.replace("\\", "\\\\").replace('"', '\\"'),
             json.dumps(value)[1:-1],
             json.dumps(value, ensure_ascii=False)[1:-1]}
    for encoded in (quote(value, safe=""), quote_plus(value, safe="")):
        forms.add(encoded)
        forms.add(re.sub(r"%[0-9A-F]{2}", lambda m: m.group(0).lower(), encoded))
    return {form for form in forms if form}


def prepare(tool: str, tool_path: str, script_path: str | None, variables: dict[str, str], target_name: str | None,
            run_dir: Path, device_names: list[str], visible: list[str] | tuple = (),
            simple: dict | None = None) -> tuple[LoadSpec, str]:
    """검사하고 실행 명령을 만든다. 돌려주는 JSON은 DB에 남기는 작업 설정이다(변수 값 없음).
    simple이 있으면 시나리오 파일 대신 그 조건으로 측정 폴더에 시나리오를 만든다.
    visible은 가리지 않을 변수 이름이다. 나머지 변수 값은 콘솔, 오류, 요청 이름에서 가린다."""
    validate_variables(variables)
    unknown = [name for name in visible if name not in variables]
    if unknown:
        raise LoadError(422, f"보이기로 한 변수 '{unknown[0]}'이(가) 변수 목록에 없습니다.")
    tool_file = validate_tool_path(tool, tool_path)
    body = simple.get("body") if simple is not None else None
    if body is not None and tool == "jmeter" and "${" in body:
        raise LoadError(422, "JMeter 본문에는 ${ 를 넣을 수 없습니다.")  # JMeter가 값을 바꿔 버린다
    if simple is not None:
        script = run_dir / ("scenario.js" if tool == "k6" else "scenario.jmx")
        default_target = split_url(simple["url"])[1]
    else:
        script = validate_script_path(tool, script_path)
        default_target = PureWindowsPath(script_path).name
    target = (target_name or "").strip() or default_target
    if target.casefold() == "perfmanager":
        raise LoadError(422, "이 이름은 자체 사용량 기록에 쓰이므로 사용할 수 없습니다.")
    if target in device_names:
        raise LoadError(422, f"측정 대상 이름 '{target}'이(가) 고른 장비 이름과 겹칩니다.")
    result = str(run_dir / "result.csv")
    console = str(run_dir / "console.log")
    if tool == "k6":
        argv = [str(tool_file), *k6_args(str(script), result, variables)]
        env = {**os.environ, "K6_CSV_TIME_FORMAT": "unix_milli"}
    else:
        java = find_java()
        if java is None:
            raise LoadError(422, "이 PC에 Java가 없습니다. 부하 도구 설정에서 내려받으세요.")
        argv = [java, *jmeter_args(str(tool_file / "bin" / "ApacheJMeter.jar"), str(script), result,
                                   str(run_dir / "jmeter.log"), variables)]
        env = dict(os.environ)
    if simple is not None and tool == "k6" and body is not None:
        env = {**env, BODY_ENV: body}
    if simple is not None:
        (write_k6_plan if tool == "k6" else write_plan)(script, **simple)
    secrets: set[str] = set()
    for name, value in variables.items():
        if name not in visible and value:
            secrets |= secret_forms(value)
    if body is not None:
        secrets |= secret_forms(body)  # 본문이 로그나 오류에 나와도 가린다
    spec = LoadSpec(tool=tool, target=target, argv=argv, workdir=str(script.parent), result_path=result,
                    console_path=console, secrets=tuple(sorted(secrets, key=len, reverse=True)), env=env,
                    log_path=str(run_dir / "jmeter.log") if tool == "jmeter" else None,
                    scratch=(str(script),) if tool == "jmeter" and body is not None else (),
                    planned_sec=float(simple["duration_sec"]) if simple is not None else None)
    job_json = json.dumps({
        "type": "load", "tool": tool, "tool_path": tool_path, "script_path": script_path,
        "target_name": target, "variables": sorted(variables),  # 이름만 남긴다
        "visible_variables": sorted(visible),
        **({"simple": {k: v for k, v in simple.items() if k != "body"}} if simple is not None else {}),  # 본문은 DB에 남기지 않는다
    }, ensure_ascii=False)
    return spec, job_json


def check_tool(tool: str, tool_path: str) -> dict:
    """도구 버전을 확인한다. k6는 k6 version, JMeter는 폴더의 파일과 java -version으로 확인한다."""
    if tool == "k6":
        path = validate_tool_path("k6", tool_path)
        line = _first_line(_run_for_check([str(path), "version"], "k6 버전을 확인하지 못했습니다"))
        return {"tool": "k6", "version": line}
    validate_tool_path("jmeter", tool_path)
    java = find_java()
    if java is None:
        raise LoadError(422, "이 PC에 Java가 없습니다. 부하 도구 설정에서 내려받으세요.")
    line = _first_line(_run_for_check([java, "-version"], "Java 버전을 확인하지 못했습니다"))
    return {"tool": "jmeter", "version": f"JMeter 폴더 확인됨 · {line}"}


def _run_for_check(argv: list[str], failure: str) -> str:
    try:
        done = subprocess.run(argv, capture_output=True, timeout=CHECK_TIMEOUT_SEC, shell=False,
                              creationflags=CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise LoadError(502, f"{failure}: {CHECK_TIMEOUT_SEC}초 안에 응답하지 않았습니다.") from None
    except OSError as error:
        raise LoadError(502, f"{failure}: {error}") from None
    output = (done.stdout + done.stderr).decode("utf-8", errors="replace")
    if done.returncode != 0 or not output.strip():
        raise LoadError(502, f"{failure}. 종료 코드 {done.returncode}")
    return output


def _first_line(text: str) -> str:
    for line in text.splitlines():
        if line.strip():
            return line.strip()[:200]
    return ""


# ---- 값 가리기 ----

def mask_text(text: str, secrets) -> str:
    for secret in sorted((s for s in secrets if s), key=len, reverse=True):
        text = text.replace(secret, "***")
    return text


class Masker:
    """콘솔 출력을 조각으로 받아 값을 가린다. 값이 조각 사이에 걸쳐도 가린다."""

    def __init__(self, secrets):
        self._secrets = sorted({s for s in secrets if s}, key=len, reverse=True)
        self._longest = max((len(s) for s in self._secrets), default=0)
        self._pending = ""

    def feed(self, text: str, final: bool = False) -> str:
        self._pending += text
        if final:
            out, self._pending = mask_text(self._pending, self._secrets), ""
            return out
        cut = self._safe_cut()
        out = mask_text(self._pending[:cut], self._secrets)
        self._pending = self._pending[cut:]
        return out

    def _safe_cut(self) -> int:
        """이 위치 앞까지는 값이 걸쳐 있을 수 없다. 걸칠 수 있는 끝부분은 다음 조각과 합친다."""
        length = len(self._pending)
        for start in range(max(0, length - self._longest + 1), length):
            tail = self._pending[start:]
            if any(len(s) > len(tail) and s.startswith(tail) for s in self._secrets):
                return start
        return length


# ---- 프로세스 ----

_KERNEL = None


def _kernel():
    global _KERNEL
    if _KERNEL is None:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.GetConsoleProcessList.argtypes = [ctypes.POINTER(ctypes.c_uint32), ctypes.c_uint32]
        k.GetConsoleProcessList.restype = ctypes.c_uint32
        k.GenerateConsoleCtrlEvent.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
        k.GenerateConsoleCtrlEvent.restype = ctypes.c_int
        k.TerminateJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        k.TerminateJobObject.restype = ctypes.c_int
        k.AttachConsole.argtypes = [ctypes.c_uint32]
        k.AttachConsole.restype = ctypes.c_int
        k.FreeConsole.argtypes = []
        k.FreeConsole.restype = ctypes.c_int
        _KERNEL = k
    return _KERNEL


def has_console() -> bool:
    """이 프로세스가 콘솔(창이 있든 없든)에 붙어 있는지. 창 없는 콘솔의 서버도 붙어 있다고 본다.
    GetConsoleWindow는 창 없는 콘솔에서 0이므로 쓰지 않는다."""
    buffer = (ctypes.c_uint32 * 2)()
    return _kernel().GetConsoleProcessList(buffer, 2) > 0


def send_ctrl_break(pid: int) -> bool:
    """이 프로세스 그룹에만 CTRL_BREAK를 보낸다. 그룹은 CREATE_NEW_PROCESS_GROUP으로 따로 만든 것이다.
    perfmanager가 콘솔에 붙어 있을 때(소스 실행)만 쓴다. 같은 콘솔의 도구에만 닿는다."""
    return bool(_kernel().GenerateConsoleCtrlEvent(CTRL_BREAK_EVENT, pid))


_CONSOLE_LOCK = threading.Lock()  # 콘솔에 붙는 동작은 한 번에 하나만 한다(붙은 콘솔은 프로세스마다 하나다)


def send_ctrl_break_detached(pid: int) -> bool:
    """콘솔이 없는 perfmanager(실행 파일)가 도구의 콘솔에 잠깐 붙어 그 그룹에만 CTRL_BREAK를 보낸다.
    도구는 창 없이 자기 콘솔을 가진 채 떠 있으므로 그 콘솔에 붙을 수 있다. 끝나면 바로 떼어 낸다.
    실패하면 False다. 그때는 호출한 쪽이 Job Object로 끝낸다."""
    with _CONSOLE_LOCK:
        kernel = _kernel()
        if not kernel.AttachConsole(pid):
            return False
        try:
            return bool(kernel.GenerateConsoleCtrlEvent(CTRL_BREAK_EVENT, pid))
        finally:
            kernel.FreeConsole()


def terminate_job(job: int | None) -> None:
    if job:
        _kernel().TerminateJobObject(job, 1)


def _spawn(spec: LoadSpec):
    """도구를 Job Object에 넣어 띄운다. 돌려주는 attached는 도구가 perfmanager와 같은 콘솔에 붙었는지다.
    콘솔이 없으면 창 없이 띄운다(도구의 콘솔은 따로 생기고, 끝낼 때 send_ctrl_break_detached가 그 콘솔에 붙는다)."""
    job = _create_kill_on_close_job()
    attached = has_console()
    flags = CREATE_NEW_PROCESS_GROUP | (0 if attached else CREATE_NO_WINDOW)
    try:
        proc = subprocess.Popen(spec.argv, cwd=spec.workdir, env=spec.env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=flags)
    except OSError as error:
        _close_handle(job)
        raise RuntimeError(f"도구를 시작하지 못했습니다: {error}") from None
    try:
        _assign_to_job(job, proc.pid)
    except OSError:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        _close_handle(job)
        raise
    return proc, job, attached


class _ConsoleDecoder:
    """콘솔 출력의 글자표. UTF-8로 먼저 읽고, 맞지 않으면 이 PC의 기본 글자표(한국어 Windows는 cp949)로 읽는다."""

    def __init__(self):
        self._utf8 = codecs.getincrementaldecoder("utf-8")(errors="strict")
        self._fallback = None

    def decode(self, data: bytes, final: bool = False) -> str:
        if self._fallback is not None:
            return self._fallback.decode(data, final)
        try:
            return self._utf8.decode(data, final)
        except UnicodeDecodeError:
            self._fallback = codecs.getincrementaldecoder(locale.getpreferredencoding(False))(errors="replace")
            return self._fallback.decode(data, final)


class LoadJob(Job):
    kind = "load"

    def __init__(self, *, spec: LoadSpec, on_samples, now=time.time, poll_sec: float = 1.0,
                 grace_sec: float = K6_GRACE_SEC):
        self._spec = spec
        self._on_samples = on_samples  # [(대상 이름, Sample)]을 저장한다. 실패하면 예외를 올린다.
        self._now = now
        self._poll = poll_sec
        self._grace = grace_sec
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._finished = threading.Event()
        self._stop_requested = False
        self._closed = False  # 멈추지 못한 뒤에는 늦게 끝난 값을 저장하지 않는다
        self._proc = None
        self._job = None
        self._attached = False  # 도구가 perfmanager의 콘솔에 붙어 있다(CTRL_BREAK를 보낼 수 있다)
        self._thread: threading.Thread | None = None
        self._masker = Masker(spec.secrets)
        self._console_file = None
        self._console_bytes = 0
        self._console_tail = ""
        self._reader: CsvTail = CsvTail(spec.result_path)
        self._events = None
        self._aggregator = Aggregator(group_seconds=(spec.tool == "jmeter"))
        self._status: str | None = None  # completed 또는 failed
        self._error: str | None = None
        self._threshold_failed = False
        self._result: dict | None = None

    def target_names(self) -> list[str]:
        return [self._spec.target]

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="load-job", daemon=True)
        self._thread.start()

    @property
    def finished(self) -> bool:
        return self._finished.is_set()

    def target_states(self) -> dict[str, tuple[str, str | None]]:
        if not self._finished.is_set():
            return {self._spec.target: ("running", None)}
        if self._status == "completed":
            return {self._spec.target: ("completed", None)}
        return {self._spec.target: ("failed", self._error or "부하 도구가 실패했습니다.")}

    def result_json(self) -> str | None:
        """전체 결과(JSON). 끝나기 전이거나 요청이 없으면 None이다."""
        if self._result is None:
            return None
        return json.dumps(self._result, ensure_ascii=False)

    def stop(self, wait_sec: float) -> bool:
        """k6는 CTRL_BREAK를 보내고 grace 초를 기다린 뒤 Job Object로 끝낸다. JMeter는 바로 끝낸다.
        perfmanager가 콘솔에 붙어 있으면(소스 실행) 같은 콘솔로 보낸다. 콘솔이 없으면(실행 파일) k6의 콘솔에 잠깐 붙어 보낸다.
        보내지 못하면 기다리지 않고 Job Object로 끝낸다."""
        started = time.monotonic()
        with self._lock:
            self._stop_requested = True
            proc, job, attached = self._proc, self._job, self._attached
        self._wake.set()
        if proc is not None and proc.poll() is None:
            if self._spec.tool == "k6" and self._send_break(proc.pid, attached):
                deadline = time.monotonic() + min(self._grace, wait_sec)
                while not self._finished.is_set() and proc.poll() is None and time.monotonic() < deadline:
                    self._finished.wait(0.1)
            if not self._finished.is_set() and proc.poll() is None:
                terminate_job(job)
        if self._finished.wait(max(0.0, wait_sec - (time.monotonic() - started))):
            return True
        with self._lock:
            self._closed = True
        return False

    @staticmethod
    def _send_break(pid: int, attached: bool) -> bool:
        if attached:
            return send_ctrl_break(pid)
        return send_ctrl_break_detached(pid)

    # ---- 실행 ----

    def _run(self) -> None:
        proc = job = None
        reader = None
        try:
            self._console_file = open(self._spec.console_path, "xb")  # 같은 이름이 있으면 실패한다
            proc, job, attached = _spawn(self._spec)
            with self._lock:
                self._proc, self._job, self._attached = proc, job, attached
                stop_now = self._stop_requested
            if stop_now:
                terminate_job(job)
            reader = threading.Thread(target=self._pump_console, args=(proc,), daemon=True)
            reader.start()
            while proc.poll() is None:
                self._wake.wait(self._poll)
                self._wake.clear()
                self._read_results(final=False)
                self._save_due(final=False)
            terminate_job(job)  # 도구가 끝난 뒤 남은 자식 프로세스를 없앤다
            reader.join()
            self._read_results(final=True)
            self._save_due(final=True)
            self._decide(proc.returncode)
        except Exception as error:
            self._fail(f"부하 도구를 실행하지 못했습니다: {error}")
        finally:
            if proc is not None and proc.poll() is None:
                terminate_job(job)
                proc.wait()
            if job is not None:
                _close_handle(job)
            if proc is not None and proc.stdout is not None:
                proc.stdout.close()
            if self._console_file is not None:
                self._console_file.close()
            if self._spec.tool == "jmeter":
                self._mask_log()  # 도구가 끝났으므로 로그를 가린 파일로 바꾼다
            for path in self._spec.scratch:
                try:
                    os.remove(path)  # 본문이 들어 있는 시나리오 파일은 측정이 끝나면 지운다
                except OSError:
                    pass
            self.ended_at = now_text()  # 측정은 이 시각까지의 장비 값을 기다린 뒤 닫는다
            self._finished.set()

    def _mask_log(self) -> None:
        """로그의 변수 값을 *** 로 바꾼다. 임시 파일에 쓰고 바꾼다. 실패하면 원래 파일을 지운다(값을 남기지 않는다)."""
        path = self._spec.log_path
        if not path or not os.path.exists(path):
            return
        temporary = path + ".masked"
        try:
            with open(path, encoding="utf-8", errors="replace", newline="") as source, \
                    open(temporary, "w", encoding="utf-8", newline="") as target:
                for line in source:
                    target.write(mask_text(line, self._spec.secrets))
            os.replace(temporary, path)
        except OSError:
            for leftover in (temporary, path):
                try:
                    os.remove(leftover)
                except OSError:
                    pass

    def _fail(self, message: str) -> None:
        """실패를 한 번 정하고 도구를 멈춘다. 뒤의 실패는 처음 것을 덮지 않는다."""
        if self._error is None:
            self._error = mask_text(message, self._spec.secrets)
        self._status = "failed"
        with self._lock:
            proc, job = self._proc, self._job
        if proc is not None and proc.poll() is None:
            terminate_job(job)

    def _pump_console(self, proc) -> None:
        decoder = _ConsoleDecoder()
        fd = proc.stdout.fileno()
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            self._write_console(self._masker.feed(decoder.decode(chunk)))
        self._write_console(self._masker.feed(decoder.decode(b"", final=True), final=True))

    def _write_console(self, text: str) -> None:
        if not text:
            return
        self._console_tail = (self._console_tail + text)[-TAIL_CHARS * 4:]
        data = text.encode("utf-8")
        if self._console_bytes >= CONSOLE_LIMIT_BYTES or self._console_file is None:
            return  # 10MB를 넘으면 버리되 읽기는 계속한다
        allowed = data[:CONSOLE_LIMIT_BYTES - self._console_bytes]
        self._console_file.write(allowed)
        self._console_bytes += len(allowed)

    def _read_results(self, final: bool) -> None:
        """결과 파일을 조각마다 읽는다. 조각을 끝낼 때마다 닫힌 초를 저장해, 큰 파일을 읽는 동안에도 값이 나온다."""
        if self._error is not None:
            return
        try:
            for batch in self._reader.batches(final=final):
                for row in batch:
                    if self._events is None:
                        self._events = self._make_events(self._reader.header)  # 헤더는 첫 행 전에 정해진다
                    for event in self._events.feed(row):
                        self._add(event)
                self._save_due(final=False)
                if self._error is not None:
                    return
        except LoadFormatError as error:
            self._fail(str(error))

    def _make_events(self, header: list[str]):
        """열 이름의 위치를 한 번만 구한다. 열이 없으면 LoadFormatError다."""
        if self._spec.tool == "k6":
            return K6Events(header)
        return JMeterEvents(header)

    def _add(self, event) -> None:
        if isinstance(event, RequestEvent):
            # 요청 이름과 응답 코드에 변수 값이 들어갔을 수 있으므로 저장 전에 가린다
            self._aggregator.add_request(RequestEvent(mask_text(event.name, self._spec.secrets), event.end_ms,
                                                      event.duration_ms, event.failed,
                                                      mask_text(event.code, self._spec.secrets)))
        elif isinstance(event, GroupEvent):
            self._aggregator.add_group(GroupEvent(mask_text(event.name, self._spec.secrets), event.end_ms,
                                                  event.duration_ms, event.failed))
        elif isinstance(event, UsersEvent):
            self._aggregator.add_users(event)

    def _save_due(self, final: bool) -> None:
        if self._closed or self._error is not None:
            return
        rows = self._aggregator.flush(self._now(), final=final)
        if not rows:
            return
        pairs = [(self._spec.target, Sample(local_time_text(second), self._spec.target, metric, value))
                 for second, metric, value in rows]
        try:
            self._on_samples(pairs)
        except Exception as error:
            self._fail(f"값을 저장하지 못했습니다: {error}")

    def _decide(self, code: int) -> None:
        overall = self._aggregator.overall.count
        if self._events is None:
            self._result = None
        self._threshold_failed = self._spec.tool == "k6" and code == 99
        if self._error is not None:
            return
        if overall == 0 and not self._aggregator.has_groups:  # 개별 요청이 없어도 묶음이 있으면 결과다
            tail = mask_text(self._console_tail[-TAIL_CHARS:], self._spec.secrets).strip()
            if code != 0 and not self._stop_requested:
                # 시작하지 못한 이유(시나리오 문법 오류 등)는 콘솔에 있다
                self._fail(reason_text(tail) if tail else f"도구가 코드 {code}로 끝났습니다.")
            elif self._events is not None and not self._events.saw_http and self._spec.tool == "k6":
                self._fail("HTTP 요청이 없는 시나리오는 지원하지 않습니다.")
            else:
                self._fail("측정값이 없습니다.")
            return
        unpaired = self._events.unpaired() if self._events is not None else 0
        # 고른 시간까지 끝까지 돈 경우에만 고른 시간으로 나눈다(code 0, k6의 기준 미달 99). 그 밖(직접 종료, 오류)은 실제 걸린 시간으로 나눈다.
        finished_normally = code == 0 or (self._spec.tool == "k6" and code == 99)
        planned = self._spec.planned_sec if finished_normally and not self._stop_requested else None
        self._result = self._aggregator.result(self._spec.tool, self._threshold_failed, unpaired, planned_sec=planned)
        if self._stop_requested or code == 0 or self._threshold_failed:
            self._status = "completed"  # 사용자가 끝냈거나 완료다. k6의 99는 기준 미달이지 실패가 아니다
            return
        tail = mask_text(self._console_tail[-TAIL_CHARS:], self._spec.secrets).strip()
        self._status = "failed"
        self._error = reason_text(tail, read_requests=overall > 0) if tail else f"도구가 코드 {code}로 끝났습니다."
