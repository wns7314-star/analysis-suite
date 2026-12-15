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
for folder in (BASE, BASE / "modules" / "eds", BASE / "modules" / "ocr", BASE / "modules" / "statistics_tool", BASE / "modules" / "image", BASE / "modules" / "metrology",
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
            got = {name: (r[0].get("H1 (nm)"), r[0]["값 연결"]) for name, r in rows.items()}
            self.assertEqual(got, {"정상/측정.png": (125, cr.LINKED), "불량/측정.png": (450, cr.LINKED)})
            self.assertAlmostEqual((average or {}).get("H1 (nm)"), 287.5)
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
            self.assertIsNone(by["정상"].get("H1 (nm)"))
            self.assertIn(cr.RECHECK, by["정상"]["값 연결"])
            self.assertEqual(by["불량"].get("H1 (nm)"), 450.0)
            self.assertAlmostEqual((average or {}).get("H1 (nm)"), 450.0)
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
            results, _ = gc.analyze(es, items, values, names, edits, design='image')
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
                  entry("normal", "B.png", [(12, "nm", 405, 118), (99, "nm", 700, 405), (55, "nm", 760, 400)], t),
                  entry("normal", "C.png", [(11.4, "nm", 402, 121), (100.5, "nm", 699, 402)], t),
                  entry("defect", "D.png", [(11.6, "nm", 398, 122), (180, "nm", 702, 398)], t),
                  entry("defect", "E.png", [(11.2, "nm", 398, 125), (100, "nm", 698, 395)], t)]
            items, values, _ = gc.align(es, 0)
            depth = self.item_of(items, values, 0, 101)
            self.assertIn(depth["key"], values[3])
            edits = {}
            gc.set_edit(edits, es[3], depth, values, 3, 101.0)      # D's reading confirmed as Depth = 101
            names = {depth["id"]: "Depth"}
            # D read again with its second mark where B's 55 is (same reading, same identity), B as reference:
            # the reading now belongs with B's 55 item, and the Depth confirmation must not come with it
            es[3]["detections"][1]["box"][0] = 760
            items, values, _ = gc.align(es, 1)
            other = self.item_of(items, values, 1, 55)
            self.assertIn(3, [i for i in range(len(es)) if other["key"] in values[i]])
            for it in items:
                self.assertNotEqual(gc.cell_value(values, edits, 3, it, es[3]), 101.0, gc.item_name(it, names))
            results, _ = gc.analyze(es, items, values, names, edits, design='image')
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
            results, _ = gc.analyze(es, items, values, {cd["id"]: "CD", depth["id"]: "Depth"}, {}, design='image')
            by = {r["name"]: r for r in results}
            self.assertNotIn(11.5, by["Depth"]["defect_values"])
            self.assertNotIn(11.5, by["CD"]["defect_values"])          # waits for the user's look
            self.assertTrue(all("순서 확인" in e["reason"] for r in results for e in r["excluded"]))
            edits = {}
            gc.set_edit(edits, es[x], cd, values, x, 11.5)
            gc.set_edit(edits, es[x], depth, values, x, 102.0)
            by = {r["name"]: r for r in gc.analyze(es, items, values, {cd["id"]: "CD", depth["id"]: "Depth"}, edits, design='image')[0]}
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
        with self.assertRaises(InputError):   # two Element columns: which one is the element? not guessed
            parse_table("Element\tMass\tElement\nSi\t40\tO\nO\t60\tSi")
        with self.assertRaises(InputError):   # a named column the program does not know: not guessed
            parse_table("Element\tMass\tFoo\nSi\t40\t1\nO\t60\t2")

    def eds_case(self, root):
        """Five defect samples through the real EDS comparison engine (modules/eds/comparison.compare)."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("eds_test_comparison", BASE / "modules" / "eds" / "tests" / "test_comparison.py")
        helpers = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(helpers)               # the EDS tests' own sample builder (not checks/test_comparison)
        sample, SCHEMA = helpers.sample, helpers.SCHEMA
        from comparison import compare
        case = Project.create(root, "EDS 5개")
        defects = []
        for n, delta in enumerate((2.0, -3.5, 1.0, 5.0, 40.0), 1):   # the last defect has the largest change
            comp = {"Si": 30.0 + delta, "O": 60.0 - delta * 0.875, "C": 10.0 - delta * 0.125}
            if n == 2:   # one defect with many elements: every row must reach the slides
                comp = {**comp, **{e: 0.5 for e in ("Na", "Mg", "Al", "P", "S", "Cl", "K", "Ca", "Ti", "Cr", "Mn",
                                                   "Fe", "Ni", "Cu")}}
            defects.append(sample(f"D{n}", comp))
        result = compare(dict(schema=SCHEMA, normal=sample("normal", {"Si": 30.0, "O": 60.0, "C": 10.0}), defects=defects))
        self.assertEqual(result["comparisons"][-1]["max_common_delta"]["presence"], "both")   # the engine's word
        (case.output_dir("eds") / "EDS_comparison_result.json").write_text(json.dumps(result, ensure_ascii=False), "utf-8")
        return case

    def test_overview_takes_every_defect_and_slides_hold_every_row(self):
        from suite.case_pptx import build_pptx
        from openpyxl import load_workbook
        with tempfile.TemporaryDirectory() as d:
            case = self.eds_case(Path(d))
            summary = cr.case_status(case)["eds"]["summary"]
            self.assertIn("가장 큰 변화 Si +40.00%p (불량부 D5)", summary)
            data = cr.eds_records(case)[-1]
            self.assertEqual(cr.eds_largest_change(data)[:2], ("D5", "Si"))
            for comp in data["comparisons"]:   # per sample, the same element as the engine's own max_common_delta
                one = cr.eds_largest_change(dict(comparisons=[comp]))
                self.assertEqual(one[1:], (comp["max_common_delta"]["element"], comp["max_common_delta"]["mass"]["delta"]))
            texts = slide_texts(build_pptx(case))
            joined = "\n".join(texts)
            self.assertIn("가장 큰 변화 Si +40.00%p (불량부 D5)", joined)
            self.assertIn("D5 | Si +40.00", joined)
            for n in range(1, 6):
                self.assertIn(f"EDS 성분 비교 · 불량부 D{n}", joined)
            data = cr.eds_records(case)[-1]
            for comp in data["comparisons"]:     # every element row of every defect sample, none cut off
                shown = [t.split(" | ")[0] for t in texts if " | " in t and not t.startswith("원소")]
                for row in comp["rows"]:
                    self.assertIn(row["element"], shown, (comp["sample_id"], row["element"]))
            rows_d2 = next(c for c in data["comparisons"] if c["sample_id"] == "D2")["rows"]
            self.assertEqual(sum(1 for t in texts if " | " in t and t.split(" | ")[0] in {r["element"] for r in rows_d2}
                                 and ("불량부에만" in t or "+" in t or "-" in t)), len(rows_d2) + 4 * 3)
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
            self.assertEqual(t.columns, ["Panel", "CD · B열", "CD · C열", "Depth"])
            self.assertEqual(t.ids, ["A", "B", "C", "D"])
            self.assertEqual([r["CD · B열"] for r in t.rows], ["12.5", "12.75", "12.0"])
            self.assertEqual([r["CD · C열"] for r in t.rows], ["13.0", "13.25", "12.5"])
            self.assertEqual(t.source["열 ID"]["CD · C열"], "C")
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


class OutputsKeepEarlierFiles(unittest.TestCase):
    """새 결과는 새 임시 결과 → 검증 → 확정: 이전 원본값 폴더·메모·하드링크 원본·이전 Excel은 그대로."""

    def tiff16(self, path):
        import numpy as np
        Image.fromarray((np.arange(32 * 64).reshape(32, 64) * 20).astype(np.uint16)).save(path)
        return path

    def snapshot(self, folder):
        return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(folder.rglob("*")) if p.is_file()}

    def test_image_excel_never_removes_an_earlier_copy_folder(self):
        import excel_image_organizer_final_ux as organizer
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            src = self.tiff16(d / "단면_01.tif")
            out = d / "결과" / "inspection.xlsx"
            old = out.parent / "inspection_원본값"            # an earlier run's folder (old naming), with a note
            old.mkdir(parents=True)
            self.tiff16(old / "0001_단면_01.tif")
            (old / "메모.txt").write_text("이전 확인 기록", "utf-8")
            first = organizer.create_excel([src], out)
            keep = self.snapshot(d / "결과")
            second = organizer.create_excel([src], out, overwrite=True)
            self.assertNotEqual(first.results[0].lossless_copy, second.results[0].lossless_copy)   # a folder per run
            after = self.snapshot(d / "결과")
            for name, sha in keep.items():
                if name != "inspection.xlsx":
                    self.assertEqual(after.get(name), sha, name)          # nothing earlier removed or changed
            # a run that fails while saving the workbook: every earlier file stays as it was
            before = self.snapshot(d / "결과")
            with patch.object(organizer, "verify_xlsx_package", side_effect=RuntimeError("검증 실패")):
                with self.assertRaises(RuntimeError):
                    organizer.create_excel([src], out, overwrite=True)
            self.assertEqual(self.snapshot(d / "결과"), before)
            self.assertEqual(sorted(p.name for p in (d / "결과").iterdir() if p.name.startswith(".")), [])

    def test_ocr_template_never_writes_through_a_fixed_temporary_name(self):
        from measurement_ocr_v2 import MeasurementTemplate, save_template
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            original = d / "원본.tif"
            self.tiff16(original)
            before = hashlib.sha256(original.read_bytes()).hexdigest()
            target = d / "order.json"
            os.link(original, d / "order.json.tmp")               # the old fixed temporary name, linked to an original
            template = MeasurementTemplate.__new__(MeasurementTemplate)
            from unittest.mock import patch
            with patch.object(MeasurementTemplate, "to_dict", lambda self: {"schema": 1}, create=True):
                save_template(template, target)
            self.assertEqual(json.loads(target.read_text("utf-8")), {"schema": 1})
            self.assertEqual(hashlib.sha256(original.read_bytes()).hexdigest(), before)
            self.assertEqual(hashlib.sha256((d / "order.json.tmp").read_bytes()).hexdigest(), before)


class StandaloneOCRExcel(unittest.TestCase):
    """단독 측정값 OCR Excel: 판독 당시 원본에만 값·그림 · 함께 이동한 치수는 순서 유지 + 미확정."""

    def result(self, path, values, shift=(0, 0), w=1000, h=600):
        from measurement_ocr_v2 import MeasurementDetection, ImageScanResult, Box, file_sha256
        dets = []
        for k, (v, x, y) in enumerate(values, 1):
            dets.append(MeasurementDetection(f"{path.stem}-{k}", Box(x + shift[0], y + shift[1], 80, 20), w, h, order=k,
                                             value_text=str(v), unit="nm", confidence=.99))
        return ImageScanResult(path, path.stem, 1, w, h, detections=dets, source_sha256=file_sha256(path))

    def test_moved_lines_keep_their_order_or_ask(self):
        from measurement_ocr_v2 import export_excel
        from openpyxl import load_workbook
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            paths = [picture(d / f"단면_{i}.png", 40 + i) for i in range(4)]
            rs = [self.result(paths[0], [(11, 200, 100), (101, 500, 300)]),
                  self.result(paths[1], [(12, 202, 101), (99, 498, 302)]),
                  self.result(paths[2], [(11.4, 199, 99), (100.5, 501, 299)]),
                  self.result(paths[3], [(11.5, 200, 100), (102, 500, 300)], shift=(300, 200))]   # both moved
            out = d / "측정.xlsx"
            export_excel(rs, out)
            sheet = load_workbook(out, data_only=True)["측정 데이터"]
            heads = [c.value for c in sheet[1]]
            rows = {r[heads.index("파일명")]: r for r in sheet.iter_rows(min_row=2, values_only=True) if r[0] != "평균"}
            first, second = [i for i, h in enumerate(heads) if h and h.endswith("(nm)")][:2]
            moved = rows["단면_3.png"]
            self.assertEqual((moved[first], moved[second]), (11.5, 102))             # order kept
            # one unique shift, residual 0, order kept: placed, and the move is written beside it
            self.assertTrue(all("함께 이동" in det.note for det in rs[3].included_detections))

    def test_changed_original_gets_neither_new_picture_nor_old_values(self):
        from measurement_ocr_v2 import export_excel
        from openpyxl import load_workbook
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            a, b = picture(d / "a.png", 60), picture(d / "b.png", 80)
            rs = [self.result(a, [(456.7, 200, 100)]), self.result(b, [(450.0, 200, 100)])]
            picture(a, 200)                                   # replaced by another picture (999.9) after reading
            out = d / "측정.xlsx"
            export_excel(rs, out, image_cell=(18, 60))
            book = load_workbook(out, data_only=True)
            sheet = book["측정 데이터"]
            heads = [c.value for c in sheet[1]]
            rows = [r for r in sheet.iter_rows(min_row=2, values_only=True)]
            row_a = next(r for r in rows if r[heads.index("파일명")] == "a.png")
            self.assertNotIn(456.7, row_a)
            self.assertIn("재확인 필요", row_a)
            self.assertIn("원본 변경 · 재확인 필요", row_a)          # no picture of the new file in that row
            self.assertEqual(len(sheet._images), 1)                  # only b's picture
            average = next(r for r in rows if r[0] == "평균")
            self.assertIn(450.0, average)                             # a's old value is not in the average
            ident = {r[2]: r[6] for r in book["원본 식별"].iter_rows(min_row=2, values_only=True)}
            self.assertIn("재확인 필요", ident["a.png"])
            # the same without pictures: the original check alone keeps the old value out
            plain = d / "그림없음.xlsx"
            export_excel(rs, plain)
            sheet = load_workbook(plain, data_only=True)["측정 데이터"]
            rows = list(sheet.iter_rows(min_row=2, values_only=True))
            self.assertIn("재확인 필요", next(r for r in rows if "a.png" in r))
            self.assertIn(450.0, next(r for r in rows if r[0] == "평균"))


def scan(path, values, w=1000, h=600, names=None):
    """An OCR result of one original: values [(value, x, y[, unit])], recorded with its SHA-256 when read."""
    from measurement_ocr_v2 import MeasurementDetection, ImageScanResult, Box, file_sha256
    dets = []
    for k, item in enumerate(values, 1):
        v, x, y, *unit = item
        dets.append(MeasurementDetection(f"{path.stem}-{k}", Box(x - 40, y - 10, 80, 20), w, h, order=k,
                                         value_text=str(v), unit=(unit or ["nm"])[0], confidence=.99,
                                         point_name=(names or {}).get(k, "")))
    return ImageScanResult(path, path.stem, 1, w, h, detections=dets, source_sha256=file_sha256(path))


def table(path):
    """{file name: row} of 측정 데이터, the average row and the value headings, from the saved XLSX."""
    from openpyxl import load_workbook
    book = load_workbook(path, data_only=True)
    sheet = book["측정 데이터"]
    heads = [c.value for c in sheet[1]]
    rows = [r for r in sheet.iter_rows(min_row=2, values_only=True)]
    name = heads.index("파일명" if "파일명" in heads else "데이터 이미지")
    by = {r[name]: dict(zip(heads, r)) for r in rows if r[0] != "평균"}
    avg = dict(zip(heads, next(r for r in rows if r[0] == "평균")))
    return book, by, avg, [h for h in heads if h and h.endswith(")") and " (" in h]


class ReadingStates(unittest.TestCase):
    """판독: 원본 검증 → 후보 매칭 → 승인 또는 재확인/미매칭 → 보고.  어떤 파일에서도 미확인 상태가 빠지지 않음."""

    def test_near_dimensions_keep_their_order(self):
        self.near(template=False)

    def test_near_dimensions_keep_their_order_with_an_unnamed_template(self):
        self.near(template=True)

    def near(self, template):
        from measurement_ocr_v2 import export_excel, create_template_from_result
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            a, b = picture(d / "A.png", 50), picture(d / "B.png", 70)
            rs = [scan(a, [(10, 200, 300), (100, 230, 300)]), scan(b, [(11, 218, 300), (101, 248, 300)])]
            export_excel(rs, d / "근접.xlsx", template=create_template_from_result(rs[0]) if template else None)
            book, by, avg, cols = table(d / "근접.xlsx")
            self.assertEqual(len(cols), 2, cols)
            first, second = cols[:2]
            self.assertEqual((by["A.png"][first], by["B.png"][first]), (10, 11))
            self.assertEqual((by["A.png"][second], by["B.png"][second]), (100, 101))
            self.assertAlmostEqual(avg[first], 10.5)
            self.assertAlmostEqual(avg[second], 100.5)
            states = {r[2].rsplit("|", 1)[1] + "@" + Path(r[2].split("|")[0]).name: r[5]
                      for r in book["판독 상태"].iter_rows(min_row=2, values_only=True)}
            self.assertEqual(set(states.values()), {"승인"})

    def test_names_reserved_first_and_unnamed_points_never_share_a_column(self):
        from measurement_ocr_v2 import export_excel, create_template_from_result
        for template in (False, True):
            with self.subTest(template=template), tempfile.TemporaryDirectory() as d:
                d = Path(d)
                a, b = picture(d / "A.png", 50), picture(d / "B.png", 70)
                rs = [scan(a, [(10, 200, 300), (100, 230, 300), (5, 500, 100), (6, 600, 100)], names={3: "H1", 4: "H2"}),
                      # B: H1/H2 swapped places and everything moved by 18 px
                      scan(b, [(11, 218, 300), (101, 248, 300), (7, 618, 100), (8, 518, 100)], names={3: "H1", 4: "H2"})]
                export_excel(rs, d / "섞임.xlsx", template=create_template_from_result(rs[0]) if template else None)
                book, by, avg, cols = table(d / "섞임.xlsx")
                h1 = next(c for c in cols if c.startswith("H1"))
                h2 = next(c for c in cols if c.startswith("H2"))
                self.assertEqual((by["B.png"][h1], by["B.png"][h2]), (7, 8))          # by name, not by place
                rest = [c for c in cols if c not in (h1, h2)]
                self.assertEqual(sorted((by["A.png"][c], by["B.png"][c]) for c in rest), [(10, 11), (100, 101)])
                keys = [r[1] for r in book["판독 상태"].iter_rows(min_row=2, values_only=True) if "B.png" in r[2]]
                self.assertEqual(len(keys), len(set(keys)))                           # one column, one reading

    def test_two_equally_good_placements_hold_the_average(self):
        from measurement_ocr_v2 import export_excel
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            a, b = picture(d / "A.png", 50), picture(d / "B.png", 70)
            # B's two marks fit A's 1st+2nd and A's 2nd+3rd equally well after a shift: not decided by position
            rs = [scan(a, [(10, 200, 300), (100, 230, 300), (50, 260, 300)]), scan(b, [(11, 218, 300), (101, 248, 300)])]
            export_excel(rs, d / "모호.xlsx")
            book, by, avg, cols = table(d / "모호.xlsx")
            self.assertTrue(all(det.review_required for det in rs[1].included_detections))
            # 2026-12-14 rule (1(a)): a placement that fits two ways is weak — B's values go in no column
            # (열 미배정 값, review list) instead of a best guess held there; the averages are A's own values
            self.assertFalse(any(by["B.png"][c] in (11, 101) for c in cols), (avg, by))
            self.assertEqual(sorted(avg[c] for c in cols), [10, 50, 100], (avg, by))
            states = [(r[5], r[6]) for r in book["판독 상태"].iter_rows(min_row=2, values_only=True) if "B.png" in r[2]]
            self.assertEqual([st for st, _ in states], ["미매칭", "미매칭"])
            self.assertTrue(all("열 미배정 값" in why for _, why in states), states)

    def test_exact_names_win_over_a_position_shift(self):
        from measurement_ocr_v2 import export_excel, MeasurementTemplate, TemplatePoint
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            a, b = picture(d / "A.png", 50), picture(d / "B.png", 70)
            template = MeasurementTemplate("A.png", 1000, 600, [
                TemplatePoint("P1", 1, 0.3, 0.5, "nm", "H1", "H1", "length"),
                TemplatePoint("P2", 2, 0.6, 0.5, "nm", "H2", "H2", "length")])
            rs = [scan(a, [(10, 300, 300), (20, 600, 300)], names={1: "H1", 2: "H2"}),
                  # B: H1 and H2 trade places and the whole picture moves by (20, 30) px
                  scan(b, [(11, 620, 330), (21, 320, 330)], names={1: "H1", 2: "H2"})]
            export_excel(rs, d / "이름.xlsx", template=template)
            book, by, avg, cols = table(d / "이름.xlsx")
            h1 = next(c for c in cols if c.startswith("H1"))
            h2 = next(c for c in cols if c.startswith("H2"))
            self.assertEqual((by["B.png"][h1], by["B.png"][h2]), (11, 21))

    def test_changed_original_has_one_state_in_every_sheet_and_does_not_block_units(self):
        from measurement_ocr_v2 import export_excel
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            a, b, c = picture(d / "a.png", 60), picture(d / "b.png", 80), picture(d / "c.png", 90)
            rs = [scan(a, [(0.51, 200, 300, "µm")]), scan(b, [(510, 200, 300)]), scan(c, [(512, 200, 300)])]
            picture(a, 200)                                   # replaced after it was read
            out = d / "교체.xlsx"
            export_excel(rs, out, compact=False, image_cell=(18, 60))
            book, by, avg, cols = table(out)
            self.assertEqual(cols, [cols[0]])
            self.assertTrue(cols[0].endswith("(nm)"))         # the replaced µm row does not mix the unit
            self.assertAlmostEqual(avg[cols[0]], 511)           # and does not hold the 510 nm average
            self.assertEqual(by["a.png"][cols[0]], "재확인 필요")
            detail = [r for r in book["전체 검출 목록"].iter_rows(min_row=2, values_only=True) if r[2] == "a.png"]
            self.assertTrue(detail and all(r[10] == "재확인 필요 (원본 변경)" and str(r[20]).startswith("재확인")
                                           for r in detail), detail)
            review = [r for r in book["검토 필요"].iter_rows(min_row=2, values_only=True) if r[2] == "a.png"]
            self.assertTrue(review and all(r[8] == "재확인" and "원본" in r[9] for r in review), review)
            states = {r[2].split("|")[0]: r[5] for r in book["판독 상태"].iter_rows(min_row=2, values_only=True)}
            self.assertEqual(states[str(a.resolve())], "재확인")
            self.assertEqual(states[str(b.resolve())], "승인")
            info = {r[0]: r[1] for r in book["설정 정보"].iter_rows(min_row=2, values_only=True)}
            self.assertEqual(info["원본 변경으로 재확인할 행"], "1")
            ident = {r[2]: r[6] for r in book["원본 식별"].iter_rows(min_row=2, values_only=True)}
            self.assertIn("재확인", ident["a.png"])

    def test_integrated_excel_and_slides_use_only_approved_readings(self):
        from measurement_ocr_v2 import export_excel
        from openpyxl import load_workbook
        from suite.case_pptx import build_pptx
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            case = Project.create(d, "판독 상태")
            shots = [picture(d / f"단면_{i}.png", 40 + 20 * i) for i in range(4)]
            case.add_inputs(shots)
            rs = [scan(shots[0], [(11.4, 200, 300), (100.0, 230, 300), (50, 260, 300)]),
                  scan(shots[1], [(11.5, 200, 300), (100.2, 230, 300), (51, 260, 300)]),
                  scan(shots[2], [(11.5, 201, 300), (100.3, 231, 300), (52, 261, 300)]),
                  # moved, and fits two places equally: 재확인, never an approved value
                  scan(shots[3], [(11.5, 218, 300), (102, 248, 300)])]
            export_excel(rs, case.output_dir("ocr") / "측정값.xlsx")
            book = load_workbook(cr.build_report(case), data_only=True)
            heads, rows, average = ledger(book)
            first, second = [h for h in heads if h and h.endswith("(nm)")][:2]
            self.assertAlmostEqual(average[first], (11.4 + 11.5 + 11.5) / 3)        # not 11.475
            self.assertAlmostEqual(average[second], (100.0 + 100.2 + 100.3) / 3)    # not 100.625
            moved = rows["단면_3.png"][0]
            self.assertIn(cr.RECHECK, moved["값 연결"])
            self.assertIn("열 미배정 값 2개", moved["값 연결"])      # 2026-12-14: kept in no column, still to check
            self.assertFalse(any(isinstance(moved[h], (int, float)) for h in (first, second)))
            ocr = book["측정값 (OCR)"]
            avg_row = next(r for r in ocr.iter_rows(min_row=3, values_only=True) if r[1] == "평균")
            self.assertAlmostEqual(avg_row[2], (11.4 + 11.5 + 11.5) / 3)
            self.assertAlmostEqual(avg_row[3], (100.0 + 100.2 + 100.3) / 3)
            texts = " ".join(slide_texts(build_pptx(case)))
            self.assertNotIn("11.475", texts)
            self.assertNotIn("100.625", texts)
            self.assertIn("승인 전 판독 2개는 평균에서 뺌", texts)

    def saved_case(self, d):
        from measurement_ocr_v2 import export_excel
        case = Project.create(d, "저장 뒤")
        a, b = picture(d / "A.png", 60), picture(d / "B.png", 90)
        case.add_inputs([a, b])
        out = case.output_dir("ocr") / "측정값.xlsx"
        export_excel([scan(a, [(456.7, 200, 300)]), scan(b, [(510, 200, 300)])], out)
        return case, a, b, out

    def three_places(self, case):
        """(photo ledger rows+average, OCR sheet rows+average, slide text) of a fresh report and deck."""
        from openpyxl import load_workbook
        from suite.case_pptx import build_pptx
        book = load_workbook(cr.build_report(case), data_only=True)
        heads, rows, average = ledger(book)
        col = next((h for h in heads if h and h.endswith("(nm)")), None)   # no column: nothing to show at all
        photo = {name: r[0].get(col) for name, r in rows.items()}, (average or {}).get(col)
        sheet = book["측정값 (OCR)"]
        ocr = {r[1]: r[2] for r in sheet.iter_rows(min_row=3, values_only=True) if r[1] and r[1] != "평균"}
        ocr_avg = next(r[2] for r in sheet.iter_rows(min_row=3, values_only=True) if r[1] == "평균")
        return photo, (ocr, ocr_avg), " ".join(slide_texts(build_pptx(case)))

    def test_original_replaced_after_saving_leaves_every_report(self):
        with tempfile.TemporaryDirectory() as d:
            case, a, b, out = self.saved_case(Path(d))
            picture(a, 200)                                 # A replaced after the OCR Excel was saved
            (photo, photo_avg), (ocr, ocr_avg), slides = self.three_places(case)
            self.assertAlmostEqual(photo_avg, 510)
            self.assertAlmostEqual(ocr_avg, 510)             # not 483.35
            self.assertFalse(isinstance(photo["A.png"], (int, float)))
            self.assertFalse(isinstance(ocr["A.png"], (int, float)))
            self.assertIn(cr.RECHECK, str(ocr["A.png"]))
            self.assertNotIn("456.7", slides)
            self.assertIn("510", slides)

    def test_reordered_rows_keep_their_own_originals(self):
        from openpyxl import load_workbook
        with tempfile.TemporaryDirectory() as d:
            case, a, b, out = self.saved_case(Path(d))
            book = load_workbook(out)
            sheet = book["측정 데이터"]
            r2 = [c.value for c in sheet[2]]
            r3 = [c.value for c in sheet[3]]
            for col, (x, y) in enumerate(zip(r2, r3), 1):    # A and B rows trade places, nothing else changes
                sheet.cell(2, col).value, sheet.cell(3, col).value = y, x
            book.save(out)
            (photo, photo_avg), (ocr, ocr_avg), slides = self.three_places(case)
            self.assertEqual((photo["A.png"], photo["B.png"]), (456.7, 510))
            self.assertEqual((ocr["A.png"], ocr["B.png"]), (456.7, 510))

    def test_edited_number_doubled_id_and_old_files_are_not_approved(self):
        from openpyxl import load_workbook
        with tempfile.TemporaryDirectory() as d:
            case, a, b, out = self.saved_case(Path(d))
            book = load_workbook(out)
            sheet = book["측정 데이터"]
            row = next(r for r in range(2, 4) if sheet.cell(r, 2).value == "A.png")
            col = next(c for c in range(1, sheet.max_column + 1) if str(sheet.cell(1, c).value).endswith("(nm)"))
            sheet.cell(row, col).value = 999.0                  # a number typed over the reading
            book.save(out)
            (photo, photo_avg), (ocr, ocr_avg), slides = self.three_places(case)
            self.assertNotEqual(photo["A.png"], 999.0)
            self.assertAlmostEqual(photo_avg, 510)
            self.assertNotIn("999", slides)
        with tempfile.TemporaryDirectory() as d:
            case, a, b, out = self.saved_case(Path(d))
            book = load_workbook(out)
            states = book["판독 상태"]
            first = [c.value for c in states[2]]
            states.append(first)                               # the same reading ID twice
            book.save(out)
            (photo, photo_avg), (ocr, ocr_avg), slides = self.three_places(case)
            doubled = next(n for n in ("A.png", "B.png") if Path(str(first[2]).split("|")[0]).name == n)
            self.assertFalse(isinstance(photo[doubled], (int, float)))
        with tempfile.TemporaryDirectory() as d:
            case, a, b, out = self.saved_case(Path(d))
            book = load_workbook(out)
            del book["판독 상태"]                              # an export from before reading states
            book.save(out)
            (photo, photo_avg), (ocr, ocr_avg), slides = self.three_places(case)
            self.assertFalse(any(isinstance(v, (int, float)) for v in photo.values()))
            self.assertFalse(any(isinstance(v, (int, float)) for v in ocr.values()))

    def test_a_name_used_twice_in_one_image_is_never_approved(self):
        from measurement_ocr_v2 import export_excel, create_template_from_result
        from openpyxl import load_workbook
        from suite.case_pptx import build_pptx
        for flipped in (False, True):
            for template in (False, True):
                with self.subTest(flipped=flipped, template=template), tempfile.TemporaryDirectory() as d:
                    d = Path(d)
                    case = Project.create(d, "이름 충돌")
                    a, b = picture(d / "A.png", 50), picture(d / "B.png", 70)
                    case.add_inputs([a, b])
                    pair = [(11, 200, 300), (91, 560, 300)]
                    rs = [scan(a, [(10, 200, 300)], names={1: "H1"}),
                          scan(b, pair[::-1] if flipped else pair, names={1: "H1", 2: "H1"})]
                    out = case.output_dir("ocr") / "측정값.xlsx"
                    export_excel(rs, out, template=create_template_from_result(rs[0]) if template else None)
                    book, by, avg, cols = table(out)
                    h1 = next(c for c in cols if c.startswith("H1"))
                    self.assertIsNone(by["B.png"][h1])                         # neither 11 nor 91 is approved
                    self.assertEqual(avg[h1], 10)                               # only A's approved 10
                    states = [(r[3], r[5]) for r in book["판독 상태"].iter_rows(min_row=2, values_only=True)
                              if "B.png" in r[2]]
                    self.assertEqual(sorted(v for v, _ in states), [11, 91])
                    self.assertTrue(all(st != "승인" for _, st in states))
                    review = [r for r in book["검토 필요"].iter_rows(min_row=2, values_only=True) if r[2] == "B.png"]
                    self.assertEqual(sorted(r[6] for r in review), ["11", "91"])        # value kept, with the reason
                    self.assertTrue(all("같은 이름" in r[9] for r in review))
                    report = load_workbook(cr.build_report(case), data_only=True)
                    heads, rows, average = ledger(report)
                    self.assertEqual(average[h1], 10)
                    self.assertFalse(isinstance(rows["B.png"][0].get(h1), (int, float)))
                    slides = " ".join(slide_texts(build_pptx(case)))
                    self.assertNotIn("91", slides)
                    self.assertNotIn("H1 11", slides)

    def test_comparison_tool_uses_the_same_name_rule(self):
        import group_compare as gc
        from test_comparison import entry
        with tempfile.TemporaryDirectory() as t:
            es = [entry("normal", "A.png", [(10, "nm", 200, 300)], t), entry("defect", "B.png", [(11, "nm", 200, 300),
                                                                                                (91, "nm", 560, 300)], t)]
            es[0]["detections"][0]["name"] = "H1"
            for det in es[1]["detections"]:
                det["name"] = "H1"
            items, values, _ = gc.align(es, 0)
            self.assertEqual([c["value"] for c in values[1].values() if not c.get("review")], [])

    def same_name_case(self, d, row_ids=True):
        from measurement_ocr_v2 import export_excel
        case = Project.create(d, "같은 이름 Lot")
        a, b = picture(d / "a" / "same.png", 60), picture(d / "b" / "same.png", 120)
        case.add_inputs([a, b])
        ra, rb = scan(a, [(125, 200, 300)]), scan(b, [(450, 200, 300)])
        ra.sample_id, rb.sample_id = "Lot A", "Lot B"
        out = case.output_dir("ocr") / "측정값.xlsx"
        export_excel([ra, rb], out)
        return case, out

    def edit(self, out, *, swap=False, drop_ids=False, lot_a=450.0):
        from openpyxl import load_workbook
        book = load_workbook(out)
        sheet = book["측정 데이터"]
        heads = [c.value for c in sheet[1]]
        if swap:
            r2, r3 = [c.value for c in sheet[2]], [c.value for c in sheet[3]]
            for col, (x, y) in enumerate(zip(r2, r3), 1):
                sheet.cell(2, col).value, sheet.cell(3, col).value = y, x
        row = next(r for r in (2, 3) if sheet.cell(r, 1).value == "Lot A")
        col = next(i for i, h in enumerate(heads, 1) if str(h).endswith("(nm)"))
        sheet.cell(row, col).value = lot_a                        # Lot A typed over with Lot B's reading
        if drop_ids:
            sheet.delete_cols(heads.index("행 ID") + 1)
        book.save(out)

    def lots(self, case):
        from openpyxl import load_workbook
        from suite.case_pptx import build_pptx
        book = load_workbook(cr.build_report(case), data_only=True)
        heads, rows, average = ledger(book)
        col = next((h for h in heads if h and h.endswith("(nm)")), None)
        photo = {name: r[0].get(col) for name, r in rows.items()}
        ocr = {r[0]: r[2] for r in book["측정값 (OCR)"].iter_rows(min_row=3, values_only=True) if r[0] and r[1] != "평균"}
        cards = {name: t for t in slide_texts(build_pptx(case)) for name in ("a/same.png", "b/same.png")
                 if name in t.split("\n")[0]}
        return photo, ocr, cards

    def test_a_row_is_identified_by_its_id_before_its_numbers(self):
        for swap in (False, True):
            with self.subTest(swap=swap), tempfile.TemporaryDirectory() as d:
                case, out = self.same_name_case(Path(d))
                self.edit(out, swap=swap)
                photo, ocr, cards = self.lots(case)
                self.assertFalse(isinstance(photo["a/same.png"], (int, float)), photo)   # Lot A: 재확인
                self.assertEqual(photo["b/same.png"], 450)                                 # Lot B: approved
                self.assertIn(cr.RECHECK, str(ocr["Lot A"]))
                self.assertEqual(ocr["Lot B"], 450)
                self.assertNotIn("450", cards["a/same.png"])
                self.assertIn("450", cards["b/same.png"])
                self.assertNotIn("125", " ".join(cards.values()))

    def test_an_export_without_row_ids_never_picks_a_sample_by_its_numbers(self):
        with tempfile.TemporaryDirectory() as d:
            case, out = self.same_name_case(Path(d))
            self.edit(out, drop_ids=True)
            photo, ocr, cards = self.lots(case)
            self.assertFalse(any(isinstance(v, (int, float)) for v in photo.values()), photo)
            self.assertFalse(any(isinstance(v, (int, float)) for v in ocr.values()), ocr)


    def test_several_records_gathered_into_one_file_are_not_picked(self):
        from test_user_flow import fake_ocr_workbook
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            case = Project.create(d, "해시 모호")
            a = picture(d / "old" / "a.png", 60)
            b = d / "old" / "b.png"
            b.write_bytes(a.read_bytes())                          # same bytes under two names
            fake_ocr_workbook(case.output_dir("ocr") / "측정값.xlsx",
                              [("A", "a.png", 125.0, None), ("B", "b.png", 450.0, None)], [a, b])
            moved = d / "new" / "c.png"
            moved.parent.mkdir()
            moved.write_bytes(a.read_bytes())
            a.unlink(); b.unlink()
            case.add_inputs([moved])
            headers, values = cr.measurement_map(case)
            self.assertNotIn(cr.image_key(moved), values)          # neither 125 nor 450 is chosen
            self.assertTrue(any("모름" in t for t in values.issues[cr.image_key(moved)]))


class GroupReadingsAccounted(unittest.TestCase):
    def test_every_reading_once_even_when_a_shift_takes_its_place(self):
        import group_compare as gc
        from test_comparison import entry
        with tempfile.TemporaryDirectory() as t:
            es = [entry("normal", "A.png", [(10, "nm", 100, 100), (20, "nm", 300, 100), (30, "nm", 500, 100)], t),
                  entry("normal", "B.png", [(11, "nm", 102, 101), (21, "nm", 301, 99), (31, "nm", 499, 102)], t),
                  # X: three readings moved by (+300, +400), and 103 left where A's first mark is
                  entry("defect", "X.png", [(103, "nm", 100, 100), (100, "nm", 400, 500), (101, "nm", 600, 500),
                                            (102, "nm", 800, 500)], t)]
            items, values, _ = gc.align(es, 0)
            got = sorted(c["value"] for c in values[2].values())
            # 2026-12-14 rule (1(a)): the reading displaced by the shift (103 where A's first mark is) is a weak
            # placement — in no item (열 미배정 값), never a guessed item; the three moved together are placed
            self.assertEqual(got, [100, 101, 102])
            ledger = gc.account(es, items, values, {})
            self.assertEqual(len(ledger), 10)                         # every included reading, once — nobody dropped
            x = {rid: st for rid, st in ledger.items() if "X.png" in rid}
            self.assertEqual(sorted(st for st, _ in x.values()), ["미매칭"] + ["재확인"] * 3)   # asked, every one
            self.assertEqual(len({k for st, k in x.values() if st == "재확인"}), 3)          # three different items


class PlacementBoundaries(unittest.TestCase):
    """PLACE_TOLERANCE 0.04 (40 px of a 1000 px picture) is kept as it is; these record where it decides.
    Columns from one image, points of a second image moved right by the given pixels."""

    def place(self, columns_x, points_x):
        from measurement_ocr_v2 import ExportColumn, MeasurementDetection, Box, place_unnamed
        cols = [ExportColumn(key=f"E{k}", display_order=k, x_norm=x / 1000, y_norm=0.5, label="", expected_unit="nm",
                             point_name="", group_key="length", points=[]) for k, x in enumerate(columns_x, 1)]
        dets = [MeasurementDetection(f"P-{k}", Box(x - 40, 290, 80, 20), 1000, 600, order=k, value_text=str(k),
                                     unit="nm", confidence=.99) for k, x in enumerate(points_x, 1)]
        plan = place_unnamed(dets, cols)
        return {d.detection_id: plan.mapping[d.detection_id].key for d in dets if d.detection_id in plan.mapping}, plan

    def test_boundaries(self):
        from measurement_ocr_v2 import PLACE_TOLERANCE
        self.assertEqual(PLACE_TOLERANCE, 0.04)
        cases = [  # (what, columns, points, expected mapping, moved, problem?)
            ("두 점 20px 이동", (200, 500), (220, 520), {"P-1": "E1", "P-2": "E2"}, False, False),
            ("두 점 40px 이동 (경계)", (200, 500), (240, 540), {"P-1": "E1", "P-2": "E2"}, False, False),
            ("두 점 41px 이동", (200, 500), (241, 541), {"P-1": "E1", "P-2": "E2"}, True, False),
            ("한 점 20px 이동", (200,), (220,), {"P-1": "E1"}, False, False),
            ("한 점 41px 이동 (근거 1점)", (200,), (241,), {"P-1": "E1"}, True, True),
            ("근접 후보 30px 사이 한 점", (200, 230), (215,), None, None, True),
            ("근접 후보 30px, 두 점 18px 이동", (200, 230), (218, 248), {"P-1": "E1", "P-2": "E2"}, False, False),
            ("근접 후보 셋, 두 점", (200, 230, 260), (218, 248), None, None, True),
        ]
        lines = []
        for what, cols, pts, want, moved, problem in cases:
            got, plan = self.place(cols, pts)
            lines.append(f"PLACEMENT {what}: 배정 {got} · 이동 {plan.moved} · 잔차 {plan.residual:.3f} · "
                         f"사유 {plan.problem or '-'}")
            with self.subTest(what):
                if want is not None:
                    self.assertEqual(got, want)
                if moved is not None:
                    self.assertEqual(plan.moved, moved)
                self.assertEqual(bool(plan.problem), problem)
        sys.stderr.write("\n".join(lines) + "\n")


class StatisticsDecimals(unittest.TestCase):
    def test_mixed_marks_are_asked_not_averaged(self):
        from data_input import read_table, AmbiguousNumbers
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "혼합.csv"
            f.write_text("ID;Y\nA;1.2\nB;\"2,5\"\n", "utf-8")
            for choice in (None, ",", "."):
                with self.assertRaises(AmbiguousNumbers):          # never 1.2 + 25 or 12 + 2.5
                    read_table(f, ["데이터"], decimal=choice)

    def test_duplicate_heading_keeps_its_unit_and_workbook_numbers_stay(self):
        from data_input import read_table
        from openpyxl import Workbook
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "중복.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.title = "데이터"
            ws.append(["Panel", "CD (nm)", "CD (nm)", "비고"])
            ws.append(["P1", 1.5, 2.25, "12,5"])
            ws.append(["P2", 1.75, 2.5, "13,0"])
            wb.save(f)
            t = read_table(f, ["데이터"], decimal=",")
            self.assertEqual(t.columns, ["Panel", "CD · B열 (nm)", "CD · C열 (nm)", "비고"])
            self.assertEqual(t.units, ["", "nm", "nm", ""])
            self.assertEqual(len(t.columns), 4)
            self.assertEqual([r["CD · B열 (nm)"] for r in t.rows], ["1.5", "1.75"])   # workbook numbers as they are
            self.assertEqual([r["비고"] for r in t.rows], ["12.5", "13.0"])           # text decimals by the choice
            self.assertEqual([c["unit"] for c in t.source["열"]], ["", "nm", "nm", ""])


    def test_nd_does_not_skip_the_check_and_a_leading_zero_is_a_decimal(self):
        from data_input import read_table, AmbiguousNumbers
        with tempfile.TemporaryDirectory() as d:
            x = Path(d) / "x.csv"
            x.write_text('ID;X\nA;"0,125"\nB;2.6\n', "utf-8")
            for choice in (None, ",", "."):
                with self.assertRaises(AmbiguousNumbers):          # 0,125 is never 125, 2.6 never 26
                    read_table(x, ["데이터"], decimal=choice)
            y = Path(d) / "y.csv"
            y.write_text('ID;Y\nA;"1,234"\nB;"2,500"\nC;"3,125"\nD;ND\nE;ND\n', "utf-8")
            with self.assertRaises(AmbiguousNumbers):              # ND rows do not let 1,234 pass unasked
                read_table(y, ["데이터"])
            self.assertEqual([r["Y"] for r in read_table(y, ["데이터"], decimal=",").rows],
                             ["1.234", "2.500", "3.125", "ND", "ND"])
            self.assertEqual([r["Y"] for r in read_table(y, ["데이터"], decimal=".").rows],
                             ["1,234", "2,500", "3,125", "ND", "ND"])      # thousands, read by the analysis as such

    def test_units_come_from_the_heading_as_written(self):
        from data_input import read_table, heading_unit
        from openpyxl import Workbook
        cases = {("CD (nm)", "CD (nm)"): ["nm", "nm"], ("CD [nm]", "CD [nm]"): ["nm", "nm"], ("CD", "CD"): ["", ""]}
        with tempfile.TemporaryDirectory() as d:
            for k, (heads, units) in enumerate(cases.items()):
                f = Path(d) / f"단위{k}.xlsx"
                wb = Workbook()
                ws = wb.active
                ws.title = "데이터"
                ws.append(["Panel", *heads, "비고"])
                ws.append(["P1", 1.5, 0.125, "ND"])
                ws.append(["P2", 1234.5, 2.5, "ND"])
                wb.save(f)
                t = read_table(f, ["데이터"])
                self.assertEqual(t.units[1:3], units, heads)
                self.assertEqual([heading_unit(n) for n in t.columns[1:3]], units, t.columns)   # the shown name too
                self.assertEqual(t.ids[1:3], ["B", "C"])
                self.assertEqual(len(set(t.columns)), 4)
                self.assertEqual([r[t.columns[1]] for r in t.rows], ["1.5", "1234.5"])   # workbook numbers stay
                self.assertEqual([r[t.columns[2]] for r in t.rows], ["0.125", "2.5"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
