"""perfmanager.exe의 시작 파일. 실제 시작 코드는 backend/perfmanager/launcher.py에 있다."""

from perfmanager.launcher import run

if __name__ == "__main__":
    raise SystemExit(run())
