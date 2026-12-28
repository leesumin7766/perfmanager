"""AI가 준비한 설정안(perfmanager-plan-1): 읽기, 검사, 적용, 준비된 측정.

검사는 schemas.py의 모델을 그대로 쓴다(DeviceCreate, LlmModelCreate, ProjectCreate, LlmJobIn, LoadJobIn, RunCreate).
검사 함수는 아무것도 바꾸지 않는다. 적용은 같은 검사를 다시 하고 한 트랜잭션으로 쓴다.
오류 문장에는 입력값을 넣지 않는다. 위치(예: devices[1].host)와 규칙 문장만 쓴다.
"""

import json
import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from .db import now_text
from .llm_client import is_external
from .rules import involves_windows, name_taken
from .routers.devices import device_busy
from .schemas import (
    DeviceCreate,
    LlmJobIn,
    LlmModelCreate,
    LoadJobIn,
    ProjectCreate,
    RunCreate,
    korean_errors,
)

FORMAT = "perfmanager-plan-1"
TEXT_LIMIT = 200_000
DEVICE_LIMIT = 50
LINK_LIMIT = 200
MODEL_LIMIT = 20
TOP_KEYS = {"format", "project", "devices", "links", "llm_models", "run"}
RUN_KEYS = {"name", "devices", "interval_sec", "duration_sec", "job"}
LLM_JOB_KEYS = {"type", "models", "prompts", "repeat", "max_tokens", "temperature", "timeout_sec"}
LOAD_JOB_KEYS = {"type", "tool", "tool_path", "script_path", "target_name", "variables", "visible_variables"}
CONNECTION_KEYS = ("host", "port", "username", "key_path")

# 비밀로 보이는 칸. 이름이 나오면 값은 읽지도 저장하지도 않고 거부한다.
SECRET_KEYS = {
    "password", "passwords", "passphrase", "pwd", "api_key", "api_keys", "apikey",
    "secret", "secrets", "token", "tokens", "private_key", "key_content", "ssh_key",
}
SECRET_MESSAGE = "비밀번호와 API 키는 설정안에 넣을 수 없습니다. 시작할 때 화면에 직접 입력하세요."
EXTRA_MESSAGE = "허용하지 않는 항목입니다."


@dataclass
class PlanDoc:
    """검사를 통과한 설정안. 이름으로 적힌 그대로다(번호는 적용할 때 정한다)."""
    project_id: int | None = None
    project: dict | None = None  # ProjectCreate 결과(이름, 기간)
    devices: list[dict] = field(default_factory=list)  # DeviceCreate 결과 + "sent"(보낸 칸 이름)
    links: list[tuple[str, str]] = field(default_factory=list)
    models: list[dict] = field(default_factory=list)  # LlmModelCreate 결과
    run: dict | None = None  # {"name", "devices": [이름], "interval_sec", "duration_sec", "job"(이름 기준)}


@dataclass
class Result:
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    changes: list[dict] = field(default_factory=list)
    project: dict = field(default_factory=lambda: {"id": None, "name": None, "is_new": True})
    run: dict | None = None
    ops: dict | None = None  # 적용할 내용(검사를 통과했을 때만)


# ---------- 읽기 ----------

def _path(prefix: str, loc: tuple) -> str:
    text = prefix
    for part in loc:
        if isinstance(part, int):
            text += f"[{part}]"
        else:
            text += f".{part}" if text else str(part)
    return text or "설정안"


def _from_pydantic(prefix: str, exc: ValidationError) -> list[str]:
    out = []
    for loc, message, kind in korean_errors(exc.errors()):
        if kind == "extra_forbidden" and loc and str(loc[-1]).lower() in SECRET_KEYS:
            continue  # 비밀 칸은 따로 알린다
        out.append(f"{_path(prefix, loc)}: {message}")
    return out


