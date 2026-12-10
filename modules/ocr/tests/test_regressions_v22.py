from __future__ import annotations

import tempfile
import unittest
import zipfile
import json
import shutil
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
from PIL import Image, ImageDraw

from benchmark_regressions import make_cases, test_font
from measurement_ocr_v2 import (
    BatchCancelled, Box, ImageIdentity, ImageScanResult, MeasurementDetection,
    OCRAttempt, RapidOCREngine, _merge_full_image_attempts, _same_text_box,
    export_excel, is_scale_bar_candidate, scan_image, search_tiles, verify_xlsx,
)


NS = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def workbook_values(path):
    with zipfile.ZipFile(path) as z:
        strings = ["".join(x.itertext()) for x in ET.fromstring(z.read("xl/sharedStrings.xml"))]
        root = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
        cells = {}
        for cell in root.findall(".//s:c", NS):
            v = cell.find("s:v", NS)
            if v is not None:
                cells[cell.attrib["r"]] = strings[int(v.text)] if cell.get("t") == "s" else float(v.text)
        names = [x.get("name") for x in ET.fromstring(z.read("xl/workbook.xml")).findall(".//s:sheet", NS)]
        return cells, names, root


class OCRRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = RapidOCREngine()
        cls.temp = tempfile.TemporaryDirectory()
        cls.cases = {p.stem: (p, expected) for p, expected in make_cases(cls.temp.name)}

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def check_case(self, name, deep=False):
        path, expected = self.cases[name]
        result = scan_image(ImageIdentity(path, "1", 1), self.engine, deep_verify=deep)
        self.assertFalse(result.error, result.error)
        found = [(d.value_text, d.unit) for d in result.included_detections if d.value_text]
        if Counter(found) != Counter(expected):
            debug_dir = Path("ocr_test_failures")
            debug_dir.mkdir(exist_ok=True)
            shutil.copy2(path, debug_dir / path.name)
            (debug_dir / (name + ".json")).write_text(json.dumps({"expected": expected, "found": found,
                "detections": [{"box": d.box.as_tuple(), "raw": d.raw_text, "note": d.note} for d in result.detections]},
                indent=2, ensure_ascii=False), encoding="utf-8")
        self.assertCountEqual(found, expected, [(d.raw_text, d.note) for d in result.detections])
        for d in result.detections:
            self.assertTrue(0 <= d.box.x < d.box.x2 <= result.image_width)
            self.assertTrue(0 <= d.box.y < d.box.y2 <= result.image_height)
        return result

    def test_left_right_edges_alongside_length(self):
        self.check_case("edges_with_center_anchor")

    def test_small_low_contrast_monochrome(self):
        self.check_case("small_faint_gray")

    def test_faint_colored_labels(self):
        result = self.check_case("faint_color")
        self.assertEqual({d.point_name for d in result.included_detections}, {"Top-W", "A1"})

    def test_high_resolution_small_labels(self):
        self.check_case("large_canvas_small_text")

    def test_bottom_angles_not_removed_as_scale(self):
        result = self.check_case("bottom_angles_and_scale")
        self.assertTrue(any(not d.included and d.value_text == "100" and d.unit == "nm" for d in result.detections))

    def test_deep_mode_uses_same_original_coordinates_and_no_duplicates(self):
        self.check_case("edges_with_center_anchor", deep=True)

    def test_clockwise_and_counterclockwise_edge_labels(self):
        self.check_case("vertical_edges")

    def test_blank_image_does_not_invent_measurements(self):
        path = Path(self.temp.name) / "blank.png"
        Image.new("RGB", (700, 480), (150, 150, 150)).save(path)
        result = scan_image(ImageIdentity(path, "1", 1), self.engine)
        self.assertFalse(result.error)
        self.assertFalse(result.selected)
        self.assertEqual(result.detections, [])

    def test_cancellation_propagates_during_image_scan(self):
        path, _ = self.cases["large_canvas_small_text"]
        with self.assertRaises(BatchCancelled):
            scan_image(ImageIdentity(path, "1", 1), self.engine, cancelled=lambda: True)


