"""Build and verify a portable package on Windows x64: AnalysisSuite, or the separate program RunTAT (--product)."""
import argparse
from dataclasses import dataclass, field
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
from urllib.request import urlretrieve
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
VERSION = "3.12.10"
EMBED = f"python-{VERSION}-embed-amd64.zip"
EMBED_HASH = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"
LAUNCHER_HASH = "7a319ffaba23a017d7b1e18ba726ba6c54c53d6446db55f92af53c279894f8ad"


# What the package holds, decided before anything is copied.  Every file in SOURCE_FILES.txt is either shipped
# (SHIP) or left out on purpose (EXCLUDE, with the reason).  A listed path that is not a real file, a path written
# the way 'git ls-files' quotes non-ASCII names ("\354\230..."), a file the rules do not place, a shipped-folder
# file missing from the list, or a REQUIRED file missing anywhere stops the build with the file and the reason.
SHIP_DIRS = ("modules/", "checks/", "suite/")
SHIP_FILES = {"start.py", "run_module.py", "CHECK_WINDOWS.cmd", "시작하기.html", "모듈_추가.md"}
EXCLUDE = {
    ".gitattributes": "저장소 설정", ".gitignore": "저장소 설정", "README.md": "저장소 안내 (배포본은 시작하기.html)",
    "BUILD_WINDOWS.cmd": "빌드용", "SOURCE_FILES.txt": "빌드 입력 목록", "requirements.txt": "빌드용 (패키지는 runtime에 설치)",
    ".github/workflows/windows-build.yml": "CI 설정", "BUILD_RUNTAT.cmd": "빌드용",
    "run_tat.py": "별도 프로그램 RunTAT", "RunTAT_안내.html": "별도 프로그램 RunTAT",
    "checks/test_runtat.py": "별도 프로그램 RunTAT의 검사",
}
EXCLUDE_DIRS = {"tools/": "빌드 도구 (고지문은 runtime에 따로 복사)", "runtat/": "별도 프로그램 RunTAT",
                "docs/": "개발 원칙 문서 (작업방 #424, 배포본에는 넣지 않음)"}
REQUIRED = (
    "시작하기.html", "모듈_추가.md", "modules/ocr/README_사용방법.md",
    "modules/ocr/examples/정상불량_비교표_예제.json",
    "start.py", "run_module.py", "suite/ui.py", "suite/safe_output.py", "checks/selfcheck.py",
)


@dataclass(frozen=True)
class Product:
    """One program: what it ships, how it is started and the check run in the built folder."""
    name: str
    title: str
    launcher: str
    requirements: str
    check: str
    required: tuple
    ship_dirs: tuple
    ship_files: frozenset
    exclude: dict = field(default_factory=dict)
    exclude_dirs: dict = field(default_factory=dict)
    qt: bool = False

    @property
    def exe(self):
        return self.name + ".exe"

    @property
    def runtime_required(self):
        return (self.exe, *RUNTIME_FILES)


RUNTIME_FILES = (
    "runtime/python.exe", "runtime/pythonw.exe", "runtime/python312.dll",
    "runtime/python312.zip", "runtime/python312._pth", "runtime/_tkinter.pyd", "runtime/tcl86t.dll",
    "runtime/tk86t.dll", "checks/release_files.json",
)
SUITE = Product("AnalysisSuite", "분석 워크스페이스", "tools/launcher_main.py", "requirements.txt", "checks/selfcheck.py", REQUIRED,
                SHIP_DIRS, frozenset(SHIP_FILES), EXCLUDE, EXCLUDE_DIRS, qt=True)
# Run · TAT 현황 (쥬드님 #277): its own folder, its own EXE; of the workspace only the theme and the file helpers
RUNTAT = Product("RunTAT", "Run · TAT 현황", "tools/launcher_runtat.py", "runtat/requirements.txt", "checks/test_runtat.py",
                 ("run_tat.py", "RunTAT_안내.html", "runtat/app/panel.py", "runtat/app/examples/가짜_TAT_일정.xlsx",
                  "suite/core.py", "suite/theme.py"),
                 ("runtat/app/",),
                 frozenset({"run_tat.py", "RunTAT_안내.html", "checks/test_runtat.py", "suite/__init__.py", "suite/boot.py",
                            "suite/core.py", "suite/theme.py"}),
                 exclude_dirs={"": "RunTAT에 쓰지 않음"})
