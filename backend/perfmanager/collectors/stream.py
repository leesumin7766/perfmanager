"""연결을 유지하며 값을 바로 받는 원격 수집기의 바탕(원격 Windows, Mac).

상대 장비에 로그 파일이나 남는 프로세스를 만들지 않는다. 명령의 표준 출력을 받는 대로 값으로 바꾼다.
시작은 START_BUDGET_SEC 안에 접속, 준비 확인, 첫 값까지 끝나야 한다. 끝나는 횟수를 명령에 주므로
연결이 끊겨도 상대 장비에서 명령이 영원히 돌지 않는다.
"""

import math
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from ..ssh import ConnectionLost, Session, SshTarget, open_session
from .base import CollectError, Sample

START_BUDGET_SEC = 60
START_GRACE_SEC = 1.0  # 첫 값을 기다리지 않을 때, 명령이 바로 끝나지 않는지 지켜보는 시간
STOP_JOIN_SEC = 30
MAX_ATTEMPTS = 3  # 헤더가 잘못되면 명령을 다시 실행하는 최대 횟수(이 PC의 typeperf와 같다)
DEFAULT_DURATION_SEC = 24 * 60 * 60
CONNECTION_LOST_MESSAGE = "서버와의 연결이 끊겨 이후 값을 받지 못했습니다."


def local_text(epoch: float) -> str:
    """PC의 지역 시각 문자열. 초 아래는 가장 가까운 초로 반올림한다."""
    return datetime.fromtimestamp(math.floor(epoch + 0.5)).strftime("%Y-%m-%d %H:%M:%S")


def samples_count(duration_sec: float, interval_sec: int) -> int:
    """측정 시간을 덮는 샘플 수. 명령의 끝나는 횟수로 쓴다."""
    return max(1, math.ceil(duration_sec / interval_sec) + 1)


