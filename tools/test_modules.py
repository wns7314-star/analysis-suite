"""Run the original tools' regression suites in separate interpreters."""
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
MODULES = ("image", "ocr", "eds")


def main(names):
    if not names:
        for name in MODULES:
            subprocess.run([sys.executable, str(Path(__file__).resolve()), name], check=True)
        return 0
    if len(names) != 1 or names[0] not in MODULES:
        raise SystemExit("Expected one of: image, ocr, eds")
    directory = ROOT / "modules" / names[0]
    # Same as checks/selfcheck.py: compare tools' resolved paths with resolved temp files
    # even when Windows reports TEMP as a short 8.3 path.
    import tempfile
    tempfile.tempdir = str(Path(tempfile.gettempdir()).resolve())
    sys.path[:0] = [str(directory), str(ROOT)]
    tests = unittest.defaultTestLoader.discover(str(directory / "tests"))
    result = unittest.TextTestRunner(verbosity=2).run(tests)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
