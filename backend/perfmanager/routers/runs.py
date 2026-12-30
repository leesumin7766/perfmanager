import json
import re
from contextlib import closing

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from .. import export
from ..config import data_dir
from ..db import Conn, connect
from ..run_active import FinishPending, RunError, RunStarting
from ..rules import DEVICE_KINDS, placeholders
from ..runs import RunManager, get_run_info
from ..schemas import Id, RunCreate, RunRename, RunStop
from ..stats import build_stats, parse_time
from .. import run_store

router = APIRouter(prefix="/api")


def get_manager(request: Request) -> RunManager:
    return request.app.state.runs


@router.post("/projects/{project_id}/runs", status_code=201)
def create_run(project_id: Id, body: RunCreate, request: Request, runs: RunManager = Depends(get_manager)):
    if request.app.state.series.busy():
        raise HTTPException(409, "차례로 재는 중이라 다른 측정을 시작할 수 없습니다. 차례가 끝나거나 멈춘 뒤에 시작하세요.")
    try:
        return runs.start(project_id, body)
    except RunError as error:
        raise HTTPException(error.status, error.detail) from None


@router.get("/projects/{project_id}/runs")
def list_runs(project_id: Id, conn: Conn):
    if conn.execute("SELECT 1 FROM projects WHERE id = ?", (project_id,)).fetchone() is None:
        raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
    # has_devices: 장비 지표(장비 종류)가 있는 측정인지. 비교 가능 여부는 이 값으로만 정한다.
    # 종류 목록은 rules.DEVICE_KINDS를 쓴다. 값은 ? 매개변수로 넣는다.
    marks = placeholders(DEVICE_KINDS)
    rows = conn.execute(
        "SELECT id, name, status, interval_sec, duration_sec, started_at, ended_at,"
        " json_extract(job, '$.type') AS job_type,"
        " json_extract(job, '$.series.first') AS series_first,"
        f" EXISTS (SELECT 1 FROM run_targets t WHERE t.run_id = runs.id AND t.kind IN ({marks}))"
        " AS has_devices,"
        f" (SELECT COUNT(*) FROM run_targets t WHERE t.run_id = runs.id AND t.kind IN ({marks})"
        " AND t.start_result IS NOT NULL) AS not_started_devices"
        " FROM runs WHERE project_id = ? ORDER BY id DESC",
        (*DEVICE_KINDS, *DEVICE_KINDS, project_id))
    return [{**dict(row), "has_devices": bool(row["has_devices"])} for row in rows]


@router.get("/runs/active")
def get_active_run(runs: RunManager = Depends(get_manager)):
    """진행 중인 측정 정보. 없으면 null이다. /runs/{run_id}보다 먼저 등록해야 한다."""
    with closing(connect()) as conn:
        row = conn.execute("SELECT id FROM runs WHERE status = 'running' ORDER BY id DESC LIMIT 1").fetchone()
    return get_run_info(row["id"], runs) if row else None


@router.get("/runs/{run_id}")
def get_run(run_id: Id, runs: RunManager = Depends(get_manager)):
    try:
        return get_run_info(run_id, runs)
    except RunError as error:
        raise HTTPException(error.status, error.detail) from None


RUNNING_DELETE_MESSAGE = "진행 중인 측정은 지울 수 없습니다. 먼저 종료하세요."


@router.patch("/runs/{run_id}")
def rename_run(run_id: Id, body: RunRename, runs: RunManager = Depends(get_manager)):
    """측정 이름을 바꾼다. 진행 중에도 된다. 없으면 404다."""
    with closing(connect()) as conn, conn:
        cursor = conn.execute("UPDATE runs SET name = ? WHERE id = ?", (body.name, run_id))
    if cursor.rowcount == 0:
        raise HTTPException(404, "측정을 찾을 수 없습니다.")
    return get_run_info(run_id, runs)


@router.delete("/runs/{run_id}")
def delete_run(run_id: Id, runs: RunManager = Depends(get_manager)):
    """측정을 지운다. DB를 먼저 한 트랜잭션으로 지우고, 폴더는 측정 번호 폴더만 지운다.
    폴더를 못 지우면 204 대신 200과 이유를 돌려준다(기록은 이미 지워졌다)."""
    if runs.get(run_id) is not None:
        raise HTTPException(409, RUNNING_DELETE_MESSAGE)
    with closing(connect()) as conn:
        row = conn.execute("SELECT status FROM runs WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "측정을 찾을 수 없습니다.")
    if row["status"] == "running":
        raise HTTPException(409, RUNNING_DELETE_MESSAGE)
    run_store.delete_run_rows(run_id)
    reason = run_store.remove_run_folder(run_id, data_dir() / "runs")
    if reason is None:
        return Response(status_code=204)
    return {"deleted": True, "folder_kept": reason}


@router.post("/runs/{run_id}/stop")
def stop_run(run_id: Id, request: Request, body: RunStop | None = None, runs: RunManager = Depends(get_manager)):
    series = request.app.state.series
    marked = series.mark_user_stop(run_id)  # 차례 중이면 남은 차례는 하지 않는다(종료 전에 표시한다)
    try:
        return _stop(run_id, body, runs, request)
    except BaseException:
        series.unmark_user_stop(run_id, marked)  # 끝내지 못했으면 표시를 되돌린다
        raise


def _stop(run_id: int, body, runs: RunManager, request: Request):
    try:
        result = runs.stop(run_id, body.force if body else False)
    except RunStarting:
        raise HTTPException(409, "측정을 시작하는 중입니다. 시작이 끝난 뒤 다시 시도하세요.") from None
    except FinishPending as error:
        raise HTTPException(502, str(error)) from None
    if result == "missing":
        with closing(connect()) as conn:
            exists = conn.execute("SELECT 1 FROM runs WHERE id = ?", (run_id,)).fetchone()
        if exists is None:
            raise HTTPException(404, "측정을 찾을 수 없습니다.")
        raise HTTPException(409, "이미 끝난 측정입니다.")
    return get_run_info(run_id, runs)


_AFTER_FORMAT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}")


