"""측정 실행 관리: 시작(검증, 정리), 종료 요청, 조회, 종료 처리, 비정상 종료 복구."""

import json
import re
from datetime import datetime
import shutil
import threading
import time
from contextlib import closing
from pathlib import Path

from . import keepawake, load_results, run_store
from .config import data_dir
from .db import connect, now_text
from .jobs import load as load_job
from .jobs.llm import ModelConfig
from .llm_client import ModelSpec, is_external
from .schemas import LoadJobIn
from .rules import CONNECTED_KINDS, DEVICE_KINDS
from .run_active import (DEFAULT_DURATION_SEC, ActiveRun, Factories, FinishPending, RunError,
                         RunStarting)
from .run_store import SELF_TARGET

__all__ = ["RunManager", "RunError", "FinishPending", "RunStarting", "Factories", "get_run_info",
           "recover_interrupted"]
DIGITS = re.compile(r"[0-9]+")
SHUTDOWN_WAIT_SEC = 20.0


def _with_leftovers(error: RunError, leftovers: list[str]) -> RunError:
    if not leftovers:
        return error
    note = " 정리하지 못한 것: " + "; ".join(leftovers)
    if isinstance(error.detail, dict):
        detail = {**error.detail, "message": error.detail["message"] + note}
    else:
        detail = f"{error.detail}{note}"
    return RunError(error.status, detail)


