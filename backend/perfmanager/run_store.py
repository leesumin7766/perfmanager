"""측정 실행의 DB 기록과 값 저장(저장 스레드). 모든 쓰기 함수는 실패하면 예외를 올린다."""

import json
import os
import queue
import shutil
import threading
import time
from pathlib import Path
from collections import Counter
from collections.abc import Callable
from contextlib import closing

from .collectors.base import Sample
from .db import connect

SELF_TARGET = "perfmanager"
_STOP = object()
FLUSH_SEC = 1.0


def next_run_id(runs_dir: Path) -> int:
    """새 측정 번호: DB의 가장 큰 번호와 runs 폴더의 가장 큰 숫자 폴더보다 크다.

    프로젝트를 지우면 SQLite가 번호를 다시 쓰므로, 폴더 이름까지 봐야 옛 폴더와 겹치지 않는다.
    """
    with closing(connect()) as conn:
        largest = conn.execute("SELECT COALESCE(MAX(id), 0) FROM runs").fetchone()[0]
    if runs_dir.is_dir():
        for child in runs_dir.iterdir():
            if child.is_dir() and child.name.isdigit():
                largest = max(largest, int(child.name))
    return largest + 1


def delete_run_rows(run_id: int) -> bool:
    """측정 한 건의 기록(답변, 값, 대상, 측정)을 한 트랜잭션으로 지운다. 없었으면 False다."""
    with closing(connect()) as conn, conn:
        for table in ("llm_answers", "samples", "run_targets"):
            conn.execute(f"DELETE FROM {table} WHERE run_id = ?", (run_id,))
        cursor = conn.execute("DELETE FROM runs WHERE id = ?", (run_id,))
        return cursor.rowcount > 0


def remove_run_folder(run_id: int, runs_dir: Path) -> str | None:
    """측정 번호로 만든 폴더 하나만 지운다. 지웠거나 없으면 None, 못 지웠으면 이유(한국어)를 돌려준다.
    링크나 정션, 측정 번호가 아닌 경로, runs 밖을 가리키는 경로는 지우지 않는다."""
    path = runs_dir / str(run_id)
    if not os.path.lexists(path):
        return None
    if path.is_symlink() or path.is_junction():
        return "측정 폴더가 링크(또는 정션)라서 지우지 않았습니다. 폴더를 직접 확인하세요."
    try:
        base = runs_dir.resolve()
        target = path.resolve()
    except OSError as error:
        return f"측정 폴더를 확인하지 못했습니다: {error}"
    if target.parent != base or target.name != str(run_id):
        return "측정 폴더가 데이터 폴더의 runs 안의 측정 번호 폴더가 아니라서 지우지 않았습니다."
    errors: list[str] = []
    shutil.rmtree(path, onexc=lambda func, failed, exc: errors.append(str(exc)))
    if errors or os.path.lexists(path):
        return f"측정 폴더를 다 지우지 못했습니다: {errors[0] if errors else '알 수 없는 이유'}"
    return None


def remove_run_folders(run_ids: list[int], runs_dir: Path) -> None:
    """지운 측정의 폴더만 지운다. 지우지 못해도 호출한 쪽의 삭제는 성공이다."""
    for run_id in run_ids:
        path = runs_dir / str(run_id)
        try:
            if path.is_dir():
                shutil.rmtree(path)
        except OSError:
            pass  # 못 지운 폴더는 번호가 겹치지 않으므로 다음 측정에 영향이 없다


def insert_run(name: str, project_id: int, interval_sec: int, duration_sec: int | None,
               started_at: str, targets: list[tuple], run_id: int | None = None,
               job_json: str | None = None) -> int:
    """측정과 장비 기록을 한 트랜잭션으로 남긴다. targets: (device_id, name, kind).
    job_json은 작업 설정이다. API 키는 들어오지 않는다."""
    with closing(connect()) as conn, conn:
        cursor = conn.execute(
            "INSERT INTO runs (id, project_id, name, interval_sec, duration_sec, status, started_at, job)"
            " VALUES (?, ?, ?, ?, ?, 'running', ?, ?)",
            (run_id, project_id, name, interval_sec, duration_sec, started_at, job_json),
        )
        run_id = cursor.lastrowid
        for device_id, target_name, kind in targets:
            conn.execute(
                "INSERT INTO run_targets (run_id, device_id, name, kind, status) VALUES (?, ?, ?, ?, 'running')",
                (run_id, device_id, target_name, kind),
            )
    return run_id


def delete_run(run_id: int) -> None:
    with closing(connect()) as conn, conn:
        conn.execute("DELETE FROM runs WHERE id = ?", (run_id,))


def update_run(run_id: int, **fields) -> None:
    assignments = ", ".join(f"{column} = ?" for column in fields)
    with closing(connect()) as conn, conn:
        conn.execute(f"UPDATE runs SET {assignments} WHERE id = ?", (*fields.values(), run_id))


def update_run_started(run_id: int, started_at: str) -> None:
    update_run(run_id, started_at=started_at)


