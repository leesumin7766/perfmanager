"""시나리오 변수 이름 찾기(사이클 28): 이름만 돌려준다. 기본값과 파일 내용은 응답에 없다."""

import pathlib

import pytest
from fastapi.testclient import TestClient

from perfmanager.jobs.load import SCENARIO_READ_LIMIT, scenario_variable_names
from perfmanager.main import create_app
from run_fakes import FakeClock, FakeFactories

SECRET_DEFAULT = "DEFAULT-SECRET-555"


@pytest.fixture
def api(tmp_path):
    app = create_app(FakeFactories(), run_options={"clock": FakeClock(), "watch_sec": 0.05, "retry_sec": 0.2})
    yield TestClient(app, base_url="http://localhost", raise_server_exceptions=False), tmp_path
    app.state.runs.shutdown()


def write(folder: pathlib.Path, name: str, text: str) -> str:
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_k6_names_from_both_forms(tmp_path):
    path = write(tmp_path, "main.js", f"const a = __ENV.USER_ID; const b = __ENV['API_KEY'] || '{SECRET_DEFAULT}';\n"
                 "const c = __ENV.USER_ID;")
    assert scenario_variable_names("k6", path) == ["API_KEY", "USER_ID"]


def test_jmeter_names_and_defaults_not_returned(tmp_path):
    path = write(tmp_path, "plan.jmx",
                 f"<x>${{__P(HOST,{SECRET_DEFAULT})}}</x><y>${{__property(PORT)}}</y>")
    assert scenario_variable_names("jmeter", path) == ["HOST", "PORT"]


def test_bad_names_are_skipped(tmp_path):
    path = write(tmp_path, "main.js", "__ENV.1BAD; __ENV.GOOD_1")
    assert scenario_variable_names("k6", path) == ["GOOD_1"]


def test_only_first_megabyte_is_read(tmp_path):
    path = tmp_path / "main.js"
    late = "__ENV.LATE_NAME"
    path.write_bytes(b" " * SCENARIO_READ_LIMIT + late.encode())
    assert scenario_variable_names("k6", str(path)) == []


def test_check_endpoint_returns_names_only(api):
    client, folder = api
    path = write(folder, "main.js", f"__ENV.TOKEN; __ENV.X || '{SECRET_DEFAULT}'")
    response = client.post("/api/load/check-script", json={"tool": "k6", "script_path": path})
    assert response.status_code == 200
    body = response.json()
    assert body == {"ok": True, "variables": ["TOKEN", "X"]}
    assert SECRET_DEFAULT not in response.text


def test_check_endpoint_rejects_wrong_extension(api):
    client, folder = api
    path = write(folder, "main.txt", "__ENV.X")
    response = client.post("/api/load/check-script", json={"tool": "k6", "script_path": path})
    assert response.status_code == 422
