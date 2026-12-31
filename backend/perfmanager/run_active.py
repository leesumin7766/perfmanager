"""진행 중인 측정 하나의 상태: 장비, 저장, 감시, 종료. 종료는 다시 시도할 수 있게 만든다."""

import math
import threading
from datetime import datetime, timedelta
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from . import run_store
from .collectors.base import CollectError  # noqa: F401  (수집기 오류는 Exception으로 다룬다)
from .collectors.linux import LinuxCollector
from .collectors.mac import MacCollector
from .collectors.windows import WindowsCollector
from .collectors.windows_remote import WindowsRemoteCollector
from . import keepawake
from .db import now_text
from .rules import CONNECTED_KINDS, DEVICE_KINDS, STREAMING_KINDS
from .jobs.llm import LlmJob
from .jobs.load import LoadJob
from .selfusage import SELF_NAME, SelfSampler
from .ssh import ConnectStepError, HostKeyError, SshTarget

LATE_VALUE_GRACE_SEC = 2  # 고른 시간이 끝난 뒤 늦게 온 값을 기다리는 시간(한 간격에 더한다)
WINDOWS_READY_INTERVAL_SEC = 10  # 간격이 이 값 이상이면 머리글을 기다리지 않는다(머리글이 간격만큼 늦게 나온다)
WINDOWS_READY_SEC = 10  # 이 PC의 typeperf가 머리글을 내보낼 때까지 기다리는 최대 시간(측정 시작 시각의 기준)
LINUX_EXTRA_SEC = 90  # 서버의 vmstat이 측정 종료보다 먼저 끝나지 않게 더하는 시간(다른 장비 시작을 최대 60초 기다린다)
LINUX_START_WORKERS = 8  # Linux 장비는 이만큼까지 동시에 시작한다
NOT_CONNECTED = "not_connected"
START_FAILED = "start_failed"
DEFAULT_DURATION_SEC = 86400
JOB_STOP_WAIT_SEC = 15  # 작업을 멈추는 데 기다리는 최대 시간(종료 요청을 받은 뒤)
JOB_KINDS = ("load", "llm")  # 작업 대상의 종류(장비와 자체 사용량이 아니다)
IDLE_CANCEL_TEXT = "시작 전 유휴 중에 종료해 작업을 하지 않았습니다."


class RunError(Exception):
    def __init__(self, status: int, detail):
        super().__init__(str(detail))
        self.status = status
        self.detail = detail


class FinishPending(Exception):
    """종료가 끝나지 않았다. 측정은 running으로 남고, 다시 종료할 수 있다."""


class RunStarting(Exception):
    """측정을 시작하는 중이라 종료할 수 없다."""


class Factories:
    """수집기 생성 함수. 테스트는 가짜 수집기로 바꿔 끼운다."""

    def windows(self, name, log_path, on_sample, interval_sec):
        return WindowsCollector(name, log_path, on_sample, interval_sec)

    def linux(self, name, ssh_target, log_path, on_sample, interval_sec, duration_sec):
        return LinuxCollector(name, ssh_target, log_path, on_sample, interval_sec, duration_sec)

    def remote(self, kind, name, ssh_target, log_path, on_sample, interval_sec, duration_sec):
        """원격 Windows(windows_remote)와 Mac(mac): 연결을 유지하고 값을 바로 받는다."""
        cls = WindowsRemoteCollector if kind == "windows_remote" else MacCollector
        return cls(name, ssh_target, log_path, on_sample, interval_sec, duration_sec)

    def self_usage(self, on_sample, interval_sec):
        return SelfSampler(on_sample, interval_sec)

    def llm(self, **kwargs):
        return LlmJob(**kwargs)

    def load(self, **kwargs):
        return LoadJob(**kwargs)


@dataclass
class Target:
    name: str
    device_id: int | None
    kind: str  # windows, linux, self
    collector: object = None
    stored: int = 0
    status: str = "running"
    start_result: str | None = None  # not_connected, start_failed: 시작하지 못한 장비(측정에서 세지 않는다)
    error: str | None = None
    fingerprint: str | None = None  # 처음 보는 서버의 지문. 저장된 키와 다른 서버에는 없다(수락을 권하지 않는다)
    log_file: str = ""
    missing: list = field(default_factory=list)
    pending: list = field(default_factory=list)  # Linux: 로그를 받았지만 아직 저장하지 않은 값
    stopped: bool = False  # Windows: 수집기를 멈췄다
    fetched: bool = False  # Linux: 로그를 받아 왔다
    done: bool = False  # Linux: 더 할 일이 없다(저장했거나 포기했다)
    times: set = field(default_factory=set)  # 고른 시간에서 저장하기로 받은 서로 다른 시각(한도를 셈)
    newest: str | None = None  # 이 장비의 값 가운데 가장 늦은 시각(버린 값도 셈). 이보다 늦은 값이 와야 그 시각의 지표가 다 온 것이다
    last_at: float | None = None  # 측정 시간 안의 값을 마지막으로 받은 때(clock 기준)


def _connection_blocked(device: dict, password: str | None) -> str | None:
    """접속하지 않고도 정할 수 있는 이유. 있으면 그 문장을 돌려주고, 없으면 None이다."""
    if not device["host"] or not device["username"]:
        return "접속 정보를 입력하지 않았습니다. 맵에서 주소와 사용자 이름을 입력하세요."
    if device["key_path"] is None and not password:
        return "비밀번호가 없어 연결하지 않았습니다. 비밀번호를 입력하거나 SSH 키를 설정하세요."
    return None


def _mask(text: str, secrets: list[str]) -> str:
    """비밀 값을 *** 로 가린다. 긴 값부터 바꾼다."""
    for secret in sorted(secrets, key=len, reverse=True):
        text = text.replace(secret, "***")
    return text