class MergeAndCoverageTests(unittest.TestCase):
    def test_every_pixel_including_outer_edges_is_covered(self):
        for width, height in [(1, 1), (641, 639), (2200, 1300), (700, 2500)]:
            covered = np.zeros((height, width), dtype=bool)
            for b in search_tiles(width, height):
                covered[b.y:b.y2, b.x:b.x2] = True
            self.assertTrue(covered.all())

    def test_invalid_tile_overlap_fails_instead_of_looping(self):
        with self.assertRaises(ValueError):
            search_tiles(100, 100, side=100, overlap=100)

    def test_identical_neighbour_values_remain_two_measurements(self):
        result = ImageScanResult(Path("x.png"), "1", 1, 4000, 2000)
        _merge_full_image_attempts(result, [
            (Box(10, 50, 75, 20), OCRAttempt("10nm", .98, "raw", "10", "nm")),
            (Box(105, 50, 75, 20), OCRAttempt("10nm", .98, "raw", "10", "nm")),
        ])
        self.assertEqual(len(result.detections), 2)

    def test_overlapping_passes_do_not_duplicate_and_conflicts_require_review(self):
        result = ImageScanResult(Path("x.png"), "1", 1, 1000, 600)
        items = [
            (Box(10, 50, 80, 20), OCRAttempt("12.5°", .98, "raw", "12.5", "°")),
            (Box(9, 49, 82, 22), OCRAttempt("12.5°", .99, "contrast", "12.5", "°")),
        ]
        _merge_full_image_attempts(result, items)
        self.assertEqual(len(result.detections), 1)
        self.assertFalse(result.detections[0].review_required)
        _merge_full_image_attempts(result, [(items[0][0], OCRAttempt("72.5°", .99, "chroma", "72.5", "°"))])
        self.assertEqual(len(result.detections), 1)
        self.assertTrue(result.detections[0].review_required)
        self.assertEqual(result.detections[0].value_text, "12.5")

    def test_bottom_length_without_bar_is_not_discarded(self):
        rgb = np.full((500, 900, 3), 150, np.uint8)
        self.assertFalse(is_scale_bar_candidate(rgb, Box(5, 455, 85, 20), OCRAttempt("25nm", .99, "raw", "25", "nm")))