def _scan_secrets(value: Any, path: str, errors: list[str]) -> None:
    """비밀로 보이는 칸을 찾는다. 값은 보지도, 적지도 않는다. 변수 목록(variables)의 이름은 자료로 본다."""
    if isinstance(value, dict):
        for key, item in value.items():
            here = f"{path}.{key}" if path else str(key)
            if str(key).lower() in SECRET_KEYS:
                errors.append(f"{here}: {SECRET_MESSAGE}")
            elif key != "variables":
                _scan_secrets(item, here, errors)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _scan_secrets(item, f"{path}[{index}]", errors)


FENCE = re.compile(r"^```[^\n]*\n(.*?)^```[ \t]*$", re.DOTALL | re.MULTILINE)


def _has_broken_text(value: Any) -> bool:
    """짝 없는 대리 문자(예: JSON의 \\ud800)가 있는지. 응답과 DB에 쓸 수 없는 글자다."""
    if isinstance(value, str):
        return any("\ud800" <= ch <= "\udfff" for ch in value)
    if isinstance(value, dict):
        return any(_has_broken_text(k) or _has_broken_text(v) for k, v in value.items())
    if isinstance(value, list):
        return any(_has_broken_text(item) for item in value)
    return False


def read_text(text: Any) -> tuple[dict | None, list[str]]:
    """본문을 읽는다. 앞뒤의 설명과 BOM은 버린다. ```가 한 벌이면 그 안만 읽고, 두 벌 이상이면 하나만 넣으라고 한다.
    JSON 오류의 줄과 칸은 붙여 넣은 글 전체 기준이다. 본문 조각은 넣지 않는다."""
    if not isinstance(text, str):
        return None, ["text: 설정안 글을 글자로 보내세요."]
    if len(text) > TEXT_LIMIT:
        return None, [f"설정안: {TEXT_LIMIT}자까지 받을 수 있습니다."]
    body = text.lstrip("\ufeff")
    if any("\ud800" <= ch <= "\udfff" for ch in body):
        return None, ["설정안: 글자가 깨져 있습니다(짝 없는 글자). 다시 복사해서 넣으세요."]
    blocks = list(FENCE.finditer(body))
    if len(blocks) >= 2:
        return None, ["설정안 표시(```)가 두 개 이상입니다. 설정안 하나만 넣으세요."]
    start, end_at = (blocks[0].start(1), blocks[0].end(1)) if blocks else (0, len(body))
    source = body[start:end_at]
    try:
        data = json.loads(source)
    except json.JSONDecodeError as error:
        position = start + error.pos
        line = body.count("\n", 0, position) + 1
        column = position - (body.rfind("\n", 0, position) + 1) + 1
        return None, [f"JSON 문법이 틀렸습니다. {line}줄 {column}칸 근처를 확인하세요."]
    except RecursionError:
        return None, ["설정안이 너무 깊게 중첩되어 있습니다."]
    except ValueError:
        return None, ["설정안의 숫자가 너무 깁니다."]
    if not isinstance(data, dict):
        return None, ["설정안: 객체({})여야 합니다."]
    return data, []


# ---------- 검사(읽기 전용 부분) ----------

