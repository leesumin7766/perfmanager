"""AI 안내의 예시와 항목 값이 서버 검사와 어긋나지 않는지 본다. 값은 frontend/src/ai/limits.json에서 읽는다."""

import copy
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = json.loads((ROOT / "frontend" / "src" / "ai" / "plan-example.json").read_text(encoding="utf-8"))
LIMITS = json.loads((ROOT / "frontend" / "src" / "ai" / "limits.json").read_text(encoding="utf-8"))


def _check(client, doc):
    return client.post("/api/plan/check", json={"text": json.dumps(doc, ensure_ascii=False)}).json()


def test_example_in_the_guide_passes_the_server_check(client):
    body = _check(client, EXAMPLE)
    assert body["ok"] is True, body["errors"]


def test_example_has_every_top_level_key_the_guide_lists(client):
    assert set(EXAMPLE) == {"format", "project", "devices", "links", "llm_models", "run"}


def _llm_plan(prompts=("안녕",), **job_over):
    doc = copy.deepcopy(EXAMPLE)
    doc["run"] = {"name": "LLM", "devices": [], "duration_sec": None, "interval_sec": 1,
                  "job": {"type": "llm", "models": ["로컬 모델"], "prompts": list(prompts), **job_over}}
    return doc


def test_devices_limit_matches_the_guide(client):
    ok = copy.deepcopy(EXAMPLE)
    ok["devices"] = [{"name": f"장비 {i}", "kind": "linux", "host": "10.0.0.1"} for i in range(LIMITS["devices"])]
    ok["links"] = []
    ok["llm_models"] = []
    ok["run"] = None
    assert _check(client, ok)["ok"] is True
    too_many = copy.deepcopy(ok)
    too_many["devices"].append({"name": "넘침", "kind": "linux", "host": "10.0.0.1"})
    assert _check(client, too_many)["ok"] is False


def test_models_limit_matches_the_guide(client):
    doc = copy.deepcopy(EXAMPLE)
    doc["run"] = None
    doc["devices"] = []
    doc["links"] = []
    doc["llm_models"] = [{"name": f"모델 {i}", "api": "ollama", "base_url": "http://localhost:11434", "model": "m"}
                         for i in range(LIMITS["models"])]
    assert _check(client, doc)["ok"] is True
    doc["llm_models"].append({"name": "넘침", "api": "ollama", "base_url": "http://localhost:11434", "model": "m"})
    assert _check(client, doc)["ok"] is False


def test_prompts_and_prompt_length_limits_match_the_guide(client):
    assert _check(client, _llm_plan(prompts=["q"] * LIMITS["prompts"]))["ok"] is True
    assert _check(client, _llm_plan(prompts=["q"] * (LIMITS["prompts"] + 1)))["ok"] is False
    assert _check(client, _llm_plan(prompts=["q" * LIMITS["prompt_chars"]]))["ok"] is True
    assert _check(client, _llm_plan(prompts=["q" * (LIMITS["prompt_chars"] + 1)]))["ok"] is False


@pytest.mark.parametrize("field, key", [("repeat", "repeat"), ("max_tokens", "max_tokens"),
                                        ("temperature", "temperature"), ("timeout_sec", "timeout_sec")])
def test_numeric_job_limits_match_the_guide(client, field, key):
    low, high = LIMITS[key]
    assert _check(client, _llm_plan(**{field: low}))["ok"] is True
    assert _check(client, _llm_plan(**{field: high}))["ok"] is True
    assert _check(client, _llm_plan(**{field: high + 1}))["ok"] is False
    if low > 0 or field == "temperature":
        assert _check(client, _llm_plan(**{field: low - 1}))["ok"] is False


def test_interval_and_duration_limits_match_the_guide(client):
    for interval in LIMITS["interval_sec"]:
        doc = copy.deepcopy(EXAMPLE)
        doc["run"]["interval_sec"] = interval
        doc["run"]["duration_sec"] = None
        assert _check(client, doc)["ok"] is True
    doc = copy.deepcopy(EXAMPLE)
    doc["run"]["interval_sec"] = LIMITS["interval_sec"][1] + 1
    assert _check(client, doc)["ok"] is False
    doc = copy.deepcopy(EXAMPLE)
    doc["run"]["duration_sec"] = LIMITS["duration_sec"][1]
    assert _check(client, doc)["ok"] is True
    doc["run"]["duration_sec"] = LIMITS["duration_sec"][1] + 1
    assert _check(client, doc)["ok"] is False


def test_text_size_limit_matches_the_guide(client):
    prefix = '{"format":"perfmanager-plan-1","project":{"name":"'
    suffix = '"}}'
    fill = LIMITS["text_chars"] - len(prefix) - len(suffix)
    ok_text = prefix + "가" * fill + suffix
    assert len(ok_text) == LIMITS["text_chars"]
    assert _check_text(client, ok_text)["ok"] is True
    assert _check_text(client, ok_text + "가")["ok"] is False


def _check_text(client, text):
    return client.post("/api/plan/check", json={"text": text}).json()


LLM_EXAMPLE = json.loads((ROOT / "frontend" / "src" / "ai" / "plan-example-llm.json").read_text(encoding="utf-8"))
LOAD_EXAMPLE = json.loads((ROOT / "frontend" / "src" / "ai" / "plan-example-load.json").read_text(encoding="utf-8"))
REQUIRED = json.loads((ROOT / "frontend" / "src" / "ai" / "required.json").read_text(encoding="utf-8"))


def test_llm_and_load_examples_pass_the_server_check(client):
    assert _check(client, LLM_EXAMPLE)["ok"] is True, _check(client, LLM_EXAMPLE)["errors"]
    assert _check(client, LOAD_EXAMPLE)["ok"] is True, _check(client, LOAD_EXAMPLE)["errors"]


def _without(doc, path):
    """경로(예: 'devices[0].name')의 칸을 뺀 사본을 만든다."""
    doc = copy.deepcopy(doc)
    parts = path.split(".")
    node = doc
    for part in parts[:-1]:
        node = node[part]
    del node[parts[-1]]
    return doc


def _required_cases():
    cases = []
    for field in REQUIRED["project"]:
        cases.append(("project." + field, EXAMPLE, "project"))
    for field in REQUIRED["devices[]"]:
        cases.append((f"devices[]{field}", EXAMPLE, "devices[1]." + field))
    for field in REQUIRED["llm_models[]"]:
        cases.append((f"llm_models[]{field}", EXAMPLE, "llm_models[0]." + field))
    for field in REQUIRED["run"]:
        cases.append(("run." + field, EXAMPLE, "run." + field))
    for field in REQUIRED["run.job.llm"]:
        cases.append(("run.job.llm." + field, LLM_EXAMPLE, "run.job." + field))
    for field in REQUIRED["run.job.load"]:
        cases.append(("run.job.load." + field, LOAD_EXAMPLE, "run.job." + field))
    return cases


@pytest.mark.parametrize("label, base, path", _required_cases(), ids=[c[0] for c in _required_cases()])
def test_each_required_field_is_refused_when_missing(client, label, base, path):
    doc = _without_path(base, path)
    body = _check(client, doc)
    assert body["ok"] is False, label
    assert body["errors"], label


def _without_path(doc, path):
    """'devices[1].name' 같은 경로의 칸을 뺀 사본. 목록 번호를 읽는다."""
    import re
    doc = copy.deepcopy(doc)
    tokens = re.findall(r"[A-Za-z_]+|\[\d+\]", path)
    node = doc
    for token in tokens[:-1]:
        node = node[int(token[1:-1])] if token.startswith("[") else node[token]
    last = tokens[-1]
    del node[last]
    return doc
