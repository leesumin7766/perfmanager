"""같은 데이터 폴더로 perfmanager를 두 번 실행하지 못하게 하는 잠금."""

from pathlib import Path

LOCK_NAME = "perfmanager.lock"
_held: list = []  # 잠금을 쥔 파일. 프로세스가 끝나면 OS가 잠금을 푼다.


def acquire_instance_lock(data_dir: Path) -> bool:
    import msvcrt

    data_dir.mkdir(parents=True, exist_ok=True)
    handle = open(data_dir / LOCK_NAME, "a+b")
    try:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        handle.close()
        return False
    _held.append(handle)
    return True
