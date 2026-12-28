import os
import sqlite3
import tempfile
import threading
import time
import weakref
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from perfmanager.main import create_app
from perfmanager.runs import RunManager

# 테스트가 사용자의 실제 data/ 폴더를 쓰지 못하게 두 겹으로 막는다.
# 테스트가 끝난 뒤 늦게 끝난 백그라운드 측정이 실제 DB의 1번 측정을 "실패"로 바꾼 적이 있다(18단계).
# 1. 시험용 폴더 설정을 풀 때 실제 폴더로 돌아가지 않고 버리는 폴더로 돌린다.
# 2. 실제 폴더 안의 DB는 열지 못한다.
REAL_DATA = (Path(__file__).resolve().parents[2] / "data").resolve()
THROWAWAY = tempfile.mkdtemp(prefix="perfmanager-late-")
os.environ["PERFMANAGER_DATA_DIR"] = THROWAWAY
_connect = sqlite3.connect


def _guarded_connect(database, *args, **kwargs):
    path = str(database)
    if path != ":memory:" and not path.startswith("file:") and Path(path).resolve().is_relative_to(REAL_DATA):
        raise RuntimeError(f"테스트가 실제 data 폴더를 열려고 했습니다: {path}")
    return _connect(database, *args, **kwargs)


sqlite3.connect = _guarded_connect

_managers = weakref.WeakSet()
_manager_init = RunManager.__init__


def _tracked_init(self, *args, **kwargs):
    _manager_init(self, *args, **kwargs)
    _managers.add(self)


RunManager.__init__ = _tracked_init


def _stop_leftover_runs(before):
    """테스트가 남긴 측정을 멈추고 스레드가 끝나기를 기다린다. 남겨 두면 다음 테스트의 DB(번호가 같은 측정)에 쓴다."""
    for manager in list(_managers):
        for run in list(manager._active.values()):
            run.abort()
            manager._forget(run.run_id)
    _managers.clear()
    deadline = time.monotonic() + 3
    for thread in threading.enumerate():
        if thread not in before and thread is not threading.current_thread():
            thread.join(max(0, deadline - time.monotonic()))


@pytest.fixture(autouse=True)
def temp_data_dir(tmp_path):
    # monkeypatch.undo()가 이 설정을 되돌리면 안 되므로 monkeypatch를 쓰지 않고 직접 설정한다.
    before = set(threading.enumerate())
    os.environ["PERFMANAGER_DATA_DIR"] = str(tmp_path)
    try:
        yield tmp_path
    finally:
        _stop_leftover_runs(before)
        os.environ["PERFMANAGER_DATA_DIR"] = THROWAWAY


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
