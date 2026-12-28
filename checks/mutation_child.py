"""One child run of the mutation checks, the same for the probe and for every mutation.

The portable Windows runtime has a ._pth file: it ignores PYTHONPATH and does not put the script's folder on
sys.path.  So the child is told where the copy's checks and project root are, puts them first itself, runs the
named checks, and records — in this same run — which files the checks and the product modules were loaded from.
Any of them coming from outside the copy (for example the original repository) makes the run invalid.

    python -I mutation_child.py --root COPY --checks COPY/checks --report OUT.json --original REPO test ...

Only the original's own code is forbidden (REPO/checks, modules, suite, tools, runtat and the entry points start.py,
run_module.py, run_tat.py): the interpreter's standard library and dependencies may live anywhere, even under REPO (the CI
copies the portable runtime there) — they are recorded apart, as 'runtime'.
"""
import argparse
import json
import os
import sys
import unittest
from pathlib import Path

PRODUCT = ("suite", "modules", "tools", "runtat")
ORIGINAL_CODE = ("checks", "modules", "suite", "tools", "runtat")
ENTRY_POINTS = ("start.py", "run_module.py", "run_tat.py")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--checks", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--original", help="the repository the copy was made from: its code must not be loaded")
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
    loaded, outside, runtime = {}, [], []
    forbid = []
    if a.original:
        original = Path(a.original).resolve()
        forbid = [original / d for d in ORIGINAL_CODE] + [original / f for f in ENTRY_POINTS]
    for name, mod in list(sys.modules.items()):
        f = getattr(mod, "__file__", None)
        if not f:
            continue
        p = Path(f).resolve()
        if p.is_relative_to(root):
            part = p.relative_to(root).parts[0]
            if part in PRODUCT or part == "checks" or part in ENTRY_POINTS:
                loaded[name] = str(p)
        elif any(p == x or p.is_relative_to(x) for x in forbid):
            outside.append(f"{name} → {p}")
        else:
            runtime.append(str(p))
    Path(a.report).write_text(json.dumps(dict(root=str(root), checks=str(checks), executable=sys.executable,
                                              sys_path=sys.path[:4], loaded=loaded, outside=outside,
                                              runtime_modules=len(runtime), runtime_sample=sorted(runtime)[:3],
                                              import_errors=failed),
                                         ensure_ascii=False, indent=1), "utf-8")
    if outside:
        print("MUTATION_CHILD 복사본 밖에서 읽은 모듈: " + "; ".join(outside), file=sys.stderr)
        return 3
    return code


if __name__ == "__main__":
    sys.exit(main())
