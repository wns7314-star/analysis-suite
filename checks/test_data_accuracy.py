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

    def test_confirmation_does_not_follow_a_reading_into_another_item(self):
        import group_compare as gc
        from test_comparison import entry
        with tempfile.TemporaryDirectory() as t:
            es = [entry("normal", "A.png", [(11, "nm", 400, 120), (101, "nm", 700, 400)], t),
                  entry("normal", "B.png", [(12, "nm", 405, 118), (99, "nm", 690, 405), (55, "nm", 770, 400)], t),
                  entry("normal", "C.png", [(11.4, "nm", 402, 121), (100.5, "nm", 699, 402)], t),
                  entry("defect", "D.png", [(11.6, "nm", 398, 122), (180, "nm", 748, 398)], t),
                  entry("defect", "E.png", [(11.2, "nm", 398, 125), (100, "nm", 698, 395)], t)]
            items, values, _ = gc.align(es, 0)
            depth = self.item_of(items, values, 0, 101)
            edits = {}
            gc.set_edit(edits, es[3], depth, values, 3, 101.0)      # D's reading confirmed as Depth = 101
            names = {depth["id"]: "Depth"}
            items, values, _ = gc.align(es, 1)                     # B as reference: D's reading joins B's 55 item
            other = self.item_of(items, values, 1, 55)
            self.assertIn(3, [i for i in range(len(es)) if other["key"] in values[i]])
            for it in items:
                self.assertNotEqual(gc.cell_value(values, edits, 3, it, es[3]), 101.0, gc.item_name(it, names))
            results, _ = gc.analyze(es, items, values, names, edits)
            moved = next(r for r in results if r["key"] == other["key"])
            self.assertEqual([(e["file"], e["value"]) for e in moved["excluded"]], [("D.png", 180)])
            self.assertIn("재확인", moved["excluded"][0]["reason"])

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


class StatisticsInput(unittest.TestCase):
    """통계: 열마다 고유 ID · 소수점 쉼표·모호한 숫자는 묻기 · Lot 배정 조건은 Lot 단위 · 순위 검정은 순위로 보고."""

    def test_decimal_comma_and_duplicate_headings(self):
        from data_input import read_table, AmbiguousNumbers
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "측정.csv"
            f.write_text("Panel;CD;CD;Depth\nP1;12,5;13,0;101,25\nP2;12,75;13,25;99,5\nP3;12,0;12,5;100,0\n", "utf-8")
            t = read_table(f, ["데이터"])
            self.assertEqual(t.columns, ["Panel", "CD [B열]", "CD [C열]", "Depth"])
            self.assertEqual(t.ids, ["A", "B", "C", "D"])
            self.assertEqual([r["CD [B열]"] for r in t.rows], ["12.5", "12.75", "12.0"])
            self.assertEqual([r["CD [C열]"] for r in t.rows], ["13.0", "13.25", "12.5"])
            self.assertEqual(t.source["열 ID"]["CD [C열]"], "C")
            g = Path(d) / "모호.csv"
            g.write_text("Panel,Y\nP1,\"1,234\"\nP2,\"2,345\"\n", "utf-8")
            with self.assertRaises(AmbiguousNumbers):
                read_table(g, ["데이터"])
            self.assertEqual([r["Y"] for r in read_table(g, ["데이터"], decimal=",").rows], ["1.234", "2.345"])
            self.assertEqual([r["Y"] for r in read_table(g, ["데이터"], decimal=".").rows], ["1,234", "2,345"])
            from data_input import splitnum
            self.assertEqual(splitnum("1,234")[0], 1234.0)
            self.assertIsNone(splitnum("12,5")[0])          # never 12 with ',5' left over

    def lots(self):
        from test_data_analysis import dataset
        rows, level = [], {"L1": 100, "L2": 104, "L3": 101, "L4": 105}
        for lot, cond in (("L1", "A"), ("L2", "A"), ("L3", "B"), ("L4", "B")):
            for p in range(5):
                rows.append((f"{lot}-P{p}", lot, cond, level[lot] + (p - 2) * 0.2 + (1 if cond == "B" else 0)))
        return dataset(["패널", "Lot", "설비", "Y"], rows)

    def test_condition_assigned_per_lot_is_compared_per_lot(self):
        from test_data_analysis import run
        from data_stats import GROUP
        from data_verdict import verdict
        r = run(self.lots(), GROUP, ["Y"], x="설비", id="패널", lot="Lot", independent=True)
        self.assertEqual(r["test"]["unit"], "Lot")
        self.assertEqual(r["test"]["n_units"], 4)
        self.assertEqual(dict(r["metrics"])["독립 단위 수"], 4)
        self.assertEqual(sorted(len(v) for v in r["chart"]["groups"].values()), [2, 2])
        self.assertTrue(any("Lot 단위로 배정" in n for n in r["notes"]))
        v = verdict(r)
        self.assertTrue(any("분석 단위 Lot 4개" in e for e in v["evidence"]), v["evidence"])

    def test_rank_test_on_equal_means_is_worded_as_ranks(self):
        from test_data_analysis import dataset, run
        from data_stats import GROUP
        from data_verdict import verdict
        groups = {"A": [1] * 9 + [91], "B": [10] * 10, "C": [5] * 5 + [15] * 5}
        for vs in groups.values():
            self.assertEqual(sum(vs) / len(vs), 10)            # the same mean in all three
        t = dataset(["ID", "조건", "Y"], [(f"{g}{i}", g, v) for g, vs in groups.items() for i, v in enumerate(vs)])
        r = run(t, GROUP, ["Y"], x="조건", id="ID", independent=True)
        self.assertEqual(r["test"]["compares"], "순위·분포")
        self.assertLess(r["p"], 0.05)
        v = verdict(r)
        self.assertNotIn("평균이 다름", v["headline"])
        self.assertIn("순위(분포)", v["headline"])
        self.assertTrue(any("평균 차이를 검정하지 않습니다" in e for e in v["evidence"]))
        with tempfile.TemporaryDirectory() as d:
            from data_charts import choices, render
            from data_report import export
            case = Project.create(d, "순위")
            kind = choices(r)[0]
            folder = export(case, r, render(r, kind), kind)
            html = (folder / "분석보고서.html").read_text("utf-8")
            self.assertIn("순위(분포)", html)
            self.assertNotIn("평균이 다름", html)
            record = json.loads((folder / "재현기록.json").read_text("utf-8"))
            self.assertEqual(record.get("test", {}).get("compares"), "순위·분포")


