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
            self.assertEqual(whole[:10] + archive.read_bytes(), whole[:-64])
            for name, data in (("cut", whole[:-1]), ("changed", whole[:500] + bytes([whole[500] ^ 1]) + whole[501:]),
                               ("short", whole[:20])):
                with self.subTest(name):
                    exe.write_bytes(data)
                    with self.assertRaises(b.PackagingError):
                        b.verify_onefile(exe, archive)

    def test_the_people_get_the_name_the_program_tells_them(self):
        from suite.core import SHARED_EXE
        self.assertIn(SHARED_EXE, (BASE / "시작하기.html").read_text("utf-8"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
