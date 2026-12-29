import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from perfmanager import main
from perfmanager.config import db_path
from perfmanager.db import connect
from perfmanager.version import VERSION

LINUX = {"name": "DB 서버", "kind": "linux", "host": "192.0.2.10", "username": "tester"}
WINDOWS = {"name": "내 PC", "kind": "windows"}


def test_tables_and_data_survive_restart(client, project_id, temp_data_dir):
    assert (temp_data_dir / "perfmanager.db").is_file()
    with closing(connect()) as conn:
        tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    # 4단계가 run_targets 테이블을 추가했다(지시서 4단계 DB 절). 9단계가 llm_models와 llm_answers를 더했다.
    # 15단계가 device_links를 더했다.
    # 18단계가 run_plans를 더했다.
    assert tables == {"projects", "devices", "runs", "samples", "run_targets", "llm_models", "llm_answers",
                      "device_links", "run_plans"}

    restarted = TestClient(main.create_app(), base_url="http://localhost")
    assert [p["id"] for p in restarted.get("/api/projects").json()] == [project_id]


def test_health(client):
    response = client.get("/api/health")
    assert (response.status_code, response.json()) == (200, {"status": "ok"})


def test_version_comes_from_version_py(client):
    response = client.get("/api/version")
    assert (response.status_code, response.json()) == (200, {"version": VERSION})


def test_project_crud(client):
    first = client.post("/api/projects", json={"name": "  첫째  "})
    assert first.status_code == 201
    assert first.json()["name"] == "첫째"
    assert set(first.json()) == {"id", "name", "created_at"}
    second = client.post("/api/projects", json={"name": "둘째"})
    assert second.status_code == 201
    assert [p["name"] for p in client.get("/api/projects").json()] == ["둘째", "첫째"]

    url = f"/api/projects/{first.json()['id']}"
    assert client.get(url).json() == first.json()
    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404
    assert client.delete(url).status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"name": "   "},
        {"name": "a", "start_date": "2026-12-01"},  # 19단계에서 기간을 뺐다
        {"name": "a", "end_date": "2026-12-01"},
        {"name": "a", "unknown": 1},
    ],
)
def test_project_invalid(client, body):
    assert client.post("/api/projects", json=body).status_code == 422
    assert client.get("/api/projects").json() == []


def test_project_saved_with_a_period_is_still_read(client, project_id):
    """19단계 이전에 기간을 넣은 프로젝트도 그대로 읽고, 저장된 값은 건드리지 않는다."""
    with closing(sqlite3.connect(db_path())) as conn, conn:
        conn.execute("UPDATE projects SET start_date = '2026-01-01', end_date = '2026-01-31' WHERE id = ?", (project_id,))
    body = client.get(f"/api/projects/{project_id}").json()
    assert set(body) == {"id", "name", "created_at"}
    assert [p["id"] for p in client.get("/api/projects").json()] == [project_id]
    with closing(sqlite3.connect(db_path())) as conn:
        assert conn.execute("SELECT start_date, end_date FROM projects").fetchall() == [("2026-01-01", "2026-01-31")]


def test_removed_plan_api_is_404(client, project_id):
    assert client.post("/api/plan/check", json={"text": "{}"}).status_code == 404
    assert client.post("/api/plan/apply", json={"text": "{}"}).status_code == 404
    assert client.get(f"/api/projects/{project_id}/plan").status_code == 404


def test_device_crud(client, project_id):
    url = f"/api/projects/{project_id}/devices"
    windows = client.post(url, json=WINDOWS)
    assert windows.status_code == 201
    assert windows.json()["port"] is None
    linux = client.post(url, json=LINUX)
    assert linux.status_code == 201
    assert linux.json()["port"] == 22
    assert client.post(url, json={**LINUX, "name": "WEB", "port": 2222}).json()["port"] == 2222
    assert [d["name"] for d in client.get(url).json()] == ["내 PC", "DB 서버", "WEB"]

    device_url = f"/api/devices/{linux.json()['id']}"
    assert client.delete(device_url).status_code == 204
    assert client.delete(device_url).status_code == 404
    assert len(client.get(url).json()) == 2


