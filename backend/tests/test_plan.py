"""AI 설정안: 검사, 적용, 준비된 측정. 모든 시험은 임시 data 폴더에서 돈다."""

import json
import sqlite3
from contextlib import closing

import pytest

from perfmanager.config import db_path

FORMAT = "perfmanager-plan-1"
SECRET_VALUE = "시험용-비밀값-7731"


def base_plan(**over):
    plan = {
        "format": FORMAT,
        "project": {"name": "쇼핑몰 측정", "start_date": "2026-12-28", "end_date": None},
        "devices": [
            {"name": "내 PC", "kind": "windows"},
            {"name": "웹 서버", "kind": "linux", "host": "192.168.0.10", "port": 22, "username": "tester",
             "key_path": "C:\\keys\\id_ed25519"},
            {"name": "DB 서버", "kind": "linux", "is_vm": True, "host": "192.168.0.11", "username": "tester"},
        ],
        "links": [["웹 서버", "DB 서버"]],
        "llm_models": [{"name": "로컬 모델", "api": "ollama", "base_url": "http://localhost:11434",
                        "model": "gemma3", "needs_key": False}],
        "run": {"name": "10분 기본 측정", "devices": ["웹 서버", "DB 서버"], "duration_sec": 600,
                "interval_sec": 1, "job": None},
    }
    plan.update(over)
    return plan


def text_of(doc):
    return {"text": json.dumps(doc, ensure_ascii=False)}


def check(client, doc):
    return client.post("/api/plan/check", json=text_of(doc))


def apply(client, doc):
    return client.post("/api/plan/apply", json=text_of(doc))


def counts():
    with closing(sqlite3.connect(db_path())) as conn:
        return {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in ("projects", "devices", "llm_models", "device_links", "run_plans", "runs")}


def all_rows_text():
    """DB 전체의 글을 모은다(비밀 값이 남았는지 찾는 데 쓴다)."""
    with closing(sqlite3.connect(db_path())) as conn:
        parts = []
        for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
            for row in conn.execute(f"SELECT * FROM {table}").fetchall():
                parts.extend(str(value) for value in row)
    return "\n".join(parts)


# ---------- 검사 ----------

def test_check_of_a_good_plan_is_ok_and_changes_nothing(client):
    before = counts()
    response = check(client, base_plan())
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True, body["errors"]
    assert body["project"]["is_new"] is True
    kinds = {(c["kind"], c["action"]) for c in body["changes"]}
    assert ("project", "create") in kinds
    assert ("device", "create") in kinds
    assert ("link", "create") in kinds
    assert ("run", "create") in kinds
    assert counts() == before


def test_check_reports_every_problem_at_once_with_positions(client):
    doc = base_plan()
    doc["devices"][2]["kind"] = "windows"
    doc["links"] = [["웹 서버", "없는 장비"]]
    doc["llm_models"][0]["api"] = "unknown"
    response = check(client, doc)
    body = response.json()
    assert response.status_code == 200
    assert body["ok"] is False
    paths = " | ".join(body["errors"])
    assert "devices[2]" in paths
    assert "links[0]" in paths
    assert "llm_models[0].api" in paths
    assert len(body["errors"]) >= 3


def test_check_removes_json_fence_and_reads_the_plan(client):
    fenced = "```json\n" + json.dumps(base_plan(), ensure_ascii=False) + "\n```"
    response = client.post("/api/plan/check", json={"text": fenced})
    assert response.json()["ok"] is True


def test_json_syntax_error_gives_line_and_column_without_body_text(client):
    secret_looking = "비밀번호는 시험용-비밀값-7731"
    broken = '{"format": "perfmanager-plan-1",\n  "project": {"name": "' + secret_looking + '"  "x"}}'
    response = client.post("/api/plan/check", json={"text": broken})
    body = response.json()
    assert body["ok"] is False
    assert "줄" in body["errors"][0] and "칸" in body["errors"][0]
    assert SECRET_VALUE not in response.text
    assert "비밀번호는" not in response.text


