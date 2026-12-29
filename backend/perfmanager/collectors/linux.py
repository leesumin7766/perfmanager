"""Linux 수집: 서버에서 vmstat을 돌리고, 끝난 뒤 로그를 가져와 값을 해석한다.

측정 중에는 SSH 연결을 유지하지 않는다. 시작과 종료 때만 접속한다.
"""

import argparse
import calendar
import getpass
import hashlib
import math
import os
import re
import shlex
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ..ssh import ConnectionLost, HostKeyError, SshTarget, open_session
from .base import CollectError, Sample

LINUX_METRICS = ("cpu_percent", "mem_percent", "disk_read_bytes_per_sec", "disk_write_bytes_per_sec")
DEFAULT_DURATION_SEC = 24 * 60 * 60
START_BUDGET_SEC = 60
STOP_BUDGET_SEC = 300
CHECK_BUDGET_SEC = 15
# 서버의 임시 로그 이름. 이 모양이 아니면 원격 파일을 지우지 않는다.
REMOTE_LOG_RE = re.compile(r"^/.+/\.perfmanager/vmstat-[0-9a-f]{16}\.log$")
PROCESS_NAME = "vmstat"


def _deadline(seconds: float) -> float:
    return time.monotonic() + seconds


def _quote(value) -> str:
    return shlex.quote(str(value))


# ---- 서버 명령 ----

@dataclass(frozen=True)
class RemoteRun:
    path: str  # 서버의 로그 경로
    pid: int
    start: str  # /proc/<pid>/stat의 22번째 값(시작 시각)


def measure_clock_offset(session, deadline: float, attempts: int = 3) -> float:
    """서버 시각에서 PC 시각을 뺀 값. 왕복 시간이 가장 짧은 측정을 쓴다."""
    fraction = True
    results = []
    for _ in range(attempts):
        command = "date +%s.%N" if fraction else "date +%s"
        t0 = time.time()
        status, out = session.run(command, deadline)
        t1 = time.time()
        text = out.decode("ascii", "replace").strip()
        if fraction and not re.fullmatch(r"\d+\.\d+", text):
            fraction = False  # %N을 지원하지 않는 date
            status, out = session.run("date +%s", deadline)
            t1 = time.time()
            text = out.decode("ascii", "replace").strip()
        if status != 0 or not re.fullmatch(r"\d+(\.\d+)?", text):
            raise CollectError("서버 시각을 읽지 못했습니다.")
        results.append((t1 - t0, (t0 + t1) / 2, float(text)))
    _, pc_mid, server = min(results, key=lambda r: r[0])
    return round(server - pc_mid, 3)


def read_mem_total_kib(session, deadline: float) -> int:
    status, out = session.run("grep '^MemTotal:' /proc/meminfo", deadline)
    match = re.search(rb"MemTotal:\s+(\d+)\s+kB", out)
    if status != 0 or match is None:
        raise CollectError("서버의 전체 메모리를 읽지 못했습니다.")
    return int(match.group(1))


_LAUNCH = r"""
d="$HOME/.perfmanager"; mkdir -p -- "$d" && chmod 700 -- "$d" || exit 2
command -v vmstat >/dev/null 2>&1 || exit 4
f="$d/vmstat-$(head -c 8 /dev/urandom | od -An -tx1 | tr -d ' \n').log"
TZ=UTC LC_ALL=C setsid nohup vmstat -n -t {interval} {count} < /dev/null > "$f" 2>/dev/null &
p=$!
echo "$f $p"
"""

_PROBE = r"""
c=$(cat /proc/{pid}/comm 2>/dev/null); s=$(cut -d ' ' -f22 /proc/{pid}/stat 2>/dev/null); st=$(cut -d ' ' -f3 /proc/{pid}/stat 2>/dev/null); echo "$c $s $st"
"""

_KILL = r"""
c=$(cat /proc/{pid}/comm 2>/dev/null); s=$(cut -d ' ' -f22 /proc/{pid}/stat 2>/dev/null); st=$(cut -d ' ' -f3 /proc/{pid}/stat 2>/dev/null)
if [ "$c" = vmstat ] && [ "$s" = {start} ] && [ "$st" != Z ]; then kill -TERM {pid} && echo killed; else echo gone; fi
"""


