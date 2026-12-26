"""python -m perfmanager 로 서버를 켠다. 같은 데이터 폴더로 두 번 켜지 못하게 잠근다."""

import uvicorn

from .config import data_dir
from .instance import acquire_instance_lock
from .main import create_app


def main() -> int:
    # DB를 건드리기 전에 잠근다.
    if not acquire_instance_lock(data_dir()):
        print("이미 실행 중입니다.")
        return 1
    uvicorn.run(create_app(), host="127.0.0.1", port=8000)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
