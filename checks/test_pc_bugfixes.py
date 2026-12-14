"""회사 PC 테스트 후기(2026-12-14) 버그 수정 — 실패 재현 검사. 합성 자료만 씀."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "modules" / "ocr", ROOT / "modules" / "comparison"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from PIL import Image  # noqa: E402


def picture(path, shade):
    Image.new("RGB", (1000, 1000), (shade, shade, shade)).save(path)
    return path


def result(path, points, w=1000, h=1000):
    """points: (value, unit, x, y[, review]) — centre in pixels."""
    from measurement_ocr_v2 import MeasurementDetection, ImageScanResult, Box, file_sha256
    dets = []
    for k, item in enumerate(points, 1):
        value, unit, x, y = item[:4]
        d = MeasurementDetection(f"{path.stem}-{k}", Box(x - 40, y - 10, 80, 20), w, h, order=k,
                                 value_text=str(value), unit=unit, confidence=.99)
        if len(item) > 4 and item[4]:
            d.review_required = True
            d.note = "신뢰도 낮음 · 확인 필요"
        dets.append(d)
    return ImageScanResult(path, path.stem, 1, w, h, detections=dets, source_sha256=file_sha256(path))


def sheet_rows(out):
    from openpyxl import load_workbook
    book = load_workbook(out)
    sheet = book["측정 데이터"]
    heads = [c.value for c in sheet[1]]
    rows = {r[heads.index("파일명")]: dict(zip(heads, r)) for r in sheet.iter_rows(min_row=2, values_only=True)
            if r[0] != "평균" and r[heads.index("파일명")]}
    states = book["판독 상태"]
    return heads, rows, [dict(zip([c.value for c in states[1]], r)) for r in states.iter_rows(min_row=2, values_only=True)]


class ExcelColumns(unittest.TestCase):
    """1(a) 측정값 자동 읽기 → Excel: 근거가 약한 열 배정은 값 칸에 경고 없이 들어가지 않음."""

    def test_t1_heights_never_slide_to_new_columns(self):
        """T1: 기준 이미지 높이 1·2·3(101/202/303 nm). 다른 이미지는 같은 세 값이 간격이 달라 하나만 제자리와 겹침
        → 수정 전: 높이 3·4·5열로 밀려 들어가고 높이 1·2는 빈칸(경고 없음). 수정 후: 새 열을 열지 않고, 세 값은 열 미배정
        값으로 분리(검토, 평균 제외) — 높이 열에 경고 없이 들어가는 값 없음."""
        from measurement_ocr_v2 import export_excel
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            a = result(picture(d / "A.png", 40), [(101, "nm", 500, 200), (202, "nm", 500, 400), (303, "nm", 500, 600)])
            b = result(picture(d / "B.png", 60), [(101, "nm", 500, 600), (202, "nm", 500, 750), (303, "nm", 500, 900)])
            out = d / "측정.xlsx"
            export_excel([a, b], out)
            heads, rows, states = sheet_rows(out)
            heights = [h for h in heads if h and h.startswith("높이")]
            self.assertEqual(heights, ["높이 1 (nm)", "높이 2 (nm)", "높이 3 (nm)"], heads)
            self.assertEqual([rows["A.png"][h] for h in heights], [101, 202, 303])
            b_cells = [rows["B.png"][h] for h in heights]
            for st in states:
                if st["행 ID"] and st["열 머리글"] and st["수치"] is not None and st["상태"] == "승인":
                    self.assertNotEqual(st["행 ID"], next(r["행 ID"] for r in rows.values() if r["파일명"] == "B.png"),
                                        ("B 값이 승인 상태로 열에 들어감", st))
            self.assertEqual(b_cells, [None, None, None], ("열 미배정 값은 값 칸에 쓰지 않음", b_cells, heads))
            b_states = [st for st in states if st["행 ID"] == rows["B.png"]["행 ID"]]
            self.assertEqual(sorted(st["수치"] for st in b_states), [101, 202, 303])
            self.assertTrue(all(st["상태"] != "승인" and "열 미배정" in (st["사유"] or "") for st in b_states), b_states)

    def test_t2_angles_are_placed_within_their_own_group(self):
        """T2: 높이 3개(하나는 확인 필요)·각도 2개. 다른 이미지에서 각도만 함께 아래로 이동
        → 수정 전: 높이와 같은 한 번의 이동으로 배정해 각도가 2·3열로 밀림. 수정 후: 높이·각도를 그룹별로 배정 —
        각도 1·2열에 제 값(이동했으므로 확인 필요 표시), 높이 1·2·3 제자리."""
        from measurement_ocr_v2 import export_excel
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            hs = [(500, 200), (500, 400), (500, 600)]
            a = result(picture(d / "A.png", 40), [(101, "nm", *hs[0]), (202, "nm", *hs[1]), (303, "nm", *hs[2]),
                                                  (11, "°", 800, 300), (22, "°", 800, 500)])
            b = result(picture(d / "B.png", 60), [(101, "nm", *hs[0]), (202, "nm", *hs[1], True), (303, "nm", *hs[2]),
                                                  (11, "°", 800, 500), (22, "°", 800, 700)])
            out = d / "측정.xlsx"
            export_excel([a, b], out)
            heads, rows, states = sheet_rows(out)
            angles = [h for h in heads if h and h.startswith("각도")]
            heights = [h for h in heads if h and h.startswith("높이")]
            self.assertEqual(angles, ["각도 1 (°)", "각도 2 (°)"], heads)
            self.assertEqual([rows["B.png"][h] for h in heights], [101, 202, 303], heads)
            self.assertEqual([rows["B.png"][h] for h in angles], [11, 22], heads)
            b_angle = [st for st in states if st["행 ID"] == rows["B.png"]["행 ID"] and st["단위"] == "°"]
            self.assertTrue(all(st["상태"] != "승인" for st in b_angle), b_angle)    # moved: shown for a check

    def test_review_screen_shows_the_excel_column(self):
        """검토 화면: 각 값이 Excel 몇 번째 열로 가는지 저장 규칙 그대로 표시 — 열 미배정 값도 그렇게 보임(원본은 그대로)."""
        from measurement_ocr_v2 import excel_columns, UNASSIGNED
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            a = result(picture(d / "A.png", 40), [(101, "nm", 500, 200), (202, "nm", 500, 400), (303, "nm", 500, 600)])
            b = result(picture(d / "B.png", 60), [(101, "nm", 500, 600), (202, "nm", 500, 750), (303, "nm", 500, 900)])
            where = excel_columns([a, b])
            self.assertEqual([where[(0, j)] for j in range(3)], ["높이 1", "높이 2", "높이 3"])
            self.assertEqual([where[(1, j)] for j in range(3)], [UNASSIGNED] * 3)
            self.assertTrue(all(not det.column_key and not det.review_required for det in b.detections))  # untouched


if __name__ == "__main__":
    unittest.main()