def test_secret_fields_are_refused_without_echoing_values(client):
    doc = base_plan()
    doc["devices"][1]["password"] = SECRET_VALUE
    doc["llm_models"][0]["api_key"] = SECRET_VALUE
    doc["run"]["job"] = {"type": "llm", "models": ["로컬 모델"], "prompts": ["안녕"],
                         "api_keys": {"0": SECRET_VALUE}}
    response = check(client, doc)
    body = response.json()
    assert body["ok"] is False
    text = " ".join(body["errors"])
    assert "비밀번호와 API 키는 설정안에 넣을 수 없습니다. 시작할 때 화면에 직접 입력하세요." in text
    assert "devices[1].password" in text
    assert "llm_models[0].api_key" in text
    assert SECRET_VALUE not in response.text


def test_secret_values_never_reach_the_database(client):
    doc = base_plan()
    doc["devices"][1]["password"] = SECRET_VALUE
    apply(client, doc)  # 거부되어야 한다
    assert SECRET_VALUE not in all_rows_text()


def test_pydantic_input_values_are_not_in_the_response(client):
    doc = base_plan()
    doc["devices"][0]["host"] = SECRET_VALUE  # Windows에는 접속 정보를 넣을 수 없다
    response = check(client, doc)
    assert response.json()["ok"] is False
    assert SECRET_VALUE not in response.text


def test_load_variables_need_visible_marker_for_values(client):
    doc = base_plan()
    doc["run"] = {"name": "부하", "devices": [], "duration_sec": 60, "interval_sec": 1, "job": {
        "type": "load", "tool": "k6", "tool_path": "C:\\tools\\k6.exe", "script_path": "C:\\t\\a.js",
        "target_name": "주문 API", "variables": {"HOST": "example.local", "TOKEN": None},
        "visible_variables": ["HOST"]}}
    assert check(client, doc).json()["ok"] is True

    doc["run"]["job"]["variables"]["TOKEN"] = SECRET_VALUE  # 가리는 변수에 값을 적었다
    response = check(client, doc)
    assert response.json()["ok"] is False
    assert "variables.TOKEN" in " ".join(response.json()["errors"])
    assert SECRET_VALUE not in response.text


def test_plan_limits_are_enforced(client):
    doc = base_plan()
    doc["devices"] = [{"name": f"장비 {i}", "kind": "linux", "host": f"10.0.0.{i % 200}"} for i in range(51)]
    assert any("devices" in e for e in check(client, doc).json()["errors"])
    too_long = {"text": "x" * 200_001}
    assert check_raw(client, too_long).json()["ok"] is False


def check_raw(client, body):
    return client.post("/api/plan/check", json=body)


def test_run_needs_a_device_or_a_job(client):
    doc = base_plan()
    doc["run"] = {"name": "빈 측정", "devices": [], "duration_sec": 60, "interval_sec": 1, "job": None}
    assert any("골라야" in e for e in check(client, doc).json()["errors"])


def test_duration_must_not_be_smaller_than_interval(client):
    doc = base_plan()
    doc["run"]["interval_sec"] = 10
    doc["run"]["duration_sec"] = 5
    assert any("측정 시간" in e for e in check(client, doc).json()["errors"])


def test_unknown_top_level_key_is_refused(client):
    doc = base_plan(extra_option=True)
    assert any("extra_option" in e for e in check(client, doc).json()["errors"])


def test_wrong_format_is_refused(client):
    doc = base_plan(format="other")
    assert any(e.startswith("format") for e in check(client, doc).json()["errors"])


# ---------- 적용 ----------

def test_apply_creates_everything_and_reapply_changes_nothing(client):
    response = apply(client, base_plan())
    assert response.status_code == 200, response.text
    first = counts()
    assert first["projects"] == 1 and first["devices"] == 3 and first["llm_models"] == 1
    assert first["device_links"] == 1 and first["run_plans"] == 1 and first["runs"] == 0

    again = apply(client, base_plan())
    assert again.status_code == 200
    assert counts() == first  # 두 번 적용해도 겹쳐 생기지 않는다
    actions = {c["action"] for c in again.json()["changes"]}
    assert actions <= {"same", "update"}


def test_apply_with_a_problem_changes_nothing_and_returns_422(client):
    before = counts()
    doc = base_plan()
    doc["links"] = [["웹 서버", "없는 장비"]]
    response = apply(client, doc)
    assert response.status_code == 422
    assert response.json()["ok"] is False
    assert response.json()["errors"]
    assert counts() == before


