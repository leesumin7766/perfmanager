# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 설정. 빌드는 build/build.ps1이 부른다. 폴더 방식(onedir), 창 없음(console=False), UPX 없음.
# 버전과 속성은 backend/perfmanager/version.py 한 곳에서 읽는다.
import os
import re

from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable,
                                                 VarFileInfo, VarStruct, VSVersionInfo)

SPEC_DIR = os.path.dirname(os.path.abspath(SPEC))  # noqa: F821 - PyInstaller가 정의한다
ROOT = os.path.abspath(os.path.join(SPEC_DIR, ".."))
ICON = os.path.join(ROOT, "build", "files", "perfmanager.ico")

with open(os.path.join(ROOT, "backend", "perfmanager", "version.py"), encoding="utf-8") as _f:
    VERSION = re.search(r'VERSION = "([^"]+)"', _f.read()).group(1)
_PARTS = tuple(([int(p) for p in VERSION.split(".")] + [0, 0, 0, 0])[:4])


def _version_info() -> VSVersionInfo:
    text = VERSION
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=_PARTS, prodvers=_PARTS),
        kids=[
            StringFileInfo([StringTable("041204B0", [
                StringStruct("FileDescription", "perfmanager"),
                StringStruct("FileVersion", text),
                StringStruct("InternalName", "perfmanager"),
                StringStruct("OriginalFilename", "perfmanager.exe"),
                StringStruct("ProductName", "perfmanager"),
                StringStruct("ProductVersion", text),
            ])]),
            VarFileInfo([VarStruct("Translation", [0x0412, 1200])]),
        ],
    )


block_cipher = None

hidden = [
    # uvicorn은 이 모듈들을 문자열로 불러오므로 분석이 놓치기 쉽다
    "uvicorn.logging",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
    # pystray는 운영체제에 맞는 쪽을 문자열로 고르므로 Windows용을 명시한다
    "pystray._win32",
]

a = Analysis(  # noqa: F821
    [os.path.join(SPEC_DIR, "entry.py")],
    pathex=[os.path.join(ROOT, "backend")],
    binaries=[],
    datas=[(os.path.join(ROOT, "frontend", "dist"), os.path.join("frontend", "dist")),
           (ICON, ".")],  # 트레이 아이콘이 _MEIPASS의 perfmanager.ico를 읽는다
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # 개발용 패키지와 쓰지 않는 큰 패키지는 넣지 않는다
    excludes=["pytest", "_pytest", "httpx", "openpyxl", "IPython", "tkinter", "unittest"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="perfmanager",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,  # 검은 창 없이 트레이로 켠다. 오류는 로그 파일과 메시지 상자로 알린다
    disable_windowed_traceback=False,
    icon=ICON,
    version=_version_info(),
)

coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="perfmanager",
)
