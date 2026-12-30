"""SSH 키 파일 경로 찾기(사이클 21): 개인 키의 경로만, 최상위 폴더만, 내용은 내보내지 않는다."""

import pathlib

import pytest
from fastapi.testclient import TestClient

from perfmanager.main import create_app
from run_fakes import FakeClock, FakeFactories

KEY_BODY = "AAAAB3NzaC1yc2EAAAADAQABAAABgQ-SECRET-BODY-123"


@pytest.fixture
def client(tmp_path, monkeypatch):
    home = tmp_path / "home"
    ssh = home / ".ssh"
    (ssh / "nested").mkdir(parents=True)
    (ssh / "id_ed25519").write_text(f"-----BEGIN OPENSSH PRIVATE KEY-----\n{KEY_BODY}\n-----END OPENSSH PRIVATE KEY-----\n", encoding="utf-8")
    (ssh / "id_rsa.pem").write_text("-----BEGIN RSA PRIVATE KEY-----\nMIIE\n-----END RSA PRIVATE KEY-----\n", encoding="utf-8")
    (ssh / "id_ed25519.pub").write_text("ssh-ed25519 AAAA user@example\n", encoding="utf-8")
    (ssh / "known_hosts").write_text("10.0.0.5 ssh-ed25519 AAAA\n", encoding="utf-8")
    (ssh / "nested" / "deep_key").write_text("-----BEGIN OPENSSH PRIVATE KEY-----\nX\n", encoding="utf-8")
    monkeypatch.setattr(pathlib.Path, "home", classmethod(lambda cls: home))
    app = create_app(FakeFactories(), run_options={"clock": FakeClock(), "watch_sec": 0.05, "retry_sec": 0.2})
    yield TestClient(app, base_url="http://localhost"), ssh
    app.state.runs.shutdown()


def test_lists_only_private_key_paths_in_the_top_folder(client):
    api, ssh = client
    response = api.get("/api/ssh-keys")
    assert response.status_code == 200
    assert sorted(response.json()["paths"]) == sorted([str(ssh / "id_ed25519"), str(ssh / "id_rsa.pem")])


def test_key_contents_are_never_returned(client):
    api, ssh = client
    text = api.get("/api/ssh-keys").text
    assert KEY_BODY not in text
    assert "BEGIN" not in text
