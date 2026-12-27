# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 설정. 빌드는 build/build.ps1이 부른다. 폴더 방식(onedir), 콘솔 프로그램, UPX 없음.
import os

SPEC_DIR = os.path.dirname(os.path.abspath(SPEC))  # noqa: F821 - PyInstaller가 정의한다
ROOT = os.path.abspath(os.path.join(SPEC_DIR, ".."))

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
]

a = Analysis(  # noqa: F821
    [os.path.join(SPEC_DIR, "entry.py")],
    pathex=[os.path.join(ROOT, "backend")],
    binaries=[],
    datas=[(os.path.join(ROOT, "frontend", "dist"), os.path.join("frontend", "dist"))],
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
    console=True,
    disable_windowed_traceback=False,
)

coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="perfmanager",
)