class RunManager:
    def __init__(self, factories: Factories | None = None, *, clock=time.time,
                 watch_sec: float = 1.0, retry_sec: float = 30.0):
        self.factories = factories or Factories()
        self.clock = clock
        self.watch_sec = watch_sec
        self.retry_sec = retry_sec
        self._lock = threading.Lock()
        self._start_gate = threading.Lock()  # 시작 한 번이 끝날 때까지 잡는다(종료가 기다린다)
        self._active: dict[int, ActiveRun] = {}
        self._closed = False

    def get(self, run_id: int) -> ActiveRun | None:
        with self._lock:
            return self._active.get(run_id)

    def active_runs(self) -> list[ActiveRun]:
        with self._lock:
            return list(self._active.values())

    def _forget(self, run_id: int) -> None:
        with self._lock:
            self._active.pop(run_id, None)

    def start(self, project_id: int, body, series: dict | None = None) -> dict:
        with self._start_gate:
            if self._closed:
                raise RunError(503, "서버가 종료 중이라 새 측정을 시작할 수 없습니다.")
            return self._start(project_id, body, series)

    def _start(self, project_id: int, body, series: dict | None = None) -> dict:
        devices, passwords = self._check_request(project_id, body)
        device_names = [device["name"] for device in devices]
        models, llm_json = [], None
        if body.job is not None and body.job.type == "llm":
            models, llm_json = self._check_job(project_id, body.job)
        with self._lock:
            if self._active or self._db_has_running_run():
                raise RunError(409, "이미 진행 중인 측정이 있습니다.")
            run_id, run_dir = self._reserve_run_folder()
            try:
                job, job_json, job_targets = self._prepare_job(body.job, models, llm_json, run_dir, device_names)
                idle_on = body.idle_before_sec > 0 or body.idle_after_sec > 0
                if job_json is not None and (series is not None or idle_on):
                    # 차례로 잰 측정: 차례 번호, 순서, 첫 측정 번호를 작업 설정에 적는다(DB 판은 그대로)
                    # 유휴: 입력한 값을 적는다. 실제 시각은 기다린 뒤에 적는다(run_active)
                    marked = json.loads(job_json)
                    if series is not None:
                        marked["series"] = {"id": series["id"], "order": series["order"], "first": series.get("first") or run_id}
                    if idle_on:
                        marked["idle"] = {"before_sec": body.idle_before_sec, "after_sec": body.idle_after_sec}
                    job_json = json.dumps(marked, ensure_ascii=False)
            except RunError:
                shutil.rmtree(run_dir, ignore_errors=True)
                raise
            targets = ([(d["id"], d["name"], d["kind"]) for d in devices]
                       + [(None, name, kind) for name, kind in job_targets]
                       + [(None, SELF_TARGET, "self")])
            try:
                run_store.insert_run(
                    body.name, project_id, body.interval_sec, body.duration_sec, now_text(), targets,
                    run_id=run_id, job_json=job_json)
            except Exception as error:
                shutil.rmtree(run_dir, ignore_errors=True)  # 방금 만든 폴더만 지운다
                raise RunError(502, f"측정 기록을 만들지 못했습니다: {error}") from None
            run = ActiveRun(run_id, run_dir, self.factories, body.interval_sec, clock=self.clock,
                            watch_sec=self.watch_sec, retry_sec=self.retry_sec, on_done=self._forget)
            self._active[run_id] = run
        try:
            try:
                ordered = sorted(devices, key=lambda d: d["kind"] not in CONNECTED_KINDS)  # 접속하는 장비를 먼저 시작한다
                deferred = run.start(ordered, passwords, body.duration_sec, job=job,
                                     allow_missing=body.allow_missing_devices,
                                     idle_before_sec=body.idle_before_sec, idle_after_sec=body.idle_after_sec)
                if job is None and run.started_device_count() == 0:
                    # 잴 것이 없으면 측정을 만들지 않는다. 장비마다의 이유를 함께 알린다.
                    raise RunError(502, "측정을 시작하지 못했습니다. 연결된 장비가 없습니다.\n" + run.not_started_message())
                started_at = now_text()
                run_store.update_run_started(run_id, started_at)  # 시작 전 유휴 중이면 작업을 시작할 때 다시 적는다
            except RunError:
                raise
            except Exception as error:
                raise RunError(502, f"측정을 시작하지 못했습니다: {error}") from None
        except RunError as error:
            raise _with_leftovers(error, self._cleanup(run, run_id, run_dir)) from None
        if deferred:
            return get_run_info(run_id, self)  # 시작 전 유휴: 기다리지 않고 돌아간다. 감시 스레드가 작업을 시작한다
        run.begin(started_at, self.clock() + (body.duration_sec or DEFAULT_DURATION_SEC))
        return get_run_info(run_id, self)

    def _prepare_job(self, job_in, models, llm_json, run_dir: Path, device_names: list[str]):
        """작업을 준비한다. 돌려주는 값: (작업 시작 설정, DB에 남길 설정, [(대상 이름, 대상 종류)])."""
        if job_in is None:
            return None, None, []
        if isinstance(job_in, LoadJobIn):
            try:
                spec, job_json = load_job.prepare(job_in.tool, job_in.tool_path, job_in.script_path,
                                                  job_in.variables, job_in.target_name, run_dir, device_names,
                                                  visible=job_in.visible_variables,
                                                  simple=job_in.simple.model_dump() if job_in.simple else None)
            except load_job.LoadError as error:
                raise RunError(error.status, error.detail) from None
            return {"type": "load", "spec": spec}, job_json, [(spec.target, "load")]
        job = {"type": "llm", "models": models, "prompts": job_in.prompts, "repeat": job_in.repeat,
               "max_tokens": job_in.max_tokens, "temperature": job_in.temperature,
               "timeout_sec": job_in.timeout_sec}
        return job, llm_json, [(config.spec.name, "llm") for config in models]

    def _reserve_run_folder(self) -> tuple[int, Path]:
        """새 측정 번호를 정하고 그 폴더를 새로 만든다. 이미 있으면 다음 번호를 쓴다."""
        runs_dir = data_dir() / "runs"
        try:
            runs_dir.mkdir(parents=True, exist_ok=True)
            candidate = run_store.next_run_id(runs_dir)
            while True:
                path = runs_dir / str(candidate)
                try:
                    path.mkdir()
                    return candidate, path
                except FileExistsError:
                    candidate += 1
        except OSError as error:
            raise RunError(502, f"측정을 시작하지 못했습니다: 측정 폴더를 만들지 못했습니다: {error}") from None

    def _cleanup(self, run: ActiveRun, run_id: int, run_dir) -> list[str]:
        """시작 실패 뒤 정리. 한 단계가 실패해도 나머지를 모두 한다."""
        leftovers = run.abort()
        self._forget(run_id)
        try:
            run_store.delete_run(run_id)
        except Exception as error:
            leftovers.append(f"측정 기록을 지우지 못했습니다: {error}")
        try:
            if run_dir.exists():
                shutil.rmtree(run_dir)
        except OSError as error:
            leftovers.append(f"로그 폴더 {run_dir}를 지우지 못했습니다: {error}")
        return leftovers

    def stop(self, run_id: int, force: bool) -> str:
        active = self.get(run_id)
        if active is None:
            return "missing"
        return active.finish(force=force)

    def shutdown(self, wait_sec: float = SHUTDOWN_WAIT_SEC) -> None:
        """정상 종료: 새 측정을 막고, 진행 중인 측정을 force와 같은 방식으로 끝낸다.

        끝내지 못해도 서버 종료를 오래 붙잡지 않는다. 그 기록은 다음 시작 때 복구된다.
        """
        self._closed = True
        with self._start_gate:  # 시작 중이면 끝나거나 실패할 때까지 기다린다
            pass
        for run in self.active_runs():
            worker = threading.Thread(target=self._finish_quietly, args=(run,), daemon=True)
            worker.start()
            worker.join(wait_sec)
        keepawake.default.shutdown()  # 서버가 꺼지면 절전 막기를 반드시 되돌린다

    @staticmethod
    def _finish_quietly(run: ActiveRun) -> None:
        try:
            run.finish(force=True)
        except Exception:
            pass

    def _db_has_running_run(self) -> bool:
        with closing(connect()) as conn:
            return conn.execute("SELECT 1 FROM runs WHERE status = 'running' LIMIT 1").fetchone() is not None

    def _check_job(self, project_id: int, job) -> tuple[list[ModelConfig], str]:
        """LLM 작업을 검사하고 실행할 모델 설정과 DB에 남길 설정(JSON, API 키 없음)을 돌려준다.
        외부 서버는 allow_external이 없으면 질문을 하나도 보내기 전에 422로 거른다."""
        with closing(connect()) as conn:
            rows = {row["id"]: dict(row) for row in conn.execute(
                "SELECT * FROM llm_models WHERE project_id = ?", (project_id,))}
        for model_id in job.model_ids:
            if model_id not in rows:
                raise RunError(422, f"LLM 모델 {model_id}은(는) 이 프로젝트에 없습니다.")
        for key in job.api_keys:
            if int(key) not in job.model_ids:
                raise RunError(422, "선택하지 않은 모델의 API 키는 보낼 수 없습니다.")
        configs = []
        for model_id in job.model_ids:
            row = rows[model_id]
            key = job.api_keys.get(str(model_id))
            if row["needs_key"] and not key:
                raise RunError(422, f"모델 '{row['name']}'에는 API 키가 필요합니다.")
            if not row["needs_key"] and key:
                raise RunError(422, f"모델 '{row['name']}'에는 API 키를 보낼 수 없습니다.")
            spec = ModelSpec(row["name"], row["api"], row["base_url"], row["model"], is_external(row["base_url"]))
            configs.append(ModelConfig(spec=spec, api_key=key, model_id=model_id))
        if any(c.spec.external for c in configs) and not job.allow_external:
            raise RunError(422, "외부 서버로 질문을 보냅니다. 보내도 되는 내용인지 확인하세요.")
        job_json = json.dumps({
            "type": "llm",
            "model_ids": list(job.model_ids),
            "models": [{"id": c.model_id, "name": c.spec.name, "api": c.spec.api, "base_url": c.spec.base_url,
                        "model": c.spec.model, "external": c.spec.external} for c in configs],
            "prompts": job.prompts, "repeat": job.repeat, "max_tokens": job.max_tokens,
            "temperature": job.temperature, "timeout_sec": job.timeout_sec,
            "allow_external": job.allow_external,
        }, ensure_ascii=False)
        return configs, job_json

    def _check_request(self, project_id: int, body) -> tuple[list[dict], dict[int, str]]:
        with closing(connect()) as conn:
            if conn.execute("SELECT 1 FROM projects WHERE id = ?", (project_id,)).fetchone() is None:
                raise RunError(404, "프로젝트를 찾을 수 없습니다.")
            rows = {row["id"]: dict(row) for row in conn.execute(
                "SELECT * FROM devices WHERE project_id = ?", (project_id,))}
        selected = []
        for device_id in body.device_ids:
            if device_id not in rows:
                raise RunError(422, f"장비 {device_id}은(는) 이 프로젝트에 없습니다.")
            selected.append(rows[device_id])
        passwords: dict[int, str] = {}
        for key, value in (body.passwords or {}).items():
            if DIGITS.fullmatch(key) is None or int(key) not in body.device_ids:
                raise RunError(422, "선택하지 않은 장비의 비밀번호는 보낼 수 없습니다.")
            device = rows[int(key)]
            if device["kind"] not in CONNECTED_KINDS:
                raise RunError(422, "이 PC에는 비밀번호를 보낼 수 없습니다.")
            passwords[int(key)] = value
        # 비밀번호가 필요한 장비에 비밀번호가 없어도 막지 않는다. 그 장비는 '연결 안 됨'으로 측정한다.
        if body.passwords is not None:
            body.passwords.clear()  # 요청 객체에서도 비밀번호 참조를 없앤다
        return selected, passwords


