"""원격 Windows 수집: SSH로 접속해 PowerShell로 정보를 읽고, typeperf 출력을 이 PC의 시각으로 바꾼다.

정보 명령과 측정 명령은 docs/tasks/29-remote-os.md에 적힌 그대로다(remote_scripts.py).
상대 장비의 기본 셸이 cmd든 PowerShell이든 되도록 PowerShell을 -EncodedCommand로 부른다.
"""

import base64
import json
import time
from datetime import datetime

from ..ssh import Session, SshTarget, open_session
from .base import CollectError, Sample
from .linux import CheckResult
from .remote_scripts import WINDOWS_INFO_SCRIPT
from .stream import StreamCollector, local_text, samples_count
from .windows import ENGLISH_NAMES, HEADER_MARK, TypeperfParser, build_counter_paths

ENCODED_INFO = base64.b64encode(WINDOWS_INFO_SCRIPT.encode("utf-16-le")).decode("ascii")
INFO_COMMAND = f"powershell -NoProfile -NonInteractive -EncodedCommand {ENCODED_INFO}"
NOT_WINDOWS = "Windows로 접속되지 않았습니다. 장비의 OS를 확인하세요."
NO_VALUES = "성능 카운터를 읽지 못했습니다. 계정이 관리자이거나 Performance Monitor Users 그룹에 있어야 합니다."
HEADER_BROKEN = "성능 카운터 헤더와 값의 열 개수가 맞지 않아 여러 번 실행했지만 실패했습니다."
READ_ATTEMPTS = 5  # 준비와 연결 확인에서 값을 한 번 읽어 보는 최대 횟수(한 번에 1초쯤, 전체 제한 시간 안에서)
EPOCH = datetime(1970, 1, 1)
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


def _epoch(moment: datetime) -> float:
    """naive 시각을 1970년 이후 초로(시간대는 계산하지 않는다)."""
    return (moment - EPOCH).total_seconds()


class RemoteInfo:
    """정보 명령의 결과. 시계 차이는 이 PC 시계 기준이다(상대 UTC - 이 PC 시각)."""

    def __init__(self, names: dict[int, str], mem_total: int, oem: int, tz_offset: float, clock_offset: float):
        self.names = names
        self.mem_total = mem_total
        self.oem = oem
        self.tz_offset = tz_offset  # 상대의 지역 시각 - UTC(초)
        self.clock_offset = clock_offset


def parse_info(text: str, pc_mid: float) -> RemoteInfo:
    """정보 명령의 JSON을 해석한다. pc_mid는 명령을 보내고 받은 시각의 가운데다."""
    try:
        data = json.loads(text.strip())
        raw_names = data["names"]
        names = {index: (str(raw_names.get(str(index)) or "") or ENGLISH_NAMES[index]) for index in ENGLISH_NAMES}
        mem_total = int(data["mem"])
        oem = int(data["oem"])
        local = datetime.strptime(data["local"], "%Y-%m-%d %H:%M:%S.%f")
        utc = datetime.strptime(data["utc"], "%Y-%m-%d %H:%M:%S.%f")
    except (ValueError, KeyError, TypeError, AttributeError):
        raise CollectError(NOT_WINDOWS) from None
    if mem_total <= 0:
        raise CollectError("Windows의 전체 메모리를 읽지 못했습니다.")
    return RemoteInfo(names, mem_total, oem, _epoch(local) - _epoch(utc), round(_epoch(utc) - pc_mid, 3))


def typeperf_command(names: dict[int, str], interval_sec: int, samples: int) -> str:
    paths = build_counter_paths(names)
    quoted = " ".join(f'"{path}"' for path in paths)
    return f"typeperf {quoted} -si {interval_sec} -sc {samples}"


def _decode(line: bytes, oem: int) -> str:
    """typeperf 줄은 UTF-8로 먼저 읽고, 안 되면 상대의 OEM 코드 페이지로 읽는다."""
    try:
        return line.decode("utf-8")
    except UnicodeDecodeError:
        return line.decode(f"cp{oem}", errors="replace")


def _info(session: Session, deadline: float) -> RemoteInfo:
    started = time.time()
    _status, out = session.run_raw(INFO_COMMAND, deadline)
    finished = time.time()
    if not out:
        raise CollectError(NOT_WINDOWS)
    return parse_info(out.decode("utf-8", "replace"), (started + finished) / 2)


