"""부하 도구(k6, JMeter)와 Java를 찾고, 없으면 공식 배포처에서 내려받는다.

- 받을 주소와 해시는 이 파일에 고정한다. 요청으로 주소를 받지 않는다.
- 해시가 맞은 파일만 푼다. 임시 폴더에 다 푼 뒤 제 이름으로 바꾸므로, 받다 만 도구가 쓰이는 일은 없다.
- 데이터 폴더의 tools에만 쓴다. PC의 환경 변수나 레지스트리는 바꾸지 않는다.
"""

import hashlib
import http.client
import os
import shutil
import tempfile
import threading
import time
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from .config import data_dir

CHUNK_BYTES = 256 * 1024
TIMEOUT_SEC = 30
TEMP_PREFIX = "받는중-"
RENAME_TRIES = 10  # 백신이 새 파일을 검사하는 동안에는 이름을 바꾸지 못할 수 있다


@dataclass(frozen=True)
class Package:
    name: str
    version: str
    urls: tuple[str, ...]  # 앞의 주소가 안 되면 다음 주소를 쓴다
    size: int
    algorithm: str
    digest: str
    license: str
    key_file: str  # 도구 폴더 안에서 이 파일이 있어야 한다


PACKAGES: dict[str, Package] = {
    "java": Package(
        name="Java(Eclipse Temurin)", version="21.0.13.1+2",
        urls=("https://github.com/adoptium/temurin21-binaries/releases/download/jdk-21.0.13.1%2B2/"
              "OpenJDK21U-jre_x64_windows_hotspot_21.0.13.1_2.zip",),
        size=49108427, algorithm="sha256",
        digest="e15ee1e54a5a3b38027a09cedfa87bc3348d7dd3ce50866dd3d9671d7fffc6c1",
        license="GPL-2.0(클래스패스 예외)", key_file="bin/java.exe"),
    "jmeter": Package(
        name="JMeter", version="5.6.3",
        urls=("https://dlcdn.apache.org/jmeter/binaries/apache-jmeter-5.6.3.zip",
              "https://archive.apache.org/dist/jmeter/binaries/apache-jmeter-5.6.3.zip"),
        size=90631635, algorithm="sha512",
        digest="387fadca903ee0aa30e3f2115fdfedb3898b102e6b9fe7cc3942703094bd2e65"
               "b235df2b0c6d0d3248e74c9a7950a36e42625fd74425368342c12e40b0163076",
        license="Apache-2.0", key_file="bin/ApacheJMeter.jar"),
    "k6": Package(
        name="k6", version="2.4.0",
        urls=("https://github.com/grafana/k6/releases/download/v2.4.0/k6-v2.4.0-windows-amd64.zip",),
        size=32143920, algorithm="sha256",
        digest="aaa90b3afc336faf90172c7addf45c4f41305f6f188e3d564f79466e80ac68e3",
        license="AGPL-3.0", key_file="k6.exe"),
}


class ToolError(Exception):
    """화면에 그대로 보일 수 있는 오류."""


class _Cancelled(Exception):
    pass


# ---- 찾기 ----

def tools_dir() -> Path:
    return data_dir() / "tools"


def _home(item: str) -> Path:
    return tools_dir() / f"{item}-{PACKAGES[item].version}"


def _downloaded(item: str) -> Path | None:
    """내려받은 도구의 폴더. 없으면 None."""
    home = _home(item)
    return home if (home / PACKAGES[item].key_file).is_file() else None


def find_java() -> str | None:
    """JAVA_HOME, PATH, 내려받은 Java 순서로 찾는다."""
    home = os.environ.get("JAVA_HOME")
    if home:
        candidate = Path(home) / "bin" / "java.exe"
        if candidate.is_file():
            return str(candidate)
    found = shutil.which("java")
    if found:
        return found
    own = _downloaded("java")
    return str(own / PACKAGES["java"].key_file) if own else None


def find_item(item: str) -> str | None:
    """경로 칸에 그대로 넣을 수 있는 경로. k6는 k6.exe 파일, JMeter는 폴더, Java는 java.exe다."""
    if item == "java":
        return find_java()
    if item == "k6":
        found = shutil.which("k6.exe")
        if found:
            return str(Path(found).resolve())
        own = _downloaded("k6")
        return str(own / "k6.exe") if own else None
    home = os.environ.get("JMETER_HOME")
    if home and (Path(home) / PACKAGES["jmeter"].key_file).is_file():
        return str(Path(home).resolve())
    own = _downloaded("jmeter")
    return str(own) if own else None


def describe() -> dict:
    return {item: {"name": package.name, "version": package.version, "size": package.size,
                   "source": urlsplit(package.urls[0]).hostname, "license": package.license,
                   "path": find_item(item), "home": str(_home(item))}
            for item, package in PACKAGES.items()}


# ---- 내려받기 ----

