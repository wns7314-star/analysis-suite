"""회사 PC 테스트 후기(2026-12-14) 버그 수정 — 실패 재현 검사. 합성 자료만 씀."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "modules" / "ocr", ROOT / "modules" / "comparison", ROOT / "modules" / "ocr" / "tests",
          ROOT / "modules" / "eds", ROOT / "modules" / "eds" / "tests"):
    if str(p) not in sys.path:
        sys.path.append(str(p))

# 2(a)(b) EDS 저장 위치·이력 — the EDS module's own checks, run here as well (selfcheck · mutations)
from test_save_and_history import SaveWhere, HistoryOpens  # noqa: E402,F401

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

    def test_a_new_point_still_opens_its_own_column(self):
        """열 미배정은 근거가 약할 때만: 기준 이미지에 없는 네 번째 높이(같은 종류의 빈 열 없음)는 새 열 ‘높이 4’에 그대로
        들어감 — 버려지지 않음."""
        from measurement_ocr_v2 import export_excel
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            a = result(picture(d / "A.png", 40), [(101, "nm", 500, 200), (202, "nm", 500, 400), (303, "nm", 500, 600)])
            b = result(picture(d / "B.png", 60), [(101, "nm", 500, 200), (202, "nm", 500, 400), (303, "nm", 500, 600),
                                                  (404, "nm", 500, 850)])
            export_excel([a, b], d / "측정.xlsx")
            heads, rows, states = sheet_rows(d / "측정.xlsx")
            heights = [h for h in heads if h and h.startswith("높이")]
            self.assertEqual(heights, ["높이 1 (nm)", "높이 2 (nm)", "높이 3 (nm)", "높이 4 (nm)"], heads)
            self.assertEqual([rows["B.png"][h] for h in heights], [101, 202, 303, 404])
            self.assertEqual([rows["A.png"][h] for h in heights], [101, 202, 303, None])

    def test_moved_readings_wait_for_a_check_in_the_case_report(self):
        """함께 이동한 치수(확실한 이동, 근거 2점)는 제 열에 들어가되 ‘확인 필요’ — 통합 보고서는 그 값을 승인값·평균으로
        쓰지 않고 ‘재확인 필요’로 표시."""
        from measurement_ocr_v2 import export_excel
        from openpyxl import load_workbook
        from suite import case_results as cr
        from suite.core import Project
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            case = Project.create(d, "이동")
            shots = [picture(d / f"단면_{i}.png", 40 + 20 * i) for i in range(3)]
            case.add_inputs(shots)
            rs = [result(shots[0], [(101, "nm", 300, 300), (202, "nm", 600, 300)]),
                  result(shots[1], [(103, "nm", 301, 301), (204, "nm", 601, 299)]),
                  result(shots[2], [(150, "nm", 500, 500), (250, "nm", 800, 500)])]     # both moved by (+200, +200)
            export_excel(rs, case.output_dir("ocr") / "측정값.xlsx")
            heads, rows, states = sheet_rows(case.output_dir("ocr") / "측정값.xlsx")
            first, second = [h for h in heads if h and h.startswith("높이")]
            self.assertEqual((rows["단면_2.png"][first], rows["단면_2.png"][second]), (150, 250))   # its own columns
            sheet = load_workbook(cr.build_report(case), data_only=True)["측정값 (OCR)"]
            table = list(sheet.iter_rows(min_row=3, values_only=True))
            moved = next(r for r in table if r[1] == "단면_2.png")
            average = next(r for r in table if r[1] == "평균")
            self.assertFalse(any(isinstance(v, (int, float)) for v in moved[2:4]), moved)
            self.assertTrue(any(cr.RECHECK in str(v) for v in moved[2:4]), moved)
            self.assertEqual((average[2], average[3]), (102, 203), average)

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


    def test_main_sheet_shows_unassigned_values_in_the_same_row(self):
        """보완 ①-1: 열 미배정 값이 주 시트 같은 행 ‘열 미배정 값’ 열에 보이고, ‘열 배정 검토’ 시트(두 번째)에 한 줄씩 남음.
        (수정 전: 주 시트 B 행은 빈칸뿐이라 행 단위 누락이 안 보임.) 미배정 값이 없으면 열·시트를 만들지 않음."""
        from measurement_ocr_v2 import export_excel
        from openpyxl import load_workbook
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            a = result(picture(d / "A.png", 40), [(101, "nm", 500, 200), (202, "nm", 500, 400), (303, "nm", 500, 600)])
            b = result(picture(d / "B.png", 60), [(101, "nm", 500, 600), (202, "nm", 500, 750), (303, "nm", 500, 900)])
            out = d / "측정.xlsx"
            export_excel([a, b], out)
            heads, rows, states = sheet_rows(out)
            self.assertIn("열 미배정 값", heads)
            self.assertLess(heads.index("높이 3 (nm)"), heads.index("열 미배정 값"))
            cell = rows["B.png"]["열 미배정 값"] or ""
            for v in ("101", "202", "303"):
                self.assertIn(f"{v} nm", cell)
            self.assertIn("3개", cell)
            self.assertIsNone(rows["A.png"]["열 미배정 값"])
            book = load_workbook(out)
            self.assertEqual(book.sheetnames[1], "열 배정 검토", book.sheetnames)
            review = book["열 배정 검토"]
            rheads = [c.value for c in review[1]]
            lines = [dict(zip(rheads, r)) for r in review.iter_rows(min_row=2, values_only=True) if r[0]]
            self.assertEqual(sorted(line["수치"] for line in lines), [101, 202, 303])
            self.assertTrue(all(line["파일명"] == "B.png" and line["행 ID"] == rows["B.png"]["행 ID"]
                                and "확인 필요" in (line["사유"] or "") for line in lines), lines)
            # nothing unassigned → the old layout, no extra column or sheet
            c = result(picture(d / "C.png", 80), [(101, "nm", 500, 200), (202, "nm", 500, 400), (303, "nm", 500, 600)])
            export_excel([a, c], d / "깨끗.xlsx")
            heads2, _rows, _states = sheet_rows(d / "깨끗.xlsx")
            self.assertNotIn("열 미배정 값", heads2)
            self.assertNotIn("열 배정 검토", load_workbook(d / "깨끗.xlsx").sheetnames)

    def test_unmoved_points_win_over_a_shifted_rival(self):
        """보완 ①-1 (0,0) rival 예외: 값 하나가 빠진 이미지(높이 두 개가 제자리에 정확히 있음)는 한 칸 이동한 다른 배정이
        같이 맞아도 제자리 높이 1·2에 들어감. (수정 전: ‘위치 매칭이 둘 이상’으로 둘 다 열 미배정 → 행이 비어 보임.)
        제자리에서도 둘로 갈리는 배정(이동 없이 겹치는 열)은 여전히 확인 요청."""
        from measurement_ocr_v2 import export_excel
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            a = result(picture(d / "A.png", 40), [(101, "nm", 500, 200), (202, "nm", 500, 400), (303, "nm", 500, 600)])
            b = result(picture(d / "B.png", 60), [(101, "nm", 500, 200), (202, "nm", 500, 400)])
            export_excel([a, b], d / "측정.xlsx")
            heads, rows, states = sheet_rows(d / "측정.xlsx")
            heights = [h for h in heads if h and h.startswith("높이")]
            self.assertEqual([rows["B.png"][h] for h in heights], [101, 202, None], heads)
            b_states = [st for st in states if st["행 ID"] == rows["B.png"]["행 ID"]]
            self.assertTrue(all(st["상태"] == "승인" for st in b_states), b_states)

    def test_user_confirmed_column_is_kept(self):
        """보완 ①-1 사용자 확정 배정 고정: 검토 화면에서 사용자가 열을 정해 확인한 값은 저장 때 다시 미배정·다른 열로 바뀌지
        않음 — 화면의 [수정] 창 ‘Excel 열’에서 고른 열로 저장. (수정 전: 저장할 때마다 자동 배정이 다시 돌아 미배정으로 돌아감)"""
        import tkinter as tk
        import display_measurement_automator_v2 as ui
        from measurement_ocr_v2 import export_excel, excel_columns, UNASSIGNED
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            a = result(picture(d / "A.png", 40), [(101, "nm", 500, 200), (202, "nm", 500, 400), (303, "nm", 500, 600)])
            b = result(picture(d / "B.png", 60), [(101, "nm", 500, 600), (202, "nm", 500, 750), (303, "nm", 500, 900)])
            self.assertEqual([excel_columns([a, b])[(1, j)] for j in range(3)], [UNASSIGNED] * 3)
            root = tk.Tk()
            root.withdraw()
            real = ui.MeasurementEditDialog
            try:
                app = ui.ReviewDialog.__new__(ui.ReviewDialog)
                for name in ("_apply_group_order", "_refresh_detection_tree", "_refresh_image_tree", "_draw_preview",
                             "_update_summary"):
                    setattr(app, name, lambda *a, **k: None)
                app.window, app.results, app.template = root, [a, b], None
                app.current_result_index = 1
                for j, label in enumerate(["높이 1", "높이 2", "높이 3"]):
                    app.current_detection_index = j
                    seen = {}

                    class Dialog:
                        def __init__(self, parent, **kw):
                            seen.update(kw)
                            self.result = (kw["point_name"], kw["value"], kw["unit"])
                            self.column = label

                    ui.MeasurementEditDialog = Dialog
                    app._edit_detection()
                    self.assertIn(label, seen["columns"])          # the column choice offered in the edit window
                self.assertEqual([excel_columns([a, b])[(1, j)] for j in range(3)], ["높이 1", "높이 2", "높이 3"])
                export_excel([a, b], d / "측정.xlsx")
                export_excel([a, b], d / "측정2.xlsx")                       # saved again: still the user's columns
                heads, rows, states = sheet_rows(d / "측정2.xlsx")
                self.assertEqual([rows["B.png"][h] for h in ("높이 1 (nm)", "높이 2 (nm)", "높이 3 (nm)")], [101, 202, 303])
                self.assertNotIn("열 미배정 값", heads)
                self.assertTrue(all(st["상태"] == "승인" for st in states), states)
            finally:
                ui.MeasurementEditDialog = real
                root.destroy()


    def test_a_confirmed_column_stays_with_its_meaning_when_another_image_is_left_out(self):
        """다츠 블로커 (8f38431): A/C/B 순서 — A 높이 1=101·높이 2=202, C 222·111(검출 순서 반대), B 123(높이 1 자리).
        검토 화면 [수정]으로 B를 ‘높이 1’로 확정 → A 제외 → 저장·재개봉 → 통합 보고서. 확정값은 C의 202 자리 값(222)과 같은 열에
        들어가면 안 됨: 같은 자리 열에 그대로 있거나, 열 이름이 바뀌었으면 미배정·재확인. A를 다시 넣거나 순서를 바꿔도 같음.
        (수정 전: 확정을 매번 다시 매기는 번호 E1로 보관 → A를 빼면 C의 다른 자리 열을 따라가 222와 같은 열에 ‘승인’으로 저장)"""
        import tkinter as tk
        import display_measurement_automator_v2 as ui
        from measurement_ocr_v2 import export_excel, UNASSIGNED
        from openpyxl import load_workbook
        from suite import case_results as cr
        from suite.core import Project
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            case = Project.create(d, "확정 열")
            shots = [picture(d / f"{n}.png", 40 + 10 * i) for i, n in enumerate("ACB")]
            case.add_inputs(shots)
            a = result(shots[0], [(101, "nm", 500, 200), (202, "nm", 500, 400)])
            c = result(shots[1], [(222, "nm", 500, 400), (111, "nm", 500, 200)])
            b = result(shots[2], [(123, "nm", 500, 200)])
            root = tk.Tk()
            root.withdraw()
            real = ui.MeasurementEditDialog
            try:
                app = ui.ReviewDialog.__new__(ui.ReviewDialog)
                for name in ("_apply_group_order", "_refresh_detection_tree", "_refresh_image_tree", "_draw_preview",
                             "_update_summary"):
                    setattr(app, name, lambda *x, **k: None)
                app.window, app.results, app.template = root, [a, c, b], None
                app.current_result_index, app.current_detection_index = 2, 0

                class Dialog:
                    def __init__(self, parent, **kw):
                        self.result = (kw["point_name"], kw["value"], kw["unit"])
                        self.column = "높이 1"

                ui.MeasurementEditDialog = Dialog
                app._edit_detection()
            finally:
                ui.MeasurementEditDialog = real
                root.destroy()

            def saved(results, name):
                out = case.output_dir("ocr") / name
                export_excel(results, out)
                heads, rows, states = sheet_rows(out)
                return heads, rows, {st["수치"]: st for st in states}

            def column_of(rows, file, value):
                return next((h for h, v in rows[file].items() if v == value and h and "(nm)" in h), None)

            # A included: B sits with A's 101 in 높이 1, approved
            heads, rows, by_value = saved([a, c, b], "포함.xlsx")
            self.assertEqual(column_of(rows, "B.png", 123), column_of(rows, "A.png", 101))
            self.assertEqual(by_value[123]["상태"], "승인")
            for label, results in (("A 제외", [a, c, b]), ("순서 바꿈", [c, a, b])):
                a.selected = label != "A 제외"
                heads, rows, by_value = saved(results, f"{label}.xlsx")
                where = column_of(rows, "B.png", 123)
                self.assertNotEqual(where, column_of(rows, "C.png", 222), label)          # never with the other place's value
                if where is None:                                                      # or: asked to check again
                    self.assertIn("123", rows["B.png"][UNASSIGNED] or "", label)
                    self.assertNotEqual(by_value[123]["상태"], "승인", label)
                else:
                    self.assertEqual(where, column_of(rows, "C.png", 111), label)
            # A put back (same session, same readings): B is back with A's 101 and approved — a save decides afresh
            a.selected = True
            heads, rows, by_value = saved([a, c, b], "다시 포함.xlsx")
            self.assertEqual(column_of(rows, "B.png", 123), column_of(rows, "A.png", 101))
            self.assertEqual(by_value[123]["상태"], "승인")
            self.assertNotIn(UNASSIGNED, by_value[123]["사유"] or "")
            # the integrated report never averages 123 with 222
            a.selected = False
            export_excel([a, c, b], case.output_dir("ocr") / "측정값.xlsx")
            sheet = load_workbook(cr.build_report(case), data_only=True)["측정값 (OCR)"]
            table = list(sheet.iter_rows(min_row=1, values_only=True))
            head = next(r for r in table if r and r[1] == "파일명") if any(r and r[1] == "파일명" for r in table) else table[1]
            average = next(r for r in table if r and r[1] == "평균")
            averages = sorted(v for v in average[2:] if isinstance(v, (int, float)))
            self.assertNotIn(172.5, averages)
            self.assertEqual(averages, [111, 222], (head, average))


class ReviewUX(unittest.TestCase):
    """피클 UX 재검증(2026-12-15, 05646c1) 보완 — 측정값 자동 읽기 검토 화면·저장. 처음 쓰는 사람 기준."""

    def t1(self, d):
        a = result(picture(d / "A.png", 40), [(101, "nm", 500, 200), (202, "nm", 500, 400), (303, "nm", 500, 600)])
        b = result(picture(d / "B.png", 60), [(101, "nm", 500, 600), (202, "nm", 500, 750), (303, "nm", 500, 900)])
        return a, b

    def review(self, root, results):
        import tkinter as tk
        import display_measurement_automator_v2 as ui
        app = ui.ReviewDialog.__new__(ui.ReviewDialog)
        app.window, app.results, app.template, app.group_order = root, results, None, ["length"]
        app.summary_var = tk.StringVar(root)
        app.current_result_index, app.current_detection_index = 1, None
        return app

    def test_excel_column_is_wide_enough_for_its_longest_text(self):
        """‘Excel 열’ 칸이 ‘열 미배정 값’을 자르지 않음 (수정 전: 110 px라 ‘열 미…’로 잘림)."""
        import tkinter as tk
        import tkinter.font as tkfont
        import display_measurement_automator_v2 as ui
        from measurement_ocr_v2 import UNASSIGNED
        root = tk.Tk()
        root.withdraw()
        try:
            for size in (10, 14, 22):          # the list's font, also enlarged (DPI scaling, larger system font)
                font = tkfont.Font(root, family="TkDefaultFont", size=size)
                self.assertGreaterEqual(ui.excel_column_width(font), font.measure(UNASSIGNED) + 24, size)
            self.assertGreaterEqual(ui.DETECTION_WIDTHS["excel"], 150)
        finally:
            root.destroy()

    def test_summary_and_image_list_count_unassigned_values(self):
        """요약에 ‘열 미배정 N개’, 확인 필요에도 포함, 이미지 목록 상태도 ‘열 미배정’ — 수정 전: ‘확인 필요 0개’·‘정상’."""
        import tkinter as tk
        with tempfile.TemporaryDirectory() as d:
            a, b = self.t1(Path(d))
            root = tk.Tk()
            root.withdraw()
            try:
                app = self.review(root, [a, b])
                app._update_summary()
                text = app.summary_var.get()
                self.assertIn("열 미배정 3개", text)
                self.assertIn("확인 필요 3개", text)
                self.assertEqual(app._image_state(0), a.status)
                self.assertEqual(app._image_state(1), "열 미배정 3개")
            finally:
                root.destroy()

    def test_saving_with_only_unassigned_values_asks_first(self):
        """미배정 값만 있어도 저장 전에 묻고, 문구에 ‘열 미배정 3개’ — 수정 전: 묻지 않고 바로 저장 창."""
        import display_measurement_automator_v2 as ui
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            a, b = self.t1(Path(d))
            app = ui.MeasurementAutomatorApp.__new__(ui.MeasurementAutomatorApp)
            app.results, app.template, app.root, app.output_dir = [a, b], None, None, d
            app.excel_image_cell = lambda: None
            reviewed = []
            app._review = lambda: reviewed.append(1)
            with mock.patch.object(ui.messagebox, "askyesno", return_value=False) as ask, \
                    mock.patch.object(ui.filedialog, "asksaveasfilename", return_value="") as save, \
                    mock.patch.object(ui.messagebox, "showerror"):
                app._export()
            self.assertEqual(ask.call_count, 1)
            self.assertIn("열 미배정 3개", ask.call_args[0][1])
            save.assert_not_called()
            self.assertEqual(reviewed, [1])

    def test_a_value_can_be_sent_to_a_new_column(self):
        """[수정] 창 ‘Excel 열’에 ‘새 열로 보내기’: 고른 값은 새 열(높이 4·5·6)에 그대로 저장 — 수정 전: 그런 선택이 없어
        같은 종류의 빈 열이 남으면 미배정에서 벗어날 수 없음."""
        from measurement_ocr_v2 import export_excel, column_choices, NEW_COLUMN
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            a, b = self.t1(d)
            choices, current = column_choices([a, b], None, 1, 0)
            self.assertIn(NEW_COLUMN, [label for _key, label in choices])
            for det in b.detections:
                det.user_column = NEW_COLUMN
            export_excel([a, b], d / "측정.xlsx")
            heads, rows, states = sheet_rows(d / "측정.xlsx")
            heights = [h for h in heads if h and h.startswith("높이")]
            self.assertEqual(len(heights), 6, heads)
            self.assertEqual([rows["B.png"][h] for h in heights], [None, None, None, 101, 202, 303])
            self.assertEqual([rows["A.png"][h] for h in heights], [101, 202, 303, None, None, None])
            self.assertNotIn("열 미배정 값", heads)



def faint_point_image(path, values, size, dot, shade, quality):
    """Gray picture with ‘Hn = value unit’ lines whose decimal point is a faint 1–2 px dot (JPEG): the way the
    company pictures lose it.  Synthetic only."""
    from PIL import ImageDraw
    from benchmark_regressions import test_font
    image = Image.new("RGB", (1000, 600), (60, 60, 60))
    draw = ImageDraw.Draw(image)
    font = test_font(size)
    for k, (value, unit) in enumerate(values):
        x, y = 80 + 450 * (k % 2), 60 + 160 * (k // 2)
        for text in (f"H{k + 1} = ", value.split(".")[0]):
            draw.text((x, y), text, font=font, fill=(240, 240, 240))
            x += draw.textlength(text, font=font)
        base = y + font.getmetrics()[0]
        draw.rectangle((x + 1, base - dot, x + dot, base - 1), fill=(shade, shade, shade))
        draw.text((x + dot + 2, y), value.split(".")[1] + " " + unit, font=font, fill=(240, 240, 240))
    image.save(path, quality=quality)
    return path


class DecimalPoint(unittest.TestCase):
    """3(a) 비교·판단 OCR 소수점 누락: 자동 보정 없이, 빠졌을 수 있는 값은 모두 확인 요청."""

    def test_split_digits_are_kept_as_read_with_their_trace(self):
        """‘2 494 µm’: 수정 전에는 판독을 통째로 버림. 수정 후: 읽은 그대로(2494) 남기고 흔적 ‘2 494’를 붙임 — 소수점을
        추측해 넣지 않음."""
        from measurement_ocr_v2 import parse_measurement_items
        items = parse_measurement_items("H1 = 2 494 µm")
        self.assertEqual([(p.point_name, p.value_text, p.unit, p.trace) for p in items], [("H1", "2494", "µm", "2 494")])
        self.assertEqual([(p.value_text, p.trace) for p in parse_measurement_items("H1 = 2.494 µm")], [("2.494", "")])

    def test_per_image_checks_ask_and_never_correct(self):
        from measurement_ocr_v2 import (MeasurementDetection, ImageScanResult, Box, OCRAttempt, decimal_checks)

        def det(i, value, unit, alts=(), trace=""):
            d = MeasurementDetection(f"d{i}", Box(100, 100 + 60 * i, 120, 20), 1000, 600, order=i, value_text=value,
                                     unit=unit, confidence=.99)
            d.alternatives = [OCRAttempt(f"{value} {unit}", .9, "full", value, unit, trace=trace)] + \
                [OCRAttempt(f"{a} {unit}", .9, "tile", a, unit) for a in alts]
            return d
        r = ImageScanResult(Path("x.png"), "x", 1, 1000, 600, detections=[
            det(1, "2494", "µm", trace="2 494"), det(2, "3456", "nm", alts=("345.6",)),
            det(3, "107", "µm"), det(4, "0.835", "µm"), det(5, "300", "nm"), det(6, "210.5", "nm")])
        decimal_checks(r)
        got = {d.detection_id: (d.value_text, d.review_required) for d in r.detections}
        self.assertEqual(got, {"d1": ("2494", True), "d2": ("3456", True), "d3": ("107", True),
                               "d4": ("0.835", False), "d5": ("300", False), "d6": ("210.5", False)})
        notes = {d.detection_id: d.note for d in r.detections}
        self.assertIn("‘2 494’", notes["d1"])
        self.assertIn("345.6 / 3456", notes["d2"])
        self.assertIn("소수점이 빠졌을 수 있음", notes["d3"])
        # Windows CI 49283875207 (흐린 1 px 점 + JPEG): 2494 · 107 · 321 µm 는 점 없이 읽혔고 0.835 µm 만 다른 판독(835)과
        # 엇갈림 — 점이 보인 그 판독을 근거로 같은 단위의 세 값도 확인 요청 (수정 전: 셋 다 경고 없음)
        r = ImageScanResult(Path("w.png"), "w", 1, 1000, 600, detections=[
            det(1, "2494", "µm"), det(2, "835", "µm", alts=("0.835",)), det(3, "107", "µm"), det(4, "321", "µm"),
            det(5, "125", "nm"), det(6, "345.6", "nm")])
        decimal_checks(r)
        self.assertEqual({d.detection_id: d.review_required for d in r.detections},
                         {"d1": True, "d2": True, "d3": True, "d4": True, "d5": False, "d6": False})

    def test_comparison_asks_when_another_image_has_the_point(self):
        """비교 도구 확인 단계: 정상 2.494 µm · 불량 2494 µm(같은 항목) → 불량 값은 소수점 확인 전까지 쓰지 않음."""
        sys.path.insert(0, str(ROOT / "checks"))
        import group_compare as gc
        from test_comparison import entry
        with tempfile.TemporaryDirectory() as t:
            es = [entry("normal", "N1.png", [(2.494, "µm", 300, 200)], t),
                  entry("normal", "N2.png", [(2.51, "µm", 301, 201)], t),
                  entry("defect", "D1.png", [(2494, "µm", 300, 200)], t)]
            items, values, _ = gc.align(es, 0)
            key = items[0]["key"]
            self.assertTrue(values[2][key]["review"], values[2])
            v, why = gc.usable_value(values, {}, 2, items[0], es[2])
            self.assertIn("소수점 자리만 다름", why)
            self.assertFalse(values[0][key]["review"] or values[1][key]["review"])

    def test_comparison_check_step_counts_decimal_reasons(self):
        """보완 ①-2: 비교 도구 확인 바가 소수점 사유도 ‘확인 필요 n건’으로 세고, [값 확인]으로 그 값으로 가며,
        확인 창에 실제 사유(소수점 자리)를 보여 줌. (수정 전: 소수점 사유는 세지 않아 바가 안 뜸)"""
        import tkinter as tk
        import group_compare as gc
        import group_panel
        from suite.core import Project
        sys.path.insert(0, str(ROOT / "checks"))
        from test_comparison import entry
        with tempfile.TemporaryDirectory() as t:
            project = Project.create(Path(t) / "case", "소수점")
            root = tk.Tk()
            root.geometry("1320x850")
            try:
                frame = tk.Frame(root)
                frame.pack(fill="both", expand=True)
                g = group_panel.GroupPanel(frame, project)
                g.state["entries"] = [entry("normal", "N1.png", [(2.494, "µm", 300, 200)], t),
                                      entry("normal", "N2.png", [(2.51, "µm", 301, 201)], t),
                                      entry("defect", "D1.png", [(2494, "µm", 300, 200)], t)]
                g.persist()
                g.refresh()
                root.update()
                self.assertEqual(len(g.unsure_values()), 1)
                text = g.review_text.get()
                self.assertIn("확인 필요 1건", text)
                self.assertIn("소수점", text)
                self.assertTrue(g.review_bar.winfo_ismapped())
                self.assertEqual(g.review_button.cget("text"), "값 확인")
                g.review_button.invoke()
                root.update()
                self.assertEqual(g.value_tree.selection(), ("2",))
                item = g.items[0]
                self.assertIn("소수점", g.review_reason(2, item))
            finally:
                root.destroy()

    def test_not_comparable_because_values_wait_for_a_check_says_so(self):
        """피클 UX: 확인 전 값 때문에 비교가 안 될 때 결론 사유가 ‘같은 순번의 측정값이 없음’이 아니라 ‘확인 전 값 n개’ —
        [값 확인]으로 이어짐. (수정 전: 같은 순번 값이 없다고 잘못 설명)"""
        import group_compare as gc
        sys.path.insert(0, str(ROOT / "checks"))
        from test_comparison import entry
        with tempfile.TemporaryDirectory() as t:
            es = [entry("normal", "N1.png", [(2.494, "µm", 300, 200)], t),
                  entry("defect", "D1.png", [(2494, "µm", 300, 200)], t)]
            for e in es:
                e["detections"][0]["review"] = True
            items, values, _ref = gc.align(es)
            for design in ("unconfirmed", "image"):
                _results, concl = gc.analyze(es, items, values, design=design)
                text = " ".join(str(v) for k, v in concl.items() if isinstance(v, str))
                self.assertNotIn("같은 순번", text, concl)
                self.assertIn("확인 전 값 2개", text, concl)

    def test_item_table_scrolls_sideways_instead_of_being_cut(self):
        """피클 UX: 1320×850 화면에서 ‘측정 항목’ 표 오른쪽(정상·불량 평균, 단위, 뺀 값)이 잘려 보이지 않던 것 — 가로
        스크롤바로 끝까지 볼 수 있음. (수정 전: 가로 스크롤 없음)"""
        import tkinter as tk
        import group_panel
        from suite.core import Project
        with tempfile.TemporaryDirectory() as t:
            project = Project.create(Path(t) / "case", "표")
            root = tk.Tk()
            root.geometry("1320x850")
            try:
                frame = tk.Frame(root)
                frame.pack(fill="both", expand=True)
                g = group_panel.GroupPanel(frame, project)
                root.update()
                self.assertTrue(str(g.item_tree.cget("xscrollcommand")))
                self.assertTrue(g.item_xscroll.winfo_ismapped())
            finally:
                root.destroy()

    def test_large_numbers_are_written_without_exponents(self):
        """피클 UX: µm→nm 환산한 큰 값이 ‘2.49e+06’ 같은 지수로 보이지 않음 — 2494000 그대로(편집 창에서도 다시 읽힘)."""
        import group_compare as gc
        self.assertEqual(gc.num(2494000.0), "2494000")
        self.assertEqual(gc.num(123456.7, 2), "123456.7")
        self.assertEqual(float(gc.num(2494000.0, 6).replace(",", ".")), 2494000.0)
        self.assertEqual(gc.num(0.0004), "0.0004")

    def test_golden_set_no_decimal_lost_without_a_warning(self):
        """골든 세트(합성, 실제 RapidOCR): 흐린 1·2 px 소수점 + JPEG. 측정값 자동 읽기·비교 도구 모두 — 소수점이 빠진
        값이 경고 없이 포함되는 경우 0건, 판독을 통째로 잃는 경우 0건. (수정 전: 이 세트에서 누락 29·무경고 오판 7)"""
        from measurement_ocr_v2 import RapidOCREngine, scan_image, ImageIdentity
        import group_compare as gc
        values = [("2.494", "µm"), ("0.835", "µm"), ("1.07", "µm"), ("12.5", "nm"), ("345.6", "nm"), ("3.21", "µm")]
        engine = RapidOCREngine()
        problems = []
        with tempfile.TemporaryDirectory() as t:
            for size, dot, shade, quality in ((14, 1, 110, 60), (16, 1, 150, 60), (20, 1, 110, 60), (20, 2, 90, 50)):
                path = faint_point_image(Path(t) / f"g{size}_{dot}_{shade}.jpg", values, size, dot, shade, quality)
                read = {d.point_name: d for d in scan_image(ImageIdentity(path, "g", 1), engine).detections}
                compared = gc.scan(path, engine)["detections"]
                for k, (value, unit) in enumerate(values):
                    d = read.get(f"H{k + 1}")
                    if d is None:
                        problems.append(("판독 없음", path.name, value))
                    elif d.value_text != value and d.included and not d.review_required:
                        problems.append(("무경고 오판", path.name, value, d.value_text))
                    c = next((c for c in compared if c["name"] == f"H{k + 1}"), None)
                    if c is not None and c["text"] != value and c["included"] and not c["review"]:
                        problems.append(("비교 도구 무경고 오판", path.name, value, c["text"]))
        self.assertEqual(problems, [])



class GuideWording(unittest.TestCase):
    """③ 도움말(guide.json)이 실제 판정 규칙·실제 결과 문구와 같음: ‘경향’(p 0.05~0.10) 판정은 없고, ‘차이 불명확’은
    범주 비율 비교에서만, 예제의 결론 문구는 도구가 실제로 내는 문구."""

    def guide(self, tool):
        import json
        return json.loads((ROOT / "modules" / tool / "guide.json").read_text("utf-8"))

    def test_comparison_guide_uses_the_real_levels_and_example(self):
        import group_compare as gc
        sys.path.insert(0, str(ROOT / "checks"))
        from test_comparison import entry
        text = json.dumps(self.guide("comparison"), ensure_ascii=False)
        self.assertNotIn("경향", text.replace("‘경향’이라고 판정하지 않습니다", ""))
        self.assertNotIn("유의하나 변화 작음", text)
        for label in ("차이 있음", "실무적으로 동등", "판단 불가", "설계 미확정", "Δ 확인 필요", "판단 보류"):
            self.assertIn(label, text)
        with tempfile.TemporaryDirectory() as t:
            es = [entry("normal", f"N{i}.png", [(cd, "nm", 300, 100), (dp, "nm", 500, 400)], t)
                  for i, (cd, dp) in enumerate([(150.2, 301), (149.6, 299), (150.4, 303)])]
            es += [entry("defect", f"D{i}.png", [(cd, "nm", 300, 100), (dp, "nm", 500, 400)], t)
                   for i, (cd, dp) in enumerate([(150.5, 341), (149.9, 339), (150.1, 346)])]
            items, values, _ = gc.align(es, 0)
            names = {items[0]["id"]: "CD", items[1]["id"]: "Depth"}
            _, before = gc.analyze(es, items, values, names, {}, {}, "unconfirmed")
            results, after = gc.analyze(es, items, values, names, {}, {it["id"]: 5.0 for it in items}, "image")
        example = self.guide("comparison")["example"]
        self.assertIn("설계 미확정 — 관찰값만: Depth 정상 평균 301 → 불량 평균 342 nm", before["headline"])
        self.assertIn("설계 미확정 — 관찰값만: Depth 정상 평균 301 → 불량 평균 342 nm", example)
        self.assertIn(after["plain"], example)
        self.assertEqual({r["name"]: gc.LEVEL_LABEL[r["level"]] for r in results}, {"CD": "실무적으로 동등", "Depth": "차이 있음"})

    def test_statistics_guide_lists_the_real_conclusions(self):
        text = json.dumps(self.guide("statistics_tool"), ensure_ascii=False)
        self.assertNotIn("우연으로 보기 어려운", text)
        step = " ".join(self.guide("statistics_tool")["steps"][2])
        self.assertIn("범주 비율을 비교하면 ‘연관 있음 / 차이 불명확’", step)   # 차이 불명확: only there
        for label in ("차이 있음", "실무적으로 동등", "판단 불가", "Δ 확인 필요", "판단 보류"):
            self.assertIn(label, step)
        self.assertIn("판단 보류", self.guide("statistics_tool")["example"])

    def test_reading_guide_says_what_the_plain_reasons_say(self):
        """결론 읽는 법(통계 도구 결과 탭)과 쉬운 이유(plain)가 같은 규칙: 차이 있음은 95% CI 0 미포함 + 90% CI ±Δ 밖."""
        from suite import plain
        guide = plain.READING_GUIDE
        _, why_diff = plain.explain(plain.DIFFERENT, delta=5, unit="nm")
        self.assertIn("0을 포함하지 않고", why_diff)
        self.assertIn("95% CI가 0을 포함하지 않고 90% CI가 ±Δ 밖", guide)
        _, why_unclear = plain.explain(plain.INCONCLUSIVE, delta=5, unit="nm")
        self.assertIn("95% CI)가 0을 포함", why_unclear)
        self.assertIn("95% CI가 0을 포함", guide.split(plain.INCONCLUSIVE + ":")[1].split("·")[0])
        self.assertIn(plain.DELTA_PENDING, guide)
        panel = (ROOT / "modules" / "statistics_tool" / "panel.py").read_text("utf-8")
        self.assertIn("text=READING_GUIDE", panel)          # the tool shows this very text


if __name__ == "__main__":
    unittest.main()
