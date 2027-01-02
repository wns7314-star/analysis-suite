"""The package list: every file shipped or left out on purpose, the required ones (Korean names included) present
under their real names — checked before anything is built, so a missing file stops the build at once."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE / "tools"), str(BASE)]


class PackageList(unittest.TestCase):
    def test_list_ships_every_required_file_under_its_real_name(self):
        import build_windows as b
        ship, excluded = b.plan(BASE)
        for name in ("시작하기.html", "모듈_추가.md", "modules/ocr/README_사용방법.md",
                     "modules/ocr/examples/정상불량_비교표_예제.json"):   # 단계 8: 설치본 예제가 바뀜
            self.assertIn(name, ship)
            self.assertTrue((BASE / name).is_file(), name)
        self.assertTrue(all(reason for reason in excluded.values()))
        self.assertFalse(any(n.startswith('"') or "\\" in n for n in ship))

    def test_run_tat_is_a_separate_package(self):
        """쥬드님 #277: 분석 워크스페이스에는 Run·TAT가 없고, RunTAT에는 Run·TAT에 필요한 것만."""
        import build_windows as b
        suite, runtat = set(b.plan(BASE)[0]), set(b.plan(BASE, product=b.RUNTAT)[0])
        self.assertEqual([n for n in suite if "runtat" in n.lower() or "run_tat" in n], [])
        self.assertTrue({"run_tat.py", "RunTAT_안내.html", "runtat/app/panel.py", "checks/test_runtat.py"} <= runtat)
        self.assertEqual([n for n in runtat if n.startswith("modules/")], [])
        self.assertEqual({n for n in runtat if n.startswith("suite/")},
                         {"suite/__init__.py", "suite/boot.py", "suite/core.py", "suite/theme.py"})
        text = (BASE / "SOURCE_FILES.txt").read_text("utf-8")
        with self.assertRaises(b.PackagingError) as caught:
            b.plan(BASE, text.replace("runtat/app/tat_calc.py\n", ""), b.RUNTAT)
        self.assertIn("runtat/app/tat_calc.py", str(caught.exception))
        whole = set(b.pinned("requirements.txt"))
        self.assertTrue(set(b.pinned("runtat/requirements.txt")) <= whole)      # the same versions in both programs

    def test_quoted_or_missing_entries_stop_the_list_check(self):
        import build_windows as b
        text = (BASE / "SOURCE_FILES.txt").read_text("utf-8")
        quoted = text.replace("modules/ocr/examples/정상불량_비교표_예제.json",
                              '"modules/ocr/examples/\\354\\240\\225\\354\\203\\201.json"')
        with self.assertRaises(b.PackagingError) as caught:
            b.plan(BASE, quoted)
        self.assertIn("이스케이프", str(caught.exception))
        dropped = "\n".join(line for line in text.splitlines() if line != "시작하기.html")
        with self.assertRaises(b.PackagingError) as caught:
            b.plan(BASE, dropped)
        self.assertIn("시작하기.html", str(caught.exception))


class PrincipleDocs424(unittest.TestCase):
    """작업방 #424 (쥬드님 결정): 제품·화면·보안 원칙 문서 3종을 저장소에 두고, 배포본에는 넣지 않는다."""
    DOCS = ("docs/PRODUCT.md", "docs/DESIGN.md", "docs/SECURITY.md")

    def test_the_three_principle_documents_are_kept_in_the_repository_not_shipped(self):
        import build_windows as b
        listed = (BASE / "SOURCE_FILES.txt").read_text("utf-8").splitlines()
        for name in self.DOCS:
            self.assertTrue((BASE / name).is_file(), name)
            self.assertIn(name, listed)
        for product in b.PRODUCTS.values():
            try:
                ship, excluded = b.plan(BASE, product=product)
            except b.PackagingError as e:
                self.fail(f'{product.name} 배포 목록이 원칙 문서를 어디에도 두지 못함: {e}')
            self.assertEqual([n for n in ship if n.startswith("docs/")], [], product.name)
            self.assertTrue(set(self.DOCS) <= set(excluded), product.name)

    def test_the_documents_keep_the_rules_the_team_works_by(self):
        text = {n: (BASE / n).read_text("utf-8") for n in self.DOCS}
        security = text["docs/SECURITY.md"]
        for rule in ("회사 사진", "외부", "합성 데이터", "읽기 전용", "토큰"):
            self.assertIn(rule, security, rule)
        self.assertIn("위치가 맞았다는 뜻", text["docs/PRODUCT.md"])         # 현미경 비교 '맞음'의 뜻
        self.assertIn("RunTAT", text["docs/PRODUCT.md"])
        for rule in ("영문", "1280", "schema", "검토"):
            self.assertIn(rule, text["docs/DESIGN.md"], rule)