PRODUCTS = {p.name: p for p in (SUITE, RUNTAT)}


class PackagingError(SystemExit):
    pass


def plan(root=ROOT, listing=None, product=SUITE):
    """(files to ship, {excluded file: reason}) from SOURCE_FILES.txt, or PackagingError with every problem."""
    lines = (listing if listing is not None else (root / "SOURCE_FILES.txt").read_text("utf-8")).splitlines()
    problems, ship, excluded = [], [], {}
    for name in filter(None, (line.strip() for line in lines)):
        if name.startswith('"') or "\\" in name or "\\3" in name or any(ch in name for ch in '"\\'):
            problems.append(f"{name}: 따옴표·이스케이프된 경로 (git ls-files의 인용 표기 대신 실제 UTF-8 경로를 쓰세요)")
            continue
        if not (root / name).is_file():
            problems.append(f"{name}: 목록에 있으나 파일이 없음")
            continue
        if name in product.exclude:
            excluded[name] = product.exclude[name]
        elif name.startswith(product.ship_dirs) or name in product.ship_files:
            ship.append(name)
        elif any(name.startswith(d) for d in product.exclude_dirs):
            excluded[name] = next(r for d, r in product.exclude_dirs.items() if name.startswith(d))
        else:
            problems.append(f"{name}: 배포 규칙이 없음 (SHIP 또는 EXCLUDE에 이유와 함께 넣으세요)")
    listed = set(ship)
    for folder in product.ship_dirs:
        for path in sorted((root / folder).rglob("*")):
            rel = path.relative_to(root).as_posix()
            if (path.is_file() and "__pycache__" not in path.parts and not rel.endswith((".pyc", ".pyo"))
                    and not any(part.startswith(".") for part in path.relative_to(root).parts)
                    and rel not in listed and rel not in excluded and rel != "checks/release_files.json"):
                problems.append(f"{rel}: 배포 폴더에 있으나 목록에 없음 (빠진 배포 항목)")
    for name in product.required:
        if name not in listed:
            problems.append(f"{name}: 필수 파일이 배포 목록에 없음")
    if problems:
        raise PackagingError("배포 목록 검증 실패:\n  " + "\n  ".join(problems))
    return ship, excluded


def verify_package(output, root=ROOT, ship=None, product=SUITE):
    """Every shipped file — the REQUIRED ones named first — is in the package with the same bytes."""
    ship = ship if ship is not None else plan(root, product=product)[0]
    problems = []
    for name in list(product.required) + [n for n in ship if n not in product.required]:
        target = output / name
        if not target.is_file():
            problems.append(f"{name}: 배포본에 없음")
        elif target.read_bytes() != (root / name).read_bytes():
            problems.append(f"{name}: 배포본 내용이 원본과 다름")
    if problems:
        raise PackagingError("배포본 검증 실패:\n  " + "\n  ".join(problems))


RUNTIME_REQUIRED = SUITE.runtime_required
PTH = "python312.zip\n.\nLib\npackages\n..\n"     # the runtime's import path, as built (never changed here)


