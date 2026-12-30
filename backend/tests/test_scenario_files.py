"""시나리오 파일 고르기(사이클 26): 폴더와 시나리오 파일 이름만, 내용은 주지 않는다, 네트워크 경로와 읽을 수 없는 폴더는 거절."""

import os
import pathlib

import pytest
from fastapi.testclient import TestClient

from perfmanager.main import create_app
from run_fakes import FakeClock, FakeFactories

BODY = "SCENARIO-BODY-SECRET-777"


@pytest.fixture
def api(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "Documents").mkdir(parents=True)
    (home / "Downloads").mkdir()
    (home / "Desktop").mkdir()
    monkeypatch.setattr(pathlib.Path, "home", classmethod(lambda cls: home))
    folder = tmp_path / "work"
    (folder / "sub").mkdir(parents=True)
    (folder / "main.js").write_text(f"// {BODY}\n", encoding="utf-8")
    (folder / "plan.jmx").write_text("<jmeterTestPlan/>", encoding="utf-8")
    (folder / "notes.txt").write_text("x", encoding="utf-8")
    app = create_app(FakeFactories(), run_options={"clock": FakeClock(), "watch_sec": 0.05, "retry_sec": 0.2})
    yield TestClient(app, base_url="http://localhost"), folder
    app.state.runs.shutdown()


def test_lists_folders_and_the_scenario_files_of_the_tool(api):
    client, folder = api
    k6 = client.get("/api/load/files", params={"tool": "k6", "folder": str(folder)}).json()
    assert k6["folders"] == ["sub"] and k6["files"] == ["main.js"]
    jmeter = client.get("/api/load/files", params={"tool": "jmeter", "folder": str(folder)}).json()
    assert jmeter["files"] == ["plan.jmx"]
    assert k6["parent"] == str(folder.parent)


def test_file_contents_are_never_returned(api):
    client, folder = api
    text = client.get("/api/load/files", params={"tool": "k6", "folder": str(folder)}).text
    assert BODY not in text


def test_empty_folder_gives_the_roots(api):
    client, folder = api
    roots = client.get("/api/load/files", params={"tool": "k6"}).json()["roots"]
    assert any(root.endswith("Documents") for root in roots)
    assert any(root.endswith("Downloads") for root in roots)


@pytest.mark.parametrize("folder", ["\\\\server\\share", "//server/share", "relative\\folder"])
def test_network_and_relative_paths_are_refused(api, folder):
    client, _ = api
    response = client.get("/api/load/files", params={"tool": "k6", "folder": folder})
    assert response.status_code == 422


def test_unreadable_folder_is_refused_in_korean(api, monkeypatch):
    client, folder = api
    real = os.scandir

    def denied(path):
        if pathlib.Path(path) == folder:
            raise PermissionError("거부됨")
        return real(path)

    monkeypatch.setattr(os, "scandir", denied)
    response = client.get("/api/load/files", params={"tool": "k6", "folder": str(folder)})
    assert response.status_code == 422
    assert "읽을 수 없습니다" in response.text


def test_at_most_five_hundred_files_are_listed(api):
    client, folder = api
    for index in range(505):
        (folder / f"s{index:03d}.js").write_text("", encoding="utf-8")
    body = client.get("/api/load/files", params={"tool": "k6", "folder": str(folder)}).json()
    assert len(body["files"]) == 500
    assert body["truncated"] is True
