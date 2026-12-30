"""고른 시간만큼 재기(30단계 사이클 6). 가짜 수집기와 가짜 시계를 쓴다.

한 시각에 지표 4개가 온다. 장비마다 서로 다른 시각을 측정 시간 // 간격개만 남기고,
채운 시각의 지표는 모두 남긴다. 그 시각보다 늦은 값이 온 뒤에야 끝낸다(한 간격 + 2초까지).
"""

import threading
import time
from contextlib import closing
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from perfmanager import runs as runs_module
from perfmanager.collectors.base import Sample
from perfmanager.db import connect
from perfmanager.main import create_app
from run_fakes import FakeClock, FakeFactories, FakeWindows

BASE = datetime(2020, 1, 1, 0, 0, 0)  # 측정 시작 시각(runs.py의 now_text를 이것으로 바꾼다)
METRICS = ["cpu_percent", "mem_percent", "disk_read_bytes_per_sec", "disk_write_bytes_per_sec"]


def at(second: int) -> str:
    return (BASE + timedelta(seconds=second)).strftime("%Y-%m-%d %H:%M:%S")


def rows(*seconds: int, metrics=METRICS) -> list:
    """시각마다 지표를 한 줄로 보낸다."""
    return [(at(s), metric, float(s)) for s in seconds for metric in metrics]


def scripted_emit(self):
    """FakeWindows 대신 쓴다: 준비된 값을 보내고, 늦은 값은 테스트가 풀어 줄 때 보낸다."""
    owner = self._owner
    for moment, metric, value in owner.script:
        self._on_sample(Sample(moment, self.name, metric, value))
    owner.first_sent.set()
    owner.release.wait(5)
    for moment, metric, value in owner.late:
        self._on_sample(Sample(moment, self.name, metric, value))
    self._halt.wait()


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(FakeWindows, "_emit", scripted_emit)
    monkeypatch.setattr(runs_module, "now_text", lambda: BASE.strftime("%Y-%m-%d %H:%M:%S"))
    fakes = FakeFactories()
    fakes.script = []
    fakes.late = []
    fakes.first_sent = threading.Event()
    fakes.release = threading.Event()
    fakes.release.set()
    clock = FakeClock()
    app = create_app(fakes, run_options={"clock": clock, "watch_sec": 0.05, "retry_sec": 0.2})
    client = TestClient(app, base_url="http://localhost")
    yield app, client, fakes, clock
    fakes.release.set()
    for run in list(app.state.runs._active.values()):
        run.abort()
        app.state.runs._forget(run.run_id)


def _project(client, devices):
    project = client.post("/api/projects", json={"name": "고른 시간"}).json()["id"]
    ids = {}
    for name, kind in devices:
        body = {"name": name, "kind": kind}
        if kind == "linux":
            body.update({"host": "127.0.0.1", "port": 2222, "username": "tester", "key_path": "/unused/key"})
        ids[name] = client.post(f"/api/projects/{project}/devices", json=body).json()["id"]
    return project, ids


def _start(client, project, device_ids, interval_sec=1, duration_sec=None):
    body = {"name": "측정", "device_ids": device_ids, "interval_sec": interval_sec}
    if duration_sec is not None:
        body["duration_sec"] = duration_sec
    response = client.post(f"/api/projects/{project}/runs", json=body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _per_metric(run_id, name):
    with closing(connect()) as conn:
        found = conn.execute("SELECT metric, COUNT(*) FROM samples WHERE run_id = ? AND target = ? GROUP BY metric",
                             (run_id, name)).fetchall()
        return {metric: count for metric, count in found}


def _times(run_id, name):
    with closing(connect()) as conn:
        found = conn.execute("SELECT DISTINCT time FROM samples WHERE run_id = ? AND target = ?", (run_id, name)).fetchall()
        return {row[0] for row in found}


def _run_row(run_id):
    with closing(connect()) as conn:
        return dict(conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone())


def _wait_for(predicate, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


def test_five_seconds_at_one_second_keeps_five_times_for_every_metric(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("내 PC", "windows")])
    fakes.script = rows(1, 2, 3, 4, 5, 6)  # 6초째 값은 한도를 넘는다
    run_id = _start(client, project, [ids["내 PC"]], duration_sec=5)
    clock.advance(5)
    assert _wait_for(lambda: _run_row(run_id)["status"] == "completed", 5)
    assert _per_metric(run_id, "내 PC") == {m: 5 for m in METRICS}
    assert _times(run_id, "내 PC") == {at(s) for s in range(1, 6)}


def test_ten_seconds_at_five_second_interval_keeps_two_times(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("내 PC", "windows")])
    fakes.script = rows(5, 10, 15, 20)
    run_id = _start(client, project, [ids["내 PC"]], interval_sec=5, duration_sec=10)
    clock.advance(10)
    assert _wait_for(lambda: _run_row(run_id)["status"] == "completed", 5)
    assert _per_metric(run_id, "내 PC") == {m: 2 for m in METRICS}
    assert _times(run_id, "내 PC") == {at(5), at(10)}


