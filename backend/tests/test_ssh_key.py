"""키 파일 읽기 문장. 암호가 걸린 키는 화면에서 암호를 넣을 수 없으므로 암호 없는 키를 쓰라고 안내한다."""

import paramiko
import pytest

from perfmanager import ssh
from perfmanager.collectors.base import CollectError


def _target(key_path, password=None):
    return ssh.SshTarget(host="127.0.0.1", port=22, username="tester", key_path=str(key_path), password=password)


def test_encrypted_key_without_passphrase_asks_for_unencrypted_key(tmp_path):
    key = paramiko.RSAKey.generate(2048)
    path = tmp_path / "id_locked"
    key.write_private_key_file(str(path), password="pass-for-test-only")

    with pytest.raises(CollectError) as caught:
        ssh._load_key(_target(path))

    assert str(caught.value) == "키에 암호가 걸려 있습니다. 암호가 없는 키를 쓰세요."
    assert "pass-for-test-only" not in str(caught.value)


def test_plain_key_loads(tmp_path):
    key = paramiko.RSAKey.generate(2048)
    path = tmp_path / "id_plain"
    key.write_private_key_file(str(path))

    loaded = ssh._load_key(_target(path))

    assert loaded.get_fingerprint() == key.get_fingerprint()
