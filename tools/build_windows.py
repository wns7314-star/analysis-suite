"""Build and verify a portable AnalysisSuite package on Windows x64."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import shutil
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


def write_launcher(output, cache):
    pip("download", "--no-deps", "--only-binary=:all:", "--dest", cache, "pip==25.0.1")
    with ZipFile(next(cache.glob("pip-25.0.1-*.whl"))) as wheel:
        stub = wheel.read("pip/_vendor/distlib/w64.exe")
    if hashlib.sha256(stub).hexdigest() != LAUNCHER_HASH:
        raise ValueError("Invalid launcher stub SHA-256")
    payload = io.BytesIO()
    with ZipFile(payload, "w") as archive:
        archive.writestr(ZipInfo("__main__.py"), (ROOT / "tools/launcher_main.py").read_bytes(),
                         compress_type=ZIP_DEFLATED)
    (output / "AnalysisSuite.exe").write_bytes(
        stub + b"#!<launcher_dir>\\runtime\\pythonw.exe\n" + payload.getvalue()
    )


def build(destination, embed):
    if os.name != "nt" or platform.machine().upper() not in {"AMD64", "X86_64"} or sys.maxsize <= 2**32:
        raise SystemExit("Run on Windows x64 with 64-bit CPython.")
    if platform.python_version() != VERSION:
        raise SystemExit(f"Install full CPython {VERSION} with Tcl/Tk and pip.")
    if destination.exists():
        raise SystemExit(f"Destination already exists: {destination}. Choose a new --output path.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
        work = Path(scratch)
        output = work / "AnalysisSuite"
        runtime = output / "runtime"
        if embed is None:
            embed = work / EMBED
            urlretrieve(f"https://www.python.org/ftp/python/{VERSION}/{EMBED}", embed)
        if digest(embed) != EMBED_HASH:
            raise ValueError("Invalid CPython embeddable package SHA-256")
        with ZipFile(embed) as archive:
            archive.extractall(runtime)
        copy_tk(runtime)
        (runtime / "python312._pth").write_text("python312.zip\n.\nLib\npackages\n..\n", "ascii")
        packages = runtime / "packages"
        pip("install", "--ignore-installed", "--only-binary=:all:", "--no-compile",
            "--target", packages, "-r", ROOT / "requirements.txt")
        for notice in (ROOT / "tools/notices").glob("*.txt"):
            shutil.copy2(notice, runtime)
        shutil.copytree(ROOT / "tools/notices/Qt-notices", packages / "Qt-notices")
        for name in (ROOT / "SOURCE_FILES.txt").read_text("utf-8").splitlines():
            if name.startswith(("modules/", "checks/", "suite/")) or name in {
                "start.py", "run_module.py", "CHECK_WINDOWS.cmd", "시작하기.html", "모듈_추가.md"
            }:
                target = output / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / name, target)
        write_launcher(output, work)
        # Ship compiled bytecode.  Without it Python compiles thousands of library files the
        # first time each tool opens (seconds per tool, more with security scanning), and on
        # every start when the install folder is read-only.  'unchecked-hash' keeps the
        # .pyc valid after the folder is zipped and copied (timestamps change on the way).
        compiled = subprocess.run(
            [str(runtime / "python.exe"), "-m", "compileall", "-q", "-j", "0",
             "--invalidation-mode", "unchecked-hash", str(packages), str(output / "suite"),
             str(output / "modules"), str(output / "checks"), str(output / "start.py"), str(output / "run_module.py")],
            cwd=output)
        if compiled.returncode:
            print("compileall: some files could not be compiled (they are compiled on first use instead)")
        files = {p.relative_to(output).as_posix(): digest(p)
                 for p in sorted(output.rglob("*")) if p.is_file() and "__pycache__" not in p.parts}
        (output / "checks/release_files.json").write_text(
            json.dumps(files, ensure_ascii=False, indent=2), "utf-8")
        env = dict(os.environ, PYTHONUTF8="1")
        subprocess.run([str(runtime / "python.exe"), "-B", "-X", "utf8", str(output / "checks/selfcheck.py")],
                       cwd=output, env=env, check=True)
        output.rename(destination)
    print(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist/AnalysisSuite")
    parser.add_argument("--embed", type=Path, help="Use a downloaded CPython embeddable package.")
    args = parser.parse_args()
    build(args.output.resolve(), args.embed)
