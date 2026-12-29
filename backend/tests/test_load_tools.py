"""부하 도구 내려받기: 인터넷 대신 이 PC의 작은 서버에서 받는다."""

import dataclasses
import hashlib
import io
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from perfmanager import load_tools
from perfmanager.jobs import load as load_job
from perfmanager.main import create_app


def _zip(root, key_file):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr(f"{root}/{key_file}", b"tool")
        bundle.writestr(f"{root}/LICENSE", b"license")
    return buffer.getvalue()


FILES = {"java": _zip("jdk-jre", "bin/java.exe"), "jmeter": _zip("apache-jmeter", "bin/ApacheJMeter.jar"),
         "k6": _zip("k6-windows", "k6.exe")}


@pytest.fixture
def server(monkeypatch):
    """배포처를 대신하는 서버. hold를 걸면 절반만 보내고 기다린다."""
    hits, hold, release = [], threading.Event(), threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            item = self.path.strip("/")
            if item not in FILES:
                self.send_error(404)
                return
            body = FILES[item]
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            half = len(body) // 2
            self.wfile.write(body[:half])
            self.wfile.flush()
            if hold.is_set():
                release.wait(10)
            try:
                self.wfile.write(body[half:])
            except OSError:
                pass

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    fakes = {item: dataclasses.replace(package, urls=(f"{base}/{item}",), size=len(FILES[item]),
                                       digest=hashlib.new(package.algorithm, FILES[item]).hexdigest())
             for item, package in load_tools.PACKAGES.items()}
    monkeypatch.setattr(load_tools, "PACKAGES", fakes)
    monkeypatch.setattr(load_tools, "CHUNK_BYTES", 16)
    # 이 PC에 깔린 도구가 결과를 바꾸지 않게 한다
    monkeypatch.delenv("JAVA_HOME", raising=False)
    monkeypatch.delenv("JMETER_HOME", raising=False)
    monkeypatch.setattr(load_tools.shutil, "which", lambda name: None)
    server = type("Server", (), {})()
    server.base, server.hits, server.hold, server.release, server.fakes = base, hits, hold, release, fakes
    yield server
    release.set()
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def api(server):
    app = create_app()
    yield TestClient(app, base_url="http://localhost")
    app.state.tools.shutdown()


def _finish(api):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        body = api.get("/api/load/tools").json()
        if body["download"]["state"] != "running":
            return body
        time.sleep(0.02)
    raise AssertionError("내려받기가 끝나지 않았습니다")


def _leftovers():
    return [path.name for path in load_tools.tools_dir().glob(load_tools.TEMP_PREFIX + "*")]


def test_real_packages_are_https_and_pinned():
    for package in load_tools.PACKAGES.values():
        assert all(url.startswith("https://") for url in package.urls)
        assert len(package.digest) == {"sha256": 64, "sha512": 128}[package.algorithm]
        assert package.size > 0


def test_missing_then_download_jmeter_and_java(api, server, temp_data_dir):
    before = api.get("/api/load/tools").json()
    assert {item: value["path"] for item, value in before["items"].items()} == {"java": None, "jmeter": None, "k6": None}
    assert before["download"]["state"] == "idle"
    assert before["items"]["jmeter"]["home"] == str(temp_data_dir / "tools" / "jmeter-5.6.3")
    assert server.hits == []  # 확인만으로는 받지 않는다

    assert api.post("/api/load/tools/download", json={"items": ["jmeter", "java"]}).status_code == 202
    after = _finish(api)
    assert after["download"]["state"] == "done"
    jmeter = after["items"]["jmeter"]["path"]
    assert jmeter == str(temp_data_dir / "tools" / "jmeter-5.6.3")
    assert load_job.validate_tool_path("jmeter", jmeter)
    assert load_job.find_java() == after["items"]["java"]["path"]
    assert after["items"]["k6"]["path"] is None
    assert _leftovers() == []

    # 이미 있으면 다시 받지 않는다
    api.post("/api/load/tools/download", json={"items": ["jmeter", "java"]})
    assert _finish(api)["download"]["state"] == "done"
    assert sorted(server.hits) == ["/java", "/jmeter"]