class StreamCollector:
    """하위 클래스가 맡는 것: _prepare(접속 뒤 준비, 명령을 돌려준다), _parse(한 줄을 Sample로),
    _exit_message(명령이 끝난 종료 코드를 오류 문장으로)."""

    raw = False  # True이면 명령을 sh로 감싸지 않는다
    waits_first_value = True  # False이면 준비 단계에서 값을 확인했으므로 START_GRACE_SEC만 지켜본다

    def __init__(self, name: str, ssh_target: SshTarget, log_path: str | Path,
                 on_sample: Callable[[Sample], None], interval_sec: int, duration_sec: float | None = None,
                 known_hosts: Path | None = None):
        if isinstance(interval_sec, bool) or not isinstance(interval_sec, int) or interval_sec < 1:
            raise ValueError("측정 간격은 1 이상의 정수여야 합니다.")
        self._name = name
        self._target = ssh_target
        self._log_path = Path(log_path)
        self._on_sample = on_sample
        self._interval = interval_sec
        self._duration = duration_sec or DEFAULT_DURATION_SEC
        self._known_hosts = known_hosts
        self._session: Session | None = None
        self._thread: threading.Thread | None = None
        self._halt = threading.Event()  # 지금 돌고 있는 명령을 멈춘다(시도마다 새로 만든다)
        self._restart = False  # 해석기가 헤더가 잘못됐다고 알렸다: 명령을 다시 실행한다
        self._first = threading.Event()
        self._lock = threading.Lock()
        self._stop_requested = False
        self._status = "stopped"
        self._error: str | None = None
        self._log = None
        self._parser = None
        self.clock_offset_sec: float | None = None
        self.remote_info: dict | None = None

    @property
    def status(self) -> str:
        return self._status

    @property
    def error(self) -> str | None:
        return self._error

    def missing_metrics(self) -> list[str]:
        """지금까지 값을 한 번도 받지 못한 지표. 시작 전에는 빈 목록이다."""
        return self._parser.missing_metrics() if self._parser else []

    # ---- 하위 클래스가 바꾸는 부분 ----

    def _prepare(self, session: Session, deadline: float) -> str:
        raise NotImplementedError

    def _parse(self, line: bytes, arrival: float) -> list[Sample]:
        raise NotImplementedError

    def _exit_message(self, status: int) -> str | None:
        return None if status == 0 else f"측정 명령이 예기치 않게 끝났습니다. (종료 코드 {status})"

    # ---- 시작과 정지 ----

    def start(self) -> None:
        if self._thread is not None:
            raise RuntimeError("이미 시작한 수집기입니다.")
        deadline = time.monotonic() + START_BUDGET_SEC
        self._log_path.parent.mkdir(parents=True, exist_ok=True)
        log = open(self._log_path, "xb")  # 같은 이름의 파일이 있으면 실패한다
        command = None
        try:
            self._session = open_session(self._target, deadline, self._known_hosts)
            command = self._prepare(self._session, deadline)
        except BaseException:
            if self._session is not None:
                self._session.close()
                self._session = None
            log.close()
            self._log_path.unlink(missing_ok=True)
            raise
        self._log = log
        self._status = "running"
        self._error = None
        self._stop_requested = False
        self._thread = threading.Thread(target=self._run, args=(command,),
                                        name=f"stream-{self._name}", daemon=True)
        self._thread.start()
        wait_until = deadline if self.waits_first_value else time.monotonic() + START_GRACE_SEC
        while not self._first.is_set() and self._thread.is_alive() and time.monotonic() < wait_until:
            self._first.wait(0.05)
        if not self._first.is_set() and (self.waits_first_value or not self._thread.is_alive()):
            message = self._error or "첫 값을 제때 받지 못했습니다."
            self.stop()
            raise CollectError(message)

    def stop(self) -> None:
        if self._thread is None:
            return
        with self._lock:
            self._stop_requested = True
            self._halt.set()
        self._thread.join(STOP_JOIN_SEC)
        if self._thread.is_alive():
            self._set_error("수집을 멈추지 못했습니다.")
            raise CollectError("수집을 멈추지 못했습니다.")

    # ---- 읽는 스레드 ----

    def _restart_error(self) -> str:
        return f"측정 명령을 {MAX_ATTEMPTS}번 실행했지만 값을 읽지 못했습니다."

    def _reset_parser(self) -> None:
        """다시 실행할 때 해석기를 처음 상태로 돌린다. 하위 클래스가 필요하면 바꾼다."""

    def _run(self, command) -> None:
        attempt = 1
        try:
            while True:
                halt = threading.Event()
                with self._lock:
                    if self._stop_requested:
                        halt.set()
                    self._halt = halt
                self._restart = False
                buffer = bytearray()

                def on_data(chunk: bytes) -> None:
                    buffer.extend(chunk)
                    while True:
                        cut = buffer.find(b"\n")
                        if cut < 0:
                            break
                        line = bytes(buffer[:cut + 1])
                        del buffer[:cut + 1]
                        self._handle_line(line)

                try:
                    status = self._session.follow(command, on_data, halt, raw=self.raw,
                                                  silence_sec=self._silence())
                except ConnectionLost:
                    if not self._stop_requested:
                        self._set_error(CONNECTION_LOST_MESSAGE)
                    break
                if self._restart and not self._stop_requested:
                    if attempt >= MAX_ATTEMPTS:
                        self._set_error(self._restart_error())
                        break
                    attempt += 1
                    self._reset_parser()
                    continue
                if not self._stop_requested and status != -1:
                    message = self._exit_message(status)
                    if message is not None:
                        self._set_error(message)
                break
        except Exception as error:
            if not self._stop_requested:
                self._set_error(f"수집 중 오류가 났습니다: {error}")
        finally:
            self._finish()

    def _silence(self) -> float:
        # 값은 측정 간격마다 나오므로, 간격에 1분을 더한 시간 동안 아무것도 없으면 끊긴 것으로 본다.
        return 60.0 + self._interval

    def _handle_line(self, line: bytes) -> None:
        try:
            self._log.write(line)
            self._log.flush()
        except OSError as error:
            self._set_error(f"로그 파일을 쓰지 못했습니다: {error}")
            self._halt.set()
            return
        try:
            samples = self._parse(line, time.time())
        except CollectError as error:
            self._set_error(str(error))
            self._halt.set()
            return
        for sample in samples:
            self._on_sample(sample)
            self._first.set()

    def _finish(self) -> None:
        self._run_step("로그 파일을 닫지 못했습니다", lambda: self._log and self._log.close())
        self._run_step("서버 연결을 닫지 못했습니다", lambda: self._session and self._session.close())
        self._status = "failed" if self._error else "stopped"

    def _run_step(self, message: str, step) -> None:
        try:
            step()
        except Exception as error:
            self._set_error(f"{message}: {error}")

    def _set_error(self, message: str) -> None:
        if self._error is None:
            self._error = message
