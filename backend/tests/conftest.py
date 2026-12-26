import os

import pytest
from fastapi.testclient import TestClient

from perfmanager.main import create_app


@pytest.fixture(autouse=True)
def temp_data_dir(tmp_path):
    # monkeypatch.undo()가 이 설정을 되돌리면 테스트가 실제 data/ 폴더를 쓰게 된다.
    # 그래서 monkeypatch를 쓰지 않고 직접 설정하고, 끝나면 되돌린다.
    previous = os.environ.get("PERFMANAGER_DATA_DIR")
    os.environ["PERFMANAGER_DATA_DIR"] = str(tmp_path)
    try:
        yield tmp_path
    finally:
        if previous is None:
            os.environ.pop("PERFMANAGER_DATA_DIR", None)
        else:
            os.environ["PERFMANAGER_DATA_DIR"] = previous


@pytest.fixture
def client():
    return TestClient(create_app(), base_url="http://localhost")


@pytest.fixture
def project_id(client):
    return client.post("/api/projects", json={"name": "시험"}).json()["id"]