def parse_doc(data: dict) -> tuple[PlanDoc, list[str]]:
    errors: list[str] = []
    _scan_secrets(data, "", errors)
    if _has_broken_text(data):
        # 이 글자는 DB에 쓸 수 없다. 더 읽지 않고 이것만 알린다.
        return PlanDoc(), ["설정안: 글자가 깨져 있습니다(짝 없는 글자). 다시 복사해서 넣으세요."]
    doc = PlanDoc()

    if data.get("format") != FORMAT:
        errors.append(f"format: 지원하는 형식은 {FORMAT}입니다.")
    for key in data:
        if key not in TOP_KEYS and key.lower() not in SECRET_KEYS:
            errors.append(f"{key}: {EXTRA_MESSAGE}")

    project = data.get("project")
    if not isinstance(project, dict):
        errors.append("project: 프로젝트를 적으세요. {\"id\": 번호} 또는 이름이 있는 항목입니다.")
    elif set(project) == {"id"} and isinstance(project["id"], int) and not isinstance(project["id"], bool):
        if 1 <= project["id"] <= 2**63 - 1:
            doc.project_id = project["id"]
        else:
            errors.append("project.id: 번호가 올바르지 않습니다.")
    else:
        try:
            doc.project = ProjectCreate.model_validate(project).model_dump()
        except ValidationError as exc:
            errors.extend(_from_pydantic("project", exc))

    parsed_devices = []
    for index, raw in enumerate(_raw_list(data, "devices", DEVICE_LIMIT, errors)):
        if not isinstance(raw, dict):
            errors.append(f"devices[{index}]: 장비는 객체({{}})여야 합니다.")
            continue
        try:
            model = DeviceCreate.model_validate(raw).model_dump()
        except ValidationError as exc:
            errors.extend(_from_pydantic(f"devices[{index}]", exc))
            continue
        model["sent"] = {key for key in CONNECTION_KEYS if key in raw}
        model["is_vm_sent"] = "is_vm" in raw
        parsed_devices.append(model)
    doc.devices = parsed_devices

    doc.links = []
    for index, raw in enumerate(_raw_list(data, "links", LINK_LIMIT, errors)):
        if (not isinstance(raw, list) or len(raw) != 2
                or not all(isinstance(name, str) and name.strip() for name in raw)):
            errors.append(f"links[{index}]: 장비 두 개의 이름을 [\"이름\", \"이름\"] 형식으로 적으세요.")
            continue
        doc.links.append((raw[0].strip(), raw[1].strip()))

    doc.models = []
    for index, raw in enumerate(_raw_list(data, "llm_models", MODEL_LIMIT, errors)):
        if not isinstance(raw, dict):
            errors.append(f"llm_models[{index}]: 모델은 객체({{}})여야 합니다.")
            continue
        try:
            doc.models.append(LlmModelCreate.model_validate(raw).model_dump())
        except ValidationError as exc:
            errors.extend(_from_pydantic(f"llm_models[{index}]", exc))

    if "run" in data and data["run"] is not None:
        doc.run = _parse_run(data["run"], errors)

    return doc, errors


def _raw_list(data: dict, key: str, limit: int, errors: list[str]) -> list:
    value = data.get(key, [])
    if value is None:
        return []
    if not isinstance(value, list):
        errors.append(f"{key}: 목록([])으로 적으세요.")
        return []
    if len(value) > limit:
        errors.append(f"{key}: {limit}개까지 적을 수 있습니다.")
        return value[:limit]
    return value


def _parse_run(raw: Any, errors: list[str]) -> dict | None:
    if not isinstance(raw, dict):
        errors.append("run: 측정은 객체({})여야 합니다.")
        return None
    for key in raw:
        if key not in RUN_KEYS and key.lower() not in SECRET_KEYS:
            errors.append(f"run.{key}: {EXTRA_MESSAGE}")
    devices = raw.get("devices", [])
    if not isinstance(devices, list) or not all(isinstance(name, str) and name.strip() for name in devices):
        errors.append("run.devices: 장비 이름의 목록([\"이름\"])으로 적으세요.")
        devices = []
    names = [name.strip() for name in devices]
    if len(set(names)) != len(names):
        errors.append("run.devices: 같은 장비를 두 번 고를 수 없습니다.")

    job_raw = raw.get("job")
    job = None
    placeholder_job = None
    if job_raw is not None:
        job, placeholder_job = _parse_job(job_raw, errors)

    # RunCreate의 규칙(장비나 작업 하나, 측정 시간과 간격)을 그대로 쓴다. 장비 번호는 자리표시다.
    probe = {
        "name": raw.get("name", ""),
        "device_ids": list(range(1, len(names) + 1)),
        "interval_sec": raw.get("interval_sec", 1),
        "duration_sec": raw.get("duration_sec"),
        "job": placeholder_job,
    }
    try:
        RunCreate.model_validate(probe)
    except ValidationError as exc:
        errors.extend(_from_pydantic("run", exc))
    if not names and job is None:
        return None
    return {
        "name": str(raw.get("name", "")).strip(),
        "devices": names,
        "interval_sec": raw.get("interval_sec", 1),
        "duration_sec": raw.get("duration_sec"),
        "job": job,
    }


