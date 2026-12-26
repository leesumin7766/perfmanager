import pytest
from fastapi.testclient import TestClient

from perfmanager.main import create_app


@pytest.fixture(autouse=True)
def temp_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("PERFMANAGER_DATA_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def client():
    return TestClient(create_app(), base_url="http://localhost")


@pytest.fixture
def project_id(client):
    return client.post("/api/projects", json={"name": "시험"}).json()["id"]