def interruption(conn, run) -> dict:
    """멈춘 측정이면 {"interrupted": True, "until_sec": 마지막 값까지의 초}. 아니면 interrupted가 False다.
    마지막 값은 장비 값과 부하 값을 모두 본다(저장된 값만). 값이 없으면 until_sec는 None이다."""
    if run["status"] != "failed":
        return {"interrupted": False, "until_sec": None}
    errors = [row[0] for row in conn.execute("SELECT error FROM run_targets WHERE run_id = ?", (run["id"],))]
    if not any(error and INTERRUPTED_TEXT in error for error in errors):
        return {"interrupted": False, "until_sec": None}
    last = conn.execute("SELECT MAX(time) FROM samples WHERE run_id = ?", (run["id"],)).fetchone()[0]
    until = None
    if last and run["started_at"]:
        fmt = "%Y-%m-%d %H:%M:%S"
        until = max(0, round((datetime.strptime(last, fmt) - datetime.strptime(run["started_at"], fmt)).total_seconds()))
    return {"interrupted": True, "until_sec": until}


def _interrupted(targets: list[dict]) -> bool:
    return any(t["error"] and INTERRUPTED_TEXT in t["error"] for t in targets)


_PARTIAL_LOCK = threading.Lock()  # 같은 측정을 두 요청이 동시에 읽지 않게 한다
_PARTIAL_TRIED: set[int] = set()  # 이 서버가 한 번 시도한 측정(성공이든 실패든 다시 읽지 않는다)


