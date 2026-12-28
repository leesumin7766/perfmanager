"""테스트 전용. Windows가 불규칙하게 내는 WinError 10014로 실패한 소켓 호출만 다시 부른다.

run_tests.py가 PYTHONPATH로 넣어 준다. 제품 코드와 배포 파일에는 들어가지 않는다.
다른 오류는 그대로 올리므로 코드의 진짜 실패를 가리지 않는다.
"""
import functools
import select
import socket
import time

FAULT = 10014
TRIES = 3000
NAMES = ("bind", "listen", "getsockname", "getpeername", "setsockopt", "getsockopt", "_accept", "connect", "connect_ex",
         "recv", "recv_into", "recvfrom", "send", "sendall", "sendto", "shutdown", "setblocking", "settimeout", "ioctl")


def retry(function):
    @functools.wraps(function)
    def call(*args, **kwargs):
        for number in range(TRIES):
            try:
                return function(*args, **kwargs)
            except OSError as error:
                if getattr(error, "winerror", None) != FAULT:
                    raise
                last = error
                if number > 200:
                    time.sleep(0.001)
        raise last
    return call


base = socket.socket.__mro__[1]
for name in NAMES:
    if hasattr(base, name):
        setattr(socket.socket, name, retry(getattr(base, name)))
socket.socket.__init__ = retry(socket.socket.__init__)
socket.create_connection = retry(socket.create_connection)
select.select = retry(select.select)
