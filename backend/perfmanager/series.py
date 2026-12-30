"""차례로 재기(30단계 사이클 16): 접속자 수마다 측정을 하나씩, 같은 조건으로 차례로 시작한다.

- 비밀번호와 키는 차례가 끝날 때까지 메모리에만 둔다. DB, 로그, 응답에 남기지 않는다. 끝나거나 멈추면 지운다.
- 프로그램이 꺼지면 남은 차례는 사라진다(DB 판은 올리지 않는다).
- 하나가 시작하지 못하거나 실패로 끝나면 나머지를 하지 않고 이유를 state에 남긴다.
- 사용자가 지금 측정을 직접 종료하면 나머지를 하지 않는다.
- 차례가 진행 중이면(쉬는 동안도) 다른 측정과 차례는 409다.
"""

import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from contextlib import closing

from .db import connect
from .run_active import RunError

SERIES_BUSY = "차례로 재는 중이라 다른 측정을 시작할 수 없습니다. 차례가 끝나거나 멈춘 뒤에 시작하세요."
POLL_SEC = 0.2
JOIN_SEC = 5.0
_BUSY_STATES = ("running", "rest")


@dataclass
class Series:
    id: int
    project_id: int
    users: list[int]
    rest_sec: int
    body: object | None  # 측정 본문(비밀번호와 작업 설정 포함). 끝나면 None으로 지운다
    run_ids: list[int] = field(default_factory=list)
    done: int = 0
    current_run_id: int | None = None
    next_at: float | None = None
    status: str = "running"  # running(측정 중), rest(쉬는 중), done, stopped, failed
    reason: str | None = None
    user_stopped: bool = False
    stop_event: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None


def body_for(body, users: int):
    """접속자 수 하나를 넣은 측정 본문. 이름은 "{이름} {N}명"이다."""
    job = body.job.model_copy(update={"simple": body.job.simple.model_copy(update={"users": users})})
    return body.model_copy(update={"name": f"{body.name} {users}명", "job": job})


