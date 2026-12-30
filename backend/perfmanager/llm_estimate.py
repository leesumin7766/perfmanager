"""예상 시간(사이클 36): 같은 모델(등록 번호 기준)이 이 프로젝트에서 답을 마친 요청의 평균 시간을 DB에서 읽는다.
LLM 작업은 요청을 차례로 보낸다(반복 → 질문 → 모델 순서). 그래서 예상 시간은 모델마다 (질문 수 × 반복 × 평균)을 더한 값이다.
지난 값이 없는 모델이 하나라도 있으면 None을 돌려주고, 화면은 시간을 보이지 않는다. 실패한 요청은 평균에 넣지 않는다."""

import json


def _average_seconds(conn, project_id: int, model_id: int, name: str) -> float | None:
    run_ids = []
    for row in conn.execute("SELECT id, job FROM runs WHERE project_id = ? AND job IS NOT NULL", (project_id,)):
        try:
            job = json.loads(row["job"])
        except (TypeError, ValueError):
            continue
        if isinstance(job, dict) and job.get("type") == "llm" and model_id in job.get("model_ids", []):
            run_ids.append(row["id"])
    values = []
    for run_id in run_ids:
        for row in conn.execute(
                "SELECT metrics FROM llm_answers WHERE run_id = ? AND target = ? AND status = 'completed'", (run_id, name)):
            try:
                metrics = json.loads(row["metrics"]) if row["metrics"] else {}
            except (TypeError, ValueError):
                continue
            seconds = metrics.get("llm_total_sec")
            if isinstance(seconds, (int, float)) and seconds >= 0:
                values.append(float(seconds))
    return sum(values) / len(values) if values else None


def estimate_seconds(conn, project_id: int, model_ids: list[int], prompts: int, repeat: int) -> float | None:
    names = {row["id"]: row["name"] for row in conn.execute(
        "SELECT id, name FROM llm_models WHERE project_id = ?", (project_id,))}
    total = 0.0
    for model_id in model_ids:
        if model_id not in names:
            return None
        average = _average_seconds(conn, project_id, model_id, names[model_id])
        if average is None:
            return None  # 지난 값이 없는 모델이 있으면 시간을 보이지 않는다
        total += prompts * repeat * average
    return round(total, 1)