def test_late_metric_of_the_last_kept_time_arrives_within_the_quiet_period_and_is_kept(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("내 PC", "windows")])
    fakes.script = rows(1, 2, 3, 4) + [(at(5), m, 5.0) for m in METRICS[:3]]  # 5초의 네 번째 지표가 아직 없다
    fakes.late = [(at(5), METRICS[3], 5.0)] + rows(6)
    fakes.release.clear()
    run_id = _start(client, project, [ids["내 PC"]], duration_sec=5)
    assert _wait_for(fakes.first_sent.is_set, 5)
    clock.advance(4.8)  # 시간이 거의 다 찼다
    time.sleep(0.2)
    assert _run_row(run_id)["status"] == "running"
    fakes.release.set()  # 5초의 네 번째 지표와 6초의 값이 0.2초 안에 온다
    time.sleep(0.2)
    clock.advance(0.4)  # 끝 시각이 지났다
    assert _wait_for(lambda: _run_row(run_id)["status"] == "completed", 5)
    assert _per_metric(run_id, "내 PC") == {m: 5 for m in METRICS}
    assert at(6) not in _times(run_id, "내 PC")


def test_run_ends_after_half_a_second_of_quiet_once_the_quota_is_full(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("내 PC", "windows")])
    fakes.script = rows(1, 2, 3, 4, 5)  # 6초의 값은 오지 않는다
    run_id = _start(client, project, [ids["내 PC"]], duration_sec=5)
    assert _wait_for(lambda: _count_times(run_id, "내 PC") == 5, 5)
    clock.advance(5)  # 끝 시각이 지났고 마지막 값에서 5초가 지났다
    assert _wait_for(lambda: _run_row(run_id)["status"] == "completed", 5)
    assert _per_metric(run_id, "내 PC") == {m: 5 for m in METRICS}


def _count_times(run_id, name):
    return len(_times(run_id, name))


def test_linux_keeps_five_times_for_every_metric(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("DB 서버", "linux")])
    original = fakes.linux

    def linux_with_script(*args, **kwargs):  # 가짜 Linux가 만들어질 때 준비된 값을 넣는다(원격 로그를 끝에 받는 길)
        fake = original(*args, **kwargs)
        fake.script = rows(1, 2, 3, 4, 5, 6)
        return fake

    fakes.linux = linux_with_script
    run_id = _start(client, project, [ids["DB 서버"]], duration_sec=5)
    clock.advance(5)
    assert _wait_for(lambda: _run_row(run_id)["status"] == "completed", 5)
    assert _per_metric(run_id, "DB 서버") == {m: 5 for m in METRICS}
    assert _times(run_id, "DB 서버") == {at(s) for s in range(1, 6)}


def test_device_without_values_waits_only_one_interval_plus_two_seconds(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("내 PC", "windows")])
    run_id = _start(client, project, [ids["내 PC"]], duration_sec=5)
    clock.advance(5 + 2.5)  # 끝난 뒤 2.5초: 한 간격 + 2초 안이라 아직 기다린다
    time.sleep(0.3)
    assert _run_row(run_id)["status"] == "running"
    clock.advance(1)  # 끝난 뒤 3.5초: 기다림이 끝나 측정을 끝낸다
    assert _wait_for(lambda: _run_row(run_id)["status"] == "failed", 5)
    assert _per_metric(run_id, "내 PC") == {}


def test_direct_stop_ends_at_once_and_keeps_every_value(env):
    app, client, fakes, clock = env
    project, ids = _project(client, [("내 PC", "windows")])
    fakes.script = rows(*range(1, 13))  # 시간을 고르지 않으면 한도가 없다
    run_id = _start(client, project, [ids["내 PC"]])
    assert _wait_for(lambda: sum(_per_metric(run_id, "내 PC").values()) >= 40, 5)
    response = client.post(f"/api/runs/{run_id}/stop", json={})
    assert response.status_code == 200
    assert response.json()["status"] == "completed"
    assert _per_metric(run_id, "내 PC") == {m: 12 for m in METRICS}
