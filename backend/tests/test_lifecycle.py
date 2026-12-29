"""정상 종료(lifespan), 비정상 종료 복구, 자체 사용량 기록을 확인한다."""

import subprocess
import sys
import threading
import time
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from perfmanager import run_store
from perfmanager.db import connect
from perfmanager.main import create_app
from perfmanager.selfusage import SelfSampler, cpu_percent
from run_fakes import FakeClock, FakeFactories

BACKEND = Path(__file__).resolve().parents[1]


def _make_app(fakes=None):
    fakes = fakes or FakeFactories()
    return create_app(fakes, run_options={"clock": FakeClock(), "watch_sec": 0.05, "retry_sec": 0.2}), fakes


def _run_row(run_id):
    with closing(connect()) as conn:
        return dict(conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone())


def _target(run_id, name):
    with closing(connect()) as conn:
        return dict(conn.execute("SELECT * FROM run_targets WHERE run_id = ? AND name = ?",
                                 (run_id, name)).fetchone())


# ---- 비정상 종료 복구(lifespan 시작) ----

def test_recovery_on_startup_marks_only_running_targets_failed():
    app, fakes = _make_app()
    client = TestClient(app, base_url="http://localhost")
    project = client.post("/api/projects", json={"name": "복구"}).json()["id"]
    url = f"/api/projects/{project}/devices"
    linux = client.post(url, json={"name": "DB 서버", "kind": "linux", "host": "127.0.0.1", "port": 2222,
                                   "username": "tester", "key_path": "/unused/key"}).json()["id"]
    other = client.post(url, json={"name": "서버 B", "kind": "linux", "host": "127.0.0.1", "port": 2222,
                                   "username": "tester", "key_path": "/unused/key"}).json()["id"]
    windows = client.post(url, json={"name": "내 PC", "kind": "windows"}).json()["id"]
    run_id = run_store.insert_run("중단된 측정", project, 1, None, "2026-12-26 10:00:00", [
        (linux, "DB 서버", "linux"), (other, "서버 B", "linux"), (windows, "내 PC", "windows"),
        (None, "perfmanager", "self")])
    run_store.set_remote_info(run_id, "DB 서버", {"pid": 4242, "path": "/home/t/.perfmanager/x.log"}, 0.0)
    run_store.update_target(run_id, "내 PC", status="completed")
    run_store.save_samples(run_id, [
        ("내 PC", _sample("2026-12-26 10:00:03")), ("perfmanager", _sample("2026-12-26 10:00:05"))])

    with TestClient(app, base_url="http://localhost"):  # lifespan 시작 = 복구
        run = _run_row(run_id)
        assert run["status"] == "failed"
        assert run["ended_at"] == "2026-12-26 10:00:05"  # 마지막 값의 시각
        assert _target(run_id, "내 PC")["status"] == "completed"  # 끝난 장비는 바꾸지 않는다
        db_linux = _target(run_id, "DB 서버")
        assert db_linux["status"] == "failed"
        assert "PID 4242" in db_linux["error"] and "x.log" in db_linux["error"]
        assert _target(run_id, "perfmanager")["status"] == "failed"
        plain = _target(run_id, "서버 B")  # remote_info가 없어도 오류 없이 failed
        assert plain["status"] == "failed" and "PID" not in plain["error"]


def test_recovery_uses_started_at_when_no_values():
    app, fakes = _make_app()
    client = TestClient(app, base_url="http://localhost")
    project = client.post("/api/projects", json={"name": "빈"}).json()["id"]
    device = client.post(f"/api/projects/{project}/devices", json={"name": "내 PC", "kind": "windows"}).json()["id"]
    run_id = run_store.insert_run("값 없음", project, 1, None, "2026-12-26 11:00:00", [(device, "내 PC", "windows")])
    with TestClient(app, base_url="http://localhost"):
        assert _run_row(run_id)["ended_at"] == "2026-12-26 11:00:00"


def _sample(moment):
    from perfmanager.collectors.base import Sample
    return Sample(moment, "x", "cpu_percent", 1.0)


# ---- 정상 종료(lifespan 종료) ----

def test_normal_shutdown_finishes_active_run_and_refuses_new_ones():
    app, fakes = _make_app()
    with TestClient(app, base_url="http://localhost") as client:
        project = client.post("/api/projects", json={"name": "종료"}).json()["id"]
        device = client.post(f"/api/projects/{project}/devices", json={"name": "내 PC", "kind": "windows"}).json()["id"]
        run_id = client.post(f"/api/projects/{project}/runs", json={"name": "진행", "device_ids": [device]}).json()["id"]
        time.sleep(0.2)
    assert _run_row(run_id)["status"] == "completed"  # 서버 종료가 force와 같은 방식으로 끝냈다
    assert app.state.runs.get(run_id) is None
    response = TestClient(app, base_url="http://localhost").post(
        f"/api/projects/{project}/runs", json={"name": "새것", "device_ids": [device]})
    assert response.status_code == 503


