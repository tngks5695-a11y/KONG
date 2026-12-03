"""Windows용 '압축 풀고 더블클릭' 패키지(timetable_generator_v<버전>_windows.zip)를 만든다.

Python을 설치하지 않은 Windows 10·11(64비트)에서도 run_app.bat을 더블클릭하면 바로 실행되도록, 공식 Windows용
Python과 필요한 패키지를 프로젝트의 python 폴더에 함께 넣는다(run_app.bat은 python\\python.exe가 있으면 그것을 쓴다).
리눅스·macOS·Windows 어디서 돌려도 같은 내용의 zip이 나온다.

1. nuget.org에서 공식 Windows용 Python(Python Software Foundation 빌드)을 받아 SHA-256을 확인하고 python/에 푼다.
2. requirements-windows.txt(테스트한 버전 그대로 고정)의 Windows용 휠을 pip로 python/Lib/site-packages에 넣고,
   Windows에서 필요한 의존 패키지가 빠지지 않았는지 확인한다.
3. 실행에 쓰지 않는 파일(테스트, C 헤더·소스, 링크용 .lib, 타입 정의, Jupyter 확장, pyarrow 원격 통신·S3 모듈)을 지운다.
4. git에 커밋된 프로젝트 파일(HEAD)과 python/을 timetable_generator 폴더 하나로 묶어 zip을 만든다.

사용(timetable_generator 폴더에서): python tools/windows/build_portable.py [--out dist]
필요한 것: 인터넷, git, pip. pandas·streamlit은 이 컴퓨터에 없어도 된다.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from importlib.metadata import distributions
from pathlib import Path

PYTHON_VERSION = "3.13.17"
PYTHON_MINOR = ".".join(PYTHON_VERSION.split(".")[:2])
PYTHON_ABI = "cp" + PYTHON_MINOR.replace(".", "")
NUGET_URL = "https://api.nuget.org/v3-flatcontainer/python/{v}/python.{v}.nupkg"
#: 받은 파일의 SHA-256(nuget.org 카탈로그에 공개된 SHA-512와도 맞춰 봄: 2026-10-21 게시, Python Software Foundation)
NUGET_SHA256 = "dce409744b088f94c6e37ba41f8100c384c27e029e843237364c602d30d475e5"
NUGET_PYTHON_ROOT = "tools/"  # nupkg 안에서 Python이 들어 있는 폴더
WHEEL_PLATFORM = "win_amd64"
PROJECT_DIR = "timetable_generator"  # zip 맨 위 폴더
RUNTIME_DIR = "python"  # run_app.bat이 찾는 폴더 이름
SITE_PACKAGES = "Lib/site-packages"
ABOUT_FILE = "ABOUT.txt"
LOCK_FILE = Path(__file__).with_name("requirements-windows.txt")
VERSION_FILE = "timetable/__init__.py"
DOWNLOAD_TIMEOUT_SEC = 300
DOWNLOAD_CHUNK = 1 << 20
ZIP_LEVEL = 9
FILE_MODE = 0o644
#: zip 안 경로가 이보다 길면 경고한다. Windows 기본 경로 한도는 260자이고, 압축을 푸는 위치
#: (예: C:\Users\이름\Downloads\timetable_generator_v1.1.1_windows\) 몫으로 100자 남짓을 남긴다.
LONG_PATH_WARN = 150
#: Python 폴더에서 빼는 것: C 헤더·링크 파일, pip(설치 도구는 실행에 안 씀)
RUNTIME_SKIP = ("include/", "libs/", "Lib/ensurepip/", "Lib/site-packages/pip/", "Lib/site-packages/pip-")
#: site-packages에서 지우는 것. bin: pip가 만든 빌드 컴퓨터용 실행 스크립트, share·nbextension: Jupyter 확장,
#: streamlit/.agents: AI 코딩 도우미용 문서, include·src: C 헤더·소스,
#: pyarrow의 flight(원격 통신)·s3(클라우드 저장소)·C++ 테스트 모듈(다른 모듈이 불러오지 않음)
DROP_GLOBS = ("bin", "share", "pydeck/nbextension/static", "streamlit/.agents", "pyarrow/include", "pyarrow/src",
              "numpy/_core/include", "pyarrow/*flight*", "pyarrow/*s3*", "pyarrow/_pyarrow_cpp_tests*")
DROP_DIR_NAMES = frozenset({"tests", "__pycache__"})
#: 실행 때 읽지 않는 파일: 링크용 라이브러리(.lib), 타입 정의(.pyi), Cython 소스(.pyx·.pxd·.pxi)
DROP_SUFFIXES = frozenset({".lib", ".pyi", ".pyx", ".pxd", ".pxi"})
#: 의존 패키지 조건(environment marker)을 Windows 기준으로 판단할 값
WINDOWS_MARKERS = {
    "sys_platform": "win32", "platform_system": "Windows", "os_name": "nt", "platform_machine": "AMD64",
    "python_version": PYTHON_MINOR, "python_full_version": PYTHON_VERSION, "implementation_name": "cpython",
    "platform_python_implementation": "CPython", "extra": "",
}


@dataclass(frozen=True)
class ZipSummary:
    """만든 zip의 요약."""

    path: Path
    files: int
    size_bytes: int
    longest: str


def read_version(project: Path) -> str:
    """timetable/__init__.py의 __version__(앱을 불러오지 않고 글자로 읽는다)."""
    text = (project / VERSION_FILE).read_text(encoding="utf-8")
    match = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    if match is None:
        raise SystemExit(f"{VERSION_FILE}에서 __version__을 찾지 못했습니다.")
    return match.group(1)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(DOWNLOAD_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fetch_python(cache: Path) -> Path:
    """공식 Windows용 Python(nupkg)을 받아 SHA-256을 확인한다(이미 받은 것이 맞으면 다시 받지 않음)."""
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / f"python.{PYTHON_VERSION}.nupkg"
    if target.exists() and _sha256(target) == NUGET_SHA256:
        return target
    partial = target.with_suffix(".part")
    url = NUGET_URL.format(v=PYTHON_VERSION)
    print(f"Python {PYTHON_VERSION} 받는 중: {url}")
    with urllib.request.urlopen(url, timeout=DOWNLOAD_TIMEOUT_SEC) as response, partial.open("wb") as out:
        shutil.copyfileobj(response, out, DOWNLOAD_CHUNK)
    actual = _sha256(partial)
    if actual != NUGET_SHA256:
        partial.unlink()
        raise SystemExit(f"받은 Python 파일의 SHA-256이 다릅니다: {actual}")
    partial.replace(target)
    return target


def unpack_python(nupkg: Path, runtime: Path) -> int:
    """nupkg의 tools/ 아래(Python 한 벌)를 runtime 폴더에 푼다. 헤더·링크 파일·pip는 뺀다. 푼 파일 수."""
    count = 0
    root = runtime.resolve()
    with zipfile.ZipFile(nupkg) as package:
        for info in package.infolist():
            if info.is_dir() or not info.filename.startswith(NUGET_PYTHON_ROOT):
                continue
            relative = info.filename[len(NUGET_PYTHON_ROOT):]
            if relative.startswith(RUNTIME_SKIP):
                continue
            destination = (runtime / relative).resolve()
            if root not in destination.parents:
                raise SystemExit(f"이상한 경로가 들어 있습니다: {info.filename}")
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(package.read(info))
            count += 1
    return count


def install_packages(site: Path) -> None:
    """requirements-windows.txt의 Windows용 휠을 site-packages에 넣는다(적힌 버전 그대로, 다른 패키지는 안 넣음)."""
    command = [
        sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--no-compile",
        "--no-deps", "--only-binary=:all:", "--target", str(site), "--platform", WHEEL_PLATFORM,
        "--python-version", PYTHON_MINOR, "--implementation", "cp", "--abi", PYTHON_ABI, "-r", str(LOCK_FILE),
    ]
    subprocess.run(command, check=True)


def _packaging_tools() -> tuple[type, Callable[[str], str]]:
    try:
        from packaging.requirements import Requirement
        from packaging.utils import canonicalize_name
    except ImportError:  # packaging이 따로 없으면 pip 안의 것을 쓴다
        from pip._vendor.packaging.requirements import Requirement
        from pip._vendor.packaging.utils import canonicalize_name
    return Requirement, canonicalize_name


def missing_dependencies(site: Path) -> list[str]:
    """Windows에서 필요한데 site-packages에 없거나 버전이 맞지 않는 의존 패키지(빈 목록이면 모두 있음)."""
    requirement_type, canonicalize = _packaging_tools()
    installed = {canonicalize(d.metadata["Name"]): d.version for d in distributions(path=[str(site)])}
    problems: list[str] = []
    for dist in distributions(path=[str(site)]):
        for line in dist.requires or []:
            requirement = requirement_type(line)
            if requirement.marker is not None and not requirement.marker.evaluate(WINDOWS_MARKERS):
                continue
            name = canonicalize(requirement.name)
            version = installed.get(name)
            if version is None:
                problems.append(f"{dist.metadata['Name']}에 필요한 {line} 없음")
            elif not requirement.specifier.contains(version, prereleases=True):
                problems.append(f"{dist.metadata['Name']}에 필요한 {line}: 설치된 버전 {version}")
    return problems


def _remove(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def trim(site: Path) -> int:
    """실행에 쓰지 않는 파일·폴더를 지운다. 지운 항목 수."""
    targets = [path for pattern in DROP_GLOBS for path in site.glob(pattern)]
    for path in site.rglob("*"):
        if (path.is_dir() and path.name in DROP_DIR_NAMES) or (path.is_file() and path.suffix.lower() in DROP_SUFFIXES):
            targets.append(path)
    removed = 0
    for path in sorted(set(targets), key=lambda p: len(p.parts)):
        if path.exists():
            _remove(path)
            removed += 1
    return removed


def write_about(runtime: Path) -> None:
    """python 폴더가 무엇인지 적은 안내 파일."""
    packages = [line.strip() for line in LOCK_FILE.read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.startswith("#")]
    text = (
        "이 폴더는 시간표 생성기를 Python 설치 없이 실행하려고 함께 넣은 공식 Windows용 Python입니다.\n"
        "run_app.bat이 이 폴더의 python.exe를 씁니다. 이 폴더를 지우거나 옮기면 실행되지 않습니다.\n\n"
        f"Python {PYTHON_VERSION} (Python Software Foundation, nuget.org의 python 패키지)\n"
        f"패키지: {', '.join(packages)}\n"
        "만든 방법: tools/windows/build_portable.py\n"
    )
    (runtime / ABOUT_FILE).write_text(text, encoding="utf-8")


def _commit_files(project: Path) -> tuple[list[tuple[str, bytes, int]], int]:
    """git에 커밋된 프로젝트 파일(HEAD)의 (경로, 내용, 권한) 목록과 커밋 시각."""
    archive = subprocess.run(["git", "archive", "--format=tar", "HEAD"], cwd=project, check=True,
                             capture_output=True).stdout
    commit_time = int(subprocess.run(["git", "log", "-1", "--format=%ct"], cwd=project, check=True,
                                     capture_output=True, text=True).stdout.strip())
    files: list[tuple[str, bytes, int]] = []
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for member in tar.getmembers():
            stream = tar.extractfile(member) if member.isfile() else None
            if stream is not None:
                files.append((member.name, stream.read(), member.mode))
    return files, commit_time


def _uncommitted(project: Path) -> bool:
    status = subprocess.run(["git", "status", "--porcelain", "--", "."], cwd=project, check=True,
                            capture_output=True, text=True).stdout
    return bool(status.strip())


def write_zip(project: Path, runtime: Path, target: Path) -> ZipSummary:
    """프로젝트 파일(HEAD)과 python 폴더를 timetable_generator/ 아래에 묶는다(날짜는 커밋 시각으로 맞춤)."""
    files, commit_time = _commit_files(project)
    stamp = time.gmtime(commit_time)[:6]
    entries: list[tuple[str, bytes | Path, int]] = [(f"{PROJECT_DIR}/{name}", data, mode) for name, data, mode in files]
    for path in runtime.rglob("*"):
        if path.is_file():
            entries.append((f"{PROJECT_DIR}/{RUNTIME_DIR}/{path.relative_to(runtime).as_posix()}", path, FILE_MODE))
    entries.sort(key=lambda entry: entry[0])
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=ZIP_LEVEL) as archive:
        for name, source, mode in entries:
            info = zipfile.ZipInfo(name, date_time=stamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (stat.S_IFREG | mode) << 16
            data = source.read_bytes() if isinstance(source, Path) else source
            archive.writestr(info, data, compresslevel=ZIP_LEVEL)
    with zipfile.ZipFile(target) as archive:
        broken = archive.testzip()
    if broken is not None:
        raise SystemExit(f"zip 확인 실패: {broken}")
    longest = max((name for name, _, _ in entries), key=len)
    return ZipSummary(target, len(entries), target.stat().st_size, longest)


def build(project: Path, out: Path) -> ZipSummary:
    """Windows 패키지 zip을 만들고 요약을 돌려준다."""
    version = read_version(project)
    if _uncommitted(project):
        print("알림: 커밋하지 않은 변경은 zip에 들어가지 않습니다(git의 HEAD로 만듦).")
    nupkg = fetch_python(out / "cache")
    with tempfile.TemporaryDirectory(prefix="timetable_win_") as temp:
        runtime = Path(temp) / RUNTIME_DIR
        print(f"Python 파일 {unpack_python(nupkg, runtime)}개를 풀었습니다.")
        site = runtime / SITE_PACKAGES
        install_packages(site)
        problems = missing_dependencies(site)
        if problems:
            raise SystemExit("빠진 의존 패키지가 있습니다(requirements-windows.txt에 추가):\n" + "\n".join(problems))
        print(f"실행에 쓰지 않는 항목 {trim(site)}개를 지웠습니다.")
        write_about(runtime)
        summary = write_zip(project, runtime, out / f"{PROJECT_DIR}_v{version}_windows.zip")
    return summary


def main(argv: list[str] | None = None) -> int:
    """명령줄 진입점: 패키지 zip을 만들고 위치·크기·가장 긴 경로를 알린다(성공하면 0)."""
    parser = argparse.ArgumentParser(description="Windows용 '압축 풀고 더블클릭' 패키지를 만든다.")
    parser.add_argument("--out", type=Path, default=Path("dist"), help="zip을 둘 폴더(기본: dist)")
    args = parser.parse_args(argv)
    project = Path(__file__).resolve().parents[2]
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    summary = build(project, out)
    print(f"완성: {summary.path} ({summary.size_bytes / 1e6:.1f} MB, 파일 {summary.files}개)")
    print(f"가장 긴 경로({len(summary.longest)}자): {summary.longest}")
    if len(summary.longest) > LONG_PATH_WARN:
        print("경고: 경로가 깁니다. 압축을 짧은 위치(예: C:\\timetable)에 풀어야 할 수 있습니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
