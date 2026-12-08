"""Data accuracy (2026-12-08 review): originals protected, values tied to the very original they came from,
calculations and reports from one checked result.  Virtual data only."""
from __future__ import annotations
import os
os.environ.setdefault('ANALYSIS_PRELAUNCH', '0')

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
for folder in (BASE, BASE / "modules" / "eds", BASE / "modules" / "statistics_tool", BASE / "modules" / "image", BASE / "modules" / "metrology",
               BASE / "modules" / "comparison", BASE / "checks"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from PIL import Image, ImageDraw  # noqa: E402

from suite import case_results as cr  # noqa: E402
from suite.core import Project  # noqa: E402


def picture(path, shade):
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", (80, 40), (shade, shade, shade))
    ImageDraw.Draw(im).text((4, 12), str(shade), fill="white")
    im.save(path)
    return path


def slide_texts(pptx):
    from pptx import Presentation
    out = []
    for slide in Presentation(str(pptx)).slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                out.append(shape.text_frame.text)
            if getattr(shape, "has_table", False) and shape.has_table:
                for row in shape.table.rows:
                    out.append(" | ".join(c.text for c in row.cells))
    return out


def ledger(book):
    """{folder/file name: (value cells..., 값 연결)} of the 사진·측정값 sheet, and its average row."""
    sheet = book["사진·측정값"]
    heads = [c.value for c in sheet[2]]
    rows, average = {}, None
    for cells in sheet.iter_rows(min_row=3, values_only=True):
        if cells[2] == "평균":
            average = dict(zip(heads, cells))
            continue
        if cells[2]:
            rows.setdefault(cells[2], []).append(dict(zip(heads, cells)))
    return heads, rows, average


class SameNameImages(unittest.TestCase):
    """같은 이름의 두 이미지(다른 폴더): 각자의 값 125·450 nm, 평균 287.5 · 판독 뒤 원본이 바뀌면 재확인."""

    def make(self, root):
        from test_user_flow import fake_ocr_workbook
        case = Project.create(root, "같은 이름")
        a = picture(root / "정상" / "측정.png", 60)
        b = picture(root / "불량" / "측정.png", 120)
        case.add_inputs([a, b])
        fake_ocr_workbook(case.output_dir("ocr") / "측정값.xlsx",
                          [("정상", "측정.png", 125.0, None), ("불량", "측정.png", 450.0, None)], [a, b])
        return case, a, b

    def test_excel_and_slides_keep_each_image_value(self):
        from openpyxl import load_workbook
        with tempfile.TemporaryDirectory() as d:
            case, a, b = self.make(Path(d))
            book = load_workbook(cr.build_report(case), data_only=True)
            heads, rows, average = ledger(book)
            got = {name: (r[0]["H1 (nm)"], r[0]["값 연결"]) for name, r in rows.items()}
            self.assertEqual(got, {"정상/측정.png": (125, cr.LINKED), "불량/측정.png": (450, cr.LINKED)})
            self.assertAlmostEqual(average["H1 (nm)"], 287.5)
            from suite.case_pptx import build_pptx
            texts = slide_texts(build_pptx(case))
            cards = sorted(t for t in texts if t.startswith("측정 · "))
            self.assertEqual(cards, ["측정 · 불량/측정.png\nH1 450.0 nm", "측정 · 정상/측정.png\nH1 125.0 nm"])

    def test_changed_original_is_not_paired_with_old_values(self):
        from openpyxl import load_workbook
        with tempfile.TemporaryDirectory() as d:
            case, a, b = self.make(Path(d))
            picture(a, 200)                       # the 정상 original replaced after it was read
            book = load_workbook(cr.build_report(case), data_only=True)
            heads, rows, average = ledger(book)
            by = {name.split("/")[0]: r[0] for name, r in rows.items()}
            self.assertIsNone(by["정상"]["H1 (nm)"])
            self.assertIn(cr.RECHECK, by["정상"]["값 연결"])
            self.assertEqual(by["불량"]["H1 (nm)"], 450.0)
            self.assertAlmostEqual(average["H1 (nm)"], 450.0)
            from suite.case_pptx import build_pptx
            texts = slide_texts(build_pptx(case))
            card = next(t for t in texts if t.startswith("측정 · 정상/측정.png"))
            self.assertNotIn("125", card)
            self.assertIn(cr.RECHECK, card)

    def test_export_without_originals_is_not_linked_by_name(self):
        from test_user_flow import fake_ocr_workbook
        with tempfile.TemporaryDirectory() as d:
            case, a, b = self.make(Path(d))
            fake_ocr_workbook(case.output_dir("ocr") / "측정값.xlsx", [("정상", "측정.png", 125.0, None)])
            headers, values = cr.measurement_map(case)
            self.assertEqual(dict(values), {})
            self.assertEqual(len(values.issues), 2)


class GroupReadings(unittest.TestCase):
    """여러 장 비교: 확인·수정은 그 판독에만 · 기준 이미지 변경 · 함께 이동한 치수선."""

    def entries(self, t, extra_top=False):
        from test_comparison import entry
        es = [entry("normal", "A.png", [(11, "nm", 400, 120), (101, "nm", 700, 400)], t),
              entry("normal", "B.png", [(12, "nm", 405, 118), (99, "nm", 702, 405)]
                    + ([(55, "nm", 300, 40)] if extra_top else []), t),
              entry("normal", "C.png", [(11.4, "nm", 402, 121), (100.5, "nm", 699, 402)], t),
              entry("defect", "D.png", [(11.6, "nm", 398, 122), (180, "nm", 701, 398)], t),
              entry("defect", "E.png", [(11.2, "nm", 398, 125), (100, "nm", 698, 395)], t),
              entry("defect", "F.png", [(11.3, "nm", 401, 119), (100.8, "nm", 700, 401)], t)]
        es[3]["detections"][1]["review"] = True          # D's Depth reading needs a look
        return es

    @staticmethod
    def item_of(items, values, i, value):
        return next(it for it in items if (values[i].get(it["key"]) or {}).get("value") == value)

    def test_reference_change_keeps_depth_correction_on_depth(self):
        import group_compare as gc
        with tempfile.TemporaryDirectory() as t:
            es = self.entries(t, extra_top=True)
            items, values, _ = gc.align(es, 0)                # reference A: CD, Depth
            depth = self.item_of(items, values, 0, 101)
            edits, names = {}, {}
            gc.set_edit(edits, es[3], depth, values, 3, 101.0)  # the user corrects D's Depth: 180 → 101
            names[depth["id"]] = "Depth"
            names[self.item_of(items, values, 0, 11)["id"]] = "CD"
            items, values, _ = gc.align(es, 1)                # reference B (one more mark above): order changes
            results, _ = gc.analyze(es, items, values, names, edits)
            by = {r["name"]: r for r in results}
            self.assertIn(101.0, by["Depth"]["defect_values"])
            self.assertNotIn(101.0, by["CD"]["defect_values"])
            self.assertEqual(sorted(by["CD"]["defect_values"]), [11.2, 11.3, 11.6])
            for it in items:   # the correction shows only in the Depth item, in every view of it
                shown = gc.cell_value(values, edits, 3, it, es[3])
                self.assertEqual(shown == 101.0, gc.item_name(it, names) == "Depth", it)

    def test_dimension_lines_moved_together_keep_order_or_ask(self):
        import group_compare as gc
        with tempfile.TemporaryDirectory() as t:
            from test_comparison import entry
            es = self.entries(t)
            es[3]["detections"][1]["review"] = False
            es.append(entry("defect", "X.png", [(11.5, "nm", 700, 400), (102, "nm", 1000, 680)], t))  # both moved
            items, values, _ = gc.align(es, 0)
            cd, depth = self.item_of(items, values, 0, 11), self.item_of(items, values, 0, 101)
            x = len(es) - 1
            self.assertEqual((values[x][cd["key"]]["value"], values[x][depth["key"]]["value"]), (11.5, 102))
            results, _ = gc.analyze(es, items, values, {cd["id"]: "CD", depth["id"]: "Depth"}, {})
            by = {r["name"]: r for r in results}
            self.assertNotIn(11.5, by["Depth"]["defect_values"])
            self.assertNotIn(11.5, by["CD"]["defect_values"])          # waits for the user's look
            self.assertTrue(all("순서 확인" in e["reason"] for r in results for e in r["excluded"]))
            edits = {}
            gc.set_edit(edits, es[x], cd, values, x, 11.5)
            gc.set_edit(edits, es[x], depth, values, x, 102.0)
            by = {r["name"]: r for r in gc.analyze(es, items, values, {cd["id"]: "CD", depth["id"]: "Depth"}, edits)[0]}
            self.assertIn(11.5, by["CD"]["defect_values"])
            self.assertIn(102.0, by["Depth"]["defect_values"])


class EDSColumnsAndReports(unittest.TestCase):
    """EDS: 이름 있는 열은 머리글대로 · 개요 최대 변화는 모든 불량부에서 · 상세 슬라이드는 행을 빠짐없이."""

    def test_named_columns_follow_their_headers(self):
        from eds_engine import parse_table, InputError
        swapped = parse_table("Element\tNorm. atomic [%]\tMass [%]\tNorm. mass [%]\nSi\t33.38\t46.74\t46.74\nO\t66.62\t53.26\t53.26")
        self.assertEqual([(r["element"], r["mass"], r["norm_mass"], r["norm_atomic"]) for r in swapped["rows"]],
                         [("Si", 46.74, 46.74, 33.38), ("O", 53.26, 53.26, 66.62)])
        two = parse_table("Element\tWt%\tAtomic %\nO\t53.26\t66.62\nSi\t46.74\t33.38")
        self.assertEqual([(r["element"], r["mass"], r["norm_atomic"]) for r in two["rows"]],
                         [("O", 53.26, 66.62), ("Si", 46.74, 33.38)])
        with self.assertRaises(InputError):   # two columns of one meaning: not guessed
            parse_table("Element\tMass\tWt%\nSi\t40\t41\nO\t60\t59")
        with self.assertRaises(InputError):   # a named column the program does not know: not guessed
            parse_table("Element\tMass\tFoo\nSi\t40\t1\nO\t60\t2")

    def eds_case(self, root):
        case = Project.create(root, "EDS 5개")
        comps = []
        for n, delta in enumerate((2.0, -3.5, 1.0, 5.0, 40.0), 1):   # the last defect has the largest change
            rows = [{"element": "Si", "presence": "common", "mass": {"normal": 30.0, "defect": 30.0 + delta, "delta": delta}},
                    {"element": "O", "presence": "common", "mass": {"normal": 70.0, "defect": 70.0 - delta, "delta": -delta}}]
            if n == 2:   # one defect with many elements: every row must reach the slides
                rows += [{"element": e, "presence": "defect_only", "mass": {"normal": None, "defect": 0.5, "delta": None}}
                         for e in ("Na", "Mg", "Al", "P", "S", "Cl", "K", "Ca", "Ti", "Cr", "Mn", "Fe", "Ni", "Cu")]
            comps.append({"sample_id": f"D{n}", "rows": rows,
                          "max_common_delta": {"element": "Si", "mass": {"delta": delta}},
                          "analysis": {"candidates": [{"material": {"name": "SiO₂계"}, "score": 80.0}]}})
        (case.output_dir("eds") / "EDS_comparison_result.json").write_text(
            json.dumps({"schema": 1, "comparisons": comps}, ensure_ascii=False), "utf-8")
        return case

    def test_overview_takes_every_defect_and_slides_hold_every_row(self):
        from suite.case_pptx import build_pptx
        from openpyxl import load_workbook
        with tempfile.TemporaryDirectory() as d:
            case = self.eds_case(Path(d))
            summary = cr.case_status(case)["eds"]["summary"]
            self.assertIn("가장 큰 변화 Si +40.00%p (불량부 D5)", summary)
            texts = slide_texts(build_pptx(case))
            joined = "\n".join(texts)
            self.assertIn("가장 큰 변화 Si +40.00%p (불량부 D5)", joined)
            self.assertIn("D5 | Si +40.00", joined)
            for n in range(1, 6):
                self.assertIn(f"EDS 성분 비교 · 불량부 D{n}", joined)
            for e in ("Na", "Fe", "Ni", "Cu"):   # rows past the first slide of D2
                self.assertTrue(any(t.startswith(e + " | ") for t in texts), e)
            book = load_workbook(cr.build_report(case))
            self.assertIn("가장 큰 변화 Si +40.00%p (불량부 D5)", str(book["EDS"]["A2"].value))


if __name__ == "__main__":
    unittest.main(verbosity=2)