class ToolInstaller:
    """한 번에 하나의 내려받기만 한다. 진행 상태는 화면이 읽어 간다."""

    def __init__(self):
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self._state = {"state": "idle", "items": [], "item": None, "step": None, "received": 0, "error": None}

    def status(self) -> dict:
        with self._lock:
            return dict(self._state)

    def _set(self, **values) -> None:
        with self._lock:
            self._state.update(values)

    def start(self, items: list[str]) -> None:
        with self._lock:
            if self._state["state"] == "running":
                raise ToolError("이미 내려받는 중입니다.")
            # 순서는 고정하고, 이미 있는 것은 받지 않는다
            todo = [item for item in PACKAGES if item in items and find_item(item) is None]
            self._cancel.clear()
            self._state = {"state": "running" if todo else "done", "items": todo, "item": None, "step": None,
                           "received": 0, "error": None}
            if todo:
                self._thread = threading.Thread(target=self._run, args=(todo,), name="tool-download", daemon=True)
                self._thread.start()

    def cancel(self) -> None:
        self._cancel.set()

    def shutdown(self, wait_sec: float = 3.0) -> None:
        self._cancel.set()
        thread = self._thread
        if thread is not None:
            thread.join(wait_sec)

    def _run(self, items: list[str]) -> None:
        name = ""
        try:
            tools_dir().mkdir(parents=True, exist_ok=True)
            for old in tools_dir().glob(TEMP_PREFIX + "*"):  # 지난번에 강제로 꺼져 남은 것
                shutil.rmtree(old, ignore_errors=True)
            for item in items:
                name = PACKAGES[item].name
                self._install(item)
            self._set(state="done", item=None, step=None)
        except _Cancelled:
            self._set(state="cancelled", item=None, step=None)
        except ToolError as error:
            self._set(state="failed", error=f"{name}: {error}")
        except OSError as error:
            self._set(state="failed", error=f"{name}: 파일을 저장하거나 풀지 못했습니다: {error}")
        except Exception as error:  # 어떤 경우에도 "받는 중"으로 남지 않게 한다
            self._set(state="failed", error=f"{name}: 내려받지 못했습니다: {error}")

    def _install(self, item: str) -> None:
        package = PACKAGES[item]
        temp = Path(tempfile.mkdtemp(prefix=TEMP_PREFIX, dir=tools_dir()))
        try:
            archive = temp / "download.zip"
            self._download(item, package, archive)
            self._set(step="extract")
            root = self._extract(package, archive, temp / "files")
            home = _home(item)
            if home.exists():  # 핵심 파일이 없는 망가진 폴더다(있었다면 받지 않는다)
                shutil.rmtree(home)
            _rename(root, home)
        finally:
            shutil.rmtree(temp, ignore_errors=True)

    def _download(self, item: str, package: Package, archive: Path) -> None:
        problem = None
        for url in package.urls:
            self._set(item=item, step="download", received=0)
            try:
                self._fetch(url, package, archive)
                return
            except ToolError as error:
                problem = error
        raise problem

    def _fetch(self, url: str, package: Package, archive: Path) -> None:
        digest = hashlib.new(package.algorithm)
        received = 0
        host = urlsplit(url).hostname
        with open(archive, "wb") as output:
            try:
                self._check_cancel()
                response = urllib.request.urlopen(url, timeout=TIMEOUT_SEC)
            except (OSError, http.client.HTTPException) as error:
                raise ToolError(f"{host}에 연결하지 못했습니다. 인터넷 연결을 확인하세요. ({error})") from None
            with response:
                while True:
                    self._check_cancel()
                    try:
                        chunk = response.read(CHUNK_BYTES)
                    except (OSError, http.client.HTTPException) as error:
                        raise ToolError(f"받는 중에 연결이 끊겼습니다. 다시 받으세요. ({error})") from None
                    if not chunk:
                        break
                    output.write(chunk)
                    digest.update(chunk)
                    received += len(chunk)
                    if received > package.size:
                        break
                    self._set(received=received)
        if received < package.size:
            raise ToolError("파일을 끝까지 받지 못했습니다. 다시 받으세요.")
        if received != package.size or digest.hexdigest() != package.digest:
            raise ToolError("받은 파일이 공식 파일과 다릅니다. 안전을 위해 지웠습니다.")

    def _extract(self, package: Package, archive: Path, target: Path) -> Path:
        """풀고, 핵심 파일이 있는 폴더를 돌려준다. 압축 파일은 맨 위에 폴더 하나를 둔다."""
        try:
            with zipfile.ZipFile(archive) as bundle:
                for member in bundle.infolist():
                    self._check_cancel()
                    bundle.extract(member, target)
        except zipfile.BadZipFile:
            raise ToolError("압축 파일을 읽지 못했습니다.") from None
        for folder in (target, *target.iterdir()):
            if (folder / package.key_file).is_file():
                return folder
        raise ToolError("압축 파일에 필요한 파일이 없습니다.")

    def _check_cancel(self) -> None:
        if self._cancel.is_set():
            raise _Cancelled


def _rename(source: Path, target: Path) -> None:
    for attempt in range(RENAME_TRIES):
        try:
            source.rename(target)
            return
        except PermissionError:
            if attempt == RENAME_TRIES - 1:
                raise
            time.sleep(0.5)
