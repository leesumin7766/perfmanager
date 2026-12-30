"""네트워크 경로 차단(사이클 26·28): 시작 글자가 달라도(\\/, /\\) 네트워크 경로면 파일 시스템에 닿기 전에 거절한다."""

import os

import pytest
from fastapi.testclient import TestClient

from perfmanager.jobs.load import is_network_path
from perfmanager.main import create_app
from run_fakes import FakeClock, FakeFactories

NETWORK = ["\\\\\\/서버/공유", "/\\서버\\공유", "\\\\서버\\공유", "//서버/공유"]
LOCAL = ["C:\\work", "C:/work", "D:\\scenario\\main.js"]


@pytest.fixture
def client():
    app = create_app(FakeFactories(), run_options={"clock": FakeClock(), "watch_sec": 0.05, "retry_sec": 0.2})
    yield TestClient(app, base_url="http://localhost")
    app.state.runs.shutdown()


def test_helper_classifies_spellings():
    for text in NETWORK:
        assert is_network_path(text), text
    for text in LOCAL:
        assert not is_network_path(text), text


@pytest.mark.parametrize("text", NETWORK)
def test_folder_listing_rejects_network_before_touching_disk(client, monkeypatch, text):
    def no_disk(*args, **kwargs):
        raise AssertionError("파일 시스템에 닿았습니다")
    # 바꾸는 범위는 요청 한 번뿐이다. 요청이 어떻게 끝나든 되돌린 뒤에 실패 보고를 한다(소켓 오류가 나도 마찬가지).
    with monkeypatch.context() as patch:
        patch.setattr(os, "scandir", no_disk)
        response = client.get("/api/load/files", params={"tool": "k6", "folder": text})
    assert response.status_code == 422
    assert "네트워크 경로" in response.json()["detail"]


@pytest.mark.parametrize("text", NETWORK)
def test_script_check_rejects_network_before_touching_disk(client, monkeypatch, text):
    def no_disk(*args, **kwargs):
        raise AssertionError("파일 시스템에 닿았습니다")
    # 바꾸는 범위는 요청 한 번뿐이다. 요청이 어떻게 끝나든 되돌린 뒤에 실패 보고를 한다(소켓 오류가 나도 마찬가지).
    with monkeypatch.context() as patch:
        patch.setattr(os, "stat", no_disk)
        response = client.post("/api/load/check-script", json={"tool": "k6", "script_path": text + "\\main.js"})
    assert response.status_code == 422
    assert "네트워크 경로" in response.json()["detail"]
