"""Mac 수집: SSH로 접속해 기본 명령(top, vm_stat, ioreg, netstat, perl)으로 값을 받는다.

스크립트는 remote_scripts.MAC_SCRIPT다(docs/tasks/29-remote-os.md 그대로). 줄 형식:
  H <지금 시각(초)> <전체 메모리 바이트 | ->        첫 줄. 시계 차이를 여기서 구한다.
  C <UTC 날짜> <시각> <idle%>                         CPU = 100 - idle
  M <시각> <쓴 메모리 | -> <디스크 수> <읽은 합> <쓴 합> <네트워크 수> <받은 합> <보낸 합>
디스크와 네트워크는 누적값이라 앞 줄과의 차이를 시간으로 나눈다.
"""

import calendar
import time
from datetime import datetime

from ..ssh import Session, SshTarget, open_session
from .base import CollectError, Sample
from .linux import CheckResult
from .remote_scripts import MAC_SCRIPT
from .stream import StreamCollector, local_text, samples_count

METRICS = (
    "cpu_percent",
    "mem_percent",
    "disk_read_bytes_per_sec",
    "disk_write_bytes_per_sec",
    "net_recv_bytes_per_sec",
    "net_sent_bytes_per_sec",
)
EXIT_NOT_MAC = 5  # 스크립트가 쓰는 종료 코드: Darwin이 아니다
EXIT_NO_PERL = 4  # perl이 없다
NOT_MAC = "Mac으로 접속되지 않았습니다. 장비의 OS를 확인하세요."
NO_PERL = "Mac에 perl이 없어 측정할 수 없습니다."
CHECK_COUNT = 2  # 연결 확인은 두 번 잰다


def mac_script(interval_sec: int, count: int) -> str:
    """스크립트의 @I@(간격), @C@(횟수), @C1@(횟수+1)을 채운다. str.format은 쓰지 않는다(중괄호가 있다)."""
    return MAC_SCRIPT.replace("@C1@", str(count + 1)).replace("@I@", str(interval_sec)).replace("@C@", str(count))


