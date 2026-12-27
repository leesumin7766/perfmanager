"""지시서 4단계 13번: 실제 수집기로 8초 자동 종료 측정. 원본 로그를 다시 해석해 DB와 비교한다."""

import sys
import time
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from linux_server import KEY_PATH, cleanup_remote_vmstat, remote_log_names, require_server, run_remote, trust_server
from perfmanager.collectors import windows as win
from perfmanager.collectors.linux import read_mem_total_kib, VmstatParser
from perfmanager.config import data_dir
from perfmanager.db import connect
from perfmanager.main import create_app
from perfmanager.ssh import open_session, SshTarget
import time as _time

requires_windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows 전용")


def _key(sample):
    return (sample.time, sample.metric, sample.value)


def _db_samples(run_id, target):
    with closing(connect()) as conn:
        rows = conn.execute("SELECT time, metric, value FROM samples WHERE run_id = ? AND target = ?",
                            (run_id, target)).fetchall()
    return sorted((r["time"], r["metric"], r["value"]) for r in rows)


def _wait_completed(client, run_id, seconds):
    end = _time.monotonic() + seconds
    while _time.monotonic() < end:
        info = client.get(f"/api/runs/{run_id}").json()
        if info["status"] != "running":
            return info
        _time.sleep(0.5)
    raise AssertionError("측정이 제한 시간 안에 끝나지 않았습니다")


@requires_windows
def test_real_windows_linux_self_run_matches_raw_logs(tmp_path):
    require_server()
    trust_server()  # 임시 데이터 폴더에 서버 키를 먼저 저장한다
    # 다른 측정(예: 실제 24시간 측정)이 같은 PC에서 typeperf와 vmstat을 쓰고 있을 수 있다.
    # 그래서 0개를 기대하지 않고, 이 테스트 시작 전보다 늘지 않았는지만 본다.
    typeperf_before = _tasklist()[1]
    vmstat_before = int(run_remote("ps -eo comm | grep -c '^vmstat$' || true")[1].strip() or b"0")
    app = create_app()
    client = TestClient(app, base_url="http://localhost")
    project = client.post("/api/projects", json={"name": "실제"}).json()["id"]
    url = f"/api/projects/{project}/devices"
    windows_id = client.post(url, json={"name": "내 PC", "kind": "windows"}).json()["id"]
    linux_id = client.post(url, json={"name": "DB 서버", "kind": "linux", "host": "127.0.0.1", "port": 2222,
                                      "username": "tester", "key_path": str(KEY_PATH)}).json()["id"]
    created = client.post(f"/api/projects/{project}/runs", json={
        "name": "8초 자동 종료", "device_ids": [windows_id, linux_id], "interval_sec": 1,
        "duration_sec": 8})
    assert created.status_code == 201, created.text
    run_id = created.json()["id"]
    try:
        info = _wait_completed(client, run_id, 150)
        assert info["status"] == "completed", info
        states = {t["name"]: t["status"] for t in info["targets"]}
        assert states == {"내 PC": "completed", "DB 서버": "completed", "perfmanager": "completed"}

        # Windows: 원본 CSV를 다시 해석한 값과 DB 값이 개수까지 같다.
        csv_path = data_dir() / "runs" / str(run_id) / f"{windows_id}-windows.csv"
        names = win.lookup_counter_names()
        parser = win.TypeperfParser("내 PC", win.total_memory_bytes(), names)
        reparsed = []
        for line in csv_path.read_bytes().decode(win.CODEPAGE, errors="replace").splitlines(keepends=True):
            reparsed.extend(parser.feed(line))
        assert sorted(_key(s) for s in reparsed) == _db_samples(run_id, "내 PC")
        assert len(reparsed) > 0

        # Linux: 원본 로그를 다시 해석하고, 시작부터 종료까지의 값만 비교한다.
        started, ended = info["started_at"], info["ended_at"]
        linux_target = [t for t in info["targets"] if t["name"] == "DB 서버"][0]
        log_path = data_dir() / "runs" / str(run_id) / f"{linux_id}-linux.log"
        ssh = open_session(SshTarget("127.0.0.1", 2222, "tester", key_path=str(KEY_PATH)),
                           _time.monotonic() + 30)
        try:
            total_kib = read_mem_total_kib(ssh, _time.monotonic() + 30)
        finally:
            ssh.close()
        vmstat = VmstatParser("DB 서버", total_kib, linux_target["clock_offset_sec"], skip_first=True)
        linux_reparsed = []
        for line in log_path.read_bytes().decode("utf-8", "replace").splitlines(keepends=True):
            linux_reparsed.extend(vmstat.feed(line))
        in_range = sorted(_key(s) for s in linux_reparsed if started <= s.time <= ended)
        assert in_range == _db_samples(run_id, "DB 서버")
        assert len(in_range) > 0

        # perfmanager: 원본 파일은 없고, 값이 있어야 한다.
        assert len(_db_samples(run_id, "perfmanager")) > 0

        # 끝난 뒤 남은 것이 없어야 한다.
        assert win.total_memory_bytes() > 0
        assert remote_log_names() == []
        _, vm = run_remote("ps -eo comm | grep -c '^vmstat$' || true")
        assert int(vm.strip() or b"0") <= vmstat_before  # 이 테스트가 남긴 vmstat이 없다
    finally:
        cleanup_remote_vmstat()
    _, tp = _tasklist()
    assert tp <= typeperf_before  # 이 테스트가 남긴 typeperf가 없다


def _tasklist():
    import subprocess
    # tasklist 출력은 콘솔 코드 페이지다. PYTHONUTF8=1에서도 읽히도록 bytes로 비교한다.
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq typeperf.exe", "/NH"], capture_output=True).stdout
    return None, out.count(b"typeperf.exe")
