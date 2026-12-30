"""부하 작업 테스트: 실제 프로세스를 띄우고(가짜 도구), 종료 코드, 값 가리기, 종료 신호, 자식 프로세스를 확인한다.
가짜 도구는 tests/fake_load_tool.py다. 어떤 서버에도 부하를 주지 않는다."""

import ctypes
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from perfmanager.jobs import load as load_job
from perfmanager.jobs import load as load_job
from perfmanager.jobs.load import (CONSOLE_LIMIT_BYTES, LoadJob, LoadSpec, Masker, jmeter_args, k6_args, mask_text,
                                   prepare, secret_forms)

FAKE = Path(__file__).parent / "fake_load_tool.py"
SECRET = "s3cr3t-value"
CTRL_DRIVER = Path(__file__).parent / "load_ctrl_driver.py"


def _env(mode: str, **extra) -> dict:
    env = dict(os.environ)
    env["FAKE_MODE"] = mode
    env.update(extra)
    return env


def _spec(tmp_path: Path, mode: str, tool: str = "k6", variables: dict | None = None, **extra) -> LoadSpec:
    run_dir = tmp_path / "run"
    run_dir.mkdir(parents=True, exist_ok=True)
    result = str(run_dir / "result.csv")
    console = str(run_dir / "console.log")
    log = str(run_dir / "jmeter.log")
    script = str(tmp_path / "main.js")
    Path(script).write_text("// fake scenario\n", encoding="utf-8")
    variables = variables if variables is not None else {"VUS": "10", "TOKEN": SECRET}
    if tool == "k6":
        args = k6_args(script, result, variables)
    else:
        args = jmeter_args(str(tmp_path / "ApacheJMeter.jar"), script, result, log, variables)
    env = _env(mode, **extra.pop("env", {}))
    forms = {form for value in variables.values() for form in secret_forms(value)}
    return LoadSpec(tool=tool, target="로그인 시나리오", argv=[sys.executable, str(FAKE), *args],
                    workdir=str(tmp_path), result_path=result, console_path=console,
                    secrets=tuple(sorted(forms, key=len, reverse=True)), env=env,
                    log_path=log if tool == "jmeter" else None)


def _run(spec: LoadSpec, timeout: float = 60, grace: float = 2.0):
    saved = []
    job = LoadJob(spec=spec, on_samples=lambda pairs: saved.extend(pairs), poll_sec=0.1, grace_sec=grace)
    job.start()
    end = time.monotonic() + timeout
    while not job.finished and time.monotonic() < end:
        time.sleep(0.05)
    assert job.finished, "작업이 끝나지 않았습니다"
    return job, saved


def _prepared(tmp_path: Path, mode: str, variables: dict, visible=()) -> LoadSpec:
    """실제 prepare로 만든 설정(검사와 가리기 규칙을 그대로 쓴다). 실행 명령만 가짜 도구로 바꾼다."""
    import dataclasses
    tool_dir = tmp_path / "tools"
    tool_dir.mkdir(exist_ok=True)
    k6 = tool_dir / "k6.exe"
    k6.write_bytes(b"not really k6")
    scenario = tmp_path / "main.js"
    scenario.write_text("// fake\n", encoding="utf-8")
    run_dir = tmp_path / "run"
    run_dir.mkdir(exist_ok=True)
    spec, _job_json = prepare("k6", str(k6), str(scenario), variables, None, run_dir, [], visible=visible)
    return dataclasses.replace(spec, argv=[sys.executable, str(FAKE), *spec.argv[1:]], env=_env(mode))


def _pid_alive(pid: int) -> bool:
    k = ctypes.WinDLL("kernel32")
    handle = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    try:
        code = ctypes.c_ulong()
        k.GetExitCodeProcess(handle, ctypes.byref(code))
        return code.value == 259  # STILL_ACTIVE
    finally:
        k.CloseHandle(handle)


def _console(spec: LoadSpec) -> str:
    return Path(spec.console_path).read_bytes().decode("utf-8", errors="replace")