def _recover_partial(run_id: int, info: dict) -> dict | None:
    """멈춘 측정의 결과 파일을 한 번만 읽어 job_result에 저장한다. 읽지 못하면 None이고, 다시 읽지 않는다."""
    job = info.get("job") or {}
    if job.get("type") != "load":
        return None
    with _PARTIAL_LOCK:
        if run_id in _PARTIAL_TRIED:
            return None
        _PARTIAL_TRIED.add(run_id)
        path = data_dir() / "runs" / str(run_id) / "result.csv"
        result = load_results.read_partial_result(job.get("tool", "k6"), path)
        if result is None:
            return None
        with closing(connect()) as conn, conn:
            conn.execute("UPDATE runs SET job_result = ? WHERE id = ? AND job_result IS NULL",
                         (json.dumps(result, ensure_ascii=False), run_id))
        return result


def _interruption_fields(conn, info: dict) -> dict:
    state = interruption(conn, info)
    return {"interrupted": state["interrupted"], "interrupted_until_sec": state["until_sec"]}


def get_run_info(run_id: int, manager: RunManager | None = None) -> dict:
    """측정 정보. 진행 중이면 장비 상태와 종료 상태는 메모리 기준이다."""
    with closing(connect()) as conn:
        row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise RunError(404, "측정을 찾을 수 없습니다.")
        targets = [dict(t) for t in conn.execute(
            "SELECT name, device_id, kind, status, error, log_file, missing_metrics, clock_offset_sec, start_result"
            " FROM run_targets WHERE run_id = ? ORDER BY rowid", (run_id,))]
    info = dict(row)
    # 시작하지 못한 장비 수. 자체 사용량과 작업은 세지 않는다.
    info["not_started_devices"] = sum(1 for t in targets
                                      if t["kind"] in DEVICE_KINDS and t["start_result"] is not None)
    info["job"] = json.loads(info["job"]) if info.get("job") else None  # 작업 설정(객체). API 키는 없다
    info["job_result"] = json.loads(info["job_result"]) if info.get("job_result") else None  # 부하 전체 결과
    if info["job_result"] is None and info.get("status") == "failed" and _interrupted(targets):
        info["job_result"] = _recover_partial(run_id, info)  # 멈춘 측정: 결과 파일을 한 번만 읽어 저장한다
    with closing(connect()) as conn:
        info.update(_interruption_fields(conn, info))
    info["stopping"] = False
    info["last_error"] = None
    info["idle_stage"] = None  # 지금 기다리는 유휴: {"phase": "before"|"after", "remaining_sec": N}(진행 중일 때만)
    active = manager.get(run_id) if manager else None
    view = active.snapshot() if active else None
    if view:
        info["stopping"] = view["stopping"]
        info["last_error"] = view["last_error"]
        info["idle_stage"] = view["idle"]
    for item in targets:
        item["missing_metrics"] = json.loads(item["missing_metrics"])
        if view and item["name"] in view["targets"]:
            mem = view["targets"][item["name"]]
            item["status"], item["error"] = mem["status"], mem["error"]
            item["missing_metrics"] = mem["missing_metrics"] or item["missing_metrics"]
    info["targets"] = targets
    return info