def _unknown_fingerprint(error: ConnectStepError) -> str | None:
    """처음 보는 서버의 지문만 돌려준다. 저장된 키와 다른 서버는 지문을 주지 않는다(수락을 권하지 않는다)."""
    if isinstance(error, HostKeyError) and error.code == "unknown_host_key":
        return error.fingerprint
    return None


def _connect_message(error: ConnectStepError) -> str:
    if isinstance(error, HostKeyError) and error.code == "unknown_host_key":
        # 처음 보는 지문은 자동으로 받지 않는다. 맵에서 확인하고 수락하게 한다.
        return "처음 접속하는 서버입니다. 맵에서 연결을 확인하고 서버 지문을 수락하세요."
    return str(error)


VALUE_QUIET_SEC = 0.5  # 한도를 채운 뒤 이만큼 값이 없으면 한 시각의 지표가 다 온 것으로 본다(한 시각은 한 번에 온다)


def _moment_after(text: str, seconds: int) -> str:
    return (datetime.strptime(text, "%Y-%m-%d %H:%M:%S") + timedelta(seconds=seconds)).strftime("%Y-%m-%d %H:%M:%S")


def _awaiting_last_value(target: "Target", job_end: str, interval: int, now: float) -> bool:
    """작업이 끝난 시각까지의 값을 아직 기다려야 하는가.
    값이 하나도 없으면 첫 값을 기다린다. 끝난 시각보다 앞이면, 다음 값(마지막 + 간격)이 끝난 시각 안에 올 때만 기다린다.
    끝난 시각의 값이 왔으면 같은 시각의 나머지 지표가 올 때까지(조용해질 때까지) 기다린다."""
    if target.newest is None:
        return True
    if target.newest > job_end:
        return False
    if target.newest < job_end:
        return _moment_after(target.newest, interval) <= job_end
    return target.last_at is None or now - target.last_at < VALUE_QUIET_SEC


def _settled(target: "Target", quota: int, now: float) -> bool:
    """고른 시간의 값이 다 왔는가: 서로 다른 시각이 한도만큼 있고, 그 뒤로 더 늦은 시각이 왔거나
    마지막으로 값을 받은 뒤 VALUE_QUIET_SEC이 지났다."""
    if quota <= 0:
        return True
    if len(target.times) < quota or target.newest is None:
        return False
    if target.newest > max(target.times):
        return True
    return target.last_at is not None and now - target.last_at >= VALUE_QUIET_SEC


