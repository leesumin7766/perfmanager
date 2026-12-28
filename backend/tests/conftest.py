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


@pytest.fixture(autouse=True)
def no_real_dialogs():
    """모든 테스트에서 실제 메시지 상자와 브라우저를 쓰지 않는다. 기록만 하는 가짜로 바꾸고, 문장은 출력에 남긴다.
    (실제 메시지 상자는 누를 때까지 테스트를 멈춘다.) monkeypatch.undo()에 풀리지 않도록 직접 바꾸고 되돌린다."""
    from perfmanager import desktop, launcher

    def fake_native_box(text, title, flags):
        print(f"[가짜 메시지 상자] {text}")
        return 0

    def fake_browser(url):
        print(f"[가짜 브라우저] {url}")

    def fake_spawn(args):
        # 다시 켜기는 새 프로세스를 띄운다. 시험에서는 띄우지 않고 기록만 한다(8000 서버와 겹치지 않게).
        print(f"[가짜 다시 켜기] {args}")

    previous = (launcher._native_box, desktop.open_browser, desktop._spawn_self)
    launcher._native_box, desktop.open_browser, desktop._spawn_self = fake_native_box, fake_browser, fake_spawn
    try:
        yield
    finally:
        launcher._native_box, desktop.open_browser, desktop._spawn_self = previous


@pytest.fixture
def client():
    return TestClient(create_app(), base_url="http://localhost")


@pytest.fixture
def project_id(client):
    return client.post("/api/projects", json={"name": "시험"}).json()["id"]