def verify_zip(archive, root=ROOT, listing=None, product=SUITE):
    """The final ZIP, checked as a whole before it is unpacked or uploaded:
      - every file the package's own manifest (checks/release_files.json) lists, with that SHA-256;
      - every file SOURCE_FILES.txt declares for shipping (web pages, examples, code), with the repository's bytes;
      - the runtime and launcher files it cannot start without, and the runtime's ._pth exactly as built.
    Returns a short summary; raises PackagingError naming every problem."""
    ship, _ = plan(root, listing, product)
    prefix = product.name + "/"
    problems = []
    with ZipFile(archive) as z:
        names = {n.replace("\\", "/"): n for n in z.namelist()}

        def read(name):
            entry = names.get(prefix + name)
            return None if entry is None else z.read(entry)

        manifest = read("checks/release_files.json")
        listed = json.loads(manifest) if manifest else {}
        if manifest is None:
            problems.append("checks/release_files.json: ZIP에 없음 (배포 목록 없음)")
        for name, sha in listed.items():
            data = read(name)
            if data is None:
                problems.append(f"{name}: ZIP에 없음")
            elif hashlib.sha256(data).hexdigest() != sha:
                problems.append(f"{name}: 내용이 배포 목록의 SHA-256과 다름")
        for name in ship:
            data = read(name)
            if data is None:
                problems.append(f"{name}: 선언된 배포 파일이 ZIP에 없음")
            elif data != (root / name).read_bytes():
                problems.append(f"{name}: ZIP 내용이 원본과 다름")
        for name in product.runtime_required:
            data = read(name)
            if data is None:
                problems.append(f"{name}: 런타임·런처 파일이 ZIP에 없음")
            elif name != "checks/release_files.json" and name not in listed:
                problems.append(f"{name}: 배포 목록(release_files.json)에 없음")
        pth = read("runtime/python312._pth")
        # written with write_text on Windows: CRLF line ends there; the lines are what count
        if pth is not None and pth.decode("ascii", "replace").replace("\r\n", "\n") != PTH:
            problems.append("runtime/python312._pth: 빌드 때와 다름")
    if problems:
        raise PackagingError("최종 ZIP 검증 실패:\n  " + "\n  ".join(problems))
    return dict(manifest=len(listed), declared=len(ship), runtime=len(product.runtime_required), sha256=digest(Path(archive)))


def make_zip(folder, archive):
    """ZIP of the package folder, names stored as UTF-8 (the flag zipfile sets for non-ASCII names)."""
    with ZipFile(archive, "w", ZIP_DEFLATED) as z:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                z.write(path, (Path(folder.name) / path.relative_to(folder)).as_posix())
    return archive


ONEFILE_MAGIC = b"ANALYSIS-ONEFILE"
LONGEST_NAME = 170      # of Windows' 260: the rest is C:/Users/<name>/AppData/Local/AnalysisSuite/program/<12 digits>/


def compile_starter(product, out, compiler=None):
    """tools/onefile_main.cs with the C# compiler that is part of Windows (.NET Framework 4)."""
    compiler = compiler or Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    with tempfile.TemporaryDirectory() as scratch:
        names = Path(scratch) / "product.cs"
        names.write_text(f'static class Product {{ public const string Name = "{product.name}", Title = "{product.title}"; }}\n',
                         "utf-8-sig")
        subprocess.run([str(compiler), "-nologo", "-target:winexe", "-platform:x64", "-optimize+", "-codepage:65001",
                        "-reference:System.dll", "-reference:System.Core.dll", "-reference:System.Drawing.dll", "-reference:System.Windows.Forms.dll",
                        "-reference:System.IO.Compression.dll", f"-out:{out}", str(names), str(ROOT / "tools/onefile_main.cs")],
                       check=True)


def file_list(archive, product):
    """'SHA-256  path' of every file in the ZIP: the starter checks the copy on the user's PC against it at every start."""
    with ZipFile(archive) as z:
        return "".join(f"{hashlib.sha256(z.read(n)).hexdigest()}  {n.removeprefix(product.name + '/')}\n"
                       for n in z.namelist()).encode("utf-8")


def make_onefile(archive, out, product, compiler=None):
    """The single EXE people get: the starter, the checked ZIP, the list of its files, where the ZIP is, and the SHA-256 of
    all that."""
    with ZipFile(archive) as z:
        long = [n for n in z.namelist() if len(n) - len(product.name) - 1 > LONGEST_NAME]
    if long:
        raise PackagingError("경로가 너무 긴 배포 파일:\n  " + "\n  ".join(long))
    with tempfile.TemporaryDirectory() as scratch:
        starter = Path(scratch) / product.exe
        compile_starter(product, starter, compiler)
        with out.open("wb") as exe, archive.open("rb") as zipped:
            exe.write(starter.read_bytes())
            start = exe.tell()
            shutil.copyfileobj(zipped, exe, 1 << 20)
            length = exe.tell() - start
            exe.write(file_list(archive, product) + struct.pack("<qq", start, length))
        whole = digest(out)
        with out.open("ab") as exe:
            exe.write(bytes.fromhex(whole) + ONEFILE_MAGIC)
    return verify_onefile(out, archive, product)


