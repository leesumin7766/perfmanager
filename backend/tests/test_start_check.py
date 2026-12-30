"""24단계: 시작하기 전에 확인. 연결 안 된 장비가 있을 때 작업이 시작되지 않고 흔적이 남지 않음,
allow_missing_devices로 진행, 지문, 409에 비밀번호 없음, 시나리오 미리 확인, 빈 가리기 변수, not_started_devices."""

import time
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from perfmanager.collectors.base import CollectError
from perfmanager.config import data_dir
from perfmanager.db import connect
from perfmanager.main import create_app
from perfmanager.schemas import LoadJobIn
from perfmanager.ssh import HostKeyError
from run_fakes import FakeClock, FakeFactories, FakeLinux

PASSWORD = "pw-비밀-7731"


class FakeJob:
    """작업 대신 세는 가짜. 시작 횟수만 기록한다."""
    kind = "load"

    def __init__(self, owner):
        self._owner = owner
        self.finished = False

    def target_names(self):
        return ["부하 도구"]

    def start(self):
        self._owner.job_starts += 1

    def stop(self, wait_sec):
        return True

    def target_states(self):
        return {"부하 도구": ("running", None)}

    def result_json(self):
        return None


class HostKeyLinux(FakeLinux):
    """서버 키 오류를 내는 수집기. code와 지문을 정한다."""

    def start(self):
        raise HostKeyError(self._owner.host_key_codes[self.name][0], "서버 키를 확인하지 못했습니다.",
                           self._owner.host_key_codes[self.name][1])


class Fakes(FakeFactories):
    def __init__(self):
        super().__init__()
        self.job_starts = 0
        self.host_key_codes: dict[str, tuple[str, str | None]] = {}

    def load(self, **kwargs):
        return FakeJob(self)

    def linux(self, name, ssh_target, log_path, on_sample, interval_sec, duration_sec):
        if name in self.host_key_codes:
            collector = HostKeyLinux(name, ssh_target, log_path, on_sample, interval_sec, duration_sec, self)
            self.created.append(collector)
            return collector
        return super().linux(name, ssh_target, log_path, on_sample, interval_sec, duration_sec)


@pytest.fixture
def env():
    fakes = Fakes()
    clock = FakeClock()
    app = create_app(fakes, run_options={"clock": clock, "watch_sec": 0.05, "retry_sec": 0.2})
    client = TestClient(app, base_url="http://localhost")
    yield app, client, fakes
    for run in list(app.state.runs._active.values()):
        run.abort()
        app.state.runs._forget(run.run_id)


def _project(client, devices):
    project = client.post("/api/projects", json={"name": "시작 확인"}).json()["id"]
    url = f"/api/projects/{project}/devices"
    ids = {}
    for name, kind in devices:
        body = {"name": name, "kind": kind}
        if kind == "linux":
            body.update({"host": "127.0.0.1", "port": 2222, "username": "tester", "key_path": "/unused/key"})
        ids[name] = client.post(url, json=body).json()["id"]
    return project, ids


def _load_files(tmp_path: Path) -> dict:
    k6 = tmp_path / "k6.exe"
    k6.write_bytes(b"exe")
    script = tmp_path / "login.js"
    script.write_text("export default function () {}", encoding="utf-8")
    return {"k6": str(k6), "script": str(script)}


def _load_job(files, **extra):
    job = {"type": "load", "tool": "k6", "tool_path": files["k6"], "script_path": files["script"],
           "variables": {}}
    job.update(extra)
    return job


def _runs_on_disk() -> set[str]:
    runs_dir = data_dir() / "runs"
    return {p.name for p in runs_dir.iterdir()} if runs_dir.exists() else set()


def _run_count(project: int) -> int:
    with closing(connect()) as conn:
        return conn.execute("SELECT COUNT(*) FROM runs WHERE project_id = ?", (project,)).fetchone()[0]


# ---- 1. 연결 안 된 장비가 있으면 작업 전에 멈춘다 ----

