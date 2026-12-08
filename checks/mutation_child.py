"""One child run of the mutation checks, the same for the probe and for every mutation.

The portable Windows runtime has a ._pth file: it ignores PYTHONPATH and does not put the script's folder on
sys.path.  So the child is told where the copy's checks and project root are, puts them first itself, runs the
named checks, and records — in this same run — which files the checks and the product modules were loaded from.
Any of them coming from outside the copy (for example the original repository) makes the run invalid.

    python mutation_child.py --root COPY --checks COPY/checks --report OUT.json [--forbid ORIGINAL] test ...
"""
import argparse
import json
import os
import sys
import unittest
from pathlib import Path

PRODUCT = ("suite", "modules", "tools")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--checks", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--forbid", action="append", default=[])
    ap.add_argument("--import", dest="imports", action="append", default=[])
    ap.add_argument("tests", nargs="*")
    a = ap.parse_args(argv)
    root, checks = Path(a.root).resolve(), Path(a.checks).resolve()
    sys.path[:0] = [str(checks), str(root)]
    os.chdir(checks)
    failed = {}
    for name in a.imports:          # product modules the probe asks for, loaded the way the checks load them
        try:
            __import__(name)
        except (Exception, SystemExit) as e:   # recorded, never counted: a module that cannot load is not a catch
            failed[name] = f"{type(e).__name__}: {e}"
    code = 0
    if a.tests:
        suite = unittest.defaultTestLoader.loadTestsFromNames(a.tests)
        result = unittest.TextTestRunner(stream=sys.stderr, verbosity=1).run(suite)
        code = 0 if result.wasSuccessful() else 1
    loaded, outside = {}, []
    forbid = [Path(f).resolve() for f in a.forbid]
    for name, mod in list(sys.modules.items()):
        f = getattr(mod, "__file__", None)
        if not f:
            continue
        p = Path(f).resolve()
        if p.is_relative_to(root):
            part = p.relative_to(root).parts[0]
            if part in PRODUCT or part == "checks":
                loaded[name] = str(p)
        elif any(p.is_relative_to(x) for x in forbid):
            outside.append(f"{name} → {p}")
    Path(a.report).write_text(json.dumps(dict(root=str(root), checks=str(checks), executable=sys.executable,
                                              sys_path=sys.path[:4], loaded=loaded, outside=outside,
                                              import_errors=failed),
                                         ensure_ascii=False, indent=1), "utf-8")
    if outside:
        print("MUTATION_CHILD 복사본 밖에서 읽은 모듈: " + "; ".join(outside), file=sys.stderr)
        return 3
    return code


if __name__ == "__main__":
    sys.exit(main())