class WindowsRemoteCollector(StreamCollector):
    raw = True  # typeperf 명령은 상대의 기본 셸로 그대로 실행한다
    # typeperf의 첫 값은 측정 간격이 한 번 지나야 나온다(최대 60초). 준비 단계에서 값을 한 번 읽었으므로 기다리지 않는다.
    waits_first_value = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._info: RemoteInfo | None = None
        self._parser: TypeperfParser | None = None
        self._good_header = ""  # 준비 단계에서 값과 열 수가 맞은 헤더 줄

    def _prepare(self, session: Session, deadline: float):
        info, _missing, self._good_header = _read_once(session, deadline)
        self._info = info
        self.clock_offset_sec = info.clock_offset
        self.remote_info = {"os": "windows"}  # 상대에 남기는 것이 없다(임시 파일도 프로세스도 만들지 않는다)
        self._reset_parser()
        return typeperf_command(info.names, self._interval, samples_count(self._duration, self._interval))

    def _reset_parser(self) -> None:
        if self._info is not None:
            self._parser = TypeperfParser(self._name, self._info.mem_total, self._info.names)

    def _restart_error(self) -> str:
        return HEADER_BROKEN

    def _parse(self, line: bytes, arrival: float) -> list[Sample]:
        if self._parser is None or self._info is None:
            return []
        text = _decode(line, self._info.oem)
        samples = self._parser.feed(text)
        if self._parser.header_broken:
            # typeperf가 가끔 헤더에서 열 하나(CPU)를 빠뜨린다. 값 줄은 온전하고 같은 명령의 열 순서는 같으므로
            # 준비 단계에서 확인한 헤더로 다시 읽는다. 그래도 맞지 않으면 다시 실행한다.
            self._parser.feed(self._good_header)
            samples = self._parser.feed(text)
        if self._parser.header_broken:
            self._restart = True
            self._halt.set()  # 지금 도는 typeperf를 멈춰야 다시 실행한다
            return []
        return [Sample(self._pc_time(sample.time), self._name, sample.metric, sample.value) for sample in samples]

    def _pc_time(self, remote_local: str) -> str:
        """상대의 지역 시각 → 이 PC의 시각. 상대 지역 시각에서 시간대를 빼 UTC로 만들고, 시계 차이를 뺀다."""
        naive = datetime.strptime(remote_local, TIME_FORMAT)
        remote_utc = _epoch(naive) - self._info.tz_offset
        return local_text(remote_utc - self._info.clock_offset)

    def _exit_message(self, status: int) -> str | None:
        if self._parser is not None and self._parser.valid_rows == 0:
            return NO_VALUES  # 명령이 끝났는데 값을 하나도 읽지 못했다
        return super()._exit_message(status)


def _check_once(session: Session, deadline: float):
    """값을 한 번 읽는다. 헤더가 잘못됐으면 None이다."""
    info = _info(session, deadline)
    command = typeperf_command(info.names, 1, 1)  # SSH 서버는 명령을 UTF-8로 읽는다(한글 카운터 이름도 그대로 보낸다)
    parser = TypeperfParser("", info.mem_total, info.names)
    header = ""
    _status, out = session.run_raw(command, deadline)
    samples = []
    for line in out.splitlines(keepends=True):
        text = _decode(line, info.oem)
        if HEADER_MARK in text:
            header = text
        samples.extend(parser.feed(text))
    if parser.header_broken:
        return None
    if not samples:
        raise CollectError(NO_VALUES)
    return info, parser.missing_metrics(), header


def _read_once(session: Session, deadline: float) -> tuple[RemoteInfo, list[str], str]:
    """정보와 값을 한 번 읽는다. 헤더가 잘못되면 다시 읽는다. (정보, 못 읽은 지표, 맞는 헤더 줄)을 돌려준다."""
    for _ in range(READ_ATTEMPTS):
        result = _check_once(session, deadline)
        if result is not None:
            return result
    raise CollectError(HEADER_BROKEN)


def check_windows_remote(ssh_target: SshTarget, known_hosts=None) -> CheckResult:
    """연결 확인: 정보와 typeperf 값을 한 번씩 읽는다(15초 안)."""
    deadline = time.monotonic() + 15
    session = open_session(ssh_target, deadline, known_hosts)
    try:
        info, missing, _header = _read_once(session, deadline)
        return CheckResult(info.mem_total, missing, info.clock_offset)
    finally:
        session.close()