def hash_part(stream, start, length):
    stream.seek(start)
    found = hashlib.sha256()
    while length:
        block = stream.read(min(length, 1 << 20))
        if not block:
            break
        found.update(block)
        length -= len(block)
    return found.hexdigest()


def verify_onefile(exe, archive, product):
    """The EXE is whole and holds exactly the ZIP that was checked, with the list of its files."""
    size = exe.stat().st_size
    with exe.open("rb") as f:
        f.seek(max(0, size - 64))
        tail = f.read()
        if len(tail) != 64 or tail[48:] != ONEFILE_MAGIC:
            raise PackagingError(f"{exe.name}: 끝 표시가 없음 (잘린 파일)")
        start, length = struct.unpack("<qq", tail[:16])
        if hash_part(f, 0, size - 48) != tail[16:48].hex():
            raise PackagingError(f"{exe.name}: 내용이 끝에 적힌 SHA-256과 다름")
        inside = hash_part(f, start, length)
        if length != archive.stat().st_size or inside != digest(archive):
            raise PackagingError(f"{exe.name}: 들어 있는 ZIP이 검사한 ZIP과 다름")
        f.seek(start + length)
        if f.read(size - 64 - start - length) != file_list(archive, product):
            raise PackagingError(f"{exe.name}: 파일 목록이 ZIP과 다름")
    return dict(size=size, zip=inside, sha256=digest(exe))


def pinned(name):
    return [line for line in (ROOT / name).read_text("utf-8").split() if line]


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def pip(*arguments):
    subprocess.run([sys.executable, "-m", "pip", *map(str, arguments)], check=True)


def copy_tk(runtime):
    base = Path(sys.base_prefix)
    shutil.copytree(base / "Lib/tkinter", runtime / "Lib/tkinter",
                    ignore=shutil.ignore_patterns("__pycache__", "test"))
    shutil.copytree(base / "tcl", runtime / "tcl")
    required = ("_tkinter.pyd", "tcl86t.dll", "tk86t.dll")
    optional = ("zlib1.dll", "msvcp140.dll", "msvcp140_1.dll", "vcruntime140_1.dll")
    for name in required + optional:
        source = next((p for p in (base / "DLLs" / name, base / name) if p.is_file()), None)
        if source:
            shutil.copy2(source, runtime / name)
        elif name in required:
            raise FileNotFoundError(f"Install the Tcl/Tk component of CPython: {name}")


def write_launcher(output, cache, product):
    pip("download", "--no-deps", "--only-binary=:all:", "--dest", cache, "pip==25.0.1")
    with ZipFile(next(cache.glob("pip-25.0.1-*.whl"))) as wheel:
        stub = wheel.read("pip/_vendor/distlib/w64.exe")
    if hashlib.sha256(stub).hexdigest() != LAUNCHER_HASH:
        raise ValueError("Invalid launcher stub SHA-256")
    payload = io.BytesIO()
    with ZipFile(payload, "w") as archive:
        archive.writestr(ZipInfo("__main__.py"), (ROOT / product.launcher).read_bytes(),
                         compress_type=ZIP_DEFLATED)
    (output / product.exe).write_bytes(
        stub + b"#!<launcher_dir>\\runtime\\pythonw.exe\n" + payload.getvalue()
    )