def _run_or_404(conn, run_id: int):
    row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "측정을 찾을 수 없습니다.")
    return row


@router.get("/runs/{run_id}/answers")
def list_answers(run_id: Id, conn: Conn):
    """LLM 답변 목록. 질문 번호, 반복, 모델 순서(측정을 시작할 때의 순서)로 정렬한다. LLM이 아니면 빈 목록이다."""
    _run_or_404(conn, run_id)
    rows = conn.execute(
        "SELECT a.target, a.prompt_index, a.repeat_index, a.status, a.error, a.text, a.started_at, a.metrics"
        " FROM llm_answers a LEFT JOIN run_targets t ON t.run_id = a.run_id AND t.name = a.target"
        " WHERE a.run_id = ? ORDER BY a.prompt_index, a.repeat_index, t.rowid, a.target", (run_id,))
    return [{**dict(row), "metrics": json.loads(row["metrics"]) if row["metrics"] else None} for row in rows]


@router.get("/runs/{run_id}/samples")
def get_samples(run_id: Id, conn: Conn, target: str = Query(...), metric: str = Query(...),
                after: str | None = None):
    _run_or_404(conn, run_id)
    if after is not None:
        try:
            if _AFTER_FORMAT.fullmatch(after) is None:
                raise ValueError(after)
            parse_time(after)
        except ValueError:
            raise HTTPException(422, "after는 YYYY-MM-DD HH:MM:SS 형식이어야 합니다.") from None
    if conn.execute("SELECT 1 FROM run_targets WHERE run_id = ? AND name = ?", (run_id, target)).fetchone() is None:
        raise HTTPException(404, "이 측정에 없는 대상입니다.")
    sql = "SELECT time, value FROM samples WHERE run_id = ? AND target = ? AND metric = ?"
    args: list = [run_id, target, metric]
    if after is not None:
        sql += " AND time > ?"
        args.append(after)
    sql += " ORDER BY time, rowid"
    rows = conn.execute(sql, args).fetchall()
    return {"target": target, "metric": metric,
            "samples": [{"time": row["time"], "value": row["value"]} for row in rows]}


@router.get("/runs/{run_id}/stats")
def get_stats(run_id: Id, conn: Conn, runs: RunManager = Depends(get_manager)):
    run = _run_or_404(conn, run_id)
    return stats_of(conn, run, runs)


def stats_of(conn, run, runs: RunManager) -> dict:
    """측정 한 건의 통계. 저장된 값만 읽는다. 차례 결과 표도 이 함수를 쓴다."""
    run_id = run["id"]
    # 시작하지 못한 장비(연결 안 됨, 시작하지 못함)는 그래프와 요약을 만들지 않는다
    rows = conn.execute("SELECT name, kind FROM run_targets WHERE run_id = ? AND start_result IS NULL"
                        " ORDER BY rowid", (run_id,)).fetchall()
    names = [row["name"] for row in rows]
    no_gap = frozenset(row["name"] for row in rows if row["kind"] == "llm")
    # 부하 대상은 측정 간격과 관계없이 1초 기준으로 공백을 본다
    intervals = {row["name"]: 1 for row in rows if row["kind"] == "load"}
    job_targets = frozenset(row["name"] for row in rows if row["kind"] in ("load", "llm"))
    samples = [(row["target"], row["metric"], row["time"], row["value"]) for row in conn.execute(
        "SELECT target, metric, time, value FROM samples WHERE run_id = ?", (run_id,))]
    active = runs.get(run_id)
    running = run["status"] == "running"  # 진행 중이면 아직 없는 값을 공백으로 세지 않는다
    return build_stats(run_id, run["interval_sec"], run["started_at"], run["ended_at"], running, names, samples,
                       no_gap_targets=no_gap, interval_overrides=intervals, job_targets=job_targets)


@router.get("/runs/{run_id}/export")
def export_run(run_id: Id, split: str | None = None):
    """끝난 측정을 엑셀로 내려준다. 파일 이름은 프로젝트_측정_시작시각.xlsx다.
    split=device이면 장비마다 엑셀 파일을 담은 zip(이름은 .zip)이다. split이 없으면 한 파일이다."""
    if split is not None and split not in export.SPLIT_VALUES:
        raise HTTPException(422, "split은 device만 쓸 수 있습니다. 한 파일로 받으려면 split을 빼세요.")
    try:
        if split == "device":
            content, filename = export.build_split(run_id)
            media_type = "application/zip"
        else:
            content, filename = export.build_workbook(run_id)
            media_type = export.EXPORT_MIME
    except export.ExportError as error:
        raise HTTPException(error.status, error.detail) from None
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": export.content_disposition(filename)},
    )