def test_failure_in_the_middle_keeps_the_original(client, monkeypatch):
    import perfmanager.plan as plan_module

    def broken_write(conn, doc, result):
        # 쓰기를 일부 하고 실패한다. 트랜잭션이 되돌려져야 한다.
        conn.execute("INSERT INTO projects (name, start_date, end_date, created_at) VALUES ('부분', NULL, NULL, '2026-01-01')")
        raise RuntimeError("시험용 중간 실패")

    before = counts()
    monkeypatch.setattr(plan_module, "_write", broken_write)
    with pytest.raises(RuntimeError):
        apply(client, base_plan())
    assert counts() == before


def test_existing_device_gets_only_the_sent_fields_changed(client):
    apply(client, base_plan())
    doc = base_plan()
    doc["devices"] = [{"name": "웹 서버", "kind": "linux", "host": "192.168.0.99"}]
    doc["links"] = []
    doc["llm_models"] = []
    doc["run"] = None
    response = apply(client, doc)
    assert response.status_code == 200, response.text
    project = client.get("/api/projects").json()[0]["id"]
    device = next(d for d in client.get(f"/api/projects/{project}/devices").json() if d["name"] == "웹 서버")
    assert device["host"] == "192.168.0.99"
    assert device["username"] == "tester"  # 적지 않은 칸은 그대로
    assert device["key_path"] == "C:\\keys\\id_ed25519"
    assert len(client.get(f"/api/projects/{project}/devices").json()) == 3  # 적지 않은 장비는 그대로


def test_kind_or_vm_mismatch_is_an_error(client):
    apply(client, base_plan())
    doc = base_plan()
    doc["devices"] = [{"name": "DB 서버", "kind": "linux", "is_vm": False, "host": "192.168.0.11", "username": "tester"}]
    doc["links"] = []
    doc["llm_models"] = []
    doc["run"] = None
    errors = " ".join(check(client, doc).json()["errors"])
    assert "VM 여부" in errors


def test_connection_change_on_a_busy_device_is_refused(client):
    apply(client, base_plan())
    project = client.get("/api/projects").json()[0]["id"]
    device = next(d for d in client.get(f"/api/projects/{project}/devices").json() if d["name"] == "웹 서버")
    with closing(sqlite3.connect(db_path())) as conn:
        conn.execute("INSERT INTO runs (project_id, name, status, interval_sec, started_at) "
                     "VALUES (?, '진행', 'running', 1, '2026-12-29 10:00:00')", (project,))
        run_id = conn.execute("SELECT id FROM runs WHERE name = '진행'").fetchone()[0]
        conn.execute("INSERT INTO run_targets (run_id, device_id, name, kind, status) VALUES (?, ?, ?, 'linux', 'running')",
                     (run_id, device["id"], "웹 서버"))
        conn.commit()
    doc = base_plan()
    doc["devices"] = [{"name": "웹 서버", "kind": "linux", "host": "10.9.9.9"}]
    doc["links"] = []
    doc["llm_models"] = []
    doc["run"] = None
    assert any("측정 중" in e for e in check(client, doc).json()["errors"])


def test_name_collision_between_device_and_model_is_refused(client):
    doc = base_plan()
    doc["llm_models"][0]["name"] = "웹 서버"
    doc["run"]["devices"] = ["웹 서버", "DB 서버"]
    assert any("같은 이름" in e for e in check(client, doc).json()["errors"])


def test_existing_model_with_different_content_is_refused(client):
    apply(client, base_plan())
    doc = base_plan()
    doc["llm_models"][0]["model"] = "llama3"
    assert any("고칠 수 없으니" in e for e in check(client, doc).json()["errors"])


def test_duplicate_project_name_asks_for_an_id(client):
    client.post("/api/projects", json={"name": "같은 이름"})
    client.post("/api/projects", json={"name": "같은 이름"})
    doc = base_plan()
    doc["project"] = {"name": "같은 이름"}
    assert any("id" in e for e in check(client, doc).json()["errors"])


def test_project_id_reference_uses_the_existing_project_and_keeps_its_period(client):
    pid = client.post("/api/projects", json={"name": "기존", "start_date": "2026-01-01"}).json()["id"]
    doc = base_plan(project={"id": pid})
    doc["project"] = {"id": pid}
    response = check(client, doc)
    body = response.json()
    assert body["ok"] is True, body["errors"]
    assert body["project"]["id"] == pid and body["project"]["is_new"] is False
    apply(client, doc)
    assert client.get(f"/api/projects/{pid}").json()["start_date"] == "2026-01-01"