def build(destination, embed, product):
    if os.name != "nt" or platform.machine().upper() not in {"AMD64", "X86_64"} or sys.maxsize <= 2**32:
        raise SystemExit("Run on Windows x64 with 64-bit CPython.")
    if platform.python_version() != VERSION:
        raise SystemExit(f"Install full CPython {VERSION} with Tcl/Tk and pip.")
    if destination.exists():
        raise SystemExit(f"Destination already exists: {destination}. Choose a new --output path.")
    ship, excluded = plan(ROOT, product=product)      # the list is checked first; nothing is downloaded or copied for a bad list
    print(f"배포 {len(ship)}개 · 의도적 제외 {len(excluded)}개: " + ", ".join(f"{k} ({v})" for k, v in sorted(excluded.items())))
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
        work = Path(scratch)
        output = work / product.name
        runtime = output / "runtime"
        if embed is None:
            embed = work / EMBED
            urlretrieve(f"https://www.python.org/ftp/python/{VERSION}/{EMBED}", embed)
        if digest(embed) != EMBED_HASH:
            raise ValueError("Invalid CPython embeddable package SHA-256")
        with ZipFile(embed) as archive:
            archive.extractall(runtime)
        copy_tk(runtime)
        (runtime / "python312._pth").write_text(PTH, "ascii")
        packages = runtime / "packages"
        pip("install", "--ignore-installed", "--only-binary=:all:", "--no-compile",
            "--target", packages, "-r", ROOT / product.requirements)
        for notice in (ROOT / "tools/notices").glob("*.txt"):
            shutil.copy2(notice, runtime)
        if product.qt:
            shutil.copytree(ROOT / "tools/notices/Qt-notices", packages / "Qt-notices")
        for name in ship:
            target = output / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, target)
        verify_package(output, ROOT, ship, product)        # before any check runs: a missing file fails here, by name
        write_launcher(output, work, product)
        # Ship compiled bytecode.  Without it Python compiles thousands of library files the
        # first time each tool opens (seconds per tool, more with security scanning), and on
        # every start when the install folder is read-only.  'unchecked-hash' keeps the
        # .pyc valid after the folder is zipped and copied (timestamps change on the way).
        compiled = subprocess.run(
            [str(runtime / "python.exe"), "-m", "compileall", "-q", "-j", "0",
             "--invalidation-mode", "unchecked-hash", str(packages),
             *(str(output / top) for top in sorted({n.split("/")[0] for n in ship if n.endswith(".py")}))],
            cwd=output)
        if compiled.returncode:
            print("compileall: some files could not be compiled (they are compiled on first use instead)")
        files = {p.relative_to(output).as_posix(): digest(p)
                 for p in sorted(output.rglob("*")) if p.is_file() and "__pycache__" not in p.parts}
        (output / "checks/release_files.json").write_text(
            json.dumps(files, ensure_ascii=False, indent=2), "utf-8")
        env = dict(os.environ, PYTHONUTF8="1")
        subprocess.run([str(runtime / "python.exe"), "-B", "-X", "utf8", str(output / product.check)],
                       cwd=output, env=env, check=True)
        output.rename(destination)
    print(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product", choices=sorted(PRODUCTS), default=SUITE.name)
    parser.add_argument("--output", type=Path, help="Default: dist/<product>.")
    parser.add_argument("--embed", type=Path, help="Use a downloaded CPython embeddable package.")
    parser.add_argument("--check-list", action="store_true", help="Only check SOURCE_FILES.txt against the rules.")
    parser.add_argument("--zip", type=Path, help="Make and verify the final ZIP of an existing --output folder.")
    parser.add_argument("--onefile", type=Path, help="With --zip: also make the single EXE that holds that ZIP.")
    args = parser.parse_args()
    if args.onefile and not args.zip:
        parser.error("--onefile needs --zip")
    product = PRODUCTS[args.product]
    folder = (args.output or ROOT / "dist" / product.name).resolve()
    if args.check_list:
        ship, excluded = plan(ROOT, product=product)
        print(f"{product.name} 배포 목록 정상 · 배포 {len(ship)}개 · 의도적 제외 {len(excluded)}개")
    elif args.zip:
        make_zip(folder, args.zip.resolve())
        summary = verify_zip(args.zip.resolve(), product=product)
        print(f"최종 ZIP 검증 통과 · 배포 목록 {summary['manifest']}개 · 선언 파일 {summary['declared']}개 · "
              f"런타임·런처 {summary['runtime']}개 · SHA-256 {summary['sha256']} · {args.zip}")
        if args.onefile:
            made = make_onefile(args.zip.resolve(), args.onefile.resolve(), product)
            print(f"단일 EXE · {made['size'] / 2**20:.0f} MB · 안의 ZIP {made['zip']} · SHA-256 {made['sha256']} · {args.onefile}")
    else:
        build(folder, args.embed, product)
