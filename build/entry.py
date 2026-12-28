"""perfmanager.exe의 시작 파일. 실제 시작 코드는 backend/perfmanager/desktop.py에 있다(트레이, 브라우저, 로그)."""

import sys

from perfmanager.desktop import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