def test_download_k6_gives_exe_path(api):
    api.post("/api/load/tools/download", json={"items": ["k6"]})
    path = _finish(api)["items"]["k6"]["path"]
    assert load_job.validate_tool_path("k6", path).name == "k6.exe"


@pytest.mark.parametrize("change", [{"digest": "0" * 64}, {"size": 20}])
def test_wrong_file_is_not_installed(api, server, change):
    server.fakes["k6"] = dataclasses.replace(server.fakes["k6"], **change)
    api.post("/api/load/tools/download", json={"items": ["k6"]})
    body = _finish(api)
    assert body["download"]["state"] == "failed"
    assert "공식 파일과 다릅니다" in body["download"]["error"]
    assert body["items"]["k6"]["path"] is None
    assert _leftovers() == []


def test_second_address_is_used_when_first_fails(api, server):
    server.fakes["jmeter"] = dataclasses.replace(server.fakes["jmeter"],
                                                 urls=(f"{server.base}/gone", f"{server.base}/jmeter"))
    api.post("/api/load/tools/download", json={"items": ["jmeter"]})
    assert _finish(api)["download"]["state"] == "done"
    assert server.hits == ["/gone", "/jmeter"]


def test_no_connection_is_told_and_can_retry(api, server):
    good = server.fakes["k6"]
    server.fakes["k6"] = dataclasses.replace(good, urls=("http://127.0.0.1:1/k6",))
    api.post("/api/load/tools/download", json={"items": ["k6"]})
    assert "인터넷 연결을 확인하세요" in _finish(api)["download"]["error"]
    server.fakes["k6"] = good
    api.post("/api/load/tools/download", json={"items": ["k6"]})
    body = _finish(api)
    assert body["download"]["state"] == "done" and body["download"]["error"] is None


def test_cancel_and_second_start(api, server):
    server.hold.set()
    api.post("/api/load/tools/download", json={"items": ["k6"]})
    again = api.post("/api/load/tools/download", json={"items": ["java"]})
    assert again.status_code == 409 and again.json()["detail"] == "이미 내려받는 중입니다."
    api.post("/api/load/tools/cancel")
    server.release.set()
    body = _finish(api)
    assert body["download"]["state"] == "cancelled"
    assert body["items"]["k6"]["path"] is None
    assert _leftovers() == []


def test_existing_tools_are_found_first(api, monkeypatch, tmp_path):
    jmeter = tmp_path / "my-jmeter"
    (jmeter / "bin").mkdir(parents=True)
    (jmeter / "bin" / "ApacheJMeter.jar").write_bytes(b"jar")
    java = tmp_path / "my-java"
    (java / "bin").mkdir(parents=True)
    (java / "bin" / "java.exe").write_bytes(b"java")
    monkeypatch.setenv("JMETER_HOME", str(jmeter))
    monkeypatch.setenv("JAVA_HOME", str(java))
    items = api.get("/api/load/tools").json()["items"]
    assert items["jmeter"]["path"] == str(jmeter.resolve())
    assert items["java"]["path"] == str(java / "bin" / "java.exe")


def test_only_known_items_and_own_site(api, server):
    assert api.post("/api/load/tools/download", json={"items": ["http://evil/x.zip"]}).status_code == 422
    assert api.post("/api/load/tools/download", json={"items": []}).status_code == 422
    other = api.post("/api/load/tools/download", json={"items": ["k6"]}, headers={"Origin": "http://evil.example"})
    assert other.status_code == 403
    assert server.hits == []


def test_jmeter_run_without_java_says_so(api, tmp_path):
    jmeter = tmp_path / "jmeter"
    (jmeter / "bin").mkdir(parents=True)
    (jmeter / "bin" / "ApacheJMeter.jar").write_bytes(b"jar")
    answer = api.post("/api/load/check", json={"tool": "jmeter", "tool_path": str(jmeter)})
    assert answer.status_code == 422
    assert answer.json()["detail"] == "이 PC에 Java가 없습니다. 부하 도구 설정에서 내려받으세요."
