"""조회 API(4-4 1, 2번): samples와 stats. 값은 저장소에 직접 넣어 기대값을 정한다."""

from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from perfmanager import run_store
from perfmanager.collectors.base import Sample
from perfmanager.db import connect
from perfmanager.main import create_app
from run_fakes import FakeClock, FakeFactories


@pytest.fixture
def env():
    fakes = FakeFactories()
    app = create_app(fakes, run_options={"clock": FakeClock(), "watch_sec": 0.05, "retry_sec": 0.2})
    client = TestClient(app, base_url="http://localhost")
    yield app, client, fakes
    for run in list(app.state.runs._active.values()):
        run.abort()
        app.state.runs._forget(run.run_id)


def _finished_run(client, devices):
    project = client.post("/api/projects", json={"name": "조회"}).json()["id"]
    url = f"/api/projects/{project}/devices"
    ids = {name: client.post(url, json={"name": name, "kind": kind,
                                        **({"host": "127.0.0.1", "port": 2222, "username": "t",
                                            "key_path": "/k"} if kind == "linux" else {})}).json()["id"]
           for name, kind in devices}
    run_id = client.post(f"/api/projects/{project}/runs", json={
        "name": "측정", "device_ids": list(ids.values()), "interval_sec": 1}).json()["id"]
    return run_id


def _sample(moment, metric, value, target="내 PC"):
    return Sample(moment, target, metric, value)


# ---- samples ----

def test_samples_validation_and_404s(env):
    app, client, fakes = env
    run_id = _finished_run(client, [("내 PC", "windows")])
    client.post(f"/api/runs/{run_id}/stop", json={})
    assert client.get(f"/api/runs/{run_id}/samples", params={"metric": "cpu_percent"}).status_code == 422
    assert client.get(f"/api/runs/{run_id}/samples", params={"target": "내 PC"}).status_code == 422
    url = f"/api/runs/{run_id}/samples"
    base = {"target": "내 PC", "metric": "cpu_percent"}
    assert client.get(url, params={**base, "after": "2026-12-26 10:00"}).status_code == 422
    assert client.get(url, params={**base, "after": "2026-13-26 10:00:00"}).status_code == 422
    assert client.get(f"/api/runs/999999/samples", params=base).status_code == 404
    assert client.get(url, params={"target": "없는 장비", "metric": "cpu_percent"}).status_code == 404


def test_samples_are_ordered_by_time_and_after_filters(env):
    app, client, fakes = env
    run_id = _finished_run(client, [("내 PC", "windows")])
    client.post(f"/api/runs/{run_id}/stop", json={})
    with closing(connect()) as conn, conn:  # 수집기가 낸 실제 시각의 값을 지우고, 이 테스트의 값만 남긴다
        conn.execute("DELETE FROM samples WHERE run_id = ?", (run_id,))
    run_store.save_samples(run_id, [
        ("내 PC", _sample("2026-12-26 10:00:03", "cpu_percent", 3.0)),
        ("내 PC", _sample("2026-12-26 10:00:01", "cpu_percent", 1.0)),
        ("내 PC", _sample("2026-12-26 10:00:02", "cpu_percent", 2.0)),
        ("내 PC", _sample("2026-12-26 10:00:02", "mem_percent", 9.0)),
    ])
    url = f"/api/runs/{run_id}/samples"
    body = client.get(url, params={"target": "내 PC", "metric": "cpu_percent"}).json()
    assert [s["time"] for s in body["samples"]] == ["2026-12-26 10:00:01", "2026-12-26 10:00:02",
                                                     "2026-12-26 10:00:03"]
    assert [s["value"] for s in body["samples"]] == [1.0, 2.0, 3.0]
    after = client.get(url, params={"target": "내 PC", "metric": "cpu_percent",
                                    "after": "2026-12-26 10:00:02"}).json()
    assert [s["value"] for s in after["samples"]] == [3.0]  # 그 시각보다 뒤의 값만
    empty = client.get(url, params={"target": "내 PC", "metric": "disk_read_bytes_per_sec"}).json()
    assert empty["samples"] == []  # 값이 없는 지표는 빈 목록


# ---- stats ----

def test_stats_endpoint_matches_stored_values_by_hand(env):
    app, client, fakes = env
    run_id = _finished_run(client, [("내 PC", "windows")])
    client.post(f"/api/runs/{run_id}/stop", json={})
    with closing(connect()) as conn, conn:  # 커밋까지 해야 반영된다
        conn.execute("UPDATE runs SET started_at = ?, ended_at = ? WHERE id = ?",
                     ("2026-12-26 10:00:00", "2026-12-26 10:00:06", run_id))
        conn.execute("DELETE FROM samples WHERE run_id = ?", (run_id,))  # 가짜 수집기가 종료 전에 만든 값을 지운다
    run_store.save_samples(run_id, [
        ("내 PC", _sample(f"2026-12-26 10:00:0{s}", "cpu_percent", float(v)))
        for s, v in [(1, 10), (2, 20), (3, 30), (4, 40), (6, 60)]])  # 5초에 값이 없다
    body = client.get(f"/api/runs/{run_id}/stats").json()
    assert body["run_id"] == run_id
    pc = [t for t in body["targets"] if t["name"] == "내 PC"][0]
    cpu = pc["metrics"]["cpu_percent"]
    # 값 10, 20, 30, 40, 60: 개수 5, 평균 32, 최대 60
    # 95백분위: 위치 0.95 × 4 = 3.8 → 40 + (60 − 40) × 0.8 = 56
    assert cpu == {"count": 5, "avg": 32.0, "max": 60.0, "p95": pytest.approx(56.0)}
    # 시작 10:00:00 → 첫 값 1초 뒤(기준 12초 미만), 4초 → 6초는 2초 차이(기준 3초 미만), 마지막 값 6초 = 끝 6초
    assert pc["gaps"] == []


def test_stats_mark_no_gap_for_linux_while_running(env):
    app, client, fakes = env
    run_id = _finished_run(client, [("DB 서버", "linux")])
    body = client.get(f"/api/runs/{run_id}/stats").json()
    linux = body["targets"][0]
    assert linux["name"] == "DB 서버"
    assert linux["gaps"] == []  # 진행 중이고 값이 없으니 공백이 아니다
    assert linux["metrics"] == {}
    client.post(f"/api/runs/{run_id}/stop", json={})  # 정리
