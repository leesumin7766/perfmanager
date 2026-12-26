import time

import paramiko
import pytest

from linux_server import key_target, password_target, require_server, server_fingerprint
from perfmanager import ssh
from perfmanager.collectors.base import CollectError
from perfmanager.ssh import HostKeyError, SshTarget


def _target(**extra) -> SshTarget:
    return SshTarget("192.0.2.10", 22, "tester", **extra)


def test_fingerprint_has_openssh_sha256_format():
    key = paramiko.RSAKey.generate(2048)
    fp = ssh.fingerprint(key)
    assert fp.startswith("SHA256:")
    assert not fp.endswith("=")
    assert len(fp) == len("SHA256:") + 43


def test_secrets_are_hidden_from_repr():
    target = _target(password="do-not-print", accept_host_key="SHA256:xyz")
    text = repr(target)
    assert "do-not-print" not in text
    assert "SHA256:xyz" not in text


def test_unknown_host_is_refused_until_fingerprint_is_accepted(tmp_path):
    path = tmp_path / "known_hosts"
    key = paramiko.RSAKey.generate(2048)
    fp = ssh.fingerprint(key)

    with pytest.raises(HostKeyError) as unknown:
        ssh._verify_host_key(key, _target(), path)
    assert unknown.value.code == "unknown_host_key"
    assert unknown.value.fingerprint == fp
    assert not path.exists()  # 확인 없이 저장하지 않는다

    other = ssh.fingerprint(paramiko.RSAKey.generate(2048))
    with pytest.raises(HostKeyError) as wrong:
        ssh._verify_host_key(key, _target(accept_host_key=other), path)
    assert wrong.value.code == "unknown_host_key"
    assert wrong.value.fingerprint == fp  # 실제 지문을 돌려준다
    assert not path.exists()

    ssh._verify_host_key(key, _target(accept_host_key=fp), path)
    assert path.exists()
    ssh._verify_host_key(key, _target(), path)  # 저장된 뒤에는 바로 통과


def test_changed_host_key_is_always_refused(tmp_path):
    path = tmp_path / "known_hosts"
    first = paramiko.RSAKey.generate(2048)
    second = paramiko.RSAKey.generate(2048)
    ssh._verify_host_key(first, _target(accept_host_key=ssh.fingerprint(first)), path)
    with pytest.raises(HostKeyError) as changed:
        ssh._verify_host_key(second, _target(accept_host_key=ssh.fingerprint(second)), path)
    assert changed.value.code == "changed_host_key"


def test_key_auth_and_password_auth_connect():
    require_server()
    from linux_server import trust_server

    trust_server()
    deadline = time.monotonic() + 30
    for target in (key_target(), password_target()):
        session = ssh.open_session(target, deadline)
        try:
            status, out = session.run("echo ok", time.monotonic() + 10)
            assert (status, out.strip()) == (0, b"ok")
        finally:
            session.close()


def test_wrong_password_is_502_style_error_without_echo():
    require_server()
    from linux_server import trust_server

    trust_server()
    bad = SshTarget("127.0.0.1", 2222, "pwtester", password="wrong-secret-value")
    with pytest.raises(CollectError) as error:
        ssh.open_session(bad, time.monotonic() + 30)
    assert "wrong-secret-value" not in str(error.value)
    assert "인증에 실패했습니다" in str(error.value)
