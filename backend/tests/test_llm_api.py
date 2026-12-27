"""LLM 모델 API, 작업이 붙은 측정, 답변 조회, 키가 파일에 남지 않음, 복구. 가짜 서버와 가짜 장비를 쓴다."""

import json
import os
import time
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fake_llm import FakeLlm, ollama_done, ollama_piece, send
from perfmanager import config
from perfmanager.db import connect
from perfmanager.main import create_app
from perfmanager.runs import recover_interrupted
from run_fakes import FakeClock, FakeFactories

KEY = "sk-live-key-0123456789abcdef"


@pytest.fixture
def fake():
    server = FakeLlm()
    yield server
    server.close()


@pytest.fixture
def env():
    fakes = FakeFactories()
    clock = FakeClock()
    app = create_app(fakes, run_options={"clock": clock, "watch_sec": 0.05, "retry_sec": 0.2})
    client = TestClient(app, base_url="http://localhost")
    yield app, client, fakes, clock
    for run in list(app.state.runs._active.values()):
        run.abort()
        app.state.runs._forget(run.run_id)


def _project(client, name="비교"):
    return client.post("/api/projects", json={"name": name}).json()["id"]


def _model(client, project, fake, name="모델A", api="ollama", needs_key=False, base=None, model=None):
    body = {"name": name, "api": api, "base_url": base or fake.base, "model": model or name, "needs_key": needs_key}
    response = client.post(f"/api/projects/{project}/llm-models", json=body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _device(client, project, name, kind):
    body = {"name": name, "kind": kind}
    if kind == "linux":
        body.update({"host": "127.0.0.1", "port": 2222, "username": "tester", "key_path": "/unused/key"})
    return client.post(f"/api/projects/{project}/devices", json=body).json()["id"]


def _job(model_ids, prompts=("첫 질문", "둘째 질문"), **extra):
    job = {"type": "llm", "model_ids": list(model_ids), "prompts": list(prompts), "repeat": 1}
    job.update(extra)
    return job


def _start(client, project, job=None, device_ids=None, **extra):
    body = {"name": "모델 비교", "device_ids": device_ids or [], "interval_sec": 1}
    if job is not None:
        body["job"] = job
    body.update(extra)
    return client.post(f"/api/projects/{project}/runs", json=body)


def _wait_status(client, run_id, status, seconds=30):
    end = time.monotonic() + seconds
    info = {}
    while time.monotonic() < end:
        info = client.get(f"/api/runs/{run_id}").json()
        if info["status"] == status:
            return info
        time.sleep(0.1)
    return info


# ---- 모델 등록과 목록 ----

def test_model_crud_and_external_flag(env, fake):
    app, client, fakes, clock = env
    project = _project(client)
    created = client.post(f"/api/projects/{project}/llm-models", json={
        "name": "로컬", "api": "ollama", "base_url": "http://localhost:11434/", "model": "llama3", "needs_key": False})
    assert created.status_code == 201
    body = created.json()
    assert body["base_url"] == "http://localhost:11434"  # 끝의 / 는 뗀다
    assert body["external"] is False
    external = client.post(f"/api/projects/{project}/llm-models", json={
        "name": "클라우드", "api": "openai", "base_url": "https://api.example.com/v1", "model": "m", "needs_key": True})
    assert external.json()["external"] is True
    assert [m["name"] for m in client.get(f"/api/projects/{project}/llm-models").json()] == ["로컬", "클라우드"]
    assert client.delete(f"/api/llm-models/{body['id']}").status_code == 204
    assert client.delete(f"/api/llm-models/{body['id']}").status_code == 404


@pytest.mark.parametrize("url", ["ftp://x", "http://user:pw@host", "http://h?x=1", "http://h#frag", "http:///nohost"])
def test_bad_base_url_is_422(env, url):
    app, client, fakes, clock = env
    project = _project(client)
    response = client.post(f"/api/projects/{project}/llm-models", json={
        "name": "나쁜", "api": "ollama", "base_url": url, "model": "m"})
    assert response.status_code == 422


def test_model_and_device_names_cannot_collide(env, fake):
    app, client, fakes, clock = env
    project = _project(client)
    _device(client, project, "PC", "windows")
    response = client.post(f"/api/projects/{project}/llm-models", json={
        "name": "PC", "api": "ollama", "base_url": fake.base, "model": "m"})
    assert response.status_code == 409
    _model(client, project, fake, name="모델A")
    response = client.post(f"/api/projects/{project}/devices", json={"name": "모델A", "kind": "linux",
                                                                     "host": "h", "username": "u"})
    assert response.status_code == 409
    response = client.post(f"/api/projects/{project}/llm-models", json={
        "name": "perfmanager", "api": "ollama", "base_url": fake.base, "model": "m"})
    assert response.status_code == 422


def test_check_reports_model_found_and_connection_errors(env, fake):
    app, client, fakes, clock = env
    project = _project(client)
    model = _model(client, project, fake, name="llama3", model="llama3")
    fake.on("GET", "/api/tags", lambda h, body: send(h, 200, [json.dumps(
        {"models": [{"name": "llama3:latest"}]}).encode()], content_type="application/json"))
    assert client.post(f"/api/llm-models/{model}/check").json() == {"ok": True, "model_found": True}
    other = _model(client, project, fake, name="없음", model="없는모델")
    fake.on("GET", "/api/tags", lambda h, body: send(h, 200, [json.dumps({"models": []}).encode()],
                                                      content_type="application/json"))
    assert client.post(f"/api/llm-models/{other}/check").json()["model_found"] is False
    dead = client.post(f"/api/projects/{project}/llm-models", json={
        "name": "죽은", "api": "ollama", "base_url": "http://127.0.0.1:1", "model": "m"}).json()["id"]
    response = client.post(f"/api/llm-models/{dead}/check")
    assert response.status_code == 502 and "연결하지 못했습니다" in response.json()["detail"]


# ---- 작업이 붙은 측정 ----

def test_job_only_run_completes_by_itself_with_answers_and_samples(env, fake):
    app, client, fakes, clock = env
    project = _project(client)
    model = _model(client, project, fake, name="모델A")
    fake.on("POST", "/api/chat", lambda h, body: send(h, 200, [ollama_piece(f"답{len(fake.posts('/api/chat'))}"),
                                                                ollama_done(eval_count=4, eval_duration=2_000_000_000)]))
    response = _start(client, project, job=_job([model]))
    assert response.status_code == 201, response.text
    run_id = response.json()["id"]
    assert response.json()["job"]["model_ids"] == [model]
    info = _wait_status(client, run_id, "completed")
    assert info["status"] == "completed"
    assert [t["kind"] for t in info["targets"] if t["name"] == "모델A"] == ["llm"]
    answers = client.get(f"/api/runs/{run_id}/answers").json()
    assert [(a["prompt_index"], a["status"]) for a in answers] == [(1, "completed"), (2, "completed")], answers
    assert answers[0]["metrics"]["llm_tokens_per_sec"] == pytest.approx(2.0)
    samples = client.get(f"/api/runs/{run_id}/samples", params={"target": "모델A", "metric": "llm_output_tokens"}).json()
    assert [s["value"] for s in samples["samples"]] == [4, 4]
    stats = client.get(f"/api/runs/{run_id}/stats").json()
    target = [t for t in stats["targets"] if t["name"] == "모델A"][0]
    assert target["gaps"] == []  # LLM 대상은 측정 공백을 계산하지 않는다
    assert target["metrics"]["llm_output_tokens"]["count"] == 2
    listed = client.get(f"/api/projects/{project}/runs").json()
    assert listed[0]["job_type"] == "llm"


def test_job_with_devices_ends_when_job_finishes_and_device_keeps_going(env, fake):
    app, client, fakes, clock = env
    project = _project(client)
    _device(client, project, "PC", "windows")
    model = _model(client, project, fake, name="모델A")
    fake.on("POST", "/api/chat", lambda h, body: send(h, 200, [ollama_piece("답"), ollama_done()]))
    pc = client.get(f"/api/projects/{project}/devices").json()[0]["id"]
    run_id = _start(client, project, job=_job([model], prompts=("하나",)), device_ids=[pc]).json()["id"]
    info = _wait_status(client, run_id, "completed")
    assert info["status"] == "completed"  # 작업이 끝나면 장비가 아직 측정 중이어도 측정을 끝낸다
    assert {t["name"]: t["status"] for t in info["targets"]}["PC"] == "completed"


def test_run_needs_devices_or_a_job(env, fake):
    app, client, fakes, clock = env
    project = _project(client)
    assert _start(client, project).status_code == 422


def test_external_model_without_allow_external_sends_nothing(env, fake):
    app, client, fakes, clock = env
    project = _project(client)
    model = _model(client, project, fake, name="외부", api="openai", base="https://api.example.com/v1",
                   needs_key=True)
    response = _start(client, project, job=_job([model], api_keys={str(model): KEY}))
    assert response.status_code == 422
    assert "외부 서버로 질문을 보냅니다" in response.json()["detail"]
    assert fake.requests == []  # 질문은 하나도 나가지 않았다


def test_api_key_rules_are_422(env, fake):
    app, client, fakes, clock = env
    project = _project(client)
    keyed = _model(client, project, fake, name="키있음", api="openai", needs_key=True)
    plain = _model(client, project, fake, name="키없음", api="ollama", needs_key=False)
    assert _start(client, project, job=_job([keyed])).status_code == 422  # 키가 필요한데 없다
    assert _start(client, project, job=_job([plain], api_keys={str(plain): KEY})).status_code == 422  # 필요 없는데 보냈다
    assert _start(client, project, job=_job([plain], api_keys={str(keyed): KEY})).status_code == 422  # 고르지 않은 모델
    assert _start(client, project, job=_job([keyed], api_keys={str(keyed): "공백 있는 키"})).status_code == 422


def test_job_validation_limits_are_422(env, fake):
    app, client, fakes, clock = env
    project = _project(client)
    model = _model(client, project, fake)
    bad_jobs = [
        _job([model], prompts=("   ",)),
        _job([model], prompts=("가" * 20001,)),
        _job([model] * 2),
        _job(list(range(1000, 1011))),
        _job([model], repeat=21),
        _job([model], timeout_sec=5),
        _job([model], max_tokens=0),
        _job([model], temperature=3),
        _job([model], prompts=()),
    ]
    for job in bad_jobs:
        assert _start(client, project, job=job).status_code == 422, job


def test_unknown_model_is_422(env, fake):
    app, client, fakes, clock = env
    project = _project(client)
    assert _start(client, project, job=_job([99999])).status_code == 422


def test_deleting_a_model_used_by_a_running_run_is_409(env, fake):
    app, client, fakes, clock = env
    project = _project(client)
    model = _model(client, project, fake)
    fake.on("POST", "/api/chat", lambda h, body: (fake.release.wait(30), send(h, 200, [ollama_done()])))
    run_id = _start(client, project, job=_job([model])).json()["id"]
    assert client.delete(f"/api/llm-models/{model}").status_code == 409
    client.post(f"/api/runs/{run_id}/stop", json={})
    fake.release.set()


def test_device_failure_does_not_end_run_while_job_runs(env, fake):
    app, client, fakes, clock = env
    project = _project(client)
    _device(client, project, "PC", "windows")
    pc = client.get(f"/api/projects/{project}/devices").json()[0]["id"]
    model = _model(client, project, fake)
    fake.on("POST", "/api/chat", lambda h, body: (time.sleep(0.4), send(h, 200, [ollama_piece("답"), ollama_done()])))
    run_id = _start(client, project, job=_job([model], prompts=("a", "b", "c", "d")), device_ids=[pc]).json()["id"]
    time.sleep(0.2)
    fakes.by_name("PC")[0].fail_now()
    time.sleep(0.6)
    assert client.get(f"/api/runs/{run_id}").json()["status"] == "running"  # 작업이 진행 중이면 계속한다
    info = _wait_status(client, run_id, "failed", seconds=30)
    assert info["status"] == "failed"  # 장비가 실패했으므로 측정은 실패다
    assert {t["name"]: t["status"] for t in info["targets"]}["모델A"] == "completed"


def test_failed_model_makes_the_run_failed(env, fake):
    app, client, fakes, clock = env
    project = _project(client)
    model = _model(client, project, fake)
    fake.on("POST", "/api/chat", lambda h, body: send(h, 500, [b"no"]))
    run_id = _start(client, project, job=_job([model], prompts=("하나",))).json()["id"]
    info = _wait_status(client, run_id, "failed")
    assert info["status"] == "failed"
    target = {t["name"]: t for t in info["targets"]}["모델A"]
    assert target["status"] == "failed" and "500" in target["error"]


def test_stop_during_a_hanging_answer_finishes_quickly(env, fake):
    app, client, fakes, clock = env
    project = _project(client)
    model = _model(client, project, fake)
    fake.on("POST", "/api/chat", lambda h, body: (fake.release.wait(30), send(h, 200, [ollama_done()])))
    run_id = _start(client, project, job=_job([model], prompts=("하나", "둘"))).json()["id"]
    time.sleep(0.5)
    started = time.monotonic()
    response = client.post(f"/api/runs/{run_id}/stop", json={})
    elapsed = time.monotonic() - started
    fake.release.set()
    assert response.status_code == 200
    assert elapsed < 10
    assert response.json()["status"] == "failed"  # 완료된 답변이 없으므로 모델이 실패다
    answers = client.get(f"/api/runs/{run_id}/answers").json()
    assert [a["status"] for a in answers] == ["cancelled"]


def test_api_key_is_sent_but_never_written_to_disk_or_responses(env, fake):
    app, client, fakes, clock = env
    project = _project(client)
    model = _model(client, project, fake, name="키모델", api="openai", needs_key=True)
    fake.on("POST", "/v1/chat/completions", lambda h, body: send(h, 500, [f"oops {KEY}".encode()],
                                                                 content_type="text/event-stream"))
    base = fake.base
    # 모델 주소를 /v1 아래로 바꿔 다시 등록한다
    client.delete(f"/api/llm-models/{model}")
    model = client.post(f"/api/projects/{project}/llm-models", json={
        "name": "키모델", "api": "openai", "base_url": base + "/v1", "model": "키모델", "needs_key": True}).json()["id"]
    run_id = _start(client, project, job=_job([model], prompts=("하나",), api_keys={str(model): KEY})).json()["id"]
    info = _wait_status(client, run_id, "failed")
    assert info["status"] == "failed"
    assert fake.posts("/v1/chat/completions")[0]["auth"] == f"Bearer {KEY}"  # 보낼 때만 쓰였다
    assert KEY not in json.dumps(info, ensure_ascii=False)
    assert KEY not in json.dumps(client.get(f"/api/runs/{run_id}/answers").json(), ensure_ascii=False)
    assert "***" in json.dumps(client.get(f"/api/runs/{run_id}/answers").json(), ensure_ascii=False)
    data = Path(config.data_dir())
    for path in data.rglob("*"):
        if path.is_file():
            assert KEY.encode() not in path.read_bytes(), f"키가 {path}에 남았습니다"


def test_recovery_marks_llm_targets_failed_and_keeps_answers(env, fake):
    app, client, fakes, clock = env
    project = _project(client)
    model = _model(client, project, fake)
    with closing(connect()) as conn, conn:
        run_id = conn.execute(
            "INSERT INTO runs (project_id, name, interval_sec, status, started_at, job) VALUES (?, '중단', 1, 'running', ?, ?)",
            (project, "2026-12-26 10:00:00", json.dumps({"type": "llm", "model_ids": [model]}))).lastrowid
        conn.execute("INSERT INTO run_targets (run_id, device_id, name, kind, status) VALUES (?, NULL, '모델A', 'llm', 'running')",
                     (run_id,))
        conn.execute("INSERT INTO llm_answers (run_id, target, prompt_index, repeat_index, status, text, started_at, metrics)"
                     " VALUES (?, '모델A', 1, 1, 'completed', '남은 답', '2026-12-26 10:00:01', NULL)", (run_id,))
    assert recover_interrupted() == 1
    info = client.get(f"/api/runs/{run_id}").json()
    assert info["status"] == "failed"
    assert {t["name"]: t["status"] for t in info["targets"]}["모델A"] == "failed"
    assert client.get(f"/api/runs/{run_id}/answers").json()[0]["text"] == "남은 답"


def test_answers_of_a_device_run_are_empty(env, fake):
    app, client, fakes, clock = env
    project = _project(client)
    _device(client, project, "PC", "windows")
    pc = client.get(f"/api/projects/{project}/devices").json()[0]["id"]
    run_id = _start(client, project, device_ids=[pc]).json()["id"]
    assert client.get(f"/api/runs/{run_id}/answers").json() == []
    client.post(f"/api/runs/{run_id}/stop", json={})


def test_export_has_llm_sheet_with_text_kept_as_text(env, fake):
    from io import BytesIO
    from openpyxl import load_workbook
    app, client, fakes, clock = env
    project = _project(client, "엑셀")
    model = _model(client, project, fake, name="모델A")
    fake.on("POST", "/api/chat", lambda h, body: send(h, 200, [
        ollama_piece("=1+1 http://a 00123"), ollama_done(eval_count=4, eval_duration=2_000_000_000)]))
    run_id = _start(client, project, job=_job([model], prompts=("=HYPERLINK(\"x\")", "둘째"))).json()["id"]
    assert _wait_status(client, run_id, "completed")["status"] == "completed"
    response = client.get(f"/api/runs/{run_id}/export")
    assert response.status_code == 200
    book = load_workbook(BytesIO(response.content), data_only=True)
    names = book.sheetnames
    assert names.index("LLM 응답") == 3  # 측정 정보, 통계, 측정 공백 다음
    assert names.index("LLM 응답") < names.index("1_모델A")
    sheet = book["LLM 응답"]
    rows = [list(r) for r in sheet.iter_rows(values_only=True)]
    assert rows[0][:4] == ["질문 번호", "반복", "모델", "상태"]
    assert rows[1][:4] == [1, 1, "모델A", "완료"]
    assert rows[1][10] == '=HYPERLINK("x")'  # 질문도 글자다
    assert rows[1][11] == "=1+1 http://a 00123"  # 답변도 글자다
    assert sheet["L2"].data_type == "s" and sheet["K2"].data_type == "s"
    assert rows[1][8] == pytest.approx(2.0)  # 생성 속도
    gaps = [list(r) for r in book["측정 공백"].iter_rows(values_only=True)]
    assert gaps[1][0] == "없음"  # LLM 대상은 측정 공백을 계산하지 않는다
    stats = [list(r) for r in book["통계"].iter_rows(values_only=True)]
    assert any(r[1] == "첫 글자까지" and r[2] == "초" for r in stats)


def test_long_answer_is_cut_with_a_note(env, fake):
    from io import BytesIO
    from openpyxl import load_workbook
    from perfmanager.export import CELL_CUT, CELL_LIMIT
    app, client, fakes, clock = env
    project = _project(client, "긴답변")
    model = _model(client, project, fake, name="모델A")
    fake.on("POST", "/api/chat", lambda h, body: send(h, 200, [ollama_piece("가" * 40000), ollama_done()]))
    run_id = _start(client, project, job=_job([model], prompts=("하나",))).json()["id"]
    assert _wait_status(client, run_id, "completed")["status"] == "completed"  # 2,000,000자 안이라 완료다
    response = client.get(f"/api/runs/{run_id}/export")
    assert response.status_code == 200
    book = load_workbook(BytesIO(response.content), data_only=True)
    cell = book["LLM 응답"]["L2"].value
    assert len(cell) == CELL_LIMIT and cell.endswith(CELL_CUT)  # 셀 한도에 맞추고 안내를 붙인다