def _parse_job(raw: Any, errors: list[str]) -> tuple[dict | None, dict | None]:
    if not isinstance(raw, dict):
        errors.append("run.job: 작업은 객체({})여야 합니다.")
        return None, None
    kind = raw.get("type")
    if kind == "llm":
        for key in raw:
            if key not in LLM_JOB_KEYS and key.lower() not in SECRET_KEYS:
                errors.append(f"run.job.{key}: {EXTRA_MESSAGE}")
        models = raw.get("models", [])
        if not isinstance(models, list) or not all(isinstance(name, str) and name.strip() for name in models):
            errors.append("run.job.models: 모델 이름의 목록([\"이름\"])으로 적으세요.")
            models = []
        names = [name.strip() for name in models]
        if len(set(names)) != len(names):
            errors.append("run.job.models: 같은 모델을 두 번 고를 수 없습니다.")
        # LlmJobIn의 규칙(질문, 반복, 온도, 시간 제한)을 그대로 쓴다. 모델 번호는 자리표시다.
        probe = {key: raw[key] for key in ("prompts", "repeat", "max_tokens", "temperature", "timeout_sec") if key in raw}
        probe.update({"type": "llm", "model_ids": list(range(1, len(names) + 1)) or [1]})
        if not names:
            errors.append("run.job.models: 모델을 하나 이상 고르세요.")
        try:
            checked = LlmJobIn.model_validate(probe).model_dump(exclude={"type", "model_ids", "allow_external", "api_keys"})
        except ValidationError as exc:
            errors.extend(_from_pydantic("run.job", exc))
            return None, None
        job = {"type": "llm", "models": names, **checked}
        return job, probe
    if kind == "load":
        for key in raw:
            if key not in LOAD_JOB_KEYS and key.lower() not in SECRET_KEYS:
                errors.append(f"run.job.{key}: {EXTRA_MESSAGE}")
        variables = raw.get("variables", {})
        visible = raw.get("visible_variables", [])
        if not isinstance(variables, dict) or not isinstance(visible, list):
            errors.append("run.job: variables는 객체({}), visible_variables는 목록([])으로 적으세요.")
            return None, None
        probe_vars: dict[str, str] = {}
        for name, value in variables.items():
            if name in visible:
                if value is None:
                    errors.append(f"run.job.variables.{name}: 보이기로 한 변수는 값을 적어야 합니다.")
                    value = ""
                elif not isinstance(value, str):
                    errors.append(f"run.job.variables.{name}: 글자로 적으세요. 예: \"10\"")
                    value = ""
                probe_vars[name] = value
            else:
                if value is not None:
                    errors.append(f"run.job.variables.{name}: 가리는 변수의 값은 설정안에 적을 수 없습니다. 시작할 때 입력하세요.")
                probe_vars[name] = ""  # 값은 시작할 때 받는다(null)
        probe = {
            "type": "load",
            "tool": raw.get("tool"),
            "tool_path": raw.get("tool_path"),
            "script_path": raw.get("script_path"),
            "target_name": raw.get("target_name"),
            "variables": probe_vars,
            "visible_variables": visible,
        }
        try:
            checked = LoadJobIn.model_validate(probe)
        except ValidationError as exc:
            errors.extend(_from_pydantic("run.job", exc))
            return None, None
        job = {
            "type": "load",
            "tool": checked.tool,
            "tool_path": checked.tool_path,
            "script_path": checked.script_path,
            "target_name": checked.target_name,
            # 가리는 변수는 값이 없다(null). 값은 시작할 때 화면에서 받는다.
            "variables": {name: (value if name in visible else None) for name, value in variables.items()},
            "visible_variables": list(checked.visible_variables),
        }
        return job, probe
    errors.append("run.job.type: llm 또는 load여야 합니다.")
    return None, None


# ---------- 읽기 전용 대조 ----------