def _remove_scratch_scenario(run_id: int, job_text: str | None) -> None:
    """측정 중에 꺼져서 남은 본문 시나리오(.jmx)를 지운다.
    주소 방식(simple)의 JMeter 측정이 body_kind와 함께 만든 파일만 해당한다. 사용자의 시나리오 파일은 건드리지 않는다."""
    try:
        job = json.loads(job_text) if job_text else {}
    except ValueError:
        return
    if not isinstance(job, dict) or job.get("type") != "load" or job.get("tool") != "jmeter":
        return
    simple = job.get("simple")
    if job.get("script_path") is not None or not isinstance(simple, dict) or simple.get("body_kind") is None:
        return
    try:
        (data_dir() / "runs" / str(run_id) / "scenario.jmx").unlink()
    except OSError:
        pass  # 없으면 그대로 둔다


# 비정상 종료로 멈춘 측정의 장비 문장. 화면과 복구 판단이 이 상수를 함께 쓴다(문구를 바꾸면 여기만 고친다).
INTERRUPTED_TEXT = "perfmanager가 비정상 종료되어 측정이 중단되었습니다."


def recover_interrupted() -> int:
    """비정상 종료로 진행 중으로 남은 측정을 failed로 바꾼다. 이미 끝난 장비는 바꾸지 않는다."""
    with closing(connect()) as conn, conn:
        runs = conn.execute("SELECT id, started_at, job FROM runs WHERE status = 'running'").fetchall()
        for run in runs:
            _remove_scratch_scenario(run["id"], run["job"])
            last = conn.execute("SELECT MAX(time) FROM samples WHERE run_id = ?", (run["id"],)).fetchone()[0]
            for target in conn.execute(
                    "SELECT name, status, remote_info FROM run_targets WHERE run_id = ?", (run["id"],)).fetchall():
                if target["status"] != "running":
                    continue
                message = INTERRUPTED_TEXT
                if target["remote_info"]:
                    remote = json.loads(target["remote_info"])
                    message += f" 서버의 PID {remote.get('pid')}, 로그 {remote.get('path')}를 직접 정리하세요."
                conn.execute("UPDATE run_targets SET status = 'failed', error = ? WHERE run_id = ? AND name = ?",
                             (message, run["id"], target["name"]))
            conn.execute("UPDATE runs SET status = 'failed', ended_at = ? WHERE id = ?",
                         (last or run["started_at"], run["id"]))
    return len(runs)
