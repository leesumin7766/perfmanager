"""폴더 목록도 500개까지만 준다. 넘으면 잘랐다고 알린다(사이클 26)."""

import pytest
from fastapi.testclient import TestClient

from perfmanager.main import create_app
from run_fakes import FakeClock, FakeFactories


@pytest.fixture
def client():
    app = create_app(FakeFactories(), run_options={"clock": FakeClock(), "watch_sec": 0.05, "retry_sec": 0.2})
    yield TestClient(app, base_url="http://localhost")
    app.state.runs.shutdown()


def test_more_than_500_folders_are_capped_and_flagged(client, tmp_path):
    for index in range(501):
        (tmp_path / f"d{index:03d}").mkdir()
    body = client.get("/api/load/files", params={"tool": "k6", "folder": str(tmp_path)}).json()
    assert len(body["folders"]) == 500
    assert body["truncated"] is True


def test_small_folder_is_not_flagged(client, tmp_path):
    (tmp_path / "only").mkdir()
    body = client.get("/api/load/files", params={"tool": "k6", "folder": str(tmp_path)}).json()
    assert body["folders"] == ["only"]
    assert body["truncated"] is False