class SimpleExcelTests(unittest.TestCase):
    def results(self):
        results = []
        for i, value in enumerate(("10.00", "12.00"), 1):
            d = MeasurementDetection(f"d{i}", Box(100, 100, 80, 20), 1000, 600,
                order=1, value_text=value, unit="nm", point_name="H1", confidence=.99)
            results.append(ImageScanResult(Path(f"{i}-01.png"), str(i), 1, 1000, 600, detections=[d]))
        return results

    def test_default_two_sheets_short_table_numeric_values_average(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "simple.xlsx"
            export_excel(self.results(), p)
            verify_xlsx(p)
            values, names, root = workbook_values(p)
        self.assertEqual(names, ["측정 데이터", "판독 상태", "전체 검출 목록", "검토 필요", "원본 식별"])
        self.assertEqual([values[x] for x in ["A1", "B1", "C1"]], ["시료번호", "파일명", "H1 (nm)"])
        self.assertEqual(values["C2"], 10)
        self.assertEqual(values["C3"], 12)
        self.assertEqual(values["C4"], 11)
        self.assertEqual(root.find(".//s:c[@r='C4']/s:f", NS).text, 'IFERROR(AVERAGE(C2:C3),"")')
        self.assertEqual(root.find("s:dimension", NS).get("ref"), "A1:D4")   # + 행 ID (moves with its row)
        self.assertEqual(values["D1"], "행 ID")

    def test_image_first_then_values_by_position(self):
        """첫 열 = 측정 이미지(이미지 정리 도구와 같은 셀 크기), 옆 = 위치별 값, 그 뒤 = 시료·파일명."""
        import zipfile
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            results = self.results()
            for r, color in zip(results, ("red", "blue")):
                r.path = Path(tmp) / r.path.name
                Image.new("RGB", (1000, 600), color).save(r.path)
            for compact in (True, False):
                p = Path(tmp) / f"image_{compact}.xlsx"
                export_excel(results, p, image_cell=(20.0, 100.0), compact=compact)
                verify_xlsx(p)
                values, names, root = workbook_values(p)
                self.assertEqual(values["A1"], "측정 이미지")
                self.assertEqual(values["B1"], "H1 (nm)")
                self.assertEqual((values["B2"], values["B3"], values["B4"]), (10, 12, 11))
                self.assertEqual(values["A4"], "평균")
                self.assertEqual(values["C1"], "시료번호")
                self.assertEqual(values["D1" if compact else "E1"], "파일명" if compact else "데이터 이미지")
                self.assertEqual(values["D2" if compact else "E2"], "1-01.png")
                rows = {r.get("r"): r for r in root.iter("{%s}row" % NS["s"])}
                self.assertEqual(rows["2"].get("ht"), "100")                  # exactly the height asked
                self.assertEqual(rows["3"].get("ht"), "100")
                col = next(c for c in root.iter("{%s}col" % NS["s"]) if c.get("min") == "1")
                self.assertAlmostEqual(float(col.get("width")), 20.71, places=1)
                with zipfile.ZipFile(p) as z:
                    media = [n for n in z.namelist() if n.startswith("xl/media/")]
                    drawing = z.read("xl/drawings/drawing1.xml").decode()
                self.assertEqual(len(media), 2)
                # Each picture spans exactly its cell: from its corner to the next cell's corner,
                # so Excel stretches it to the cell whatever font or screen scale the PC uses.
                import re
                anchors = re.findall(r"<xdr:from><xdr:col>(\d+)</xdr:col><xdr:colOff>(\d+)</xdr:colOff><xdr:row>(\d+)</xdr:row>"
                                     r"<xdr:rowOff>(\d+)</xdr:rowOff></xdr:from><xdr:to><xdr:col>(\d+)</xdr:col>"
                                     r"<xdr:colOff>(\d+)</xdr:colOff><xdr:row>(\d+)</xdr:row><xdr:rowOff>(\d+)</xdr:rowOff></xdr:to>", drawing)
                self.assertEqual(anchors, [("0", "0", "1", "0", "1", "0", "2", "0"), ("0", "0", "2", "0", "1", "0", "3", "0")])
                self.assertEqual(drawing.count("<xdr:twoCellAnchor>"), 2)    # moves and sizes with its cell
                # Values beside the picture sit in the middle of their cells.
                from openpyxl import load_workbook
                cell = load_workbook(p)["측정 데이터"]["B2"]
                self.assertEqual((cell.alignment.horizontal, cell.alignment.vertical), ("center", "center"))
                self.assertEqual(load_workbook(p)["측정 데이터"]["B4"].alignment.vertical, "center")

    def test_user_cell_size_35_by_80(self):
        """사용자 설정 35 × 80: 행 높이 80 그대로, 이미지는 셀 모서리에서 다음 셀 모서리까지."""
        import re, zipfile
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            results = self.results()
            for r in results:
                r.path = Path(tmp) / r.path.name
                Image.new("RGB", (1280, 960), "gray").save(r.path)
            p = Path(tmp) / "user.xlsx"
            export_excel(results, p, image_cell=(35.0, 80.0))
            verify_xlsx(p)
            values, names, root = workbook_values(p)
            self.assertEqual({r.get("ht") for r in root.iter("{%s}row" % NS["s"]) if r.get("r") in ("2", "3")}, {"80"})
            col = next(c for c in root.iter("{%s}col" % NS["s"]) if c.get("min") == "1")
            self.assertEqual(float(col.get("width")), 35.7109375)  # Excel shows this as 35
            with zipfile.ZipFile(p) as z:
                drawing = z.read("xl/drawings/drawing1.xml").decode()
            self.assertEqual(len(re.findall(r"<xdr:to><xdr:col>1</xdr:col><xdr:colOff>0</xdr:colOff>", drawing)), 2)
            self.assertNotIn("<xdr:to><xdr:col>0</xdr:col>", drawing)
            # Without pictures the layout stays as before.
            plain = Path(tmp) / "plain.xlsx"
            export_excel(results, plain)
            values, names, root = workbook_values(plain)
            self.assertEqual(values["A1"], "시료번호")

    def test_detailed_layout_remains_available(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "detail.xlsx"
            export_excel(self.results(), p, compact=False)
            verify_xlsx(p)
            values, names, root = workbook_values(p)
        self.assertEqual(len(names), 6)   # + 판독 상태, 원본 식별
        self.assertEqual(values["C1"], "데이터 이미지")
        self.assertEqual(values["D4"], 11)

    def test_unconfirmed_numbers_do_not_get_averaged(self):
        results = self.results()
        results[1].detections[0].review_required = True
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "review.xlsx"
            export_excel(results, p)
            values, names, root = workbook_values(p)
        self.assertEqual(values["C4"], "값 확인 필요")
        self.assertIsNone(root.find(".//s:c[@r='C4']/s:f", NS))

    def test_zero_and_missing_value_are_different(self):
        results = self.results()
        results[0].detections[0].value_text = "0.00"
        results[1].detections.clear()
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "zero.xlsx"
            export_excel(results, p)
            values, _, _ = workbook_values(p)
        self.assertEqual(values["C2"], 0)
        self.assertNotIn("C3", values)
        self.assertEqual(values["C4"], 0)

    def test_failed_export_preserves_existing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "keep.xlsx"
            p.write_bytes(b"original")
            with self.assertRaises(ValueError):
                export_excel([], p, overwrite=True)
            self.assertEqual(p.read_bytes(), b"original")


if __name__ == "__main__":
    unittest.main(verbosity=2)


class FieldFixes(unittest.TestCase):
    """2026-12-10 회사 PC 실제 시험에서 나온 결함 (T1·T2·T3·T6)."""

    @classmethod
    def setUpClass(cls):
        cls.engine = RapidOCREngine()

    def scan(self, image, name):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / f"{name}.png"
            image.save(path)
            result = scan_image(ImageIdentity(path, "1", 1), self.engine)
        self.assertFalse(result.error, result.error)
        return result

    @staticmethod
    def report(result):
        return [(d.value_text, d.unit, d.box.as_tuple(), d.included, d.review_required, d.note) for d in result.detections]

    def test_t1_excel_keeps_the_original_pixels(self):
        """T1: 셀 크기에만 맞춰 넣고 그림 자체는 원본 해상도 그대로 (2000×1500)."""
        import io as _io
        with tempfile.TemporaryDirectory() as tmp:
            results = SimpleExcelTests().results()
            for i, r in enumerate(results):
                r.path = Path(tmp) / r.path.name
                pixels = np.zeros((1500, 2000, 3), np.uint8)
                pixels[..., 0] = np.linspace(0, 255, 2000, dtype=np.uint8)[None, :]
                pixels[..., 1] = np.linspace(0, 255, 1500, dtype=np.uint8)[:, None]
                pixels[..., 2] = 80 * i
                Image.fromarray(pixels).save(r.path)
            p = Path(tmp) / "big.xlsx"
            export_excel(results, p, image_cell=(17.0, 80.0))
            verify_xlsx(p)
            with zipfile.ZipFile(p) as z:
                sizes = [Image.open(_io.BytesIO(z.read(n))).size for n in z.namelist() if n.startswith("xl/media/")]
                drawing = z.read("xl/drawings/drawing1.xml").decode()
        self.assertEqual(sizes, [(2000, 1500), (2000, 1500)])
        self.assertEqual(drawing.count("<xdr:twoCellAnchor>"), 2)     # still fills its own cell

    def test_t2_black_info_bar_at_the_bottom_is_left_out(self):
        """T2: 하단 약 8% 검정 정보 바의 흰 글씨는 기본 제외·검토, 위쪽 측정값은 그대로."""
        image = Image.new("RGB", (1000, 600), (85, 85, 85))
        draw = ImageDraw.Draw(image)
        green = (20, 240, 20)
        draw.line((350, 240, 650, 240), fill=green, width=2)
        draw.line((350, 230, 350, 250), fill=green, width=2)
        draw.line((650, 230, 650, 250), fill=green, width=2)
        draw.text((410, 207), "123.4 nm", font=test_font(22), fill=green)
        draw.rectangle((0, 552, 999, 599), fill=(0, 0, 0))
        draw.text((40, 562), "500 nm", font=test_font(22), fill=(255, 255, 255))
        draw.text((620, 562), "2026/12/10 15:44", font=test_font(22), fill=(255, 255, 255))
        result = self.scan(image, "info_bar")
        top = [d for d in result.detections if d.box.y2 < 552]
        bar = [d for d in result.detections if d.box.cy >= 552]
        self.assertEqual([(d.value_text, d.unit, d.included) for d in top], [("123.4", "nm", True)], self.report(result))
        self.assertTrue(bar, self.report(result))
        for d in bar:
            self.assertFalse(d.included, self.report(result))
            self.assertTrue(d.review_required)
            self.assertIn("하단 정보 바 — 기본 제외", d.note)

    def saved(self, image, name):
        """Read through the product path and save to Excel: (result, numbers in the measurement sheet, hashes)."""
        import hashlib
        from openpyxl import load_workbook
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / f"{name}.png"
            image.save(path)
            before = hashlib.sha256(path.read_bytes()).hexdigest()
            result = scan_image(ImageIdentity(path, "1", 1), self.engine)
            self.assertFalse(result.error, result.error)
            out = Path(tmp) / f"{name}.xlsx"
            export_excel([result], out, image_cell=(17.0, 80.0))
            verify_xlsx(out)
            sheet = load_workbook(out).worksheets[0]
            numbers = sorted(c.value for row in sheet.iter_rows(min_row=2, max_row=2) for c in row
                             if isinstance(c.value, (int, float)))
            after = hashlib.sha256(path.read_bytes()).hexdigest()
        return result, numbers, (before, after, result.source_sha256)

    def test_t2_dark_sample_is_not_an_info_bar(self):
        """T2 대조: 정보 바·경계 없는 어두운 시료 사진의 밝은 라벨(위 80.0 nm, 아래 123.4 nm)은 둘 다 Excel 숫자로 남음."""
        rng = np.random.default_rng(7)
        pixels = np.clip(28 + rng.normal(0, 6, (600, 1000, 1)), 0, 255).astype(np.uint8).repeat(3, axis=2)
        image = Image.fromarray(pixels)
        draw = ImageDraw.Draw(image)
        draw.text((420, 80), "80.0 nm", font=test_font(22), fill=(235, 235, 235))
        draw.text((420, 560), "123.4 nm", font=test_font(22), fill=(235, 235, 235))
        result, numbers, (before, after, read) = self.saved(image, "dark_sample")
        self.assertEqual(numbers, [80.0, 123.4], self.report(result))
        self.assertTrue(all(d.included for d in result.detections if d.value_text), self.report(result))
        self.assertFalse(any("정보 바" in d.note for d in result.detections), self.report(result))
        self.assertEqual((before, after), (read, read))                    # the original is untouched

    def test_t2_real_info_bar_in_the_saved_excel(self):
        """T2 (Excel): 실제 검정 정보 바의 흰 글씨는 Excel 숫자에서 빠지고, 바 위 측정값은 남고, 바에 걸친 라벨은 검토로 남음."""
        image = Image.new("RGB", (1000, 600), (85, 85, 85))
        draw = ImageDraw.Draw(image)
        draw.text((410, 207), "123.4 nm", font=test_font(22), fill=(235, 235, 235))
        draw.rectangle((0, 552, 999, 599), fill=(0, 0, 0))
        draw.text((40, 562), "500 nm", font=test_font(22), fill=(255, 255, 255))
        draw.text((620, 562), "2026/12/10 15:44", font=test_font(22), fill=(255, 255, 255))
        draw.text((760, 540), "67.8 nm", font=test_font(22), fill=(255, 255, 255))      # half on the bar
        result, numbers, (before, after, read) = self.saved(image, "info_bar_excel")
        self.assertIn(123.4, numbers, self.report(result))
        self.assertNotIn(500, numbers, self.report(result))
        straddle = [d for d in result.detections if (d.value_text, d.unit) == ("67.8", "nm")]
        self.assertTrue(straddle, self.report(result))
        self.assertTrue(all(d.review_required and "하단 정보 바와 겹침" in d.note for d in straddle), self.report(result))
        self.assertEqual((before, after), (read, read))

    def test_t3_lines_are_never_read_as_values(self):
        """T3: 초록 세로 측정바(200×3)와 3점 꺾인 각도선은 값이 아님, 따로 쓴 45.6 nm만 포함."""
        image = Image.new("RGB", (1000, 600), (85, 85, 85))
        draw = ImageDraw.Draw(image)
        green = (20, 240, 20)
        draw.rectangle((150, 150, 152, 349), fill=green)                 # vertical bar 3 px × 200 px
        draw.line([(420, 420), (520, 300), (640, 430)], fill=green, width=3)   # an angle's three points
        draw.text((700, 120), "45.6 nm", font=test_font(22), fill=(235, 235, 235))
        result = self.scan(image, "lines")
        included = [(d.value_text, d.unit) for d in result.included_detections]
        self.assertEqual(included, [("45.6", "nm")], self.report(result))
        for d in result.detections:
            if (d.value_text, d.unit) != ("45.6", "nm"):
                self.assertFalse(d.included, self.report(result))

    def left_edge_image(self):
        from PIL import ImageFilter
        image = Image.new("RGB", (1000, 600), (150, 150, 150))
        ImageDraw.Draw(image).text((0, 300), "123.4 nm", font=test_font(16), fill=(172, 172, 172))
        return image.filter(ImageFilter.GaussianBlur(0.8))

    def test_t6_left_edge_value_keeps_its_first_digit(self):
        """T6: x=0에 붙은 저대비·흐린 123.4 nm이 23.4 nm로 잘리지 않음 (OCR 도구와 그룹 비교 모두)."""
        result = self.scan(self.left_edge_image(), "left_edge")
        found = [(d.value_text, d.unit) for d in result.included_detections]
        self.assertIn(("123.4", "nm"), found, self.report(result))
        self.assertNotIn(("23.4", "nm"), found, self.report(result))
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "comparison"))
        import group_compare
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "left_edge.png"
            self.left_edge_image().save(path)
            read = group_compare.scan(path, self.engine)
        values = [(d["text"], d["unit"]) for d in read["detections"] if d["included"]]
        self.assertIn(("123.4", "nm"), values, read)
        self.assertNotIn(("23.4", "nm"), values, read)

    def test_t6_leading_digit_conflict_is_never_settled_quietly(self):
        """T6: 같은 자리·같은 단위에서 앞자리만 다른 두 판독(23.4 / 123.4)은 어느 순서로 와도 긴 쪽을 보이고 확인 필요."""
        for first, second in (("23.4", "123.4"), ("123.4", "23.4")):
            with self.subTest(first=first):
                result = ImageScanResult(Path("edge.png"), "1", 1, 1000, 600)
                boxes = {"23.4": Box(9, 300, 60, 18), "123.4": Box(0, 300, 69, 18)}
                _merge_full_image_attempts(result, [(boxes[v], OCRAttempt(v + " nm", .95, "contrast", v, "nm"))
                                                    for v in (first, second)])
                self.assertEqual(len(result.detections), 1)
                d = result.detections[0]
                self.assertEqual((d.value_text, d.unit), ("123.4", "nm"))
                self.assertTrue(d.review_required)
                self.assertIn("앞자리 불일치 — 확인 필요", d.note)

    def test_t6_shifted_grid_puts_every_tile_edge_inside_another_tile(self):
        """T6: 두 번째 타일 격자(약 side/2 이동) — 첫 격자의 안쪽 경계는 모두 다른 타일의 안쪽(그림을 자르는 타일 경계에서 side/4 이상)에 들어감."""
        from measurement_ocr_v2 import detection_tiles
        for width, height, side in ((1000, 600, 640), (2000, 1500, 640), (2000, 1500, 480)):
            tiles = detection_tiles(width, height, side)
            first = search_tiles(width, height, side=side)
            self.assertTrue(set((t.x, t.y, t.w, t.h) for t in first) <= set((t.x, t.y, t.w, t.h) for t in tiles))
            edges = {t.x for t in first if t.x > 0} | {t.x2 for t in first if t.x2 < width}
            for x in edges:
                # well inside a tile: at least side/4 from any tile border that cuts the picture (the picture's own
                # border cuts nothing)
                self.assertTrue(any((t.x == 0 or t.x + side // 4 <= x) and (t.x2 == width or x <= t.x2 - side // 4)
                                    for t in tiles), (width, side, x))
