"""The mutation child in both directions, with the interpreter isolated (-I) as on the portable runtime:
  - a runtime (standard library, dependencies) that lives under the original repository is allowed;
  - a product or check module loaded from the original repository instead of the copy makes the run invalid.
Run directly (python -I checks/test_mutation_harness.py) or with unittest."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run_child(original, copy, module):
    report = copy.parent / "report.json"
    proc = subprocess.run([sys.executable, "-I", "-B", str(copy / "checks" / "mutation_child.py"),
                           "--root", str(copy), "--checks", str(copy / "checks"), "--report", str(report),
                           "--original", str(original), "--import", module],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    return proc.returncode, json.loads(report.read_text("utf-8")), proc.stdout + proc.stderr


class MutationChild(unittest.TestCase):
    def layout(self, root):
        original, copy = root / "repo", root / "repo_copy"
        for base in (original, copy):
            (base / "checks").mkdir(parents=True)
            (base / "suite").mkdir()
            (base / "suite" / "__init__.py").write_text("", "utf-8")
            (base / "suite" / "product.py").write_text("WHERE = __file__\n", "utf-8")
            shutil.copy2(HERE / "mutation_child.py", base / "checks" / "mutation_child.py")
        (original / "runtime" / "Lib").mkdir(parents=True)        # the CI's runtime copied under the repository
        (original / "runtime" / "Lib" / "runtime_dep.py").write_text("OK = 1\n", "utf-8")
        (original / "modules" / "tool").mkdir(parents=True)
        (original / "modules" / "tool" / "only_in_original.py").write_text("OK = 1\n", "utf-8")
        return original, copy

    def test_runtime_under_the_repository_is_allowed(self):
        with tempfile.TemporaryDirectory() as t:
            original, copy = self.layout(Path(t))
            (copy / "checks" / "uses_runtime.py").write_text(
                "import sys\nsys.path.append(%r)\nimport runtime_dep, suite.product\n" % str(original / "runtime" / "Lib"),
                "utf-8")
            code, info, out = run_child(original, copy, "uses_runtime")
            self.assertEqual(code, 0, out)
            self.assertEqual(info["outside"], [])
            self.assertEqual(info["import_errors"], {})
            self.assertTrue(Path(info["loaded"]["suite.product"]).is_relative_to(copy.resolve()))
            self.assertGreater(info["runtime_modules"], 0)

    def test_original_product_or_check_module_makes_the_run_invalid(self):
        with tempfile.TemporaryDirectory() as t:
            original, copy = self.layout(Path(t))
            (copy / "checks" / "leaky.py").write_text(
                "import sys\nsys.path.insert(0, %r)\nimport only_in_original\n" % str(original / "modules" / "tool"),
                "utf-8")
            code, info, out = run_child(original, copy, "leaky")
            self.assertEqual(code, 3, out)
            self.assertTrue(any("only_in_original" in x for x in info["outside"]), info)
        with tempfile.TemporaryDirectory() as t:
            original, copy = self.layout(Path(t))
            (copy / "checks" / "leaky_check.py").write_text(
                "import sys\nsys.path.insert(0, %r)\nimport suite.product\n" % str(original), "utf-8")
            (copy / "suite" / "product.py").unlink()            # so only the original's would load
            shutil.rmtree(copy / "suite")
            code, info, out = run_child(original, copy, "leaky_check")
            self.assertEqual(code, 3, out)
            self.assertTrue(any("suite.product" in x for x in info["outside"]), info)

    def test_an_import_error_is_recorded_not_counted(self):
        sys.path.insert(0, str(HERE))
        import mutations
        self.assertEqual(mutations.verdict(1, "=" * 70 + "\nERROR: test_x\nModuleNotFoundError: No module named 'x'\n"),
                         "실행 불가")
        self.assertEqual(mutations.verdict(1, "=" * 70 + "\nERROR: test_x\n  File \"x.py\"\nSyntaxError: bad\n"),
                         "실행 불가")
        self.assertEqual(mutations.verdict(1, "=" * 70 + "\nFAIL: test_x\nAssertionError: 1 != 2\n"), "검출")
        self.assertEqual(mutations.verdict(0, ""), "놓침")
        product = ("=" * 70 + "\nERROR: test_x\nTraceback (most recent call last):\n  File \"/c/checks/test_a.py\", line 3\n"
                   "  File \"/c/suite/inference.py\", line 9\nTypeError: bad operand\n")
        self.assertEqual(mutations.verdict(1, product), "검출(제품 예외)")     # counted apart from assertions
        broken = ("=" * 70 + "\nERROR: test_x\nTraceback (most recent call last):\n  File \"/c/checks/test_a.py\", line 3\n"
                  "TypeError: '>=' not supported between instances of 'NoneType' and 'float'\n")
        self.assertEqual(mutations.verdict(1, broken), "검사 오류")             # the check itself broke: no catch


if __name__ == "__main__":
    unittest.main(verbosity=2)
