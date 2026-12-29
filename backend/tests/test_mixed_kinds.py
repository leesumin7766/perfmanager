"""섞인 측정: 이 PC, Linux, 원격 Windows, Mac을 함께 시작한다. 원격 Windows는 일부러 시작하지 못하게 하고,
나머지는 값을 낸 뒤 종료한다. 목록의 장비 수, 저장된 값, 엑셀 두 방식을 확인한다. 가짜 수집기를 쓴다."""

import io
import threading
import time
import zipfile
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from perfmanager.db import connect
from perfmanager.main import create_app
from run_fakes import FakeClock, FakeFactories


@pytest.fixture
def env(temp_data_dir):
    fakes = FakeFactories()
    clock = FakeClock()
    app = create_app(fakes, run_options={"clock": clock, "watch_sec": 0.05, "retry_sec": 0.2})
    client = TestClient(app, base_url="http://localhost")
    yield app, client, fakes
    for run in list(app.state.runs._active.values()):
        run.abort()
        app.state.runs._forget(run.run_id)


def _count(run_id, name):
    with closing(connect()) as conn:
        return conn.execute("SELECT COUNT(*) FROM samples WHERE run_id = ? AND target = ?", (run_id, name)).fetchone()[0]


def _wait_for(predicate, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


def test_mixed_run_starts_all_kinds_and_remote_failure_is_only_that_device(env):
    app, client, fakes = env
    project = client.post("/api/projects", json={"name": "섞임"}).json()["id"]
    url = f"/api/projects/{project}/devices"
    ids = {
        "이 PC": client.post(url, json={"name": "이 PC", "kind": "windows"}).json()["id"],
        "서버": client.post(url, json={"name": "서버", "kind": "linux", "host": "127.0.0.1", "port": 2222,
                                      "username": "tester", "key_path": "/unused/key"}).json()["id"],
        "원격": client.post(url, json={"name": "원격", "kind": "windows_remote", "host": "10.0.0.7",
                                      "username": "admin", "key_path": "/unused/key"}).json()["id"],
        "맥": client.post(url, json={"name": "맥", "kind": "mac", "host": "10.0.0.8",
                                    "username": "me", "key_path": "/unused/key"}).json()["id"],
    }
    fakes.start_errors["원격"] = "시험용 시작 실패"  # 원격 Windows만 시작하지 못한다

    response = client.post(f"/api/projects/{project}/runs", json={
        "name": "섞인 측정", "device_ids": list(ids.values()), "interval_sec": 1})
    assert response.status_code == 201, response.text
    run_id = response.json()["id"]

    with closing(connect()) as conn:
        kinds = {row["name"]: row["kind"] for row in conn.execute(
            "SELECT name, kind FROM run_targets WHERE run_id = ?", (run_id,))}
    assert kinds["이 PC"] == "windows"
    assert kinds["서버"] == "linux"
    assert kinds["원격"] == "windows_remote"
    assert kinds["맥"] == "mac"
    assert kinds["perfmanager"] == "self"

    info = client.get(f"/api/runs/{run_id}").json()
    assert info["not_started_devices"] == 1  # 원격 Windows만 세었다

    listed = [row for row in client.get(f"/api/projects/{project}/runs").json() if row["id"] == run_id][0]
    assert listed["has_devices"] is True
    assert listed["not_started_devices"] == 1

    assert _wait_for(lambda: _count(run_id, "맥") > 0 and _count(run_id, "이 PC") > 0)
    assert _count(run_id, "원격") == 0  # 시작하지 못한 장비에는 값이 없다(0으로 채우지 않는다)

    app.state.runs.stop(run_id, False)
    with closing(connect()) as conn:
        assert conn.execute("SELECT status FROM runs WHERE id = ?", (run_id,)).fetchone()[0] == "completed"
        states = {row["name"]: row["status"] for row in conn.execute(
            "SELECT name, status FROM run_targets WHERE run_id = ?", (run_id,))}
    assert states["원격"] == "failed"
    assert states["맥"] == "completed"
    assert states["이 PC"] == "completed"

    # 엑셀 한 파일: 메모리를 낸 장비 가운데 계산 기준이 다른 것(Linux와 Mac)이 있으므로 안내가 나온다
    book_bytes = client.get(f"/api/runs/{run_id}/export").content
    book = load_workbook(io.BytesIO(book_bytes), read_only=True)
    sheets = book.sheetnames
    assert any(name.endswith("_맥") for name in sheets)  # 시트 이름은 번호_장비 이름이다
    assert not any(name.endswith("_원격") for name in sheets)  # 시작하지 못한 장비는 시트가 없다
    info_rows = [str(cell) for row in book["측정 정보"].iter_rows(values_only=True) for cell in row if cell]
    # 이 PC의 가짜는 CPU만 내므로 메모리 기준은 Linux와 Mac뿐이다(계산 기준이 다른 둘)
    assert "메모리는 Linux와 Mac의 계산 기준이 달라 직접 비교할 때 주의하세요." in info_rows

    # 장비마다 파일 나누기(zip)
    split = client.get(f"/api/runs/{run_id}/export?split=device")
    assert split.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(split.content)).namelist()
    assert any("맥" in name for name in names)
    assert any("원격" in name for name in names)  # 시작하지 못한 장비도 이유가 적힌 파일을 받는다


def test_values_before_the_run_starts_are_not_stored(env):
    """먼저 시작한 Mac은 다른 장비를 기다리는 동안에도 값을 낸다. 그 값은 이 측정의 값이 아니다."""
    app, client, fakes = env
    project = client.post("/api/projects", json={"name": "기다림"}).json()["id"]
    url = f"/api/projects/{project}/devices"
    ids = [client.post(url, json={"name": name, "kind": kind, "host": "10.0.0.8", "username": "me",
                                  "key_path": "/unused/key"}).json()["id"]
           for name, kind in (("맥", "mac"), ("느린 서버", "linux"))]
    fakes.block_start = threading.Event()  # Linux의 시작을 붙잡는다
    threading.Timer(2.2, fakes.block_start.set).start()
    response = client.post(f"/api/projects/{project}/runs", json={
        "name": "기다림", "device_ids": ids, "interval_sec": 1})
    assert response.status_code == 201, response.text
    run_id = response.json()["id"]
    assert _wait_for(lambda: _count(run_id, "맥") > 0)
    app.state.runs.stop(run_id, False)
    with closing(connect()) as conn:
        run = conn.execute("SELECT started_at, ended_at FROM runs WHERE id = ?", (run_id,)).fetchone()
        first, last = conn.execute("SELECT MIN(time), MAX(time) FROM samples WHERE run_id = ? AND target = '맥'",
                                   (run_id,)).fetchone()
    assert run["started_at"] <= first
    assert last <= run["ended_at"]