# ---- 종료 코드와 결과 ----

def test_exit_zero_completes_with_samples_and_result(tmp_path):
    job, saved = _run(_spec(tmp_path, "ok"))
    assert job.target_states() == {"로그인 시나리오": ("completed", None)}
    assert saved, "초별 값이 저장되어야 한다"
    assert {metric for _, sample in saved for metric in [sample.metric]} >= {"load_requests_per_sec"}
    assert all(name == "로그인 시나리오" for name, _ in saved)
    import json
    result = json.loads(job.result_json())
    assert result["overall"]["count"] == 6
    assert result["threshold_failed"] is False


def test_exit_99_completes_and_marks_thresholds_not_failure(tmp_path):
    job, _ = _run(_spec(tmp_path, "threshold"))
    assert job.target_states()["로그인 시나리오"][0] == "completed"
    assert '"threshold_failed": true' in job.result_json()


def test_other_exit_code_fails_with_console_tail_and_masked_values(tmp_path):
    spec = _spec(tmp_path, "fail")
    job, _ = _run(spec)
    status, error = job.target_states()["로그인 시나리오"]
    assert status == "failed"
    assert "boom" in error
    assert SECRET not in error
    assert SECRET not in _console(spec)
    assert "variable TOKEN is ***" in _console(spec)


def test_no_requests_fails_with_measured_nothing(tmp_path):
    job, _ = _run(_spec(tmp_path, "empty"))
    assert job.target_states()["로그인 시나리오"] == ("failed", "측정값이 없습니다.")
    assert job.result_json() is None


def test_k6_without_http_says_it_is_not_supported(tmp_path):
    job, _ = _run(_spec(tmp_path, "nohttp"))
    assert job.target_states()["로그인 시나리오"] == ("failed", "HTTP 요청이 없는 시나리오는 지원하지 않습니다.")


def test_jmeter_exit_zero_completes(tmp_path):
    job, saved = _run(_spec(tmp_path, "ok", tool="jmeter"))
    assert job.target_states()["로그인 시나리오"][0] == "completed"
    import json
    result = json.loads(job.result_json())
    names = {item["name"] for item in result["names"]}
    assert names == {"로그인, \"인증\"", "목록"}


def test_variable_values_never_reach_result_or_names(tmp_path):
    """요청 이름에 변수 값이 들어가도 결과와 저장 값에는 *** 로 남는다."""
    spec = _spec(tmp_path, "ok", variables={"TOKEN": "abcdef12"})
    job, saved = _run(spec)
    assert "abcdef12" not in job.result_json()
    assert "abcdef12" not in _console(spec)


# ---- 값 가리기 ----

def test_masker_hides_a_value_split_across_chunks():
    masker = Masker(["secret-value"])
    out = masker.feed("abc secr") + masker.feed("et-val") + masker.feed("ue xyz", final=True)
    assert "secret-value" not in out
    assert out == "abc *** xyz"


def test_masker_hides_long_value_split_into_many_chunks():
    masker = Masker(["0123456789ABCDEF"])
    text = "a0123456789ABCDEFb"
    out = "".join(masker.feed(ch) for ch in text) + masker.feed("", final=True)
    assert out == "a***b"


def test_mask_text_handles_short_values_and_longest_first():
    assert mask_text("pa ab1 pass", ["ab", "pass"]) == "pa ***1 ***"  # 긴 값부터 가린다
    assert mask_text("x12", ["1"]) == "x***2"


# ---- 종료 ----

def test_stop_on_a_tool_that_ignores_the_signal_ends_it_through_the_job(tmp_path):
    spec = _spec(tmp_path, "ignore")
    job = LoadJob(spec=spec, on_samples=lambda pairs: None, poll_sec=0.1, grace_sec=1.0)
    job.start()
    time.sleep(1.0)
    started = time.monotonic()
    assert job.stop(wait_sec=15) is True
    assert time.monotonic() - started < 15
    assert job.finished
    assert job._proc.poll() is not None  # 도구는 끝났다
    assert job.target_states()["로그인 시나리오"] == ("failed", "측정값이 없습니다.")


