"""포함된 패키지의 라이선스 원문을 설치된 패키지에서 복사한다. 직접 쓰지 않는다.

사용: python build/collect_licenses.py <출력 폴더> <PYZ-00.pyz 경로> <frontend 폴더>
- Python 패키지: 묶음의 모듈 목록(PYZ)에서 찾은 배포판과 실행에 필요한 의존 패키지
- 화면 라이브러리: react, react-dom, scheduler, uplot (frontend/node_modules)
- Python 자체: 설치 폴더의 LICENSE.txt, PyInstaller 부트로더: COPYING.txt
찾지 못한 라이선스 파일은 이름을 출력한다(빌드는 실패시키지 않는다).
"""

import re
import shutil
import sys
from importlib import metadata
from pathlib import Path

from PyInstaller.archive.readers import ZlibArchiveReader

RUNTIME_ROOTS = ["fastapi", "uvicorn", "paramiko", "XlsxWriter"]
FRONTEND_PACKAGES = ["react", "react-dom", "scheduler", "uplot"]
LICENSE_PREFIXES = ("LICENSE", "COPYING", "NOTICE")
REQ_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


def normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def runtime_closure() -> set[str]:
    """실행에 필요한 배포판 이름 모음. extra 전용 의존은 뺀다."""
    seen: set[str] = set()
    todo = list(RUNTIME_ROOTS)
    while todo:
        name = normalize(todo.pop())
        if name in seen:
            continue
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue
        seen.add(name)
        for requirement in dist.requires or []:
            if "extra ==" in requirement:
                continue
            match = REQ_NAME.match(requirement)
            if match:
                todo.append(match.group(1))
    return seen


def bundled_modules(pyz: Path) -> set[str]:
    return set(ZlibArchiveReader(str(pyz)).toc.keys())


def dists_of_modules(modules: set[str]) -> set[str]:
    owners = metadata.packages_distributions()
    names: set[str] = set()
    for module in modules:
        top = module.split(".")[0]
        for dist_name in owners.get(top, []):
            names.add(normalize(dist_name))
    return names


def copy_license_files(files, target: Path, label: str, missing: list[str]) -> bool:
    """라이선스 파일을 복사한다. 하나도 없으면 찾지 못한 목록에 넣고 False를 돌려준다."""
    found = [path for path in files if path and path.is_file()]
    if not found:
        missing.append(label)
        return False
    target.mkdir(parents=True, exist_ok=True)
    for path in found:
        shutil.copy2(path, target / path.name)
    return True


def dist_license_files(dist: metadata.Distribution) -> list[Path]:
    """배포판의 .dist-info 안(licenses/ 폴더 포함)에 있는 라이선스 파일."""
    result = []
    for file in dist.files or []:
        if not file.parts[0].endswith(".dist-info"):
            continue
        if file.name.upper().startswith(LICENSE_PREFIXES):
            result.append(Path(dist.locate_file(file)))
    return result


def main() -> int:
    out, bundle, frontend = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    out.mkdir(parents=True, exist_ok=True)
    missing: list[str] = []
    copied: list[str] = []

    pyz = bundle
    names = set()
    if pyz.is_file():
        names |= dists_of_modules(bundled_modules(pyz))
    else:
        print("주의: 모듈 목록(PYZ)을 찾지 못해 실행 의존 패키지만 확인합니다.")
    names |= runtime_closure()

    for name in sorted(names):
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            missing.append(name)
            continue
        label = f"{dist.metadata['Name']}-{dist.version}"
        if copy_license_files(dist_license_files(dist), out / label, label, missing):
            copied.append(label)

    for package in FRONTEND_PACKAGES:
        folder = frontend / "node_modules" / package
        label = f"{package}-frontend"
        files = [p for p in folder.glob("*") if p.name.upper().startswith(LICENSE_PREFIXES)] if folder.is_dir() else []
        if copy_license_files(files, out / label, label, missing):
            copied.append(label)

    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    if copy_license_files([python_license], out / "Python", "Python", missing):
        copied.append("Python")
    try:
        pyinstaller = metadata.distribution("pyinstaller")
        if copy_license_files(dist_license_files(pyinstaller), out / "PyInstaller-bootloader", "PyInstaller", missing):
            copied.append("PyInstaller-bootloader")
    except metadata.PackageNotFoundError:
        missing.append("PyInstaller")

    print(f"라이선스 폴더 {len(copied)}개를 복사했습니다: {', '.join(copied)}")
    if missing:
        print("라이선스 파일을 찾지 못한 항목(보고서에 적을 것): " + ", ".join(missing))
    else:
        print("찾지 못한 라이선스 파일은 없습니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