def launch_vmstat(session, interval: int, count: int, deadline: float) -> tuple[str, int]:
    status, out = session.run(_LAUNCH.format(interval=interval, count=count), deadline)
    if status == 4:
        raise CollectError("서버에 vmstat이 없습니다.")
    if status != 0:
        raise CollectError("서버에서 측정 로그를 만들지 못했습니다.")
    parts = out.decode("utf-8", "replace").split()
    if len(parts) != 2 or not parts[1].isdigit() or not REMOTE_LOG_RE.match(parts[0]):
        raise CollectError("서버에서 vmstat을 시작하지 못했습니다.")
    return parts[0], int(parts[1])


def _probe(session, pid: int, deadline: float) -> tuple[str, str, str]:
    status, out = session.run(_PROBE.format(pid=pid), deadline)
    parts = out.decode("ascii", "replace").split()
    if len(parts) != 3:
        return "", "", ""
    return parts[0], parts[1], parts[2]


def wait_until_started(session, path: str, pid: int, deadline: float) -> RemoteRun | None:
    """최대 3초 기다려 PID가 vmstat이 되었는지 본다. 안 되면 None."""
    for _ in range(15):
        comm, start, state = _probe(session, pid, deadline)
        if comm == PROCESS_NAME and start and state != "Z":
            return RemoteRun(path, pid, start)
        time.sleep(0.2)
    return None


def _is_running(session, run: RemoteRun, deadline: float) -> bool:
    comm, start, state = _probe(session, run.pid, deadline)
    return comm == PROCESS_NAME and start == run.start and state != "Z"


def send_kill(session, run: RemoteRun, deadline: float) -> bool:
    """자신이 실행한 vmstat에 TERM을 보낸다. 서버가 종료 신호를 보냈다고 답하면 True.

    이 함수는 종료를 기다리지 않는다. 기다리는 것은 wait_until_gone이 한다.
    """
    status, out = session.run(_KILL.format(pid=run.pid, start=_quote(run.start)), deadline)
    return out.strip() == b"killed"


def wait_until_gone(session, run: RemoteRun, deadline: float, timeout_sec: float = 10.0) -> None:
    until = min(deadline, time.monotonic() + timeout_sec)
    while _is_running(session, run, until):
        if time.monotonic() >= until:
            raise CollectError("서버의 vmstat이 종료되지 않았습니다.")
        time.sleep(0.2)


def download_verified(session, path: str, dest: Path, deadline: float) -> str:
    """서버 로그를 바이트 그대로 dest에 쓰고, 서버의 sha256과 같은지 본다.

    연결 오류는 ConnectionLost로 올라온다. PC 파일 쓰기 오류는 여기서 PC 오류로 바꾼다.
    """
    digest = hashlib.sha256()
    try:
        with open(dest, "wb") as f:
            def write(chunk: bytes) -> None:
                digest.update(chunk)
                f.write(chunk)

            status = session.stream("cat -- " + _quote(path), deadline, write)
    except OSError as error:
        raise CollectError(f"PC에 로그 파일을 쓰지 못했습니다: {error}") from None
    if status != 0:
        raise CollectError("서버에서 로그를 가져오지 못했습니다.")
    status, out = session.run("sha256sum -- " + _quote(path), deadline)
    fields = out.split()
    remote = fields[0].decode("ascii", "replace") if status == 0 and fields else ""
    if digest.hexdigest() != remote:
        raise CollectError("가져온 로그가 서버의 로그와 다릅니다.")
    return digest.hexdigest()


def remove_remote_log(session, path: str, deadline: float) -> None:
    if not REMOTE_LOG_RE.match(path):
        raise CollectError("지울 수 없는 서버 경로입니다.")
    status, _ = session.run("rm -f -- " + _quote(path), deadline)
    if status != 0:
        raise CollectError("서버의 로그 파일을 지우지 못했습니다.")


# ---- 출력 해석 ----