def test_stop_on_jmeter_ends_at_once(tmp_path):
    spec = _spec(tmp_path, "ignore", tool="jmeter")
    job = LoadJob(spec=spec, on_samples=lambda pairs: None, poll_sec=0.1, grace_sec=10.0)
    job.start()
    time.sleep(1.0)
    started = time.monotonic()
    assert job.stop(wait_sec=15) is True
    assert time.monotonic() - started < 9  # JMeter는 CTRL_BREAK 없이 바로 끝낸다


def test_child_processes_do_not_survive_the_job(tmp_path):
    pidfile = tmp_path / "child.pid"
    spec = _spec(tmp_path, "child", env={"FAKE_PIDFILE": str(pidfile)})
    job = LoadJob(spec=spec, on_samples=lambda pairs: None, poll_sec=0.1, grace_sec=1.0)
    job.start()
    end = time.monotonic() + 20
    while not pidfile.exists() and time.monotonic() < end:
        time.sleep(0.05)
    child = int(pidfile.read_text(encoding="utf-8"))
    assert _pid_alive(child)
    assert job.stop(wait_sec=15) is True
    time.sleep(0.5)
    assert not _pid_alive(child), "자식 프로세스가 남았다"


def test_console_output_is_capped_and_the_job_still_finishes(tmp_path):
    spec = _spec(tmp_path, "flood")
    job, _ = _run(spec, timeout=60)
    assert job.target_states()["로그인 시나리오"][0] == "completed"
    assert Path(spec.console_path).stat().st_size <= CONSOLE_LIMIT_BYTES


def test_ctrl_break_goes_only_to_the_tool_group(tmp_path):
    """CTRL_BREAK가 perfmanager 쪽에 가면 이 드라이버가 함께 끝난다. 드라이버는 자기 콘솔에서 따로 돈다."""
    out = tmp_path / "driver.out"
    mark = tmp_path / "break.mark"
    env = _env("break", FAKE_MARK=str(mark))
    proc = subprocess.run(
        [sys.executable, str(CTRL_DRIVER), str(tmp_path), str(out)],
        env=env, capture_output=True, timeout=120,
        creationflags=subprocess.CREATE_NEW_CONSOLE,
    )
    assert out.exists(), proc.stderr.decode("utf-8", errors="replace")
    text = out.read_text(encoding="utf-8")
    assert text.startswith("driver survived; stopped=True; mark=True"), text


def test_path_with_spaces_and_korean_and_odd_values_reach_the_tool_unchanged(tmp_path):
    """공백과 한글이 있는 폴더의 시나리오, 그리고 & " % 가 있는 값이 그대로 전달된다(가리지 않는 값으로 확인)."""
    odd = 'a&b "c" %PATH% ^| 한글'
    folder = tmp_path / "공백 폴더 scenario"
    folder.mkdir()
    spec = _spec(folder, "echo", variables={"MSG": odd}, env={})
    spec = LoadSpec(tool=spec.tool, target=spec.target, argv=spec.argv, workdir=str(folder),
                    result_path=spec.result_path, console_path=spec.console_path, secrets=(), env=spec.env)
    job, _ = _run(spec)
    assert job.target_states()["로그인 시나리오"][0] == "completed"
    assert f"variable MSG is {odd}" in _console(spec)


# ---- 콘솔 종류, 값의 꼴, 로그, 시나리오 오류, 보이는 변수 ----

def test_escaped_url_and_json_forms_of_a_value_are_hidden_in_the_console(tmp_path):
    """k6 로그가 따옴표와 역슬래시를 이스케이프해 쓰는 꼴, JSON 꼴, URL 인코딩 꼴이 콘솔에 남지 않는다."""
    value = 'p@ss&"%x 한글\\back'
    spec = _spec(tmp_path, "echo", variables={"PASS": value})
    _run(spec)
    console = _console(spec)
    assert "variable PASS is ***" in console
    for form in secret_forms(value):
        assert form not in console, form