def _number(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def _utc_epoch(date_text: str, time_text: str) -> float | None:
    try:
        moment = datetime.strptime(f"{date_text} {time_text}", "%Y/%m/%d %H:%M:%S")
    except ValueError:
        return None
    return float(calendar.timegm(moment.timetuple()))


class MacParser:
    """스크립트 출력 줄을 Sample 목록으로 바꾼다. 시각은 이 PC의 시각이다(offset을 뺀다)."""

    def __init__(self, target: str):
        self._target = target
        self.total: int | None = None
        self.offset: float | None = None  # 상대 시계 - 이 PC 시계(초)
        self._prev: tuple | None = None  # (시각, 디스크 수, 읽은 합, 쓴 합, 네트워크 수, 받은 합, 보낸 합)
        self._seen: set[str] = set()

    def feed(self, line: str, arrival: float) -> list[Sample]:
        parts = line.split()
        if not parts:
            return []
        kind = parts[0]
        if kind == "H":
            return self._header(parts, arrival)
        if self.offset is None or self.total is None:
            return []  # H 줄 전의 값은 시각을 정할 수 없어 버린다
        if kind == "C" and len(parts) == 4:
            return self._cpu(parts)
        if kind == "M" and len(parts) == 9:
            return self._memory_disk_net(parts)
        return []  # 잘리거나 모르는 줄은 건너뛴다

    def missing_metrics(self) -> list[str]:
        return [metric for metric in METRICS if metric not in self._seen]

    # ---- 줄별 해석 ----

    def _header(self, parts: list[str], arrival: float) -> list[Sample]:
        server = _number(parts[1]) if len(parts) == 3 else None
        if server is None:
            return []
        self.offset = round(server - arrival, 3)
        if not parts[2].isdigit() or int(parts[2]) <= 0:
            raise CollectError("Mac의 전체 메모리를 읽지 못했습니다.")
        self.total = int(parts[2])
        return []

    def _sample(self, server: float, metric: str, value: float) -> Sample:
        self._seen.add(metric)
        return Sample(local_text(server - self.offset), self._target, metric, value)

    def _cpu(self, parts: list[str]) -> list[Sample]:
        server = _utc_epoch(parts[1], parts[2])
        idle = _number(parts[3])
        if server is None or idle is None:
            return []
        return [self._sample(server, "cpu_percent", 100 - idle)]

    def _memory_disk_net(self, parts: list[str]) -> list[Sample]:
        server = _number(parts[1])
        if server is None:
            return []
        samples: list[Sample] = []
        used = _number(parts[2]) if parts[2] != "-" else None
        if used is not None and self.total:
            samples.append(self._sample(server, "mem_percent", used / self.total * 100))
        numbers = [_number(value) for value in parts[3:]]
        if any(value is None for value in numbers):
            self._prev = None  # 줄이 깨졌으면 다음 차이는 믿지 않는다
            return samples
        disks, read, write, nets, recv, sent = (int(value) for value in numbers)
        current = (server, disks, read, write, nets, recv, sent)
        prev = self._prev
        self._prev = current
        if prev is None or server <= prev[0]:
            return samples
        span = server - prev[0]
        if disks > 0 and prev[1] == disks and read >= prev[2] and write >= prev[3]:
            samples.append(self._sample(server, "disk_read_bytes_per_sec", (read - prev[2]) / span))
            samples.append(self._sample(server, "disk_write_bytes_per_sec", (write - prev[3]) / span))
        if nets > 0 and prev[4] == nets and recv >= prev[5] and sent >= prev[6]:
            samples.append(self._sample(server, "net_recv_bytes_per_sec", (recv - prev[5]) / span))
            samples.append(self._sample(server, "net_sent_bytes_per_sec", (sent - prev[6]) / span))
        return samples


def _exit_text(status: int) -> str | None:
    if status == EXIT_NOT_MAC:
        return NOT_MAC
    if status == EXIT_NO_PERL:
        return NO_PERL
    return None


class MacCollector(StreamCollector):
    raw = False  # 스크립트는 sh로 감싸서 실행한다

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._parser = MacParser(self._name)

    def _prepare(self, session: Session, deadline: float) -> str:
        self.remote_info = {"os": "mac"}  # 상대에 남기는 것이 없다
        return mac_script(self._interval, samples_count(self._duration, self._interval))

    def _parse(self, line: bytes, arrival: float) -> list[Sample]:
        samples = self._parser.feed(line.decode("utf-8", "replace"), arrival)
        self.clock_offset_sec = self._parser.offset
        return samples

    def _exit_message(self, status: int) -> str | None:
        return _exit_text(status) or super()._exit_message(status)


def check_mac(ssh_target: SshTarget, known_hosts=None) -> CheckResult:
    """연결 확인: 스크립트를 두 번 재고 값을 읽는다(15초 안)."""
    deadline = time.monotonic() + 15
    session = open_session(ssh_target, deadline, known_hosts)
    try:
        # 줄이 도착한 시각을 함께 받는다(시계 차이는 H 줄이 도착한 순간으로 구한다).
        arrivals: list[tuple[float, bytes]] = []
        status = session.stream(mac_script(1, CHECK_COUNT), deadline,
                                lambda chunk: arrivals.append((time.time(), chunk)))
        text = _exit_text(status)
        if text is not None:
            raise CollectError(text)
        parser = MacParser("")
        samples = []
        pending = b""
        for arrived, chunk in arrivals:
            pending += chunk
            while b"\n" in pending:
                line, pending = pending.split(b"\n", 1)
                samples.extend(parser.feed(line.decode("utf-8", "replace") + "\n", arrived))
        if parser.total is None or parser.offset is None:
            raise CollectError("Mac의 출력에서 H 줄을 읽지 못했습니다.")
        if not samples:
            raise CollectError("Mac 출력에서 값을 하나도 읽지 못했습니다.")
        return CheckResult(parser.total, parser.missing_metrics(), parser.offset)
    finally:
        session.close()