class SeriesManager:
    def __init__(self, runs, clock=time.time):
        self._runs = runs
        self._clock = clock
        self._lock = threading.Lock()
        self._current: Series | None = None
        self._next_id = 1

    def busy(self) -> bool:
        with self._lock:
            return self._current is not None and self._current.status in _BUSY_STATES

    def start(self, project_id: int, body, users: list[int], rest_sec: int) -> dict:
        with self._lock:
            if self._current is not None and self._current.status in _BUSY_STATES:
                raise RunError(409, SERIES_BUSY)
            info = self._runs.start(project_id, body_for(body, users[0]), series={"id": self._next_id, "order": 1})  # 다른 측정이 있으면 여기서 409
            series = Series(id=self._next_id, project_id=project_id, users=list(users), rest_sec=rest_sec,
                            body=body, run_ids=[info["id"]], current_run_id=info["id"])
            self._next_id += 1
            self._current = series
            series.thread = threading.Thread(target=self._drive, args=(series,), name="series", daemon=True)
            series.thread.start()
        return {"id": series.id, "run_ids": [info["id"]], "total": len(users)}

    def active(self) -> dict | None:
        with self._lock:
            series = self._current
            if series is None or series.status not in _BUSY_STATES + ("failed",):
                return None
            return self._view(series)  # 실패한 차례는 이유를 보일 수 있게 다음 차례를 시작할 때까지 남는다

    def stop(self, series_id: int) -> dict | None:
        """남은 차례를 취소하고 지금 측정도 끝낸다. 그 번호의 차례가 없으면 None이다."""
        with self._lock:
            series = self._current
            if series is None or series.id != series_id or series.status not in _BUSY_STATES:
                return None
            series.stop_event.set()
            run_id = series.current_run_id
        if run_id is not None and self._runs.get(run_id) is not None:
            try:
                self._runs.stop(run_id, force=False)
            except Exception:
                pass  # 끝내지 못해도 차례는 멈춘 것으로 두고, 측정은 그대로 끝나기를 기다린다
        return self.active() or self._final_view(series_id)

    def mark_user_stop(self, run_id: int) -> bool:
        """사용자가 측정 화면에서 지금 측정을 직접 끝내려 한다. 종료가 끝나기 전에 표시해, 차례 스레드가
        완료를 먼저 보고 다음 측정을 시작하지 않게 한다. 표시를 새로 했으면 True를 돌려준다."""
        with self._lock:
            series = self._current
            if series is None or series.current_run_id != run_id or series.status not in _BUSY_STATES:
                return False
            if series.user_stopped:
                return False
            series.user_stopped = True
            return True

    def unmark_user_stop(self, run_id: int, marked: bool) -> None:
        """직접 종료가 실패했으면(끝나지 않았으면) 표시를 되돌린다. 표시를 새로 했을 때만 되돌린다."""
        if not marked:
            return
        with self._lock:
            series = self._current
            if series is not None and series.current_run_id == run_id:
                series.user_stopped = False

    def shutdown(self) -> None:
        """서버 종료: 차례를 멈추고 스레드가 끝나기를 기다린다."""
        with self._lock:
            series = self._current
            if series is None or series.status not in _BUSY_STATES:
                return
            series.stop_event.set()
            thread = series.thread
            run_id = series.current_run_id
        if run_id is not None and self._runs.get(run_id) is not None:
            try:
                self._runs.stop(run_id, force=True)  # 지금 측정도 끝낸다(다음 시작 때 복구되지 않도록 기다린다)
            except Exception:
                pass
        if thread is not None:
            thread.join(JOIN_SEC)

    # ---- 차례의 스레드 ----

    def _drive(self, series: Series) -> None:
        try:
            index = 0
            while True:
                outcome = self._wait_finished(series.current_run_id)
                with self._lock:
                    series.done += 1
                    series.current_run_id = None
                if series.user_stopped or series.stop_event.is_set():
                    return self._finish(series, "stopped", "사용자가 멈춰 나머지는 하지 않았습니다.")
                if outcome != "completed":
                    return self._finish(series, "failed", f"{series.users[index]}명 측정이 실패로 끝나 나머지는 하지 않았습니다.")
                index += 1
                if index >= len(series.users):
                    return self._finish(series, "done", None)
                with self._lock:
                    series.status = "rest"
                    series.next_at = self._clock() + series.rest_sec
                if series.stop_event.wait(series.rest_sec):
                    return self._finish(series, "stopped", "사용자가 멈춰 나머지는 하지 않았습니다.")
                with self._lock:
                    series.status = "running"
                    series.next_at = None
                try:
                    info = self._runs.start(series.project_id, body_for(series.body, series.users[index]),
                                            series={"id": series.id, "order": index + 1, "first": series.run_ids[0]})
                except RunError as error:
                    return self._finish(series, "failed", f"{series.users[index]}명 측정을 시작하지 못했습니다: {error.detail}")
                with self._lock:
                    series.run_ids.append(info["id"])
                    series.current_run_id = info["id"]
                    stop_now = series.stop_event.is_set()  # 시작하는 동안 멈추기를 눌렀을 수 있다
                if stop_now:
                    self._end_run(info["id"])
        except Exception:
            self._finish(series, "failed", "차례를 진행하는 중 오류가 났습니다.")

    def _end_run(self, run_id: int) -> None:
        try:
            self._runs.stop(run_id, force=False)
        except Exception:
            pass  # 끝내지 못해도 차례는 멈춘 것으로 두고, 측정이 끝나기를 기다린다

    def _wait_finished(self, run_id: int) -> str:
        """측정이 끝날 때까지 기다리고, 끝난 뒤 DB의 상태(completed, failed 등)를 돌려준다."""
        while self._runs.get(run_id) is not None:
            time.sleep(POLL_SEC)
        with closing(connect()) as conn:
            row = conn.execute("SELECT status FROM runs WHERE id = ?", (run_id,)).fetchone()
        return row["status"] if row else "failed"

    def _finish(self, series: Series, status: str, reason: str | None) -> None:
        with self._lock:
            series.status = status
            series.reason = reason
            series.next_at = None
            series.body = None  # 비밀번호와 작업 설정을 지운다
            series.current_run_id = None

    def _view(self, series: Series) -> dict:
        next_at = None
        if series.next_at is not None:
            next_at = datetime.fromtimestamp(series.next_at).strftime("%Y-%m-%d %H:%M:%S")
        return {
            "id": series.id,
            "project_id": series.project_id,
            "users": list(series.users),
            "run_ids": list(series.run_ids),  # 지금까지 시작한 측정 번호(순서대로). 화면이 따라갈 때 쓴다
            "done": series.done,
            "current_run_id": series.current_run_id,
            "next_at": next_at,
            "state": {"status": series.status, "reason": series.reason},
        }

    def _final_view(self, series_id: int) -> dict | None:
        with self._lock:
            series = self._current
            if series is None or series.id != series_id:
                return None
            return self._view(series)
