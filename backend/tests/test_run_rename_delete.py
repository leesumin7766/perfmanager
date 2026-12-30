"""측정 이름 바꾸기(14)와 측정 지우기(15). 임시 데이터 폴더와 가짜 수집기만 쓴다."""

import os
import subprocess
import time
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from perfmanager import run_store
from perfmanager.config import data_dir
from perfmanager.db import connect
from perfmanager.main import create_app
from run_fakes import FakeClock, FakeFactories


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


def _project(client, devices):
    project = client.post("/api/projects", json={"name": "지우기"}).json()["id"]
    ids = {}
    for name, kind in devices:
        ids[name] = client.post(f"/api/projects/{project}/devices", json={"name": name, "kind": kind}).json()["id"]
    return project, ids


def _start(client, project, device_ids):
    response = client.post(f"/api/projects/{project}/runs", json={"name": "처음 이름", "device_ids": device_ids, "interval_sec": 1})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _wait_for(predicate, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


def _row_count(sql, *args):
    with closing(connect()) as conn:
        return conn.execute(sql, args).fetchone()[0]


def _finished_run(client, project, ids):
    run_id = _start(client, project, [ids["내 PC"]])
    assert _wait_for(lambda: _row_count("SELECT COUNT(*) FROM samples WHERE run_id = ?", run_id) > 0, 5)
    assert client.post(f"/api/runs/{run_id}/stop", json={}).status_code == 200
    return run_id


# ---- 14. 이름 바꾸기 ----

def test_rename_a_finished_run(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("내 PC", "windows")])
    run_id = _finished_run(client, project, ids)
    response = client.patch(f"/api/runs/{run_id}", json={"name": "  새 이름  "})
    assert response.status_code == 200
    assert response.json()["name"] == "새 이름"
    assert _row_count("SELECT COUNT(*) FROM runs WHERE id = ? AND name = ?", run_id, "새 이름") == 1


def test_rename_a_running_run_is_allowed(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("내 PC", "windows")])
    run_id = _start(client, project, [ids["내 PC"]])
    assert client.patch(f"/api/runs/{run_id}", json={"name": "진행 중 이름"}).status_code == 200
    client.post(f"/api/runs/{run_id}/stop", json={})


def test_rename_rejects_empty_name_and_missing_run(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("내 PC", "windows")])
    run_id = _finished_run(client, project, ids)
    assert client.patch(f"/api/runs/{run_id}", json={"name": "   "}).status_code == 422
    assert client.patch("/api/runs/999999", json={"name": "없는 측정"}).status_code == 404


# ---- 15. 지우기 ----

def test_delete_a_running_run_is_409_and_keeps_it(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("내 PC", "windows")])
    run_id = _start(client, project, [ids["내 PC"]])
    response = client.delete(f"/api/runs/{run_id}")
    assert response.status_code == 409
    assert "먼저 종료하세요" in response.json()["detail"]
    assert _row_count("SELECT COUNT(*) FROM runs WHERE id = ?", run_id) == 1
    client.post(f"/api/runs/{run_id}/stop", json={})


def test_delete_a_finished_run_removes_rows_and_folder(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("내 PC", "windows")])
    run_id = _finished_run(client, project, ids)
    folder = data_dir() / "runs" / str(run_id)
    assert folder.is_dir()
    assert client.delete(f"/api/runs/{run_id}").status_code == 204
    assert _row_count("SELECT COUNT(*) FROM runs WHERE id = ?", run_id) == 0
    assert _row_count("SELECT COUNT(*) FROM samples WHERE run_id = ?", run_id) == 0
    assert _row_count("SELECT COUNT(*) FROM run_targets WHERE run_id = ?", run_id) == 0
    assert not folder.exists()
    assert client.delete(f"/api/runs/{run_id}").status_code == 404


def test_leftover_folder_gives_200_with_the_reason_and_the_rows_stay_deleted(env, monkeypatch):
    app, client, fakes, clock = env
    project, ids = _project(client, [("내 PC", "windows")])
    run_id = _finished_run(client, project, ids)
    monkeypatch.setattr(run_store.shutil, "rmtree", lambda *args, **kwargs: None)  # 폴더를 못 지운 것처럼
    response = client.delete(f"/api/runs/{run_id}")
    assert response.status_code == 200
    assert "지우지 못" in response.json()["folder_kept"]
    assert _row_count("SELECT COUNT(*) FROM runs WHERE id = ?", run_id) == 0


def test_a_new_run_never_reuses_a_leftover_folder(env, monkeypatch):
    app, client, fakes, clock = env
    project, ids = _project(client, [("내 PC", "windows")])
    run_id = _finished_run(client, project, ids)
    monkeypatch.setattr(run_store.shutil, "rmtree", lambda *args, **kwargs: None)
    client.delete(f"/api/runs/{run_id}")
    assert (data_dir() / "runs" / str(run_id)).is_dir()
    assert run_store.next_run_id(data_dir() / "runs") > run_id


def test_folder_outside_runs_or_a_link_is_never_removed(tmp_path):
    runs_dir = tmp_path / "data" / "runs"
    runs_dir.mkdir(parents=True)
    outside = tmp_path / "other"
    outside.mkdir()
    keep = outside / "keep.txt"
    keep.write_text("남겨야 합니다", encoding="utf-8")
    link = runs_dir / "7"
    try:
        os.symlink(outside, link, target_is_directory=True)
    except OSError:
        # 심볼릭 링크 권한이 없으면 정션(관리자 권한 없이 만들 수 있다)으로 시험한다
        done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True)
        if done.returncode != 0:
            pytest.skip("이 PC에서 링크를 만들 수 없습니다")
    reason = run_store.remove_run_folder(7, runs_dir)
    assert reason is not None and "링크" in reason
    assert keep.exists()
    assert os.path.lexists(runs_dir / "7")


def test_missing_folder_is_not_an_error(tmp_path):
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    assert run_store.remove_run_folder(3, runs_dir) is None