class ActiveRun:
    def __init__(self, run_id: int, run_dir: Path, factories: Factories, interval_sec: int, *,
                 clock, watch_sec: float, retry_sec: float, on_done):
        self.run_id = run_id
        self.run_dir = run_dir
        self.interval_sec = interval_sec
        self.targets: dict[str, Target] = {}
        self.begun = False  # 시작이 모두 끝났다(begin 호출 뒤)
        self.started_at: str | None = None
        self.stopping = False
        self.last_error: str | None = None
        self.finished = False
        self.end_epoch: float | None = None
        self.duration_sec: int | None = None  # 고른 측정 시간(직접 종료면 None)
        self.ended_at: str | None = None
        self._job_end_text: str | None = None  # 작업이 끝난 시각. 이 뒤의 장비 값은 저장하지 않는다
        self._job_seen_at: float | None = None  # 측정이 작업의 끝을 처음 본 시각(감시 시계)
        self._factories = factories
        self._clock = clock
        self._watch_sec = watch_sec
        self._retry_sec = retry_sec
        self._on_done = on_done
        self._sampler = None
        self._self_stopped = False
        self._self_pending: list = []  # 시작 전(begin 전)에 온 자체 사용량 값. begin이 시각을 보고 거른다
        self._job = None  # 작업(지금은 LLM 비교). 측정에 최대 하나다
        self._job_stopped = False
        self.idle_before_sec = 0  # 작업 시작 전 유휴(고른 값)
        self.idle_after_sec = 0  # 작업 종료 뒤 유휴(고른 값)
        self._pending_job = None  # 시작 전 유휴가 끝나면 시작할 작업(이미 만들었다)
        self._idle_phase: str | None = None  # "before": 시작 전 유휴 중. 그 밖에는 None
        self._idle_cancelled = False  # 시작 전 유휴 중에 종료했다(작업을 시작하지 않았다)
        self._before_start: str | None = None  # 시작 전 유휴가 시작된 실제 시각
        self._before_deadline: float | None = None
        self._before_end: str | None = None  # 시작 전 유휴가 끝난(또는 중에 종료한) 실제 시각
        self._started_unsaved = False  # 작업 시작 시각을 DB에 쓰지 못했다(_finalize가 다시 쓴다)
        self._after_end: str | None = None  # 종료 전 유휴가 끝난(측정을 닫은) 실제 시각
        self._watch_started = False
        self._state = threading.RLock()  # 장비 상태(메모리)를 지킨다. 조회는 이 락만 잠깐 쓴다.
        self._finish_lock = threading.Lock()  # 종료는 한 번에 한 번만. 작업을 시작하는 동안에도 잡는다
        self._unsaved: dict[str, dict] = {}  # DB에 쓰지 못한 장비 상태(나중에 다시 쓴다)
        self._closed = threading.Event()
        self._writer_closed = False
        self._retry_at: float | None = None
        self._auto_busy = False
        self.writer = run_store.ValueWriter(run_id, self._on_write_failure, self._on_stored)

    # ---- 저장 스레드가 부르는 함수 ----

    def _on_write_failure(self, names: set[str], message: str) -> None:
        with self._state:
            for name in names:
                target = self.targets.get(name)
                if target and target.status == "running":
                    self._fail(target, f"값을 저장하지 못했습니다: {message}")

    def _on_stored(self, name: str, count: int) -> None:
        with self._state:
            target = self.targets.get(name)
            if target:
                target.stored += count

    # ---- 장비 상태와 DB ----

    def _add_target(self, target: Target) -> None:
        with self._state:
            self.targets[target.name] = target

    def _fail(self, target: Target, message: str) -> None:
        """한 번 실패한 장비는 failed로 남는다. DB 쓰기가 안 되면 나중에 다시 쓴다."""
        with self._state:
            if target.status == "failed":
                return
            target.status = "failed"
            target.error = message
            self._persist(target.name, status="failed", error=message)

    def _persist(self, name: str, **fields) -> None:
        with self._state:
            # 전에 쓰지 못한 것이 있으면 함께 쓴다. 이번 것만 쓰고 지우면 미뤄 둔 실패 상태와 이유가 사라진다.
            fields = {**self._unsaved.get(name, {}), **fields}
            try:
                run_store.update_target(self.run_id, name, **fields)
                self._unsaved.pop(name, None)
            except Exception:
                self._unsaved[name] = {**self._unsaved.get(name, {}), **fields}

    def _flush_unsaved(self) -> None:
        with self._state:
            for name, fields in list(self._unsaved.items()):
                try:
                    run_store.update_target(self.run_id, name, **fields)
                    del self._unsaved[name]
                except Exception:
                    pass

    def snapshot(self) -> dict:
        """조회용 상태(메모리 기준)."""
        with self._state:
            return {
                "begun": self.begun,
                "stopping": self.stopping,
                "last_error": self.last_error,
                "idle": self.idle_status(),
                "targets": {
                    name: {"status": t.status, "error": t.error, "missing_metrics": list(t.missing),
                           "start_result": t.start_result}
                    for name, t in self.targets.items()
                },
            }

    def idle_status(self) -> dict | None:
        """지금 기다리는 중인 유휴: {"phase": "before"|"after", "remaining_sec": 남은 초}. 기다리는 중이 아니면 None."""
        with self._state:
            now = self._clock()
            if self._idle_phase == "before" and self._before_deadline is not None:
                return {"phase": "before", "remaining_sec": max(0, math.ceil(self._before_deadline - now))}
            if self.idle_after_sec > 0 and self._job_seen_at is not None and self._after_end is None \
                    and not self.stopping and not self.finished:
                deadline = self._job_seen_at + self.idle_after_sec
                if now < deadline:
                    return {"phase": "after", "remaining_sec": max(0, math.ceil(deadline - now))}
            return None

    def waiting_before_job(self) -> bool:
        """시작 전 유휴 중인가(작업을 아직 시작하지 않았다)."""
        with self._state:
            return self._idle_phase == "before"

    # ---- 시작 ----

    def start(self, devices: list[dict], passwords: dict[int, str], duration_sec: int | None,
              job: dict | None = None, allow_missing: bool = False,
              idle_before_sec: int = 0, idle_after_sec: int = 0) -> None:
        """장비를 시작한다. 장비 하나가 시작하지 못해도 나머지는 계속한다(그 장비는 start_result로 남는다).
        Linux는 동시에(최대 LINUX_START_WORKERS), 그다음 Windows, 자체 사용량, 작업 순서다.
        작업이 있고 연결하지 못한 장비가 있으면, 작업을 시작하기 전에 RunError(409)로 멈춘다.
        allow_missing이면 그대로 진행한다. DB 오류처럼 장비와 관계없는 실패는 그대로 올린다
        (호출한 쪽이 측정 전체를 취소한다).
        idle_before_sec가 있으면 작업은 그 시간이 지난 뒤에 시작한다. 이 함수는 기다리지 않고 돌아오며,
        감시 스레드가 시각을 보고 작업을 시작한다(waiting_before_job()이 True다)."""
        self.writer.start()
        self.duration_sec = duration_sec
        self.idle_after_sec = idle_after_sec
        connected = [d for d in devices if d["kind"] in CONNECTED_KINDS]
        if connected:
            # 접속하는 장비는 종류가 섞여도 모두 동시에 시작한다(최대 LINUX_START_WORKERS)
            workers = min(LINUX_START_WORKERS, len(connected))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                list(pool.map(lambda d: self._start_connected(d, passwords.get(d["id"]), duration_sec), connected))
        for device in (d for d in devices if d["kind"] == "windows"):
            self._start_windows(device)
        self._wait_windows_ready()
        self._start_self()
        if job is not None:
            if not allow_missing:
                error = self._missing_error(passwords)
                if error is not None:
                    raise error  # 작업은 한 번도 시작하지 않는다. 정리는 호출한 쪽이 한다.
            if job is not None and idle_before_sec > 0:
                self._defer_job(job, idle_before_sec)  # 시작 전 유휴가 끝나면 감시 스레드가 작업을 시작한다
                return True
            if job is not None:
                self._start_job(job)  # 장비와 자체 사용량이 모두 시작된 뒤에 작업을 시작한다
        return False

    def _defer_job(self, job: dict, idle_before_sec: int) -> None:
        """시작 전 유휴를 건다. 작업 대상은 지금 만들고 등록한다(시작은 유휴가 끝난 뒤). 감시 스레드를 먼저 켠다."""
        created = self._create_job(job)
        with self._state:
            self.idle_before_sec = idle_before_sec
            self._pending_job = created
            self._idle_phase = "before"
            self._before_start = now_text()
            self._before_deadline = self._clock() + idle_before_sec
        run_store.set_idle_times(self.run_id, "before", self._before_start)
        keepawake.default.acquire(self.run_id)  # 유휴 동안에도 절전에 들어가지 않게 한다
        self._start_watch()

    def _missing_error(self, passwords: dict[int, str]) -> RunError | None:
        """작업을 시작하기 전에 연결하지 못한 장비를 확인한다. 있으면 409 detail(장비마다 이유와 지문)을 돌려준다.
        이유와 메시지에는 비밀번호가 들어가지 않도록 가린다."""
        secrets = [value for value in passwords.values() if value]
        with self._state:
            missing = [t for t in self.targets.values()
                       if t.kind in DEVICE_KINDS and t.start_result is not None]
            devices = [{"id": t.device_id, "name": t.name, "reason": _mask(t.error or "", secrets),
                        "fingerprint": t.fingerprint} for t in missing]
        if not missing:
            return None
        message = (f"연결하지 못한 장비가 {len(missing)}대 있어 작업을 시작하지 않았습니다. "
                   "장비를 고쳐 다시 시작하거나 '서버 값 없이 진행'을 누르세요.")
        return RunError(409, {"code": "devices_not_ready", "message": message, "devices": devices})

    def _create_job(self, job: dict):
        """작업 객체를 만들고 대상을 등록한다(아직 시작하지 않는다). 작업이 대상 이름과 종류(kind)를 정한다."""
        try:
            if job["type"] == "llm":
                created = self._factories.llm(
                    models=job["models"], prompts=job["prompts"], repeat=job["repeat"],
                    max_tokens=job["max_tokens"], temperature=job["temperature"], timeout_sec=job["timeout_sec"],
                    on_record=self._job_record)
            else:
                created = self._factories.load(spec=job["spec"], on_samples=self._job_samples)
        except Exception as error:
            raise RunError(502, f"작업을 시작하지 못했습니다: {error}") from None
        for name in created.target_names():
            self._add_target(Target(name=name, device_id=None, kind=created.kind))
        return created

    def _run_job(self, created) -> None:
        self._job = created
        try:
            created.start()
        except Exception as error:
            raise RunError(502, f"작업을 시작하지 못했습니다: {error}") from None

    def _start_job(self, job: dict) -> None:
        """작업을 만들고 바로 시작한다. 대상을 먼저 적고 나서 시작한다."""
        self._run_job(self._create_job(job))

    def _start_after_idle(self) -> None:
        """시작 전 유휴가 끝났다(감시 스레드). 작업을 시작하고, 실제 시작 시각으로 started_at을 다시 적는다.
        끝내기와 겹치지 않도록 종료 락을 잡는다. 시작하지 못하면 작업 대상을 failed로 하고 측정을 닫는다."""
        with self._finish_lock:
            with self._state:
                if self._idle_phase != "before" or self._idle_cancelled or self.finished:
                    return
                created = self._pending_job
                self._pending_job = None
                self._idle_phase = None
                self._before_deadline = None
            failure = None
            try:
                self._run_job(created)
            except RunError as error:
                failure = error
            started_at = now_text()
            try:
                run_store.update_run_started(self.run_id, started_at)
                run_store.set_idle_times(self.run_id, "before", self._before_start, started_at)
            except Exception as error:
                # 작업은 이미 돌고 있다. 기록을 못 써도 측정은 이어 가고, 못 쓴 시각은 _finalize가 다시 쓴다.
                with self._state:
                    self._started_unsaved = True
                    self.last_error = f"측정 시작 시각을 DB에 쓰지 못했습니다: {error}"
            self._before_end = started_at
            if failure is not None:
                with self._state:
                    for target in self.targets.values():
                        if target.kind in JOB_KINDS:
                            self._fail(target, f"작업을 시작하지 못했습니다: {failure.detail}")
            self.begin(started_at, self._clock() + (self.duration_sec or DEFAULT_DURATION_SEC))
            if failure is not None:
                self._auto_finish()  # 작업을 시작하지 못했으므로 측정을 닫는다(감시 스레드가 다시 시도한다)

    def _cancel_before_job(self) -> None:
        """시작 전 유휴 중에 종료했다. 작업은 시작하지 않고, 작업 대상을 failed로 남긴다. 호출한 쪽이 _state를 잡는다."""
        self._idle_cancelled = True
        self._idle_phase = None
        self._before_deadline = None
        self._pending_job = None
        self._before_end = now_text()  # DB에는 _finalize가 쓴다
        for target in self.targets.values():
            if target.kind in JOB_KINDS:
                self._fail(target, IDLE_CANCEL_TEXT)

    def _job_record(self, row: dict, samples: list) -> None:
        """LLM 답변과 측정값을 한 트랜잭션으로 남긴다. 성공했을 때만 장비별 저장 수를 올린다."""
        run_store.save_answer_with_samples(self.run_id, row, samples)
        self._count_stored(samples)

    def _job_samples(self, pairs: list) -> None:
        """작업이 만든 측정값(부하 지표)을 저장한다. 성공했을 때만 저장 수를 올린다."""
        run_store.save_samples(self.run_id, pairs)
        self._count_stored(pairs)

    def _count_stored(self, pairs: list) -> None:
        with self._state:
            for name, _sample in pairs:
                target = self.targets.get(name)
                if target is not None:
                    target.stored += 1

    def _sync_job(self, final: bool) -> None:
        """작업의 대상 상태를 측정 기록에 옮긴다. 실패는 한 번 정해지면 바뀌지 않는다.
        final이면 작업이 끝난 뒤의 결과이므로 완료도 옮긴다."""
        job = self._job
        if job is None:
            return
        for name, (status, error) in job.target_states().items():
            with self._state:
                target = self.targets.get(name)
                if target is None or target.status != "running":
                    continue
                if status == "failed":
                    self._fail(target, error or "작업이 실패했습니다.")
                elif status == "completed" and final:
                    target.status = "completed"
                    self._persist(name, status="completed")

    def _not_started(self, target: Target, result: str, message: str, fingerprint: str | None = None) -> None:
        """시작하지 못한 장비. 실패로 세지 않고(start_result로 구분), 값을 저장하지 않는다."""
        with self._state:
            target.start_result = result
            target.status = "failed"
            target.error = message
            target.fingerprint = fingerprint
            self._persist(target.name, status="failed", error=message, start_result=result)

    def started_device_count(self) -> int:
        """시작한 장비 수(Linux와 Windows). 자체 사용량과 작업은 셈에 넣지 않는다."""
        with self._state:
            return sum(1 for t in self.targets.values()
                       if t.kind in DEVICE_KINDS and t.start_result is None)

    def not_started_message(self) -> str:
        """시작하지 못한 장비마다 한 줄씩의 이유."""
        with self._state:
            return "\n".join(f"장비 '{t.name}': {t.error}" for t in self.targets.values()
                             if t.start_result is not None)

    def _start_linux(self, device: dict, password: str | None, duration_sec: int | None) -> None:
        name = device["name"]
        target = Target(name=name, device_id=device["id"], kind="linux")
        self._add_target(target)
        target.log_file = f"runs/{self.run_id}/{device['id']}-linux.log"
        run_store.update_target(self.run_id, name, log_file=target.log_file)
        blocked = _connection_blocked(device, password)
        if blocked is not None:
            self._not_started(target, NOT_CONNECTED, blocked)  # 접속하지 않고 정할 수 있는 것은 접속하지 않는다
            return
        try:
            ssh_target = SshTarget(device["host"], device["port"], device["username"],
                                   key_path=device["key_path"], password=password)
            collector = self._factories.linux(
                name, ssh_target, self.run_dir / f"{device['id']}-linux.log",
                lambda sample, t=target: t.pending.append(sample), self.interval_sec,
                (duration_sec or DEFAULT_DURATION_SEC) + LINUX_EXTRA_SEC)
            collector.start()
        except ConnectStepError as error:
            self._not_started(target, NOT_CONNECTED, _connect_message(error), _unknown_fingerprint(error))
            return
        except Exception as error:
            self._not_started(target, START_FAILED, f"장비 '{name}'을(를) 시작하지 못했습니다: {error}")
            return
        target.collector = collector
        run_store.set_remote_info(self.run_id, name, collector.remote_info or {}, collector.clock_offset_sec)

    def _start_connected(self, device: dict, password: str | None, duration_sec: int | None) -> None:
        if device["kind"] == "linux":
            self._start_linux(device, password, duration_sec)
        else:
            self._start_remote(device, password, duration_sec)

    def _start_remote(self, device: dict, password: str | None, duration_sec: int | None) -> None:
        """원격 Windows와 Mac. 이 PC와 같이 값을 바로 저장한다(writer). 상대에 파일을 남기지 않는다."""
        name, kind = device["name"], device["kind"]
        target = Target(name=name, device_id=device["id"], kind=kind)
        self._add_target(target)
        target.log_file = f"runs/{self.run_id}/{device['id']}-{kind}.log"
        run_store.update_target(self.run_id, name, log_file=target.log_file)
        blocked = _connection_blocked(device, password)
        if blocked is not None:
            self._not_started(target, NOT_CONNECTED, blocked)
            return
        try:
            ssh_target = SshTarget(device["host"], device["port"], device["username"],
                                   key_path=device["key_path"], password=password)
            collector = self._factories.remote(
                kind, name, ssh_target, self.run_dir / f"{device['id']}-{kind}.log",
                lambda sample, t=target: self._put_live(t, sample), self.interval_sec,
                duration_sec or DEFAULT_DURATION_SEC)
            collector.start()
        except ConnectStepError as error:
            self._not_started(target, NOT_CONNECTED, _connect_message(error), _unknown_fingerprint(error))
            return
        except Exception as error:
            self._not_started(target, START_FAILED, f"장비 '{name}'을(를) 시작하지 못했습니다: {error}")
            return
        target.collector = collector
        run_store.set_remote_info(self.run_id, name, collector.remote_info or {}, collector.clock_offset_sec)

    def _quota(self) -> int | None:
        """고른 시간에서 장비마다 남길 값의 수(시간 // 간격). 직접 종료면 None이다."""
        if self.duration_sec is None or self.interval_sec <= 0:
            return None
        return self.duration_sec // self.interval_sec

    def _job_cutoff(self) -> str | None:
        """작업이 끝난 시각(DB 형식). 이 뒤의 값은 저장하지 않는다. 작업이 아직 끝나지 않았으면 None."""
        if self._job_end_text is not None:
            return self._job_end_text
        return self._job.ended_at if self._job is not None and self._job.finished else None

    def _put_live(self, target: Target, sample) -> None:
        """Windows, 원격 Windows, Mac의 값. 다른 장비가 시작하기를 기다리는 동안에도 값이 오므로,
        Linux와 같이 측정 시작부터 종료까지의 값만 저장한다(양 끝 포함). 고른 시간이면 장비마다 한도를 넘기지 않는다."""
        with self._state:
            if self._idle_phase == "before" or self._idle_cancelled:
                return  # 시작 전 유휴 중의 값은 저장하지 않는다(메모리에도 쌓지 않는다)
            if self.started_at is None:
                target.pending.append(sample)  # 시작 시각이 정해지면 begin이 고른다
                return
            if sample.time < self.started_at or (self.ended_at is not None and sample.time > self.ended_at):
                return
            if target.newest is None or sample.time > target.newest:
                target.newest = sample.time  # 버리는 값도 센다(작업이 끝난 뒤 기다림이 여기서 풀린다)
            target.last_at = self._clock()
            job_end = self._job_cutoff()
            if job_end is not None and sample.time > job_end:
                return  # 작업이 끝난 뒤의 값은 저장하지 않는다
            quota = self._quota()
            if quota is not None and sample.time not in target.times:
                if len(target.times) >= quota:
                    return  # 한도를 채운 시각 뒤의 시각은 버린다. 채운 시각의 나머지 지표는 남긴다
                target.times.add(sample.time)
        self.writer.put(target.name, sample)

    def _start_windows(self, device: dict) -> None:
        name = device["name"]
        target = Target(name=name, device_id=device["id"], kind="windows")
        self._add_target(target)
        target.log_file = f"runs/{self.run_id}/{device['id']}-windows.csv"
        run_store.update_target(self.run_id, name, log_file=target.log_file)
        try:
            collector = self._factories.windows(
                name, self.run_dir / f"{device['id']}-windows.csv",
                lambda sample, t=target: self._put_live(t, sample), self.interval_sec)
            collector.start()
        except Exception as error:
            self._not_started(target, START_FAILED, f"장비 '{name}'을(를) 시작하지 못했습니다: {error}")
            return
        target.collector = collector

    def _wait_windows_ready(self) -> None:
        """이 PC의 수집기가 머리글을 내보낼 때까지 기다린다. 측정 시작 시각은 그 뒤에 정하므로 앞부분에 빈 구간이 없다.
        최대 WINDOWS_READY_SEC까지만 기다리고, 그 안에 나오지 않으면 지금처럼 시작한다. 실패한 수집기는 기다리지 않는다."""
        if self.interval_sec >= WINDOWS_READY_INTERVAL_SEC:
            return  # 간격이 10초 이상이면 typeperf의 머리글이 간격만큼 늦게 나와 기다려도 헛되므로 바로 시작한다
        deadline = time.monotonic() + WINDOWS_READY_SEC
        for target in list(self.targets.values()):
            if target.kind == "windows" and target.collector is not None:
                target.collector.wait_ready(max(0.0, deadline - time.monotonic()))

    def _start_self(self) -> None:
        """자체 사용량. 실패해도 측정 전체는 실패가 아니다. 그 대상만 failed가 된다."""
        target = Target(name=SELF_NAME, device_id=None, kind="self")
        self._add_target(target)
        try:
            self._sampler = self._factories.self_usage(self._self_put, self.interval_sec)
            self._sampler.start()
        except Exception as error:
            self._fail(target, f"자체 사용량을 시작하지 못했습니다: {error}")

    def _self_put(self, sample) -> None:
        """자체 사용량 값. 장비와 같은 시각 검사를 한다: 시작 전(유휴 포함)과 작업 종료 뒤의 값은 저장하지 않는다."""
        with self._state:
            if self._idle_phase == "before" or self._idle_cancelled:
                return
            if self.started_at is None:
                self._self_pending.append(sample)  # begin이 시작 시각을 보고 거른다
                return
            if not self._in_window(sample.time):
                return
        self.writer.put(SELF_NAME, sample)

    def _in_window(self, moment: str) -> bool:
        """측정 시작부터 종료(작업이 끝났으면 그 시각)까지인가(양 끝 포함)."""
        if self.started_at is not None and moment < self.started_at:
            return False
        if self.ended_at is not None and moment > self.ended_at:
            return False
        cutoff = self._job_cutoff()
        return cutoff is None or moment <= cutoff

    def begin(self, started_at: str, end_epoch: float) -> None:
        """모든 시작이 끝났을 때 부른다. 이때부터 종료를 받는다. 시작 전에 온 값은 시작 시각으로 거른다."""
        with self._state:
            self.started_at = started_at
            self.end_epoch = end_epoch
            self.begun = True
            waiting = [(t, t.pending) for t in self.targets.values() if t.kind in STREAMING_KINDS and t.pending]
            for target, _samples in waiting:
                target.pending = []
            early_self, self._self_pending = self._self_pending, []
        for target, samples in waiting:
            for sample in samples:
                self._put_live(target, sample)
        for sample in early_self:
            self._self_put(sample)
        keepawake.default.acquire(self.run_id)  # 측정하는 동안 Windows가 절전에 들어가지 않게 한다
        self._start_watch()

    def _start_watch(self) -> None:
        with self._state:
            if self._watch_started:
                return
            self._watch_started = True
        threading.Thread(target=self._watch, name="run-watch", daemon=True).start()

    # ---- 감시 ----

    def _watch(self) -> None:
        while not self._closed.wait(self._watch_sec):
            try:
                self._tick()
            except Exception as error:
                with self._state:
                    self.last_error = f"감시 중 오류: {error}"

    def _tick(self) -> None:
        self._flush_unsaved()
        to_stop: list[Target] = []
        with self._state:
            for target in self.targets.values():
                if target.kind in STREAMING_KINDS and target.collector is not None:
                    if target.status == "running" and target.collector.status == "failed":
                        self._fail(target, target.collector.error or "수집이 실패했습니다.")
                    if target.status == "failed" and not target.stopped and target.collector is not None:
                        to_stop.append(target)
                if target.kind == "self" and self._sampler is not None and self._sampler.status == "failed":
                    self._fail(target, self._sampler.error or "자체 사용량 기록이 실패했습니다.")
            # 시작한 장비만 본다. 시작하지 못한 장비는 측정을 끝내는 판단에 넣지 않는다.
            devices = [t for t in self.targets.values()
                       if t.kind in DEVICE_KINDS and t.start_result is None]
            job_done = self._job is None or self._job.finished
            # 장비가 모두 실패해도 작업이 진행 중이면 측정을 계속한다
            all_failed = bool(devices) and all(t.status == "failed" for t in devices) and job_done
            now = self._clock()
            # 작업이 끝나면 그 시각까지의 장비 값이 모두 올 때까지 기다린다(한 간격 + 2초가 한도). 직접 종료와 장비 없음은 기다리지 않는다.
            job_finished = self._job is not None and self._job.finished
            if job_finished and self._job_end_text is None:
                self._job_end_text = self._job.ended_at or now_text()
                self._job_seen_at = now
            job_wait = False
            if job_finished and not self.stopping and self._job_seen_at is not None:
                limit = self._job_seen_at + self.interval_sec + LATE_VALUE_GRACE_SEC
                job_wait = now < limit and any(
                    t.kind in STREAMING_KINDS and t.start_result is None and t.status == "running"
                    and _awaiting_last_value(t, self._job_end_text, self.interval_sec, now)
                    for t in self.targets.values())
            # 종료 전 유휴: 작업이 끝난 뒤 idle_after_sec만큼 기다린 뒤에 닫는다(값은 작업 끝 시각까지만 저장한다)
            after_wait = (job_finished and self.idle_after_sec > 0 and self._job_seen_at is not None
                          and now < self._job_seen_at + self.idle_after_sec)
            job_end = job_finished and not job_wait and not after_wait
            all_failed = all_failed and not after_wait  # 종료 전 유휴 중에는 장비가 모두 실패해도 유휴를 자르지 않는다
            before_due = self._idle_phase == "before" and self._before_deadline is not None \
                and now >= self._before_deadline
            end_due = self.end_epoch is not None and now >= self.end_epoch
            # 고른 시간이면 끝난 뒤에도 늦게 온 값을 기다린다. 장비마다 한도를 채우거나 한 간격 + 2초가 지나면 끝낸다.
            quota = self._quota()
            if end_due and quota is not None and now < self.end_epoch + self.interval_sec + LATE_VALUE_GRACE_SEC:
                waiting = any(t.kind in STREAMING_KINDS and t.start_result is None and t.status == "running"
                              and not _settled(t, quota, now) for t in self.targets.values())
                end_due = not waiting
            retry_due = self._retry_at is not None and now >= self._retry_at
        for target in to_stop:
            try:
                target.collector.stop()
            except Exception:
                pass
            target.stopped = True
        if before_due:
            self._start_after_idle()  # 시작 전 유휴가 끝났다. 작업을 시작하고 측정을 이어 간다
            return
        self._sync_job(final=False)
        # 작업이 끝나면 측정도 자동으로 끝낸다
        if not self.finished and (all_failed or end_due or retry_due or job_end):
            self._auto_finish()

    def _auto_finish(self) -> None:
        with self._state:
            if self.finished or self._auto_busy or not (self.begun or self._idle_cancelled):
                return
            if self._retry_at is not None and self._clock() < self._retry_at:
                return
            self._auto_busy = True
        threading.Thread(target=self._auto_run, name="run-auto-finish", daemon=True).start()

    def _auto_run(self) -> None:
        try:
            self.finish(force=False)
            self._retry_at = None
        except (FinishPending, RunStarting):
            self._retry_at = self._clock() + self._retry_sec
        except Exception as error:
            with self._state:
                self.last_error = f"자동 종료 중 오류: {error}"
            self._retry_at = self._clock() + self._retry_sec
        finally:
            with self._state:
                self._auto_busy = False

    # ---- 종료 ----

    def finish(self, force: bool) -> str:
        """측정을 끝낸다. 직접 종료와 자동 종료가 같이 불러도 한 번만 처리한다.

        반환: "done"(방금 끝냈다), "already"(이미 끝나 있었다).
        처리하지 못한 것이 있으면 FinishPending, 시작 중이면 RunStarting을 올린다.
        """
        with self._state:
            if self._idle_phase == "before":
                self._cancel_before_job()  # 시작 전 유휴 중 종료: 작업을 시작하지 않는다
        with self._finish_lock:
            with self._state:
                if self.finished:
                    return "already"
                if not self.begun and not self._idle_cancelled:
                    raise RunStarting()
                self.stopping = True
                self.last_error = None  # 다시 처리하는 동안에는 이전 실패 문구를 보이지 않는다
                if self._job_end_text is not None and self.idle_after_sec > 0 and self._after_end is None:
                    # 작업이 끝난 뒤 종료 전 유휴 중이었다. 종료 전 유휴가 끝난 시각은 지금이다(실제로 기다린 만큼만 남긴다).
                    self._after_end = now_text()
                if self.ended_at is None:
                    # 작업이 끝난 뒤의 유휴 중이면 측정의 끝은 작업이 끝난 시각이다(유휴가 끝난 시각을 넣으면 공백이 생긴다)
                    self.ended_at = self._job_end_text if self._after_end is not None else now_text()
            self._stop_job()  # 작업을 먼저 멈춘다
            self._stop_windows()
            self._stop_self()
            if not self._writer_closed:
                self.writer.close()
                self._writer_closed = True
            failures: list[str] = []
            for target in [t for t in self.targets.values() if t.kind == "linux"]:
                try:
                    self._finish_linux(target, force)
                except FinishPending as error:
                    failures.append(str(error))  # 한 대가 실패해도 나머지는 계속 처리한다
            if failures:
                with self._state:
                    self.last_error = "; ".join(failures)
                raise FinishPending(self.last_error)
            self._finalize()
            keepawake.default.release(self.run_id)  # 측정이 끝났으므로 절전 막기를 되돌린다
            return "done"

    def _stop_job(self) -> None:
        if self._job is None or self._job_stopped:
            return
        stopped = self._job.stop(JOB_STOP_WAIT_SEC)
        self._job_stopped = True
        if not stopped:
            for name, (status, _) in self._job.target_states().items():
                target = self.targets.get(name)
                if status == "running" and target is not None:
                    self._fail(target, "작업을 제때 멈추지 못했습니다.")

    def _stop_windows(self) -> None:
        for target in [t for t in self.targets.values() if t.kind in STREAMING_KINDS]:
            if target.stopped or target.collector is None:
                continue
            try:
                target.collector.stop()
            except Exception as error:
                self._fail(target, f"수집을 멈추지 못했습니다: {error}")
            target.stopped = True
            with self._state:
                if target.collector.status == "failed" and target.status == "running":
                    self._fail(target, target.collector.error or "수집이 실패했습니다.")

    def _stop_self(self) -> None:
        target = self.targets.get(SELF_NAME)
        if self._sampler is None or self._self_stopped or target is None:
            return
        try:
            self._sampler.stop()
        except Exception as error:
            self._fail(target, f"자체 사용량 기록을 멈추지 못했습니다: {error}")
        self._self_stopped = True
        with self._state:
            if self._sampler.status == "failed" and target.status == "running":
                self._fail(target, self._sampler.error or "자체 사용량 기록이 실패했습니다.")

    def _finish_linux(self, target: Target, force: bool) -> None:
        if target.done:
            return
        if target.start_result is not None:
            target.done = True  # 시작하지 못한 장비는 원격에서 할 일이 없다(로그도 값도 없다)
            return
        if not target.fetched:
            try:
                target.collector.stop()
            except Exception as error:
                if force:
                    remote = target.collector.remote_info or {}
                    self._fail(target, f"{error} 서버의 PID {remote.get('pid')}, 로그 "
                                       f"{remote.get('path')}를 직접 정리하세요.")
                    target.done = True
                    return
                raise FinishPending(f"장비 '{target.name}': {error}") from None
            target.fetched = True
            with self._state:
                target.missing = list(target.collector.missing_metrics())
                if target.collector.status == "failed":
                    self._fail(target, target.collector.error or "수집이 실패했습니다.")
        # 측정 시작부터 종료까지의 값만 저장한다(양 끝 포함). 원본 로그는 그대로 둔다.
        cutoff = self._job_cutoff()
        keep = [(target.name, s) for s in target.pending
                if self.started_at is not None and self.started_at <= s.time <= self.ended_at
                and (cutoff is None or s.time <= cutoff)]  # 작업을 시작하지 못한 측정(시작 시각 없음)은 값을 남기지 않는다
        quota = self._quota()
        if quota is not None:
            # 서로 다른 시각을 앞에서부터 한도만큼 고르고, 그 시각의 지표는 모두 남긴다
            allowed: list[str] = []
            for _name, s in keep:
                if s.time not in allowed and len(allowed) < quota:
                    allowed.append(s.time)
            keep = [(n, s) for n, s in keep if s.time in allowed]
        if keep:
            try:
                run_store.save_samples(self.run_id, keep)
            except Exception as error:
                raise FinishPending(f"장비 '{target.name}': 값을 저장하지 못했습니다: {error}") from None
            with self._state:
                target.stored += len(keep)
        with self._state:
            target.pending = []
        target.done = True

    def _finalize(self) -> None:
        self._sync_job(final=True)
        with self._state:
            device_failed = False
            for target in self.targets.values():
                if target.status == "running":
                    if target.stored == 0:
                        self._fail(target, "측정값이 없습니다.")
                    else:
                        target.status = "completed"
                        self._persist(target.name, status="completed")
                # 시작한 뒤에 실패한 장비만 측정을 failed로 만든다. 시작하지 못한 장비는 세지 않는다.
                if target.kind != "self" and target.status == "failed" and target.start_result is None:
                    device_failed = True
                self._persist(target.name, missing_metrics=list(target.missing))
            self._flush_unsaved()
            if self._unsaved:
                self.last_error = "측정 기록을 DB에 쓰지 못했습니다. 다시 종료하세요."
                raise FinishPending(self.last_error)
            run_status = "failed" if device_failed else "completed"
            job_result = self._job.result_json() if self._job is not None else None
            try:
                if self._started_unsaved:
                    run_store.update_run_started(self.run_id, self.started_at)
                if self._before_end is not None:
                    run_store.set_idle_times(self.run_id, "before", self._before_start, self._before_end)
                if self._after_end is not None:
                    run_store.set_idle_times(self.run_id, "after", self._job_end_text, self._after_end)
                run_store.update_run(self.run_id, status=run_status, ended_at=self.ended_at, job_result=job_result)
            except Exception as error:
                self.last_error = f"측정 기록을 DB에 쓰지 못했습니다: {error}"
                raise FinishPending(self.last_error) from None
            self.finished = True
            self.stopping = False
            self.last_error = None
            self._job = None
            for target in self.targets.values():
                target.collector = None  # 비밀번호를 가진 객체의 참조를 없앤다
                target.pending = []
            self._sampler = None
            self._closed.set()
        self._on_done(self.run_id)

    # ---- 시작 실패 정리 ----

    def abort(self) -> list[str]:
        """시작한 것을 모두 멈춘다. 각 단계가 실패해도 나머지를 계속하고, 못 한 것을 돌려준다."""
        leftovers: list[str] = []
        self._closed.set()
        keepawake.default.release(self.run_id)  # 시작한 뒤 멈춘 측정도 절전 막기를 되돌린다(멱등)
        if self._job is not None and not self._job_stopped:
            try:
                if not self._job.stop(JOB_STOP_WAIT_SEC):
                    leftovers.append("작업을 제때 멈추지 못했습니다")
            except Exception as error:
                leftovers.append(f"작업: {error}")
            self._job_stopped = True
        if self._sampler is not None and not self._self_stopped:
            try:
                self._sampler.stop()
            except Exception as error:
                leftovers.append(f"자체 사용량 기록: {error}")
        for target in self.targets.values():
            if target.collector is None:
                continue
            try:
                target.collector.stop()
            except Exception as error:
                remote = getattr(target.collector, "remote_info", None) or {}
                note = f" 서버의 PID {remote.get('pid')}, 로그 {remote.get('path')}를 직접 정리하세요." \
                    if remote else ""
                leftovers.append(f"장비 '{target.name}': {error}{note}")
        try:
            self.writer.close()
        except Exception as error:
            leftovers.append(f"값 저장 스레드를 닫지 못했습니다: {error}")
        return leftovers