@pytest.mark.parametrize(
    "body",
    [
        {**LINUX, "name": " "},
        {**LINUX, "kind": "solaris"},  # 29단계: mac은 이제 맞는 종류다
        {**LINUX, "port": 0},
        {**LINUX, "port": 65536},
        {**LINUX, "key_path": "-----BEGIN OPENSSH PRIVATE KEY-----"},
        {**WINDOWS, "host": "192.0.2.10"},
        {**WINDOWS, "port": 22},
        {**WINDOWS, "username": "tester"},
        {**WINDOWS, "key_path": "C:/key"},
    ],
)
def test_device_invalid(client, project_id, body):
    url = f"/api/projects/{project_id}/devices"
    assert client.post(url, json=body).status_code == 422
    assert client.get(url).json() == []


@pytest.mark.parametrize("body", [
    {**LINUX, "host": " "},  # 15단계: 맵에 먼저 그리고 접속 정보는 나중에 넣으므로 host와 username은 비워도 된다
    {**LINUX, "username": None},
    {"name": "a", "kind": "linux"},
])
def test_linux_host_and_user_may_be_empty_for_the_map(client, project_id, body):
    response = client.post(f"/api/projects/{project_id}/devices", json=body)
    assert response.status_code == 201, response.text
    assert response.json()["is_vm"] is False


def test_password_is_rejected_without_echo(client, project_id):
    # 모델 전체 검증 오류에도 입력값이 섞이지 않는지 함께 본다(15단계: 주소 없는 Linux는 이제 422가 아니다).
    for body in (LINUX, {"name": "a", "kind": "windows"}):
        response = client.post(
            f"/api/projects/{project_id}/devices", json={**body, "password": "do-not-echo"}
        )
        assert response.status_code == 422
        assert "do-not-echo" not in response.text


def test_device_conflicts(client, project_id):
    url = f"/api/projects/{project_id}/devices"
    client.post(url, json=WINDOWS)
    client.post(url, json=LINUX)
    second_windows = client.post(url, json={**WINDOWS, "name": "다른 PC"})
    assert second_windows.status_code == 409
    assert "1대" in second_windows.json()["detail"]
    same_name = client.post(url, json=LINUX)
    assert same_name.status_code == 409
    assert "이름" in same_name.json()["detail"]

    other = client.post("/api/projects", json={"name": "다른 프로젝트"}).json()["id"]
    assert client.post(f"/api/projects/{other}/devices", json=WINDOWS).status_code == 201


def test_missing_project(client):
    assert client.get("/api/projects/999").status_code == 404
    assert client.get("/api/projects/999/devices").status_code == 404
    assert client.post("/api/projects/999/devices", json=LINUX).status_code == 404
    assert client.get(f"/api/projects/{2**63}").status_code == 422


def test_delete_project_cascades(client, project_id):
    client.post(f"/api/projects/{project_id}/devices", json=LINUX)
    with closing(connect()) as conn, conn:
        run_id = conn.execute(
            "INSERT INTO runs (project_id, name, status, started_at)"
            " VALUES (?, '측정', 'completed', '2026-12-26 10:00:00')",
            (project_id,),
        ).lastrowid
        conn.execute(
            "INSERT INTO samples VALUES (?, '2026-12-26 10:00:01', 'DB 서버', 'cpu_percent', 37.5)", (run_id,)
        )
    assert client.delete(f"/api/projects/{project_id}").status_code == 204
    with closing(connect()) as conn:
        for table in ("projects", "devices", "runs", "samples"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_untrusted_host_is_rejected(client):
    assert client.get("/api/health", headers={"Host": "evil.example"}).status_code == 400


@pytest.mark.parametrize("has_dist", [True, False])
def test_unknown_api_is_json_404(tmp_path, monkeypatch, has_dist):
    dist = tmp_path / "dist"
    if has_dist:
        dist.mkdir()
        (dist / "index.html").write_text("화면", encoding="utf-8")
    monkeypatch.setattr(main, "FRONTEND_DIST", dist)
    client = TestClient(main.create_app(), base_url="http://localhost")
    response = client.get("/api/nothing")
    assert response.status_code == 404
    assert response.json() == {"detail": "없는 주소입니다."}
    assert client.get("/").status_code == (200 if has_dist else 404)
    assert client.get("/api/health").status_code == 200