def test_shutdown_waits_for_a_start_in_progress_then_finishes_it():
    fakes = FakeFactories()
    fakes.block_start = threading.Event()
    app, fakes = _make_app(fakes)
    client = TestClient(app, base_url="http://localhost")
    project = client.post("/api/projects", json={"name": "대기"}).json()["id"]
    url = f"/api/projects/{project}/devices"
    linux = client.post(url, json={"name": "DB 서버", "kind": "linux", "host": "127.0.0.1", "port": 2222,
                                   "username": "tester", "key_path": "/unused/key"}).json()["id"]
    results = {}
    starter = threading.Thread(target=lambda: results.update(
        r=client.post(f"/api/projects/{project}/runs", json={"name": "시작 중", "device_ids": [linux]})))
    starter.start()
    for _ in range(100):
        if app.state.runs.active_runs():
            break
        time.sleep(0.05)
    run_id = app.state.runs.active_runs()[0].run_id
    shutter = threading.Thread(target=lambda: app.state.runs.shutdown(wait_sec=10))
    shutter.start()
    time.sleep(0.3)
    assert shutter.is_alive()  # 시작이 끝날 때까지 기다린다
    fakes.block_start.set()
    starter.join(10)
    shutter.join(15)
    assert results["r"].status_code == 201
    assert _run_row(run_id)["status"] == "completed"


# ---- 자체 사용량 ----

def test_cpu_percent_formula():
    assert cpu_percent(0.5, 1.0, 4) == pytest.approx(12.5)
    assert cpu_percent(1.0, 2.0, 1) == pytest.approx(50.0)


def test_self_sampler_records_from_first_tick_with_same_timestamps():
    values = []
    cpu_ticks = iter(i * 0.1 for i in range(1000))
    clock_ticks = iter(float(i) for i in range(1000))
    sampler = SelfSampler(values.append, 0.02, cpu_time=lambda: next(cpu_ticks), clock=lambda: next(clock_ticks),
                          memory=lambda: 50, total_memory=lambda: 100, cpus=lambda: 2)
    sampler.start()
    deadline = time.monotonic() + 5
    while len(values) < 4 and time.monotonic() < deadline:
        time.sleep(0.02)
    sampler.stop()
    assert sampler.status == "stopped"
    cpu = [s.value for s in values if s.metric == "cpu_percent"]
    mem = [s.value for s in values if s.metric == "mem_percent"]
    assert cpu and all(v == pytest.approx(5.0) for v in cpu)  # 0.1 / 1.0 / 2 × 100
    assert mem and all(v == pytest.approx(50.0) for v in mem)
    assert {s.target for s in values} == {"perfmanager"}
    assert len(cpu) == len(mem)


def test_self_sampler_failure_is_reported_not_raised():
    def broken():
        raise OSError("메모리 조회 실패")

    sampler = SelfSampler(lambda s: None, 0.02, memory=broken, total_memory=lambda: 100)
    sampler.start()
    deadline = time.monotonic() + 5
    while sampler.status == "running" and time.monotonic() < deadline:
        time.sleep(0.02)
    sampler.stop()
    assert sampler.status == "failed"
    assert "자체 사용량을 기록하지 못했습니다" in sampler.error


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 전용")
def test_real_working_set_is_positive():
    from perfmanager.selfusage import working_set_bytes
    assert working_set_bytes() > 0


# ---- 중복 실행 방지(12번) ----

def _run_cli(data_dir: Path, timeout=60):
    import os
    # 자식은 UTF-8로 쓰고, 부모도 UTF-8로 읽는다(로케일 기본 인코딩인 cp949로 읽으면 글자가 깨진다).
    env = {**os.environ, "PERFMANAGER_DATA_DIR": str(data_dir), "PYTHONIOENCODING": "utf-8"}
    return subprocess.run([sys.executable, "-m", "perfmanager"], cwd=BACKEND, env=env,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def test_second_instance_exits_with_code_1_and_does_not_touch_db(tmp_path):
    from perfmanager.instance import acquire_instance_lock
    assert acquire_instance_lock(tmp_path)  # 첫 번째 실행이 잠근 상태
    result = _run_cli(tmp_path)
    assert result.returncode == 1
    assert "이미 실행 중입니다." in result.stdout
    assert not (tmp_path / "perfmanager.db").exists()  # DB를 건드리기 전에 끝났다


def test_killing_the_holder_releases_the_lock(tmp_path):
    import os
    from perfmanager.instance import acquire_instance_lock
    holder_code = ("import sys, time; from pathlib import Path; "
                   "from perfmanager.instance import acquire_instance_lock; "
                   "assert acquire_instance_lock(Path(sys.argv[1])); print('locked', flush=True); time.sleep(120)")
    holder = subprocess.Popen([sys.executable, "-c", holder_code, str(tmp_path)], cwd=BACKEND,
                              env={**os.environ}, stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "locked"
        assert _run_cli(tmp_path).returncode == 1
    finally:
        holder.kill()  # 이 테스트가 띄운 프로세스만 끈다
        holder.wait()
    # 강제 종료되면 잠금이 풀린다. venv의 python.exe는 실제 파이썬을 자식으로 띄우므로 자식이 끝날 때까지 잠깐 걸린다.
    deadline = time.monotonic() + 5
    while not acquire_instance_lock(tmp_path):
        assert time.monotonic() < deadline, "강제 종료 뒤에도 잠금이 풀리지 않았다"
        time.sleep(0.05)
