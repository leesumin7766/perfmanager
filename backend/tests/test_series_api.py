"""차례로 재기(30단계 사이클 16): 접속자 수마다 측정 하나씩, 실패와 직접 종료, 409, 종료, 값 검사.

부하 도구는 가짜다(test_load_api의 env와 files를 쓴다). FAKE_MODE로 정상(ok), 빈 값(empty), 멈춤(stall)을 고른다.
"""

import time
from contextlib import closing

import pytest

from perfmanager.db import connect
from test_load_api import _project, env, files  # noqa: F401 - fixtures
from run_fakes import FakeFactories  # noqa: E402


def _series_body(files, users, rest_sec=0, **extra):
    body = {
        "name": "차례",
        "device_ids": [],
        "interval_sec": 1,
        "users": users,
        "rest_sec": rest_sec,
        "job": {"type": "load", "tool": "k6", "tool_path": files["k6"],
                "simple": {"url": "http://a.test/x", "users": 1, "duration_sec": 5, "think_sec": 0}},
    }
    body.update(extra)
    return body


def _wait_until(predicate, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


def _runs_of(project):
    with closing(connect()) as conn:
        return [dict(r) for r in conn.execute(
            "SELECT id, name, status FROM runs WHERE project_id = ? ORDER BY id", (project,))]


def _series_done(client):
    """차례가 끝날 때까지 기다린다. 실패한 차례는 이유를 보이려고 active에 남으므로 끝난 것으로 본다."""
    def finished():
        active = client.get("/api/series/active").json()
        return active is None or active["state"]["status"] not in ("running", "rest")
    return _wait_until(finished, 60)


def test_series_runs_each_user_count_in_turn(env, files):  # noqa: F811
    app, client, fakes, clock = env
    project = _project(client)
    response = client.post(f"/api/projects/{project}/series", json=_series_body(files, [2, 3]))
    assert response.status_code == 201, response.text
    assert response.json()["total"] == 2
    assert _series_done(client)
    runs = _runs_of(project)
    assert [r["name"] for r in runs] == ["차례 2명", "차례 3명"]
    assert [r["status"] for r in runs] == ["completed", "completed"]


def test_busy_series_refuses_other_runs_and_series_during_rest(env, files):  # noqa: F811
    app, client, fakes, clock = env
    project = _project(client)
    assert client.post(f"/api/projects/{project}/series", json=_series_body(files, [2, 3], rest_sec=5)).status_code == 201
    assert _wait_until(lambda: (client.get("/api/series/active").json() or {}).get("state", {}).get("status") == "rest", 30)
    other = client.post(f"/api/projects/{project}/runs", json={"name": "다른", "device_ids": [], "interval_sec": 1,
                                                                "job": {"type": "load", "tool": "k6", "tool_path": files["k6"], "script_path": files["script"]}})
    assert other.status_code == 409
    assert client.post(f"/api/projects/{project}/series", json=_series_body(files, [2, 3])).status_code == 409
    active = client.get("/api/series/active").json()
    assert active["users"] == [2, 3] and active["state"]["status"] == "rest" and active["next_at"]
    assert len(active["run_ids"]) == 1  # 쉬는 동안에도 지금까지 시작한 측정 번호가 남는다
    client.post(f"/api/series/{active['id']}/stop")
    assert _series_done(client)


def test_failed_run_stops_the_rest(env, files, monkeypatch):  # noqa: F811
    app, client, fakes, clock = env
    monkeypatch.setenv("FAKE_MODE", "empty")  # 값이 하나도 없이 끝나는 가짜 도구
    project = _project(client)
    assert client.post(f"/api/projects/{project}/series", json=_series_body(files, [2, 3, 4])).status_code == 201
    assert _series_done(client)
    assert len(_runs_of(project)) == 1  # 첫 측정이 실패해서 나머지는 시작하지 않았다
    state = app.state.series._current.reason
    assert state is not None and "실패" in state


def test_user_stop_of_the_current_run_keeps_the_rest_from_running(env, files, monkeypatch):  # noqa: F811
    app, client, fakes, clock = env
    monkeypatch.setenv("FAKE_MODE", "stall")
    project = _project(client)
    assert client.post(f"/api/projects/{project}/series", json=_series_body(files, [2, 3, 4])).status_code == 201
    run_id = _runs_of(project)[0]["id"]
    assert _wait_until(lambda: app.state.runs.get(run_id) is not None, 10)
    assert client.post(f"/api/runs/{run_id}/stop", json={}).status_code == 200
    assert _series_done(client)
    assert len(_runs_of(project)) == 1
    assert "직접 종료" in app.state.series._current.reason or "멈춰" in app.state.series._current.reason


def test_stop_series_cancels_the_rest_and_ends_the_current_run(env, files, monkeypatch):  # noqa: F811
    app, client, fakes, clock = env
    monkeypatch.setenv("FAKE_MODE", "stall")
    project = _project(client)
    series_id = client.post(f"/api/projects/{project}/series", json=_series_body(files, [2, 3, 4])).json()["id"]
    run_id = _runs_of(project)[0]["id"]
    assert _wait_until(lambda: app.state.runs.get(run_id) is not None, 10)
    stopped = client.post(f"/api/series/{series_id}/stop")
    assert stopped.status_code == 200
    assert _series_done(client)
    assert len(_runs_of(project)) == 1
    assert client.post(f"/api/series/{series_id}/stop").status_code == 404


@pytest.mark.parametrize("change", [
    {"users": [5]},
    {"users": list(range(1, 12))},
    {"users": [10, 10]},
    {"users": [0, 5]},
    {"users": [1001, 5]},
    {"rest_sec": 601},
    {"job": None},
])
def test_bad_series_bodies_are_refused(env, files, change):  # noqa: F811
    app, client, fakes, clock = env
    project = _project(client)
    body = _series_body(files, [2, 3])
    body.update(change)
    assert client.post(f"/api/projects/{project}/series", json=body).status_code == 422
    assert app.state.series.active() is None


def test_shutdown_leaves_no_series_thread(env, files, monkeypatch):  # noqa: F811
    app, client, fakes, clock = env
    monkeypatch.setenv("FAKE_MODE", "stall")
    project = _project(client)
    client.post(f"/api/projects/{project}/series", json=_series_body(files, [2, 3]))
    thread = app.state.series._current.thread
    assert thread.is_alive()
    app.state.series.shutdown()
    assert not thread.is_alive()


SECRET_PASSWORD = "SECRET-PW-98765"


def test_passwords_never_reach_the_db_responses_or_errors(env, files):  # noqa: F811
    app, client, fakes, clock = env
    project = _project(client)
    body = _series_body(files, [2, 3], passwords={"99": SECRET_PASSWORD})
    response = client.post(f"/api/projects/{project}/series", json=body)
    assert SECRET_PASSWORD not in response.text
    assert client.get("/api/series/active").status_code == 200
    assert SECRET_PASSWORD not in client.get("/api/series/active").text
    _series_done(client)
    with closing(connect()) as conn:
        dump = "\n".join(str(tuple(row)) for table in ("runs", "run_targets", "samples")
                         for row in conn.execute(f"SELECT * FROM {table}"))
    assert SECRET_PASSWORD not in dump
    assert SECRET_PASSWORD not in client.get("/api/projects/%d/runs" % project).text


def test_stop_during_the_start_of_the_next_run_ends_that_run(env, files, monkeypatch):  # noqa: F811
    import threading
    app, client, fakes, clock = env
    monkeypatch.setenv("FAKE_MODE", "ok")
    project = _project(client)
    entered = threading.Event()
    gate = threading.Event()
    calls = []
    real_start = app.state.runs.start

    def gated_start(project_id, body, series=None):
        calls.append(body.name)
        if len(calls) == 2:
            monkeypatch.setenv("FAKE_MODE", "stall")  # 두 번째 측정은 스스로 끝나지 않는다
            entered.set()
            assert gate.wait(30)  # 시작을 붙잡아 두고, 그 사이에 멈추기를 누른다
        return real_start(project_id, body, series)

    monkeypatch.setattr(app.state.runs, "start", gated_start)
    series_id = client.post(f"/api/projects/{project}/series", json=_series_body(files, [2, 3])).json()["id"]
    assert entered.wait(30)  # 두 번째 측정을 시작하는 중이다(이때 현재 측정 번호는 아직 없다)
    assert client.post(f"/api/series/{series_id}/stop").status_code == 200
    gate.set()  # 시작을 끝낸다. 이 측정은 바로 끝나야 한다
    assert _series_done(client)
    runs = _runs_of(project)
    assert len(runs) == 2 and runs[1]["status"] != "running"
    assert "멈춰" in app.state.series._current.reason


def test_user_stop_is_unmarked_when_the_stop_fails(env, files, monkeypatch):  # noqa: F811
    from perfmanager.run_active import RunStarting
    app, client, fakes, clock = env
    monkeypatch.setenv("FAKE_MODE", "stall")
    project = _project(client)
    client.post(f"/api/projects/{project}/series", json=_series_body(files, [2, 3]))
    run_id = _runs_of(project)[0]["id"]
    assert _wait_until(lambda: app.state.runs.get(run_id) is not None, 10)

    def refuse(run_id_arg, force):
        raise RunStarting()

    monkeypatch.setattr(app.state.runs, "stop", refuse)
    assert client.post(f"/api/runs/{run_id}/stop", json={}).status_code == 409
    assert app.state.series._current.user_stopped is False  # 끝나지 않았으니 표시를 되돌렸다
    monkeypatch.undo()
    client.post(f"/api/series/{app.state.series._current.id}/stop")
    assert _series_done(client)


def test_failed_series_stays_visible_until_the_next_start(env, files, monkeypatch):  # noqa: F811
    app, client, fakes, clock = env
    monkeypatch.setenv("FAKE_MODE", "empty")
    project = _project(client)
    client.post(f"/api/projects/{project}/series", json=_series_body(files, [2, 3]))
    assert _wait_until(lambda: (client.get("/api/series/active").json() or {}).get("state", {}).get("status") == "failed", 60)
    active = client.get("/api/series/active").json()
    assert active["state"]["status"] == "failed" and "실패" in active["state"]["reason"]
    assert app.state.series.busy() is False  # 실패한 차례는 바쁜 상태가 아니다


def test_each_run_of_the_series_records_its_series_id_order_and_first_run(env, files):  # noqa: F811
    app, client, fakes, clock = env
    project = _project(client)
    series_id = client.post(f"/api/projects/{project}/series", json=_series_body(files, [2, 3])).json()["id"]
    assert _series_done(client)
    runs = _runs_of(project)
    assert len(runs) == 2
    first = runs[0]["id"]
    for index, run in enumerate(runs):
        job = client.get(f"/api/runs/{run['id']}").json()["job"]
        assert job["series"] == {"id": series_id, "order": index + 1, "first": first}


def test_results_are_grouped_by_first_run_and_survive_a_restart(env, files):  # noqa: F811
    from perfmanager.main import create_app
    from fastapi.testclient import TestClient
    from run_fakes import FakeClock, FakeFactories
    app, client, fakes, clock = env
    project = _project(client)
    client.post(f"/api/projects/{project}/series", json=_series_body(files, [2, 3]))
    assert _series_done(client)
    first_a = _runs_of(project)[0]["id"]
    # 서버를 껐다 켠다: 번호는 1부터 다시 세지만, 결과 표는 첫 측정 번호로 모은다
    app2 = create_app(LoadFakesOk(), run_options={"clock": FakeClock(), "watch_sec": 0.05, "retry_sec": 0.2})
    client2 = TestClient(app2, base_url="http://localhost")
    client2.post(f"/api/projects/{project}/series", json=_series_body(files, [4, 5]))
    assert _series_done(client2)
    first_b = _runs_of(project)[2]["id"]
    table_a = client2.get(f"/api/projects/{project}/series/{first_a}").json()
    table_b = client2.get(f"/api/projects/{project}/series/{first_b}").json()
    assert [row["users"] for row in table_a["rows"]] == [2, 3]
    assert [row["users"] for row in table_b["rows"]] == [4, 5]
    assert all(row["overall"] is not None for row in table_a["rows"])
    assert table_a["project_name"]
    app2.state.runs.shutdown()


def test_results_keep_working_when_the_first_run_is_deleted(env, files):  # noqa: F811
    app, client, fakes, clock = env
    project = _project(client)
    client.post(f"/api/projects/{project}/series", json=_series_body(files, [2, 3]))
    assert _series_done(client)
    first = _runs_of(project)[0]["id"]
    assert client.delete(f"/api/runs/{first}").status_code == 204
    table = client.get(f"/api/projects/{project}/series/{first}").json()
    assert [row["users"] for row in table["rows"]] == [3]


def test_unknown_first_run_is_404(env):  # noqa: F811
    app, client, fakes, clock = env
    project = _project(client)
    assert client.get(f"/api/projects/{project}/series/9999").status_code == 404


def test_a_failed_stats_read_is_an_error_not_a_null(env, files, monkeypatch):  # noqa: F811
    import perfmanager.routers.series as series_router
    app, client, fakes, clock = env
    project = _project(client)
    client.post(f"/api/projects/{project}/series", json=_series_body(files, [2, 3]))
    assert _series_done(client)
    first = _runs_of(project)[0]["id"]

    def broken(conn, run, runs):
        raise RuntimeError("통계를 읽지 못했습니다(시험)")

    monkeypatch.setattr(series_router, "stats_of", broken)
    from fastapi.testclient import TestClient as Client
    quiet = Client(app, base_url="http://localhost", raise_server_exceptions=False)
    response = quiet.get(f"/api/projects/{project}/series/{first}")
    assert response.status_code == 500  # 0이나 빈 값이 아니라 오류로 보인다


class LoadFakesOk(FakeFactories):
    def load(self, **kwargs):
        from test_load_api import LoadFakes
        return LoadFakes.load(self, **kwargs)