def build(conn: sqlite3.Connection, doc: PlanDoc, parse_errors: list[str]) -> Result:
    """DB와 대조해 무엇을 만들고 바꿀지 정한다. DB에는 아무것도 쓰지 않는다."""
    result = Result(errors=list(parse_errors))
    errors = result.errors

    # 프로젝트
    project_row = None
    if doc.project_id is not None:
        project_row = conn.execute("SELECT * FROM projects WHERE id = ?", (doc.project_id,)).fetchone()
        if project_row is None:
            errors.append("project.id: 프로젝트를 찾을 수 없습니다.")
    elif doc.project is not None:
        rows = conn.execute("SELECT * FROM projects WHERE name = ? ORDER BY id", (doc.project["name"],)).fetchall()
        if len(rows) > 1:
            errors.append("project: 같은 이름의 프로젝트가 여러 개 있습니다. {\"id\": 번호}로 고르세요.")
        elif len(rows) == 1:
            project_row = rows[0]
            if any(doc.project[k] and doc.project[k] != project_row[k] for k in ("start_date", "end_date")):
                result.notes.append("이미 있는 프로젝트의 기간은 바꾸지 않았습니다.")
    if project_row is not None:
        pid = project_row["id"]
        result.project = {"id": pid, "name": project_row["name"], "is_new": False}
        result.changes.append({"kind": "project", "action": "same", "name": project_row["name"],
                               "detail": "기존 프로젝트를 씁니다."})
    else:
        pid = None
        name = doc.project["name"] if doc.project else None
        result.project = {"id": None, "name": name, "is_new": True}
        if doc.project is not None:
            result.changes.append({"kind": "project", "action": "create", "name": name,
                                   "detail": "새 프로젝트를 만듭니다."})

    existing_devices = []
    existing_models = []
    existing_links = []
    if pid is not None:
        existing_devices = [dict(r) for r in conn.execute("SELECT * FROM devices WHERE project_id = ? ORDER BY id", (pid,))]
        existing_models = [dict(r) for r in conn.execute("SELECT * FROM llm_models WHERE project_id = ? ORDER BY id", (pid,))]
        existing_links = [(r["a_id"], r["b_id"]) for r in conn.execute(
            "SELECT a_id, b_id FROM device_links WHERE project_id = ?", (pid,))]
    dev_by_name = {d["name"]: d for d in existing_devices}
    model_by_name = {m["name"]: m for m in existing_models}
    plan_model_names = [m["name"] for m in doc.models]
    plan_device_names = [d["name"] for d in doc.devices]
    if len(set(plan_device_names)) != len(plan_device_names):
        errors.append("devices: 같은 이름의 장비가 두 번 나옵니다.")
    if len(set(plan_model_names)) != len(plan_model_names):
        errors.append("llm_models: 같은 이름의 모델이 두 번 나옵니다.")

    windows_in_plan = [d for d in doc.devices if d["kind"] == "windows"]
    if len(windows_in_plan) > 1:
        errors.append("devices: 내 PC(Windows 장비)는 하나만 적을 수 있습니다.")
    existing_windows = [d for d in existing_devices if d["kind"] == "windows"]

    # 장비
    for index, device in enumerate(doc.devices):
        name = device["name"]
        where = f"devices[{index}]"
        if name_taken(name, [*model_by_name, *plan_model_names]):
            errors.append(f"{where}.name: 같은 이름의 LLM 모델이 있습니다. 장비 이름을 바꾸세요.")
            continue
        current = dev_by_name.get(name)
        if current is None:
            if device["kind"] == "windows" and existing_windows:
                errors.append(f"{where}.kind: 내 PC(Windows 장비)는 프로젝트마다 하나입니다.")
                continue
            values = {k: device[k] for k in ("host", "port", "username", "key_path", "is_vm")}
            result.changes.append({"kind": "device", "action": "create", "name": name,
                                   "detail": "Windows 장비" if device["kind"] == "windows"
                                   else ("VM" if device["is_vm"] else "Linux 장비")})
            result.ops = result.ops or {}
            result.ops.setdefault("devices", []).append({"action": "create", "name": name, "kind": device["kind"],
                                                         "values": values})
            continue
        if current["kind"] != device["kind"]:
            errors.append(f"{where}.kind: 이미 있는 장비와 종류가 다릅니다.")
            continue
        if device["is_vm_sent"] and bool(current["is_vm"]) != bool(device["is_vm"]):
            errors.append(f"{where}.is_vm: 이미 있는 장비의 VM 여부는 바꿀 수 없습니다.")
            continue
        changed = {}
        if device["kind"] == "linux":
            for key in CONNECTION_KEYS:
                if key in device["sent"] and device[key] != current[key]:
                    changed[key] = device[key]
        if changed and device_busy(conn, current["id"]):
            errors.append(f"{where}: 측정 중인 장비라 접속 정보를 바꿀 수 없습니다.")
            continue
        if changed:
            result.changes.append({"kind": "device", "action": "update", "name": name,
                                   "detail": "접속 정보: " + ", ".join(changed)})
            result.ops = result.ops or {}
            result.ops.setdefault("devices", []).append({"action": "update", "id": current["id"], "name": name,
                                                         "values": changed})
        else:
            result.changes.append({"kind": "device", "action": "same", "name": name, "detail": "그대로입니다."})

    # 장비 이름 → 종류(계획과 DB 합친 것)
    kinds = {d["name"]: d["kind"] for d in existing_devices}
    kinds.update({d["name"]: d["kind"] for d in doc.devices})

    # 선
    seen_pairs = set()
    for index, (a, b) in enumerate(doc.links):
        where = f"links[{index}]"
        if a == b:
            errors.append(f"{where}: 같은 장비끼리는 이을 수 없습니다.")
            continue
        missing = [name for name in (a, b) if name not in kinds]
        if missing:
            errors.append(f"{where}: 장비 '{missing[0]}'을(를) 찾을 수 없습니다.")
            continue
        if involves_windows((kinds[a], kinds[b])):
            errors.append(f"{where}: 내 PC와는 선을 이을 수 없습니다.")
            continue
        pair = frozenset((a, b))
        if pair in seen_pairs:
            errors.append(f"{where}: 같은 선을 두 번 적었습니다.")
            continue
        seen_pairs.add(pair)
        if a in dev_by_name and b in dev_by_name:
            ids = (dev_by_name[a]["id"], dev_by_name[b]["id"])
            if ids in existing_links or ids[::-1] in existing_links:
                result.changes.append({"kind": "link", "action": "same", "name": f"{a} – {b}", "detail": "이미 이어져 있습니다."})
                continue
        result.changes.append({"kind": "link", "action": "create", "name": f"{a} – {b}", "detail": "선을 잇습니다."})
        result.ops = result.ops or {}
        result.ops.setdefault("links", []).append((a, b))

    # 모델
    for index, model in enumerate(doc.models):
        name = model["name"]
        where = f"llm_models[{index}]"
        if name_taken(name, [*dev_by_name, *plan_device_names]):
            errors.append(f"{where}.name: 같은 이름의 장비가 있습니다. 모델 이름을 바꾸세요.")
            continue
        current = model_by_name.get(name)
        if current is None:
            result.changes.append({"kind": "llm_model", "action": "create", "name": name, "detail": model["api"]})
            result.ops = result.ops or {}
            result.ops.setdefault("models", []).append({"action": "create", "name": name, "values": model})
            continue
        same = (current["api"] == model["api"] and current["base_url"] == model["base_url"]
                and current["model"] == model["model"] and bool(current["needs_key"]) == bool(model["needs_key"]))
        if same:
            result.changes.append({"kind": "llm_model", "action": "same", "name": name, "detail": "그대로입니다."})
        else:
            errors.append(f"{where}: 이미 있는 모델 '{name}'의 내용이 다릅니다. 모델은 고칠 수 없으니 다른 이름을 쓰세요.")

    # 준비된 측정
    if doc.run is not None:
        run = doc.run
        for index, name in enumerate(run["devices"]):
            if name not in kinds:
                errors.append(f"run.devices[{index}]: 장비 '{name}'을(를) 찾을 수 없습니다.")
        if run["job"] and run["job"]["type"] == "llm":
            model_names = set(plan_model_names) | set(model_by_name)
            for index, name in enumerate(run["job"]["models"]):
                if name not in model_names:
                    errors.append(f"run.job.models[{index}]: 모델 '{name}'을(를) 찾을 수 없습니다.")
        stored = _has_plan(conn, pid) if pid is not None else False
        result.changes.append({"kind": "run", "action": "update" if stored else "create",
                               "name": run["name"], "detail": "준비된 측정을 저장합니다."})
        result.run = {"name": run["name"], "devices": run["devices"], "interval_sec": run["interval_sec"],
                      "duration_sec": run["duration_sec"],
                      "job": run["job"]["type"] if run["job"] else None}
        result.ops = result.ops or {}
        result.ops["run"] = run

    if result.errors:
        result.ops = None  # 문제가 있으면 적용할 것도 없다
    return result


