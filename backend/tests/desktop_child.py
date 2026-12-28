"""창 없는 시작 흉내. pythonw.exe로 띄우면 표준 출력과 오류 출력이 None이다(실행 파일과 같은 조건).
인자: 포트, 표식 폴더. 서버가 켜지면 ready 파일을 쓰고, stop 파일이 생기면 서버를 끝낸다. 트레이는 쓰지 않는다.
test_desktop.py가 띄운다. 파일 이름이 test_로 시작하지 않으므로 pytest가 따로 모으지 않는다."""

import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # backend 폴더

from perfmanager import desktop  # noqa: E402

port, marks = int(sys.argv[1]), Path(sys.argv[2])


def _fake_box(text, *args, **kwargs) -> int:
    """실제 메시지 상자는 누를 때까지 멈춘다. 대신 문장을 표식 폴더의 dialogs.txt에 남긴다."""
    with open(marks / "dialogs.txt", "a", encoding="utf-8") as handle:
        handle.write(text + "\n")
    return 0


desktop.launcher.message_box = _fake_box
desktop._spawn_self = lambda args: (marks / "relaunch.txt").write_text(repr(args), encoding="utf-8")  # 새 프로세스를 띄우지 않는다
desktop.open_browser = lambda url: (marks / "browser.txt").write_text(url, encoding="utf-8")


def watch(server) -> None:
    deadline = time.monotonic() + 120
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    if not server.started:
        return
    (marks / "ready").write_text("ready", encoding="utf-8")
    while not (marks / "stop").exists():
        time.sleep(0.1)
    server.should_exit = True


def hook(server) -> None:
    threading.Thread(target=watch, args=(server,), daemon=True).start()


if __name__ == "__main__":
    raise SystemExit(desktop.main(["--no-browser"], port=port, tray=False, server_hook=hook))
