"""시험용 SSH 서버(paramiko). 127.0.0.1에서만 열고, 받은 명령을 이 PC에서 실제로 실행한다.

- 명령은 Windows의 OpenSSH 서버와 같은 방식으로 셸에 넘긴다(openssh-portable의 w32-doexec.c).
  cmd: cmd.exe /c "명령" 그대로, PowerShell: -c 뒤에 따옴표를 이스케이프한 인자 하나.
  원격 Windows 시험에서는 typeperf와 PowerShell이 실제로 돈다.
- 채널이 닫히면 명령의 프로세스 트리를 끝낸다(상대에 남는 프로세스가 없어야 한다는 시험을 하려고).
- drop_after 초가 지나면 연결을 끊는다(연결이 도중에 끊긴 경우를 시험하려고).
- 비밀번호는 한 개만 받는다. 틀리면 인증을 거절한다. 메시지에 비밀번호를 쓰지 않는다.
"""

import os
import shlex
import shutil
import socket
import subprocess
import threading
import time

import paramiko

HOST = "127.0.0.1"


class _Interface(paramiko.ServerInterface):
    def __init__(self, server):
        self._server = server
        self._exec_event = threading.Event()

    def get_allowed_auths(self, username):
        return "password"

    def check_auth_password(self, username, password):
        if username == self._server.user and password == self._server.password:
            return paramiko.AUTH_SUCCESSFUL
        return paramiko.AUTH_FAILED

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED if kind == "session" else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_exec_request(self, channel, command):
        self._exec_event.set()
        threading.Thread(target=self._server.run, args=(channel, command.decode("utf-8", "replace")),
                         daemon=True).start()
        return True

    def check_channel_pty_request(self, channel, *args):
        return False


def _kill_tree(pid: int) -> None:
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, check=False)


class ExecServer:
    def __init__(self, user: str = "winuser", password: str = "pw-7741", env: dict | None = None,
                 shell: str = "cmd"):
        self.user = user
        self.password = password
        self.shell = shell  # 장비의 기본 셸: cmd 또는 powershell
        self._env = {**os.environ, **(env or {})}
        self._key = paramiko.RSAKey.generate(2048)
        self._listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._listener.bind((HOST, 0))
        self._listener.listen(8)
        self.port = self._listener.getsockname()[1]
        self.drop_after: float | None = None  # 이 초 뒤 연결을 끊는다
        self.commands: list[str] = []
        self.children: list[int] = []  # 실행한 프로세스의 번호(시험 뒤 남았는지 본다)
        self._transports: list[paramiko.Transport] = []
        self._closing = False
        threading.Thread(target=self._accept, daemon=True).start()

    @property
    def fingerprint(self) -> str:
        import base64
        import hashlib
        digest = hashlib.sha256(self._key.asbytes()).digest()
        return "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")

    def close(self) -> None:
        self._closing = True
        try:
            self._listener.close()
        except OSError:
            pass
        for transport in list(self._transports):
            transport.close()

    # ---- 연결 ----

    def _accept(self) -> None:
        while not self._closing:
            try:
                conn, _ = self._listener.accept()
            except OSError:
                return
            transport = paramiko.Transport(conn)
            transport.add_server_key(self._key)
            self._transports.append(transport)
            try:
                transport.start_server(server=_Interface(self))
            except (paramiko.SSHException, OSError):
                transport.close()
                continue
            if self.drop_after is not None:
                threading.Timer(self.drop_after, transport.close).start()

    # ---- 명령 ----

    def run(self, channel, command: str) -> None:
        self.commands.append(command)
        try:
            process = subprocess.Popen(self._argv(command), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT, env=self._env,
                                       creationflags=subprocess.CREATE_NO_WINDOW)
        except OSError:
            channel.send_exit_status(255)
            channel.close()
            return
        self.children.append(process.pid)
        closed = threading.Event()

        def pump() -> None:
            try:
                while True:
                    data = process.stdout.read1(65536) if hasattr(process.stdout, "read1") else process.stdout.read(4096)
                    if not data:
                        break
                    channel.send(data)
            except OSError:
                pass

        reader = threading.Thread(target=pump, daemon=True)
        reader.start()
        watcher = threading.Thread(target=self._watch_close, args=(channel, process, closed), daemon=True)
        watcher.start()
        code = process.wait()
        reader.join(5)
        closed.set()
        try:
            channel.send_exit_status(code)
            channel.close()
        except (OSError, paramiko.SSHException):
            pass

    def _argv(self, command: str):
        """sh -c 명령은 sh를 직접 부른다(cmd를 거치면 스크립트의 따옴표가 깨진다). 나머지는 정한 기본 셸로 실행한다."""
        if command.startswith("sh -c "):
            parts = shlex.split(command)
            shell = shutil.which("sh", path=self._env.get("PATH")) or "sh"
            return [shell, "-c", parts[2]]
        if self.shell == "powershell":
            return ["powershell.exe", "-c", command]
        return f'"cmd.exe" /c "{command}"'

    def _watch_close(self, channel, process, closed) -> None:
        """클라이언트가 채널을 닫으면 프로세스 트리를 끝낸다."""
        while not closed.is_set():
            if channel.closed or channel.eof_received:
                if process.poll() is None:
                    _kill_tree(process.pid)
                return
            time.sleep(0.05)