def test_missing_device_stops_before_the_job_and_leaves_nothing(env, tmp_path):
    app, client, fakes = env
    project, ids = _project(client, [("서버 A", "linux"), ("서버 B", "linux")])
    fakes.start_errors["서버 B"] = f"접속 실패: {PASSWORD}"  # 오류 문장에 비밀번호가 있어도 가린다
    before = _runs_on_disk()
    body = {"name": "부하", "device_ids": [ids["서버 A"], ids["서버 B"]], "interval_sec": 1,
            "passwords": {str(ids["서버 B"]): PASSWORD}, "job": _load_job(_load_files(tmp_path))}
    response = client.post(f"/api/projects/{project}/runs", json=body)
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "devices_not_ready"
    assert [d["name"] for d in detail["devices"]] == ["서버 B"]
    assert detail["devices"][0]["id"] == ids["서버 B"]
    assert detail["devices"][0]["fingerprint"] is None
    assert fakes.job_starts == 0  # 작업은 한 번도 시작하지 않았다
    assert _run_count(project) == 0  # 측정 기록 없음
    assert _runs_on_disk() == before  # 측정 폴더 없음
    a = fakes.by_name("서버 A")[0]
    assert a.stops == 1  # 먼저 시작한 장비는 정리했다
    assert app.state.runs._active == {}
    assert PASSWORD not in response.text
    assert "***" in detail["devices"][0]["reason"]


def test_cleanup_failure_is_reported_like_other_start_failures(env, tmp_path):
    app, client, fakes = env
    project, ids = _project(client, [("서버 A", "linux"), ("서버 B", "linux")])
    fakes.start_errors["서버 B"] = "접속 실패"
    before = _runs_on_disk()
    original = fakes.linux

    def linux_with_bad_stop(name, *args):
        collector = original(name, *args)
        if name == "서버 A":
            collector.stop_errors = [CollectError("정리 실패")]
        return collector

    fakes.linux = linux_with_bad_stop
    body = {"name": "부하", "device_ids": [ids["서버 A"], ids["서버 B"]], "interval_sec": 1,
            "job": _load_job(_load_files(tmp_path))}
    response = client.post(f"/api/projects/{project}/runs", json=body)
    assert response.status_code == 409
    message = response.json()["detail"]["message"]
    assert "정리하지 못한 것" in message and "서버 A" in message
    assert fakes.job_starts == 0
    assert _runs_on_disk() == before


def test_allow_missing_devices_lets_the_job_start(env, tmp_path):
    app, client, fakes = env
    project, ids = _project(client, [("서버 A", "linux"), ("서버 B", "linux")])
    fakes.start_errors["서버 B"] = "접속 실패"
    body = {"name": "부하", "device_ids": [ids["서버 A"], ids["서버 B"]], "interval_sec": 1,
            "allow_missing_devices": True, "job": _load_job(_load_files(tmp_path))}
    response = client.post(f"/api/projects/{project}/runs", json=body)
    assert response.status_code == 201
    assert fakes.job_starts == 1
    info = client.get(f"/api/runs/{response.json()['id']}").json()
    assert info["not_started_devices"] == 1


def test_devices_only_run_is_unchanged_and_counts_the_missing_one(env):
    app, client, fakes = env
    project, ids = _project(client, [("서버 A", "linux"), ("서버 B", "linux")])
    fakes.start_errors["서버 B"] = "접속 실패"
    response = client.post(f"/api/projects/{project}/runs",
                           json={"name": "장비만", "device_ids": [ids["서버 A"], ids["서버 B"]]})
    assert response.status_code == 201
    run_id = response.json()["id"]
    info = client.get(f"/api/runs/{run_id}").json()
    assert info["not_started_devices"] == 1
    assert info["status"] in ("running", "completed", "failed")
    listed = client.get(f"/api/projects/{project}/runs").json()
    assert [item["not_started_devices"] for item in listed if item["id"] == run_id] == [1]


def test_all_devices_missing_without_job_is_still_422_or_502_as_before(env):
    app, client, fakes = env
    project, ids = _project(client, [("서버 A", "linux")])
    fakes.start_errors["서버 A"] = "접속 실패"
    response = client.post(f"/api/projects/{project}/runs", json={"name": "x", "device_ids": [ids["서버 A"]]})
    assert response.status_code == 502
    assert _run_count(project) == 0


# ---- 2. 지문 ----