class SixteenBitImages(unittest.TestCase):
    """이미지 Excel: 16비트 값은 손실 없는 사본으로 그대로, 셀 그림은 하얗게 잘리지 않은 미리보기."""

    def test_values_kept_and_preview_not_clipped(self):
        import numpy as np
        import excel_image_organizer_final_ux as organizer
        from openpyxl import load_workbook
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            values = np.linspace(1000, 60000, 64 * 32).reshape(32, 64).astype(np.uint16)
            src = d / "단면_01.tif"
            Image.fromarray(values).save(src, save_all=True, append_images=[Image.fromarray(values[::-1].copy())])
            before = hashlib.sha256(src.read_bytes()).hexdigest()
            out = d / "결과" / "대장.xlsx"
            summary = organizer.create_excel([src], out)
            self.assertEqual(summary.inserted_count, 1)
            result = summary.results[0]
            self.assertEqual(result.bit_depth, 16)
            copy = out.parent / result.lossless_copy
            with Image.open(copy) as kept:
                self.assertTrue(kept.mode.startswith("I"))
                self.assertTrue(np.array_equal(np.asarray(kept).astype(np.uint16), values))
            self.assertEqual(hashlib.sha256(src.read_bytes()).hexdigest(), before)
            import zipfile, io
            with zipfile.ZipFile(out) as z:
                media = [n for n in z.namelist() if n.startswith("xl/media/")]
                with Image.open(io.BytesIO(z.read(media[0]))) as shown:
                    grey = np.asarray(shown.convert("L"))
            self.assertLess(grey.min(), 5)              # a stretched preview: dark to light,
            self.assertGreater(grey.max(), 250)
            self.assertGreater(len(np.unique(grey)), 100)   # not a clipped all-white picture
            book = load_workbook(out)
            sheet = book[book.sheetnames[-1]] if "처리 결과" not in book.sheetnames else book["처리 결과"]
            heads = [c.value for c in sheet[1]]
            row = dict(zip(heads, [c.value for c in sheet[2]]))
            self.assertEqual(row["원본 비트 깊이"], 16)
            self.assertEqual(row["원본값 사본"], result.lossless_copy)
            self.assertIn("8비트 미리보기", row["비고"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