class FinalZip(unittest.TestCase):
    """The ZIP that is unpacked, run and uploaded: a declared web file, a runtime or launcher file missing fails."""

    def package(self, folder, drop=(), pth=None, absent=()):
        import hashlib
        import json
        import shutil
        import build_windows as b
        out = folder / "AnalysisSuite"
        ship, _ = b.plan(BASE)
        for name in ship:
            (out / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(BASE / name, out / name)
        for name in b.RUNTIME_REQUIRED:
            if name != "checks/release_files.json":
                (out / name).parent.mkdir(parents=True, exist_ok=True)
                (out / name).write_bytes(b"stand-in " + name.encode())
        (out / "runtime/python312._pth").write_bytes((pth or b.PTH).replace("\n", "\r\n").encode("ascii"))  # as on Windows
        for name in absent:                     # never built: missing from the manifest as well as the ZIP
            (out / name).unlink()
        files = {q.relative_to(out).as_posix(): hashlib.sha256(q.read_bytes()).hexdigest()
                 for q in sorted(out.rglob("*")) if q.is_file()}
        (out / "checks/release_files.json").write_text(json.dumps(files, ensure_ascii=False), "utf-8")
        for name in drop:                       # removed after the manifest: the ZIP lacks what was built
            (out / name).unlink()
        return b.make_zip(out, folder / "AnalysisSuite.zip")

    def test_whole_zip_passes_and_any_missing_piece_fails_by_name(self):
        import tempfile
        import build_windows as b
        ship, _ = b.plan(BASE)
        web = next(n for n in ship if n.endswith(".html") and n != "시작하기.html")
        with tempfile.TemporaryDirectory() as d:
            summary = b.verify_zip(self.package(Path(d)))
            self.assertEqual(summary["declared"], len(ship))
            self.assertEqual(len(summary["sha256"]), 64)
        for missing in (web, "runtime/python312.dll", "AnalysisSuite.exe", "runtime/pythonw.exe"):
            with self.subTest(missing), tempfile.TemporaryDirectory() as d:
                with self.assertRaises(b.PackagingError) as caught:
                    b.verify_zip(self.package(Path(d), drop=[missing]))
                self.assertIn(missing, str(caught.exception))
        for missing in ("AnalysisSuite.exe", "runtime/python312.dll"):
            with self.subTest(never_built=missing), tempfile.TemporaryDirectory() as d:
                with self.assertRaises(b.PackagingError) as caught:
                    b.verify_zip(self.package(Path(d), absent=[missing]))
                self.assertIn(missing, str(caught.exception))
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(b.PackagingError) as caught:
                b.verify_zip(self.package(Path(d), pth="python312.zip\n.\n"))
            self.assertIn("_pth", str(caught.exception))


class OneFile(unittest.TestCase):
    """작업방 #292: the single EXE holds exactly the ZIP that was checked.  (The EXE itself is run by tools/check_onefile.py.)"""

    def made(self, folder):
        from unittest import mock
        from zipfile import ZipFile
        import build_windows as b
        archive = folder / "p.zip"
        with ZipFile(archive, "w") as z:
            z.writestr("RunTAT/RunTAT.exe", bytes(range(256)) * 40)
        with mock.patch.object(b, "compile_starter", lambda product, out, compiler=None: out.write_bytes(b"MZ starter")):
            b.make_onefile(archive, folder / "one.exe", b.RUNTAT)
        return b, folder / "one.exe", archive

    def test_the_checked_zip_is_inside_and_any_change_fails(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            b, exe, archive = self.made(Path(d))
            whole = exe.read_bytes()
            self.assertEqual(whole[:10] + archive.read_bytes() + b.file_list(archive, b.RUNTAT), whole[:-64])
            self.assertTrue(b.file_list(archive, b.RUNTAT).endswith(b"  RunTAT.exe\n"))
            for name, data in (("cut", whole[:-1]), ("changed", whole[:500] + bytes([whole[500] ^ 1]) + whole[501:]),
                               ("starter", b"X" + whole[1:]), ("short", whole[:20])):
                with self.subTest(name):
                    exe.write_bytes(data)
                    with self.assertRaises(b.PackagingError):
                        b.verify_onefile(exe, archive, b.RUNTAT)

    def test_the_people_get_the_name_the_program_tells_them(self):
        from suite.core import SHARED_EXE
        self.assertIn(SHARED_EXE, (BASE / "시작하기.html").read_text("utf-8"))


def compiler():
    """The C# compiler of Windows itself; mono's elsewhere, when it is there."""
    import os
    import shutil
    if os.name == "nt":
        return Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    return shutil.which("mcs") if shutil.which("mono") else None


@unittest.skipUnless(compiler(), "C# 컴파일러 없음")
class Starter295(unittest.TestCase):
    """Dot #295: the real starter (tools/onefile_main.cs) with a small program inside.  A copy that is damaged without a
    change of length is put back, a changed EXE is refused also when the copy is ready, and updating never removes work."""

    @classmethod
    def setUpClass(cls):
        import subprocess
        import tempfile
        import build_windows as b
        cls.b, cls.tmp = b, tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name).resolve()
        cls.starter, program = cls.dir / "starter.exe", cls.dir / "program.exe"
        b.compile_starter(b.RUNTAT, cls.starter, compiler())
        source = cls.dir / "p.cs"
        source.write_text("class P { static int Main() { return 0; } }", "ascii")
        subprocess.run([str(compiler()), "-nologo", f"-out:{program}", str(source)], check=True)
        cls.program = program.read_bytes()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        import tempfile
        self.work = Path(tempfile.mkdtemp(dir=self.dir))
        self.home = self.work / "local"
        self.programs = self.home / "RunTAT" / "program"

    def version(self, n):
        """(EXE, the folder it uses) of version n."""
        import hashlib
        import json
        import shutil
        from unittest import mock
        from zipfile import ZipFile
        files = {"RunTAT.exe": self.program, "run_tat.py": b"VERSION = %d\n" % n, "runtat/app/panel.py": b"import tkinter\n" * 50,
                 "runtat/app/가짜.xlsx": bytes(range(256)) * 300, "__pycache__/run_tat.cpython-312.pyc": b"pyc"}
        listed = {k: hashlib.sha256(v).hexdigest() for k, v in files.items() if "__pycache__" not in k}
        files["checks/release_files.json"] = json.dumps(listed, ensure_ascii=False, indent=2).encode()
        archive, exe = self.work / f"{n}.zip", self.work / f"받음 {n}.exe"
        with ZipFile(archive, "w") as z:
            for name, data in files.items():
                z.writestr("RunTAT/" + name, data)
        with mock.patch.object(self.b, "compile_starter", lambda product, out, compiler=None: shutil.copy2(self.starter, out)):
            self.b.make_onefile(archive, exe, self.b.RUNTAT)
        return exe, self.programs / exe.read_bytes()[-48:-16].hex()[:12]

    def start(self, exe, *args):
        import os
        import subprocess
        return subprocess.run([*([] if os.name == "nt" else ["mono"]), str(exe), *args], timeout=60,
                              env=dict(os.environ, LOCALAPPDATA=str(self.home))).returncode

    def ended(self, program):
        """The starter does not wait for the program: Windows lets its file be written only once it has ended."""
        import time
        end = time.monotonic() + 30
        while True:
            try:
                with program.open("r+b"):
                    return
            except PermissionError:
                if time.monotonic() > end:
                    raise
                time.sleep(.05)

    def said(self):
        return (self.home / "RunTAT" / "실행_오류.txt").read_text("utf-8-sig")

    def used(self, folder, when):
        import os
        os.utime(folder / ".ready", (when, when))

    def test_a_copy_damaged_at_the_same_length_is_put_back(self):
        exe, folder = self.version(1)
        self.assertEqual(self.start(exe, "--prepare-only"), 0)
        for name in ("runtat/app/panel.py", "runtat/app/가짜.xlsx", "__pycache__/run_tat.cpython-312.pyc", "checks/release_files.json"):
            with self.subTest(name):
                good = (folder / name).read_bytes()
                (folder / name).write_bytes(bytes([good[0] ^ 1]) + good[1:])
                self.assertEqual(self.start(exe, "--prepare-only"), 0)
                self.assertEqual((folder / name).read_bytes(), good)
        self.assertEqual(sorted(folder.rglob("*.new")), [])

    def test_a_file_that_cannot_be_put_back_stops_the_start(self):
        exe, folder = self.version(1)
        self.assertEqual(self.start(exe, "--prepare-only"), 0)
        panel = folder / "runtat/app/panel.py"
        panel.unlink()
        panel.mkdir()                   # stands for a file that is held by another program
        self.assertEqual(self.start(exe, "--prepare-only"), 1)
        self.assertIn("모두 닫고 다시 실행", self.said())
        self.assertFalse((folder / ".ready").exists())
        panel.rmdir()
        self.assertEqual(self.start(exe, "--prepare-only"), 0)
        self.assertTrue(panel.is_file() and (folder / ".ready").is_file())

    def test_a_changed_exe_is_refused_although_the_copy_is_ready(self):
        exe, folder = self.version(1)
        self.assertEqual(self.start(exe, "--prepare-only"), 0)
        whole = exe.read_bytes()
        at = whole.index(bytes(range(256)))         # inside the ZIP's data
        before = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
        for name, data in (("ZIP", whole[:at] + b"\xff" + whole[at + 1:]), ("list", whole[:-70] + b"#" + whole[-69:]),
                           ("cut", whole[:-100])):
            with self.subTest(name):
                exe.write_bytes(data)
                self.assertEqual(self.start(exe, "--prepare-only"), 1)
                self.assertIn("다시 내려받아", self.said())
        self.assertEqual({p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}, before)
        exe.write_bytes(whole)
        self.assertEqual(self.start(exe, "--prepare-only"), 0)

    def update(self, spoil):
        """Versions 1, 2 and 3 one after the other; spoil(folder of version 1) after its start.  → folders"""
        folders = []
        for n in (1, 2, 3):
            exe, folder = self.version(n)
            self.assertEqual(self.start(exe), 0)
            self.ended(folder / "RunTAT.exe")
            if n == 1:
                spoil(folder)
            self.used(folder, 1_700_000_000 + n)
            folders.append(folder)
        return folders

    def test_an_old_version_without_work_is_cleared_away(self):
        def python_ran(folder):
            (folder / "runtat/app/__pycache__").mkdir()
            (folder / "runtat/app/__pycache__/panel.cpython-312.pyc").write_bytes(b"made by Python")
        folders = self.update(python_ran)
        self.assertEqual([f.exists() for f in folders], [False, True, True])
        self.assertEqual(sorted(p.name for p in self.programs.iterdir()), sorted(f.name for f in folders[1:]))

    def test_a_version_from_before_the_list_is_cleared_away_too(self):
        folders = self.update(lambda folder: (folder / ".files").unlink())
        self.assertEqual([f.exists() for f in folders], [False, True, True])

    def test_work_saved_in_an_old_version_stays_and_opens_again(self):
        from suite.core import Project
        seen = {}

        def save(folder):
            case = Project.create(folder / "work", "시료 1")
            report = case.output_dir("ocr") / "측정.xlsx"
            report.write_bytes(b"measured")
            case.record_output("ocr", report)
            seen.update(case=case.folder, files={p: p.read_bytes() for p in folder.rglob("*") if p.is_file() and p.name != ".ready"})
        folders = self.update(save)
        self.assertEqual([f.exists() for f in folders], [True, True, True])
        self.assertEqual({p: p.read_bytes() for p in folders[0].rglob("*") if p.is_file() and p.name != ".ready"}, seen["files"])
        self.assertEqual(Project(seen["case"]).name, "시료 1")

    def test_anything_that_is_not_the_programs_own_keeps_the_folder(self):
        def file(folder):
            (folder / "runtat/app/보고.png").write_bytes(b"x")

        def edited(folder):
            data = (folder / "runtat/app/가짜.xlsx").read_bytes()
            (folder / "runtat/app/가짜.xlsx").write_bytes(b"Z" + data[1:])

        def empty(folder):
            (folder / "새 폴더").mkdir()
        for spoil in (file, edited, empty):
            with self.subTest(spoil.__name__):
                self.setUp()
                folder = self.update(spoil)[0]
                self.assertTrue((folder / "run_tat.py").is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