def test_unknown_host_key_gives_the_fingerprint(env, tmp_path):
    app, client, fakes = env
    project, ids = _project(client, [("서버 A", "linux"), ("서버 B", "linux")])
    fakes.host_key_codes["서버 B"] = ("unknown_host_key", "SHA256:처음지문")
    body = {"name": "부하", "device_ids": [ids["서버 A"], ids["서버 B"]], "interval_sec": 1,
            "job": _load_job(_load_files(tmp_path))}
    response = client.post(f"/api/projects/{project}/runs", json=body)
    assert response.status_code == 409
    device = response.json()["detail"]["devices"][0]
    assert device["fingerprint"] == "SHA256:처음지문"


def test_changed_host_key_gives_no_fingerprint(env, tmp_path):
    app, client, fakes = env
    project, ids = _project(client, [("서버 A", "linux"), ("서버 B", "linux")])
    fakes.host_key_codes["서버 B"] = ("changed_host_key", "SHA256:바뀐지문")
    body = {"name": "부하", "device_ids": [ids["서버 A"], ids["서버 B"]], "interval_sec": 1,
            "job": _load_job(_load_files(tmp_path))}
    response = client.post(f"/api/projects/{project}/runs", json=body)
    assert response.status_code == 409
    assert response.json()["detail"]["devices"][0]["fingerprint"] is None
    assert "SHA256:바뀐지문" not in response.text


# ---- 3. 시나리오 파일 미리 확인 ----

def test_check_script_accepts_a_real_script_and_rejects_others(tmp_path):
    app = create_app(Fakes(), run_options={"clock": FakeClock(), "watch_sec": 0.05, "retry_sec": 0.2})
    client = TestClient(app, base_url="http://localhost")
    files = _load_files(tmp_path)
    ok = client.post("/api/load/check-script", json={"tool": "k6", "script_path": files["script"]})
    assert ok.status_code == 200 and ok.json() == {"ok": True, "variables": []}
    missing = client.post("/api/load/check-script", json={"tool": "k6", "script_path": str(tmp_path / "없음.js")})
    assert missing.status_code == 422
    wrong = client.post("/api/load/check-script", json={"tool": "jmeter", "script_path": files["script"]})
    assert wrong.status_code == 422
    relative = client.post("/api/load/check-script", json={"tool": "k6", "script_path": "login.js"})
    assert relative.status_code == 422
    assert "export default" not in ok.text  # 파일 내용은 돌려주지 않는다


# ---- 5. 빈 가리기 변수 ----

def _job_model(files, **extra):
    data = {"type": "load", "tool": "k6", "tool_path": files["k6"], "script_path": files["script"],
            "variables": {"pswd": ""}}
    data.update(extra)
    return data


def test_empty_hidden_variable_is_refused_and_empty_visible_is_allowed(tmp_path):
    files = _load_files(tmp_path)
    with pytest.raises(ValidationError) as caught:
        LoadJobIn(**_job_model(files, visible_variables=[]))
    assert "변수 'pswd'의 값이 비어 있습니다. 비워 두려면 '결과에서 가리기'를 끄세요." in str(caught.value)
    LoadJobIn(**_job_model(files, visible_variables=["pswd"]))  # 가리지 않는 변수는 안내만 한다
    with pytest.raises(ValidationError):
        LoadJobIn(**_job_model(files, variables={"pswd": "   "}, visible_variables=[]))


def test_empty_hidden_variable_gives_422_from_the_api(env, tmp_path):
    app, client, fakes = env
    project, ids = _project(client, [("서버 A", "linux")])
    body = {"name": "부하", "device_ids": [], "interval_sec": 1, "job": _job_model(_load_files(tmp_path))}
    response = client.post(f"/api/projects/{project}/runs", json=body)
    assert response.status_code == 422
    assert fakes.job_starts == 0


# ---- 4. 응답에 비밀번호가 없다 ----

def test_password_never_appears_in_a_409_response(env, tmp_path):
    app, client, fakes = env
    project, ids = _project(client, [("서버 A", "linux"), ("서버 B", "linux")])
    fakes.start_errors["서버 B"] = f"{PASSWORD} 로 거절됨"
    body = {"name": "부하", "device_ids": [ids["서버 A"], ids["서버 B"]], "interval_sec": 1,
            "passwords": {str(ids["서버 B"]): PASSWORD}, "job": _load_job(_load_files(tmp_path))}
    response = client.post(f"/api/projects/{project}/runs", json=body)
    assert response.status_code == 409
    assert PASSWORD not in response.text
    assert "로 거절됨" in response.text