def test_scenario_error_with_nothing_measured_shows_the_console_reason(tmp_path):
    spec = _spec(tmp_path, "broken")
    job, _ = _run(spec)
    status, error = job.target_states()["로그인 시나리오"]
    assert status == "failed"
    # 이유 한 줄(줄 번호 포함) 다음에 빈 줄과 도구 출력 원문이 온다
    reason, _, raw = error.partition("\n\n")
    assert reason == "시나리오 문법 오류입니다(3번째 줄)."
    assert raw == "SyntaxError: main.js line 3: unexpected token"


def test_windowless_console_still_receives_ctrl_break(tmp_path):
    """창 없는 콘솔(CREATE_NO_WINDOW)에서 도구는 perfmanager와 같은 콘솔에 붙는다. CTRL_BREAK가 닿고 바로 끝난다."""
    out = tmp_path / "driver.out"
    mark = tmp_path / "break.mark"
    subprocess.run([sys.executable, str(CTRL_DRIVER), str(tmp_path), str(out)],
                   env=_env("break", FAKE_MARK=str(mark)), capture_output=True, timeout=120,
                   creationflags=subprocess.CREATE_NO_WINDOW)
    text = out.read_text(encoding="utf-8")
    assert "stopped=True; mark=True" in text, text
    assert _elapsed(text) < 5, text


def test_no_console_at_all_still_stops_the_tool_with_ctrl_break(tmp_path):
    """콘솔이 전혀 없는 실행 파일도 k6를 정상 종료시킨다. 도구의 콘솔에 잠깐 붙어 그 그룹에만 CTRL_BREAK를 보낸다.
    pythonw.exe는 콘솔이 없는 Python이다(DETACHED_PROCESS는 콘솔을 없애지 못했다).
    이전에는 CTRL_BREAK를 보내지 않고 바로 Job Object로 끝냈다. 실행 파일에서 k6가 정상 종료하도록 14단계에서 바꾸었다."""
    out = tmp_path / "driver.out"
    mark = tmp_path / "break.mark"
    windowed = Path(sys.executable).with_name("pythonw.exe")
    subprocess.run([str(windowed), str(CTRL_DRIVER), str(tmp_path), str(out)],
                   env=_env("break", FAKE_MARK=str(mark)), capture_output=True, timeout=120)
    text = out.read_text(encoding="utf-8")
    assert "stopped=True; mark=True" in text, text
    assert _elapsed(text) < 5, text


def _elapsed(text: str) -> float:
    return float(text.split("elapsed=")[1].split()[0])


def test_jmeter_log_values_are_masked_after_the_run(tmp_path):
    spec = _spec(tmp_path, "ok", tool="jmeter", variables={"PASS": SECRET, "HOST": "example"})
    job, _ = _run(spec)
    assert job.target_states()["로그인 시나리오"][0] == "completed"
    log = Path(spec.log_path).read_text(encoding="utf-8")
    assert "Setting JMeter property: PASS=***" in log
    assert SECRET not in log


def test_failed_log_rewrite_removes_the_log(tmp_path, monkeypatch):
    """가린 로그로 바꾸지 못하면 원래 로그를 지운다(값을 남기지 않는다)."""
    spec = _spec(tmp_path, "ok", tool="jmeter", variables={"PASS": SECRET})

    def broken_replace(src, dst):
        raise OSError("바꾸지 못했습니다(테스트)")

    monkeypatch.setattr(load_job.os, "replace", broken_replace)
    _run(spec)
    assert not Path(spec.log_path).exists()


def test_visible_variable_is_not_hidden_and_others_still_are(tmp_path):
    spec = _prepared(tmp_path, "echo", {"BASE_URL": "http://app.test", "TOKEN": SECRET}, visible=["BASE_URL"])
    _run(spec)
    console = _console(spec)
    assert "variable BASE_URL is http://app.test" in console
    assert SECRET not in console
    assert "variable TOKEN is ***" in console