def _has_plan(conn: sqlite3.Connection, project_id: int) -> bool:
    return conn.execute("SELECT 1 FROM run_plans WHERE project_id = ?", (project_id,)).fetchone() is not None


def check_text(conn: sqlite3.Connection, text: Any) -> dict:
    """설정안을 검사한다. 아무것도 바꾸지 않는다."""
    data, read_errors = read_text(text)
    if data is None:
        return _response(Result(errors=read_errors))
    try:
        doc, parse_errors = parse_doc(data)
    except RecursionError:
        return _response(Result(errors=["설정안이 너무 깊게 중첩되어 있습니다."]))
    return _response(build(conn, doc, parse_errors))


def _response(result: Result) -> dict:
    return {
        "ok": not result.errors,
        "errors": result.errors,
        "notes": result.notes,
        "project": result.project,
        "changes": result.changes,
        "run": result.run,
    }


# ---------- 적용 ----------

def apply_text(conn: sqlite3.Connection, text: Any) -> dict:
    """검사를 다시 하고 한 트랜잭션으로 적용한다. 문제가 하나라도 있으면 아무것도 바꾸지 않는다."""
    data, read_errors = read_text(text)
    if data is None:
        return _response(Result(errors=read_errors))
    try:
        doc, parse_errors = parse_doc(data)
    except RecursionError:
        return _response(Result(errors=["설정안이 너무 깊게 중첩되어 있습니다."]))
    conn.isolation_level = None
    conn.execute("BEGIN IMMEDIATE")
    try:
        result = build(conn, doc, parse_errors)
        if result.errors:
            conn.execute("ROLLBACK")
            return _response(result)
        pid = _write(conn, doc, result)
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    result.project["id"] = pid
    return _response(result)