def set_idle_times(run_id: int, key: str, start: str, end: str | None = None) -> None:
    """작업 전후 유휴의 실제 시각을 작업 설정(runs.job)의 idle 안에 적는다. key는 before 또는 after."""
    with closing(connect()) as conn, conn:
        row = conn.execute("SELECT job FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None or row["job"] is None:
            raise ValueError("작업 설정이 없는 측정에는 유휴 시각을 쓸 수 없습니다.")
        job = json.loads(row["job"])
        idle = job.setdefault("idle", {})
        idle[key] = {"start": start} if end is None else {"start": start, "end": end}
        conn.execute("UPDATE runs SET job = ? WHERE id = ?", (json.dumps(job, ensure_ascii=False), run_id))


def update_target(run_id: int, target_name: str, **fields) -> None:
    """장비 기록을 고친다. fields의 키는 이 파일과 호출하는 쪽이 정한 열 이름만 쓴다."""
    fields = dict(fields)
    if "missing_metrics" in fields:
        fields["missing_metrics"] = json.dumps(fields["missing_metrics"], ensure_ascii=False)
    assignments = ", ".join(f"{column} = ?" for column in fields)
    with closing(connect()) as conn, conn:
        conn.execute(
            f"UPDATE run_targets SET {assignments} WHERE run_id = ? AND name = ?",
            (*fields.values(), run_id, target_name),
        )


def set_remote_info(run_id: int, target_name: str, remote: dict, clock_offset_sec: float) -> None:
    update_target(run_id, target_name, remote_info=json.dumps(remote), clock_offset_sec=clock_offset_sec)


def save_samples(run_id: int, pairs: list[tuple[str, Sample]]) -> None:
    """값을 한 트랜잭션으로 저장한다. 하나라도 실패하면 아무것도 저장되지 않는다."""
    rows = [(run_id, sample.time, name, sample.metric, sample.value) for name, sample in pairs]
    if not rows:
        return
    with closing(connect()) as conn, conn:
        conn.executemany(
            "INSERT INTO samples (run_id, time, target, metric, value) VALUES (?, ?, ?, ?, ?)", rows)


def save_answer_with_samples(run_id: int, row: dict, samples: list[tuple[str, Sample]]) -> None:
    """LLM 답변 한 개와 그 수치를 한 트랜잭션으로 남긴다. 하나라도 실패하면 아무것도 남지 않는다.
    metrics는 JSON 문자열이다."""
    metrics = json.dumps(row["metrics"], ensure_ascii=False) if row.get("metrics") is not None else None
    values = [(run_id, sample.time, name, sample.metric, sample.value) for name, sample in samples]
    with closing(connect()) as conn, conn:  # 블록이 끝나면 commit, 예외가 나면 rollback
        conn.execute(
            "INSERT INTO llm_answers (run_id, target, prompt_index, repeat_index, status, error, text, started_at, metrics)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, row["target"], row["prompt_index"], row["repeat_index"], row["status"], row["error"],
             row["text"], row["started_at"], metrics),
        )
        if values:
            conn.executemany(
                "INSERT INTO samples (run_id, time, target, metric, value) VALUES (?, ?, ?, ?, ?)", values)


class ValueWriter:
    """Windows와 자체 사용량의 값을 큐로 받아 1초 안팎으로 모아 저장한다.

    저장 스레드는 어떤 예외에도 죽지 않는다. 저장하지 못한 값의 장비는 on_failure로 알린다.
    """

    def __init__(self, run_id: int, on_failure: Callable[[set[str], str], None],
                 on_stored: Callable[[str, int], None]):
        self._run_id = run_id
        self._on_failure = on_failure
        self._on_stored = on_stored
        self._queue: queue.Queue = queue.Queue()
        self._thread = threading.Thread(target=self._loop, name="value-writer", daemon=True)
        self._conn = None
        self._started = False
        self._closed = False

    def start(self) -> None:
        self._started = True
        self._thread.start()

    def put(self, target_name: str, sample: Sample) -> None:
        self._queue.put((target_name, sample))

    def close(self) -> None:
        """남은 값을 모두 저장하고 끝난다. 여러 번 불러도 되고, 시작하지 않았으면 아무것도 하지 않는다."""
        if self._closed:
            return
        self._closed = True
        if self._started:
            self._queue.put(_STOP)
            self._thread.join()
        self._drop_connection()

    def _loop(self) -> None:
        while True:
            batch, stopping = self._collect()
            self._flush(batch)
            if stopping:
                break
        self._drop_connection()

    def _collect(self) -> tuple[list, bool]:
        batch: list = []
        until = time.monotonic() + FLUSH_SEC
        while True:
            left = until - time.monotonic()
            if left <= 0:
                return batch, False
            try:
                item = self._queue.get(timeout=left)
            except queue.Empty:
                return batch, False
            if item is _STOP:
                return batch, True
            batch.append(item)

    def _flush(self, batch: list) -> None:
        if not batch:
            return
        names = {name for name, _ in batch}
        try:
            if self._conn is None:
                self._conn = connect()
            rows = [(self._run_id, sample.time, name, sample.metric, sample.value) for name, sample in batch]
            with self._conn:
                self._conn.executemany(
                    "INSERT INTO samples (run_id, time, target, metric, value) VALUES (?, ?, ?, ?, ?)", rows)
        except Exception as error:
            self._drop_connection()
            self._report(lambda: self._on_failure(names, str(error)))
            return
        for name, count in Counter(name for name, _ in batch).items():
            self._report(lambda n=name, c=count: self._on_stored(n, c))

    def _report(self, call: Callable[[], None]) -> None:
        try:
            call()
        except Exception:
            pass  # 알림이 실패해도 저장 스레드는 계속 돈다

    def _drop_connection(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None