def test_existing_project_period_is_not_changed_by_name(client):
    client.post("/api/projects", json={"name": "쇼핑몰 측정", "start_date": "2026-01-01"})
    response = check(client, base_plan())
    assert any("기간" in note for note in response.json()["notes"])


def test_missing_project_id_is_an_error(client):
    doc = base_plan(project={"id": 999})
    assert any("project.id" in e for e in check(client, doc).json()["errors"])


def test_windows_device_is_one_per_project(client):
    apply(client, base_plan())
    doc = base_plan()
    doc["devices"] = [{"name": "다른 PC", "kind": "windows"}]
    doc["links"] = []
    doc["llm_models"] = []
    doc["run"] = None
    assert any("하나" in e for e in check(client, doc).json()["errors"])


def test_link_to_windows_device_is_refused(client):
    doc = base_plan()
    doc["links"] = [["내 PC", "웹 서버"]]
    assert any("내 PC" in e for e in check(client, doc).json()["errors"])


def test_apply_starts_nothing(client):
    apply(client, base_plan())
    assert counts()["runs"] == 0


# ---------- 준비된 측정 ----------

def test_stored_plan_is_read_back_and_removed_devices_are_reported(client):
    apply(client, base_plan())
    pid = client.get("/api/projects").json()[0]["id"]
    plan = client.get(f"/api/projects/{pid}/plan").json()
    assert plan["name"] == "10분 기본 측정"
    assert {d["name"] for d in plan["devices"]} == {"웹 서버", "DB 서버"}
    assert plan["removed"] == []
    assert any(n["kind"] == "password" and "DB 서버" in n["names"] for n in plan["needs"])

    device = next(d for d in client.get(f"/api/projects/{pid}/devices").json() if d["name"] == "DB 서버")
    assert client.delete(f"/api/devices/{device['id']}").status_code == 204
    plan = client.get(f"/api/projects/{pid}/plan").json()
    assert any("DB 서버" in r for r in plan["removed"])
    assert {d["name"] for d in plan["devices"]} == {"웹 서버"}


def test_new_run_in_a_later_plan_replaces_the_stored_one(client):
    apply(client, base_plan())
    doc = base_plan()
    doc["devices"] = []
    doc["links"] = []
    doc["llm_models"] = []
    doc["run"] = {"name": "두 번째", "devices": ["웹 서버"], "duration_sec": 120, "interval_sec": 1, "job": None}
    assert apply(client, doc).status_code == 200
    pid = client.get("/api/projects").json()[0]["id"]
    assert client.get(f"/api/projects/{pid}/plan").json()["name"] == "두 번째"


def test_plan_without_run_keeps_the_stored_run(client):
    apply(client, base_plan())
    doc = base_plan()
    doc["run"] = None
    assert apply(client, doc).status_code == 200
    pid = client.get("/api/projects").json()[0]["id"]
    assert client.get(f"/api/projects/{pid}/plan").json()["name"] == "10분 기본 측정"


def test_delete_plan_clears_it(client):
    apply(client, base_plan())
    pid = client.get("/api/projects").json()[0]["id"]
    assert client.delete(f"/api/projects/{pid}/plan").status_code == 204
    assert client.get(f"/api/projects/{pid}/plan").json() is None


def test_plan_of_missing_project_is_404(client):
    assert client.get("/api/projects/999/plan").status_code == 404


# ---------- 다른 사이트 요청 거부 ----------

EVIL = {"Origin": "http://evil.example"}


def test_cross_site_post_to_check_is_refused(client):
    response = client.post("/api/plan/check", json=text_of(base_plan()), headers=EVIL)
    assert response.status_code == 403


def test_cross_site_post_to_apply_is_refused_and_changes_nothing(client):
    before = counts()
    response = client.post("/api/plan/apply", json=text_of(base_plan()), headers=EVIL)
    assert response.status_code == 403
    assert counts() == before


def test_cross_site_delete_of_plan_is_refused(client):
    apply(client, base_plan())
    pid = client.get("/api/projects").json()[0]["id"]
    response = client.delete(f"/api/projects/{pid}/plan", headers=EVIL)
    assert response.status_code == 403
    assert client.get(f"/api/projects/{pid}/plan").json() is not None


