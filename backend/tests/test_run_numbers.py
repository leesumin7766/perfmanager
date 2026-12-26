"""5단계 서버 변경: 측정 번호 재사용 결함, 프로젝트 삭제 때 측정 폴더 정리, /api/runs/active."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from perfmanager import run_store
from perfmanager.main import create_app
from run_fakes import FakeClock, FakeFactories


@pytest.fixture
def env(tmp_path):
    fakes = FakeFactories()
    app = create_app(fakes, run_options={"clock": FakeClock(), "watch_sec": 0.05, "retry_sec": 0.2})
    client = TestClient(app, base_url="http://localhost")
    yield app, client, fakes, tmp_path / "runs"
    for run in list(app.state.runs._active.values()):
        run.abort()
        app.state.runs._forget(run.run_id)


def _project_with_windows(client, name):
    project = client.post("/api/projects", json={"name": name}).json()["id"]
    device = client.post(f"/api/projects/{project}/devices", json={"name": "내 PC", "kind": "windows"}).json()["id"]
    return project, device


def _start(client, project, device, name="측정"):
    return client.post(f"/api/projects/{project}/runs", json={"name": name, "device_ids": [device]})


def test_run_after_project_delete_does_not_collide_with_old_folder(env):
    app, client, fakes, runs_dir = env
    project, device = _project_with_windows(client, "첫째")
    first = _start(client, project, device)
    assert first.status_code == 201
    first_id = first.json()["id"]
    client.post(f"/api/runs/{first_id}/stop", json={})
    assert (runs_dir / str(first_id)).is_dir()
    assert client.delete(f"/api/projects/{project}").status_code == 204
    assert not (runs_dir / str(first_id)).exists()  # 그 프로젝트의 측정 폴더는 지워졌다

    project2, device2 = _project_with_windows(client, "둘째")
    second = _start(client, project2, device2)
    assert second.status_code == 201, second.text  # 예전에는 "File exists"로 502가 났다
    assert (runs_dir / str(second.json()["id"])).is_dir()  # 새 측정 폴더가 만들어졌다
    client.post(f"/api/runs/{second.json()['id']}/stop", json={})


def test_leftover_folder_is_not_reused_or_deleted_by_failed_start(env):
    app, client, fakes, runs_dir = env
    leftover = runs_dir / "1"
    leftover.mkdir(parents=True)
    (leftover / "marker.txt").write_text("옛 측정", encoding="utf-8")
    project, device = _project_with_windows(client, "새")
    fakes.start_errors["내 PC"] = "테스트 실패"
    response = _start(client, project, device)
    assert response.status_code == 502
    assert (leftover / "marker.txt").read_text(encoding="utf-8") == "옛 측정"  # 옛 폴더는 그대로
    assert not any(p.name != "1" for p in runs_dir.iterdir())  # 이번 측정이 만든 폴더만 지워졌다


def test_new_run_skips_existing_numeric_folder(env):
    app, client, fakes, runs_dir = env
    (runs_dir / "7").mkdir(parents=True)
    (runs_dir / "7" / "keep.txt").write_text("남김", encoding="utf-8")
    project, device = _project_with_windows(client, "번호")
    response = _start(client, project, device)
    assert response.status_code == 201
    new_id = response.json()["id"]
    assert new_id > 7  # 폴더 번호보다 커야 한다
    assert (runs_dir / "7" / "keep.txt").exists()
    client.post(f"/api/runs/{new_id}/stop", json={})


def test_project_delete_succeeds_even_if_folder_cannot_be_removed(env):
    app, client, fakes, runs_dir = env
    project, device = _project_with_windows(client, "잠김")
    run_id = _start(client, project, device).json()["id"]
    client.post(f"/api/runs/{run_id}/stop", json={})

    def locked(path, *args, **kwargs):
        raise PermissionError("잠긴 파일")

    # 저장 모듈이 쓰는 shutil 이름만 바꾼다. 프로세스 전체의 rmtree는 건드리지 않는다.
    original = run_store.shutil
    run_store.shutil = SimpleNamespace(rmtree=locked)
    try:
        assert client.delete(f"/api/projects/{project}").status_code == 204  # 폴더를 못 지워도 삭제는 성공
    finally:
        run_store.shutil = original
    project2, device2 = _project_with_windows(client, "다음")
    response = _start(client, project2, device2)
    assert response.status_code == 201
    assert response.json()["id"] != run_id
    client.post(f"/api/runs/{response.json()['id']}/stop", json={})


def test_delete_project_removes_only_its_run_folders(env):
    app, client, fakes, runs_dir = env
    project, device = _project_with_windows(client, "지울것")
    run_id = _start(client, project, device).json()["id"]
    client.post(f"/api/runs/{run_id}/stop", json={})
    other = runs_dir / "50"
    other.mkdir(parents=True)
    (other / "keep.txt").write_text("다른 측정", encoding="utf-8")
    assert client.delete(f"/api/projects/{project}").status_code == 204
    assert not (runs_dir / str(run_id)).exists()
    assert (other / "keep.txt").read_text(encoding="utf-8") == "다른 측정"


def test_active_endpoint_is_null_then_the_running_run(env):
    app, client, fakes, runs_dir = env
    assert client.get("/api/runs/active").json() is None
    project, device = _project_with_windows(client, "활성")
    run_id = _start(client, project, device).json()["id"]
    active = client.get("/api/runs/active").json()
    assert active["id"] == run_id and active["status"] == "running"
    client.post(f"/api/runs/{run_id}/stop", json={})
    assert client.get("/api/runs/active").json() is None
