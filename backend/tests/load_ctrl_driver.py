"""CTRL_BREAK 확인용 드라이버. 테스트가 CREATE_NEW_CONSOLE로 따로 띄운다.
도구에만 CTRL_BREAK가 가고 이 드라이버는 살아 있어야 한다. 결과는 out 파일에 한 줄로 쓴다."""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # backend 폴더

from perfmanager.jobs.load import LoadJob, LoadSpec, k6_args  # noqa: E402

FAKE = Path(__file__).parent / "fake_load_tool.py"


def main() -> int:
    work = Path(sys.argv[1])
    out = Path(sys.argv[2])
    run_dir = work / "run"
    run_dir.mkdir(parents=True, exist_ok=True)
    script = work / "main.js"
    script.write_text("// fake\n", encoding="utf-8")
    args = k6_args(str(script), str(run_dir / "result.csv"), {"VUS": "1"})
    # 도구는 실제 콘솔을 가진 Python 본체로 띄운다. venv의 python.exe는 런처라서 콘솔을 붙일 수 없다
    # (k6.exe는 네이티브 실행 파일이므로 실제로는 이 문제가 없다).
    interpreter = str(Path(sys.base_prefix) / "python.exe")  # pythonw로 돌아도 콘솔이 있는 본체를 쓴다
    spec = LoadSpec(tool="k6", target="드라이버", argv=[interpreter, str(FAKE), *args], workdir=str(work),
                    result_path=str(run_dir / "result.csv"), console_path=str(run_dir / "console.log"),
                    secrets=("1",), env=None)  # 환경을 물려받아 FAKE_MODE와 FAKE_MARK를 쓴다
    job = LoadJob(spec=spec, on_samples=lambda pairs: None, poll_sec=0.1, grace_sec=5.0)
    job.start()
    time.sleep(1.5)  # 도구가 CTRL_BREAK 처리기를 등록할 시간
    began = time.monotonic()
    stopped = job.stop(wait_sec=15)
    elapsed = time.monotonic() - began
    mark = (work / "break.mark").exists()
    out.write_text(f"driver survived; stopped={stopped}; mark={mark}; elapsed={elapsed:.1f}\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
