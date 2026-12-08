"""The package list: every file shipped or left out on purpose, the required ones (Korean names included) present
under their real names — checked before anything is built, so a missing file stops the build at once."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "tools"))


class PackageList(unittest.TestCase):
    def test_list_ships_every_required_file_under_its_real_name(self):
        import build_windows as b
        ship, excluded = b.plan(BASE)
        for name in ("시작하기.html", "모듈_추가.md", "modules/ocr/README_사용방법.md",
                     "modules/statistics_tool/examples/예제1_정상불량_CD비교.csv",
                     "modules/statistics_tool/examples/예제2_시간순_CD변화.csv"):
            self.assertIn(name, ship)
            self.assertTrue((BASE / name).is_file(), name)
        self.assertTrue(all(reason for reason in excluded.values()))
        self.assertFalse(any(n.startswith('"') or "\\" in n for n in ship))

    def test_quoted_or_missing_entries_stop_the_list_check(self):
        import build_windows as b
        text = (BASE / "SOURCE_FILES.txt").read_text("utf-8")
        quoted = text.replace("modules/statistics_tool/examples/예제1_정상불량_CD비교.csv",
                              '"modules/statistics_tool/examples/\\354\\230\\210\\354\\240\\2341.csv"')
        with self.assertRaises(b.PackagingError) as caught:
            b.plan(BASE, quoted)
        self.assertIn("이스케이프", str(caught.exception))
        dropped = "\n".join(line for line in text.splitlines() if line != "시작하기.html")
        with self.assertRaises(b.PackagingError) as caught:
            b.plan(BASE, dropped)
        self.assertIn("시작하기.html", str(caught.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