def test_plan_post_without_json_type_is_refused(client):
    response = client.post("/api/plan/check", content=b"text=1", headers={"Content-Type": "text/plain"})
    assert response.status_code == 415


def test_plan_body_without_text_is_refused_without_echo(client):
    response = client.post("/api/plan/check", json={"wrong": SECRET_VALUE})
    assert response.status_code == 422
    assert SECRET_VALUE not in response.text


def test_secret_value_is_not_written_to_any_file_in_the_data_folder(client, temp_data_dir):
    doc = base_plan()
    doc["devices"][1]["password"] = SECRET_VALUE
    check(client, doc)
    apply(client, doc)
    found = []
    for path in temp_data_dir.rglob("*"):
        if path.is_file() and SECRET_VALUE.encode("utf-8") in path.read_bytes():
            found.append(path.name)
    assert found == []


# ---------- 검수 1차: 입력 방어 ----------

def _plan_text_check(client, text):
    return client.post("/api/plan/check", json={"text": text})


def test_deeply_nested_text_gives_a_korean_message_not_500(client):
    response = _plan_text_check(client, "[" * 100000)
    assert response.status_code == 200
    assert response.json()["ok"] is False
    assert "너무 깊게" in response.json()["errors"][0]


def test_deeply_nested_request_body_gives_422_not_500(client):
    response = client.post("/api/plan/check", content=b"[" * 100000,
                           headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    assert "너무 깊게" in response.text


def test_huge_integer_is_refused_with_a_message(client):
    text = '{"format": "perfmanager-plan-1", "project": {"id": ' + "9" * 5000 + "}}"
    response = _plan_text_check(client, text)
    assert response.status_code == 200
    assert response.json()["ok"] is False
    assert "너무 깁니다" in response.json()["errors"][0]


def test_project_id_out_of_range_is_refused(client):
    doc = base_plan(project={"id": 10**30})
    body = check(client, doc).json()
    assert body["ok"] is False
    assert any(e.startswith("project.id") for e in body["errors"])


def test_lone_surrogate_in_a_name_is_refused(client):
    text = '{"format": "perfmanager-plan-1", "project": {"name": "\\ud800"}}'
    response = _plan_text_check(client, text)
    assert response.status_code == 200
    assert response.json()["ok"] is False
    assert "깨져" in " ".join(response.json()["errors"])


def test_visible_variable_must_be_text(client):
    doc = base_plan()
    doc["run"] = {"name": "부하", "devices": [], "duration_sec": 60, "interval_sec": 1, "job": {
        "type": "load", "tool": "k6", "tool_path": "C:\\tools\\k6.exe", "script_path": "C:\\t\\a.js",
        "target_name": "주문", "variables": {"VUS": 10}, "visible_variables": ["VUS"]}}
    errors = " ".join(check(client, doc).json()["errors"])
    assert '글자로 적으세요. 예: "10"' in errors


def test_prose_around_one_fence_is_read_from_inside_it(client):
    text = "설정안입니다.\n```json\n" + json.dumps(base_plan(), ensure_ascii=False) + "\n```\n끝"
    assert _plan_text_check(client, text).json()["ok"] is True


def test_bom_at_the_start_is_ignored(client):
    text = "\ufeff" + json.dumps(base_plan(), ensure_ascii=False)
    assert _plan_text_check(client, text).json()["ok"] is True


def test_two_fences_ask_for_one_plan(client):
    body = json.dumps(base_plan(), ensure_ascii=False)
    text = f"```json\n{body}\n```\n\n```json\n{body}\n```"
    body_out = _plan_text_check(client, text).json()
    assert body_out["ok"] is False
    assert "하나만" in body_out["errors"][0]


def test_json_error_line_is_counted_in_the_whole_pasted_text(client):
    text = "앞 설명 한 줄\n둘째 줄\n```json\n{\n  \"format\": \"perfmanager-plan-1\",\n  \"project\": x\n}\n```"
    message = _plan_text_check(client, text).json()["errors"][0]
    # 붙여 넣은 글 전체의 여섯째 줄, 열네째 칸(x)이다
    assert "JSON 문법이 틀렸습니다. 6줄 14칸" in message