def _write(conn: sqlite3.Connection, doc: PlanDoc, result: Result) -> int:
    ops = result.ops or {}
    pid = result.project["id"]
    if pid is None:
        cursor = conn.execute(
            "INSERT INTO projects (name, start_date, end_date, created_at) VALUES (?, ?, ?, ?)",
            (doc.project["name"], doc.project["start_date"], doc.project["end_date"], now_text()))
        pid = cursor.lastrowid
    device_ids: dict[str, int] = {}
    for row in conn.execute("SELECT id, name FROM devices WHERE project_id = ?", (pid,)):
        device_ids[row["name"]] = row["id"]
    for op in ops.get("devices", []):
        if op["action"] == "create":
            v = op["values"]
            cursor = conn.execute(
                "INSERT INTO devices (project_id, name, kind, host, port, username, key_path, created_at,"
                " is_vm, map_x, map_y) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL)",
                (pid, op["name"], op["kind"], v["host"], v["port"], v["username"], v["key_path"], now_text(),
                 1 if v["is_vm"] else 0))
            device_ids[op["name"]] = cursor.lastrowid
        else:
            sets = ", ".join(f"{column} = ?" for column in op["values"])
            conn.execute(f"UPDATE devices SET {sets} WHERE id = ?", (*op["values"].values(), op["id"]))
    for op in ops.get("models", []):
        m = op["values"]
        conn.execute(
            "INSERT INTO llm_models (project_id, name, api, base_url, model, needs_key, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (pid, m["name"], m["api"], m["base_url"], m["model"], int(m["needs_key"]), now_text()))
    model_ids = {row["name"]: row["id"] for row in conn.execute("SELECT id, name FROM llm_models WHERE project_id = ?", (pid,))}
    for a, b in ops.get("links", []):
        conn.execute("INSERT INTO device_links (project_id, a_id, b_id) VALUES (?, ?, ?)",
                     (pid, device_ids[a], device_ids[b]))
    if ops.get("run") is not None:
        body = _stored_body(ops["run"], device_ids, model_ids)
        conn.execute("INSERT OR REPLACE INTO run_plans (project_id, body, created_at) VALUES (?, ?, ?)",
                     (pid, json.dumps(body, ensure_ascii=False), now_text()))
    return pid


def _stored_body(run: dict, device_ids: dict[str, int], model_ids: dict[str, int]) -> dict:
    job = run["job"]
    stored_job = None
    if job is not None and job["type"] == "llm":
        stored_job = {k: v for k, v in job.items() if k != "models"}
        stored_job["models"] = [{"id": model_ids[name], "name": name} for name in job["models"]]
    elif job is not None:
        stored_job = dict(job)
    return {
        "name": run["name"],
        "devices": [{"id": device_ids[name], "name": name} for name in run["devices"]],
        "interval_sec": run["interval_sec"],
        "duration_sec": run["duration_sec"],
        "job": stored_job,
    }


# ---------- 준비된 측정 읽기 ----------

def read_plan(conn: sqlite3.Connection, project_id: int) -> dict | None:
    row = conn.execute("SELECT body, created_at FROM run_plans WHERE project_id = ?", (project_id,)).fetchone()
    if row is None:
        return None
    body = json.loads(row["body"])
    devices_now = {r["id"]: r for r in conn.execute("SELECT id, name, kind, key_path FROM devices WHERE project_id = ?",
                                                    (project_id,))}
    models_now = {r["id"]: r for r in conn.execute("SELECT * FROM llm_models WHERE project_id = ?", (project_id,))}
    removed = []
    devices = []
    for item in body["devices"]:
        found = devices_now.get(item["id"])
        if found is None:
            removed.append(f"장비 '{item['name']}'")
        else:
            devices.append({"id": found["id"], "name": found["name"], "kind": found["kind"]})
    job = body["job"]
    needs: list[dict] = []
    if job is not None and job["type"] == "llm":
        kept = []
        for item in job["models"]:
            found = models_now.get(item["id"])
            if found is None:
                removed.append(f"모델 '{item['name']}'")
            else:
                kept.append({"id": found["id"], "name": found["name"]})
        job = {**{k: v for k, v in job.items() if k != "models"}, "models": kept}
        key_models = [m["name"] for m in kept if models_now[m["id"]]["needs_key"]]
        external = [m["name"] for m in kept if is_external(models_now[m["id"]]["base_url"])]
        if key_models:
            needs.append({"kind": "api_key", "names": key_models})
        if external:
            needs.append({"kind": "external", "names": external})
    elif job is not None and job["type"] == "load":
        secret = [name for name, value in job["variables"].items() if value is None]
        if secret:
            needs.append({"kind": "secret_variable", "names": secret})
        needs.append({"kind": "load_confirm", "names": [job.get("target_name") or ""]})
    passwords = [d["name"] for d in devices if d["kind"] == "linux" and not devices_now[d["id"]]["key_path"]]
    if passwords:
        needs.insert(0, {"kind": "password", "names": passwords})
    return {
        "project_id": project_id,
        "name": body["name"],
        "interval_sec": body["interval_sec"],
        "duration_sec": body["duration_sec"],
        "devices": devices,
        "job": job,
        "needs": needs,
        "removed": removed,
        "created_at": row["created_at"],
    }