def _parse_utc(date_text: str, time_text: str) -> float | None:
    try:
        moment = datetime.strptime(f"{date_text} {time_text}", "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    return float(calendar.timegm(moment.timetuple()))


def _metric_values(values: dict[str, str], total_kib: int) -> list[tuple[str, float]]:
    def number(name: str) -> float | None:
        raw = values.get(name)
        if raw is None:
            return None
        try:
            value = float(raw)
        except ValueError:
            return None
        return value if math.isfinite(value) else None

    out: list[tuple[str, float]] = []
    idle = number("id")
    if idle is not None:
        out.append(("cpu_percent", 100 - idle))
    free, buff, cache = number("free"), number("buff"), number("cache")
    if None not in (free, buff, cache) and total_kib > 0:
        used = total_kib - (free + buff + cache)
        out.append(("mem_percent", used / total_kib * 100))
    read, write = number("bi"), number("bo")
    if read is not None:
        out.append(("disk_read_bytes_per_sec", read * 1024))
    if write is not None:
        out.append(("disk_write_bytes_per_sec", write * 1024))
    return out


class VmstatParser:
    """vmstat -n -t 출력을 Sample 목록으로 바꾼다. 열은 이름 줄로 찾는다.

    skip_first=True이면 첫 값 줄(부팅 이후 평균)은 Sample로 만들지 않는다.
    """

    def __init__(self, target: str, total_kib: int, offset_sec: float, *, skip_first: bool):
        self._target = target
        self._total_kib = total_kib
        self._offset = offset_sec
        self._skip_first = skip_first
        self._labels: list[str] | None = None
        self._orphan_lines = 0  # 이름 줄 앞에 나온 값처럼 생긴 줄
        self._value_lines = 0  # 이름 줄 뒤의 값처럼 생긴 줄
        self._valid_rows = 0  # 칸 수와 시각이 맞는 값 줄
        self._seen: set[str] = set()

    @property
    def valid_rows(self) -> int:
        return self._valid_rows

    def feed(self, line: str) -> list[Sample]:
        if not line.endswith("\n"):  # 줄바꿈 없이 끝난 마지막 줄
            return []
        tokens = line.split()
        if len(tokens) < 2 or tokens[0] == "procs":
            return []
        if "swpd" in tokens and "free" in tokens:
            self._labels = tokens[:-1]  # 마지막 칸은 시간대 이름(UTC)
            return []
        if self._labels is None:
            self._orphan_lines += 1
            return []
        self._value_lines += 1
        if len(tokens) != len(self._labels) + 2:  # 시각이 날짜와 시간 두 칸이다
            return []
        server = _parse_utc(tokens[-2], tokens[-1])
        if server is None:
            return []
        self._valid_rows += 1
        if self._skip_first and self._valid_rows == 1:
            return []
        values = dict(zip(self._labels, tokens[:-2]))
        # 가장 가까운 초로 반올림한다(.5는 위로). vmstat 시각은 이미 잘려 있어서 다시 자르면 1초 밀린다.
        local_epoch = math.floor(server - self._offset + 0.5)
        local_time = datetime.fromtimestamp(local_epoch).strftime("%Y-%m-%d %H:%M:%S")
        samples = []
        for metric, value in _metric_values(values, self._total_kib):
            self._seen.add(metric)
            samples.append(Sample(local_time, self._target, metric, value))
        return samples

    def check(self) -> None:
        """로그 전체를 읽은 뒤 호출한다. 값이 하나도 없거나 해석할 수 없으면 오류."""
        if self._labels is None:
            if self._orphan_lines:
                raise CollectError("vmstat 출력에 이름 줄이 없습니다.")
            raise CollectError("vmstat 출력에서 값을 하나도 읽지 못했습니다.")
        if self._value_lines == 0:
            raise CollectError("vmstat 출력에서 값을 하나도 읽지 못했습니다.")
        if self._valid_rows == 0:
            raise CollectError("vmstat 값 줄의 칸 수가 맞지 않습니다.")

    def missing_metrics(self) -> list[str]:
        return [metric for metric in LINUX_METRICS if metric not in self._seen]


# ---- 수집기 ----

class LinuxCollector:
    """SSH로 서버에서 vmstat을 돌리고, stop()할 때 로그를 가져와 값을 콜백으로 넘긴다."""

    def __init__(
        self,
        target: str,
        ssh_target: SshTarget,
        log_path: str | Path,
        on_sample,
        interval_sec: int = 1,
        duration_sec: int | None = None,
        known_hosts: Path | None = None,
    ):
        if isinstance(interval_sec, bool) or not isinstance(interval_sec, int) or interval_sec < 1:
            raise ValueError("측정 간격은 1 이상의 정수여야 합니다.")
        duration = DEFAULT_DURATION_SEC if duration_sec is None else duration_sec
        if isinstance(duration, bool) or not isinstance(duration, int) or duration < 1:
            raise ValueError("측정 시간은 1 이상의 정수 초여야 합니다.")
        self._target = target
        self._ssh = ssh_target
        self._log_path = Path(log_path)
        self._on_sample = on_sample
        self._interval = interval_sec
        self._count = -(-duration // interval_sec) + 1  # 필요한 값 줄 수 + 첫 줄
        self._known_hosts = known_hosts
        self._status = "stopped"
        self._error: str | None = None
        self._run: RemoteRun | None = None
        self._was_killed = False  # 우리가 vmstat을 종료하도록 보냈는지
        self._total_kib = 0
        self._offset = 0.0
        self._parser: VmstatParser | None = None

    @property
    def status(self) -> str:
        return self._status

    @property
    def error(self) -> str | None:
        return self._error

    def missing_metrics(self) -> list[str]:
        return self._parser.missing_metrics() if self._parser else []

    @property
    def clock_offset_sec(self) -> float | None:
        return self._offset if self._run is not None else None

    @property
    def remote_info(self) -> dict | None:
        """서버에서 실행 중인 vmstat의 PID와 로그 경로(안내용). 시작하지 않았으면 None."""
        if self._run is None:
            return None
        return {"pid": self._run.pid, "path": self._run.path}

    def start(self) -> None:
        if self._run is not None:
            raise RuntimeError("이미 시작한 수집기입니다.")
        if self._log_path.exists():
            raise FileExistsError(f"원본 로그 파일이 이미 있습니다: {self._log_path}")
        self._log_path.parent.mkdir(parents=True, exist_ok=True)
        deadline = _deadline(START_BUDGET_SEC)
        session = open_session(self._ssh, deadline, self._known_hosts)
        launched: tuple[str, int] | None = None
        launch_attempted = False
        try:
            offset = measure_clock_offset(session, deadline)
            total_kib = read_mem_total_kib(session, deadline)
            launch_attempted = True
            launched = launch_vmstat(session, self._interval, self._count, deadline)
            path, pid = launched
            run = wait_until_started(session, path, pid, deadline)
            if run is None:
                raise CollectError("서버에서 vmstat이 3초 안에 시작하지 않았습니다.")
        except BaseException as error:
            notice = None
            if launched is not None:
                # vmstat을 띄운 뒤의 실패: 정리하고, 안 되면 남아 있을 수 있다고 알린다.
                if not self._discard_remote(launched[0], launched[1], session):
                    notice = f"서버에 측정이 남아 있을 수 있습니다. PID {launched[1]}, 로그 {launched[0]}"
            elif launch_attempted and isinstance(error, ConnectionLost):
                # 실행 명령의 응답을 받지 못했다. 실행됐는지 알 수 없다.
                notice = "서버에 측정이 남아 있을 수 있습니다. PID와 로그 경로는 알 수 없습니다."
            session.close()
            if notice:
                raise CollectError(f"{error} {notice}") from None
            raise
        session.close()
        self._run, self._offset, self._total_kib = run, offset, total_kib
        self._status = "running"
        self._error = None

    def stop(self) -> None:
        if self._run is None or self._status != "running":
            return
        if self._log_path.exists():
            raise CollectError(f"원본 로그 파일이 이미 있습니다: {self._log_path}")
        part = self._log_path.with_name(self._log_path.name + ".part")
        deadline = _deadline(STOP_BUDGET_SEC)
        session = open_session(self._ssh, deadline, self._known_hosts)
        removal_error = None
        try:
            if _is_running(session, self._run, deadline):
                # 종료 신호를 보내기 전에 기록한다. 응답을 못 받아도 우리가 종료한 것으로 본다.
                self._was_killed = True
                send_kill(session, self._run, deadline)
                wait_until_gone(session, self._run, deadline)
            download_verified(session, self._run.path, part, deadline)
            _store(part, self._log_path)  # PC에 온전히 저장된 뒤에만 서버 로그를 지운다
            try:
                remove_remote_log(session, self._run.path, deadline)
            except CollectError:
                removal_error = "서버의 로그 파일을 지우지 못했습니다. 서버에서 직접 지우세요."
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        finally:
            session.close()

        parser = VmstatParser(self._target, self._total_kib, self._offset, skip_first=True)
        try:
            text = self._log_path.read_bytes().decode("utf-8", "replace")
        except OSError as error:
            self._fail(f"PC에 저장한 로그를 읽지 못했습니다: {error}")
            return
        samples: list[Sample] = []
        for line in text.splitlines(keepends=True):
            samples.extend(parser.feed(line))
        self._parser = parser
        try:
            parser.check()
        except CollectError as error:
            self._fail(str(error))
            return
        try:
            for sample in samples:
                self._on_sample(sample)
        except Exception as error:
            self._fail(f"콜백에서 오류가 났습니다: {error}")
            return
        if removal_error:
            self._fail(removal_error)
            return
        if not self._was_killed and parser.valid_rows < self._count:
            self._fail("vmstat이 정해진 횟수를 채우기 전에 끝났습니다.")
            return
        self._status = "stopped"

    def _fail(self, message: str) -> None:
        self._status = "failed"
        self._error = message

    def _discard_remote(self, path: str, pid: int, session) -> bool:
        """시작하다 만 vmstat과 그 로그를 정리한다. 기존 연결이 안 되면 새로 접속한다. 성공하면 True."""
        for existing in (session, None):
            try:
                own = existing or open_session(self._ssh, _deadline(START_BUDGET_SEC), self._known_hosts)
                try:
                    deadline = _deadline(START_BUDGET_SEC)
                    comm, _, _ = _probe(own, pid, deadline)
                    if comm == PROCESS_NAME:
                        own.run(f"kill -TERM {pid}", deadline)
                    remove_remote_log(own, path, deadline)
                    return True
                finally:
                    if existing is None:
                        own.close()
            except Exception:
                continue
        return False


def _store(part: Path, final: Path) -> None:
    try:
        os.replace(part, final)
    except OSError as error:
        raise CollectError(f"PC에 로그 파일을 저장하지 못했습니다: {error}") from None


# ---- 연결 확인 ----

@dataclass(frozen=True)
class CheckResult:
    mem_total_bytes: int
    missing_metrics: list[str]
    clock_offset_sec: float


def check_linux(ssh_target: SshTarget, known_hosts: Path | None = None) -> CheckResult:
    deadline = _deadline(CHECK_BUDGET_SEC)
    session = open_session(ssh_target, deadline, known_hosts)
    try:
        status, out = session.run("uname -s", deadline)
        if status != 0 or out.strip() != b"Linux":
            raise CollectError("Linux로 접속되지 않았습니다. 장비의 OS를 확인하세요.")
        offset = measure_clock_offset(session, deadline)
        total_kib = read_mem_total_kib(session, deadline)
        status, out = session.run(
            "command -v vmstat >/dev/null 2>&1 || exit 4; TZ=UTC LC_ALL=C vmstat -n -t 1 2", deadline)
        if status == 4:
            raise CollectError("서버에 vmstat이 없습니다.")
        if status != 0:
            raise CollectError("vmstat 실행에 실패했습니다.")
        parser = VmstatParser("", total_kib, offset, skip_first=False)
        samples: list[Sample] = []
        for line in out.decode("utf-8", "replace").splitlines(keepends=True):
            samples.extend(parser.feed(line))
        parser.check()
        if not samples:
            raise CollectError("vmstat 출력에서 값을 하나도 읽지 못했습니다.")
        return CheckResult(total_kib * 1024, parser.missing_metrics(), offset)
    finally:
        session.close()


# ---- 직접 확인용 명령 ----

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Linux 서버를 vmstat으로 지정한 시간만큼 측정합니다.")
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, default=22)
    parser.add_argument("--user", required=True)
    parser.add_argument("--key", help="SSH 키 파일 경로. 없으면 비밀번호를 입력받습니다.")
    parser.add_argument("--seconds", type=int, required=True)
    parser.add_argument("--out", required=True, help="원본 로그 경로(없는 파일이어야 함)")
    parser.add_argument("--interval", type=int, default=1)
    parser.add_argument("--target", default="시험용 Linux")
    parser.add_argument("--accept-host-key", dest="accept_host_key", help="처음 보는 서버의 지문을 저장할 때 씁니다.")
    args = parser.parse_args(None if argv is None else list(argv))

    password = None if args.key else getpass.getpass("비밀번호: ")
    ssh_target = SshTarget(
        host=args.host,
        port=args.port,
        username=args.user,
        key_path=args.key,
        password=password,
        accept_host_key=args.accept_host_key,
    )
    collector = LinuxCollector(
        args.target,
        ssh_target,
        args.out,
        lambda s: print(f"{s.time}  {s.metric}={s.value}", flush=True),
        args.interval,
        args.seconds,
    )
    try:
        collector.start()
    except HostKeyError as error:
        print(f"{error}", file=sys.stderr)
        if error.fingerprint:
            print(f"서버 지문: {error.fingerprint}", file=sys.stderr)
        return 1
    except (CollectError, FileExistsError, ValueError) as error:
        print(f"시작하지 못했습니다: {error}", file=sys.stderr)
        return 1
    time.sleep(args.seconds)
    try:
        collector.stop()
    except CollectError as error:
        print(f"종료하지 못했습니다(다시 실행하면 이어서 가져옵니다): {error}", file=sys.stderr)
        return 1
    print(f"원본 로그: {args.out}", flush=True)
    if collector.status == "failed":
        print(f"실패: {collector.error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
