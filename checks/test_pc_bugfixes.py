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
        """함께 이동했지만 모호한 치수(한 값이 옆 열 자리에 그대로 놓임)는 제 열에 들어가되 ‘확인 필요’ — 통합 보고서는 그 값을
        승인값·평균으로 쓰지 않고 ‘재확인 필요’로 표시. (확실한 이동은 #357부터 정상 — SureMove357)"""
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
                  result(shots[2], [(150, "nm", 600, 300), (250, "nm", 900, 300)])]     # both moved by +300: 150 on 202's place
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
            # #284 (2026-12-28): B keeps 높이 1 while A is left out, together with C's 111 at the same place → (111+123)/2
            # (before: B fell back to 열 미배정 and 111 stood alone)
            self.assertEqual(averages, [117, 222], (head, average))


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









class GuideWording(unittest.TestCase):
    """③ 도움말(guide.json)이 실제 판정 규칙·실제 결과 문구와 같음: ‘경향’(p 0.05~0.10) 판정은 없고, ‘차이 불명확’은
    범주 비율 비교에서만, 예제의 결론 문구는 도구가 실제로 내는 문구."""

    def guide(self, tool):
        import json
        return json.loads((ROOT / "modules" / tool / "guide.json").read_text("utf-8"))

    def test_comparison_guide_uses_the_real_levels_and_example(self):
        """도구 재편 단계 1 (2026-12-16)에서 비교 도구는 ‘두 장 겹쳐 비교’ 한 화면이 됨 — 이 검사의 뜻(도움말이 화면에 없는
        판정을 설명하지 않고, 예제가 화면이 실제로 내는 숫자와 같음)은 그대로, 대상만 두 장 비교 화면으로 바꿈."""
        text = json.dumps(self.guide("comparison"), ensure_ascii=False)
        self.assertNotIn("경향", text)
        self.assertNotIn("유의하나 변화 작음", text)
        for label in ("실무적으로 동등", "판단 불가", "설계 미확정", "Δ 확인 필요", "판단 보류", "신뢰구간"):
            self.assertNotIn(label, text)              # the many-image verdicts are no longer on this screen
        example = self.guide("comparison")["example"]
        a, b = 301.0, 342.0
        diff, pct = (b - a), (b - a) / a * 100      # what the pair table shows: f'{diff:+.4g}', f'{pct:+.1f}%'
        self.assertEqual((f"{diff:+.4g}", f"{pct:+.1f}%"), ("+41", "+13.6%"))
        self.assertIn(f"Depth {a:.4g} → {b:.4g} nm ({diff:+.4g} nm, {pct:+.1f}%)", example)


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
        # 단계 8: 이 글을 보여 주던 측정 데이터 분석 화면은 삭제됨 — 옛 기록 설명에 쓰는 plain 규칙만 확인


if __name__ == "__main__":
    unittest.main()


FAR = "위치 확인 필요"


class ColumnBatch149(unittest.TestCase):
    """뮤즈 149-1 (쥬드님 실사용): 열 미배정 값의 Excel 열을 한 장에서 정하면 나머지 이미지의 같은 순서 값에도 한꺼번에 —
    ‘현재 순서를 기준으로 설정’처럼.  수정 전: 이미지마다 값마다 [수정]에서 하나씩 골라야 했음."""

    def three(self, d):
        a = result(picture(d / "A.png", 40), [(101, "nm", 500, 200), (202, "nm", 500, 400), (303, "nm", 500, 600)])
        b = result(picture(d / "B.png", 60), [(111, "nm", 500, 600), (212, "nm", 500, 750), (313, "nm", 500, 900)])
        c = result(picture(d / "C.png", 80), [(121, "nm", 500, 610), (222, "nm", 500, 760), (323, "nm", 500, 910)])
        return [a, b, c]

    def test_fixture_starts_with_every_b_and_c_value_unassigned(self):
        from measurement_ocr_v2 import unassigned_counts
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(unassigned_counts(self.three(Path(d)), None), {1: 3, 2: 3})

    def test_one_value_column_goes_to_the_same_place_in_the_other_images(self):
        """B의 첫 값을 ‘높이 1’로 정하고 한꺼번에 적용 → C의 첫 값도 ‘높이 1’. 나머지 값은 그대로 미배정."""
        from measurement_ocr_v2 import excel_columns, column_choices, apply_column_like, matching_unassigned, UNASSIGNED
        with tempfile.TemporaryDirectory() as d:
            results = self.three(Path(d))
            self.assertEqual(matching_unassigned(results, None, 1, 0), [(2, 0)])
            choices, _ = column_choices(results, None, 1, 0)
            results[1].detections[0].user_column = dict((l, k) for k, l in choices)["높이 1"]
            applied, skipped, unsure = apply_column_like(results, None, 1, [0])
            self.assertEqual((applied, skipped, unsure), ([(2, 0, "높이 1")], 0, 0))
            where = excel_columns(results, None)
            self.assertEqual([where[(i, 0)] for i in range(3)], ["높이 1"] * 3)
            self.assertEqual([where[(2, j)] for j in (1, 2)], [UNASSIGNED] * 2)

    def test_whole_image_columns_set_every_other_image_at_once(self):
        """A(열이 정해진 이미지)의 열 배정을 기준으로 → B·C 미배정 6개가 모두 같은 순서의 열로, Excel에도 그대로."""
        from measurement_ocr_v2 import apply_column_like, unassigned_counts, export_excel
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            results = self.three(d)
            applied, skipped, unsure = apply_column_like(results, None, 0, range(3))
            self.assertEqual((len(applied), skipped, unsure), (6, 0, 0))
            self.assertEqual(unassigned_counts(results, None), {})
            export_excel(results, d / "측정.xlsx")
            heads, rows, _ = sheet_rows(d / "측정.xlsx")
            heights = [h for h in heads if h and h.startswith("높이")]
            self.assertEqual(len(heights), 3, heads)
            for name, values in (("A.png", [101, 202, 303]), ("B.png", [111, 212, 313]), ("C.png", [121, 222, 323])):
                self.assertEqual([rows[name][h] for h in heights], values, name)

    def test_placed_values_and_left_out_images_are_not_touched(self):
        """이미 열이 있는 값·사용 안 함 이미지·사용 안 함 값은 바꾸지 않음. 사용 안 함 값은 자리를 지켜 다음 값이 그 열로
        밀려 올라가지 않음 (Dot #155: 수정 전 B의 3번째 값 313이 ‘높이 2’로 확정 저장)."""
        from measurement_ocr_v2 import apply_column_like, excel_columns
        with tempfile.TemporaryDirectory() as d:
            results = self.three(Path(d))
            results[2].selected = False
            results[1].detections[1].included = False
            applied, _, unsure = apply_column_like(results, None, 0, range(3))
            self.assertEqual(sorted(applied), [(1, 0, "높이 1"), (1, 2, "높이 3")])
            self.assertEqual(unsure, 0)
            self.assertEqual(results[1].detections[1].user_column, "")
            self.assertTrue(all(not d_.user_column for d_ in results[2].detections))
            self.assertTrue(all(not d_.user_column for d_ in results[0].detections))
            where = excel_columns(results, None)
            self.assertEqual((where[(1, 0)], where[(1, 1)], where[(1, 2)]), ("높이 1", "", "높이 3"))

    def saved(self, d, results):
        """Excel로 저장 후 다시 열어: ({파일명: [높이 1·2·3 칸]}, [평균 행의 높이 1·2·3 칸]).  평균 칸: 열 자리가 기준과
        멀리 떨어진 값(이 사례의 B·C — 그래서 처음에 열 미배정)이 있는 열은 기존 규칙대로 ‘위치 확인 필요’로 평균을 내지
        않음 — 높이 2는 B가 비어 A 값만이라 평균이 나옴."""
        from measurement_ocr_v2 import export_excel
        from openpyxl import load_workbook
        out = d / "측정.xlsx"
        export_excel(results, out)
        heads, rows, _ = sheet_rows(out)
        heights = [h for h in heads if h and h.startswith("높이")]
        self.assertEqual(heights, ["높이 1 (nm)", "높이 2 (nm)", "높이 3 (nm)"], heads)
        sheet = load_workbook(out, data_only=True)["측정 데이터"]   # the average formulas' saved values
        average = next(r for r in sheet.iter_rows(min_row=2, values_only=True) if r[0] == "평균")
        return ({name: [row[h] for h in heights] for name, row in rows.items()},
                [average[heads.index(h)] for h in heights])

    def excluded_b(self, d):
        """Dot #155 재현: A 101/202/303, B 111/212/313 nm (C 없음). B의 212만 사용 안 함."""
        results = self.three(d)[:2]
        results[1].detections[1].included = False
        return results

    def test_dot155_left_out_point_keeps_its_column_empty_in_the_saved_excel(self):
        """함수 진입점: A 열 배정 기준 일괄 지정 → 저장·재개봉 B = [111, 빈칸, 313] (수정 전 [111, 313, 빈칸]),
        평균: 높이 2는 A 하나뿐이라 202 (수정 전: 313이 들어가 평균이 어긋남)."""
        from measurement_ocr_v2 import apply_column_like
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            results = self.excluded_b(d)
            applied, skipped, unsure = apply_column_like(results, None, 0, range(3))
            self.assertEqual((sorted(applied), skipped, unsure), ([(1, 0, "높이 1"), (1, 2, "높이 3")], 0, 0))
            cells, average = self.saved(d, results)
            self.assertEqual(cells["A.png"], [101, 202, 303])
            self.assertEqual(cells["B.png"], [111, None, 313])
            self.assertEqual(average, [FAR, 202, FAR])

    def test_dot155_button_entry_point_same_columns(self):
        """[현재 이미지 열 배정을 기준으로 설정] 진입점도 같은 결과 — 저장 Excel 열·평균까지."""
        import tkinter as tk
        import display_measurement_automator_v2 as ui
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            results = self.excluded_b(d)
            root = tk.Tk()
            root.withdraw()
            try:
                app = self.review(root, results, 0)
                with mock.patch.object(ui.messagebox, "showinfo") as info:
                    app._set_column_template()
                self.assertIn("2개", info.call_args[0][1])
            finally:
                root.destroy()
            cells, average = self.saved(d, results)
            self.assertEqual(cells["B.png"], [111, None, 313])
            self.assertEqual(average, [FAR, 202, FAR])

    def test_dot155_edit_window_entry_point_does_not_fill_the_left_out_place(self):
        """[값 수정] 창 진입점: B를 기준으로, B에서 사용 안 함인 자리(높이 2)는 C에 적용될 때 C의 2번째 값으로만 감.
        반대로 C의 2번째 값에 열을 정해 적용하면 B의 사용 안 함 자리엔 아무것도 안 들어가고 B의 313도 그대로 미배정."""
        import tkinter as tk
        import display_measurement_automator_v2 as ui
        from measurement_ocr_v2 import excel_columns, UNASSIGNED
        from unittest import mock

        class Fake:
            def __init__(self, parent, **kw):
                self.result = (kw["point_name"], kw["value"], kw["unit"])
                self.column, self.apply_all = "높이 2", True
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            results = self.three(d)
            results[1].detections[1].included = False
            root = tk.Tk()
            root.withdraw()
            try:
                app = self.review(root, results, 2)
                app.current_detection_index = 1
                with mock.patch.object(ui, "MeasurementEditDialog", Fake):
                    app._edit_detection()
            finally:
                root.destroy()
            where = excel_columns(results, None)
            self.assertEqual((where[(2, 1)], where[(1, 1)], where[(1, 2)]), ("높이 2", "", UNASSIGNED))
            cells, _ = self.saved(d, results)
            self.assertIsNone(cells["B.png"][1])
            self.assertEqual(cells["C.png"][1], 222)

    def test_dot155_missing_value_cannot_be_matched_and_stays_unassigned(self):
        """누락: B에서 212가 아예 안 읽혀(또는 지워) 같은 종류 값이 2개뿐 → 어느 값이 같은 점인지 알 수 없어 B는 그대로
        미배정(검토·평균 제외), 그 개수를 알림. 개수가 같은 C는 정상 적용."""
        import tkinter as tk
        import display_measurement_automator_v2 as ui
        from measurement_ocr_v2 import excel_columns, unassigned_counts, UNASSIGNED
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            results = self.three(d)
            del results[1].detections[1]
            root = tk.Tk()
            root.withdraw()
            try:
                app = self.review(root, results, 0)
                with mock.patch.object(ui.messagebox, "showinfo") as info:
                    app._set_column_template()
                text = info.call_args[0][1]
            finally:
                root.destroy()
            self.assertEqual(unassigned_counts(results, None), {1: 2})
            self.assertIn("확인할 수 없는 열 미배정 값 2개", text)
            self.assertIn("3개", text)
            where = excel_columns(results, None)
            self.assertEqual([where[(1, j)] for j in range(2)], [UNASSIGNED] * 2)
            cells, average = self.saved(d, results)
            self.assertEqual(cells["B.png"], [None, None, None])
            self.assertEqual(cells["C.png"], [121, 222, 323])
            self.assertEqual(average, [FAR] * 3)

    def test_a_value_that_does_not_land_is_put_back(self):
        """적용 뒤 Excel 규칙으로 다시 확인: 그 열에 못 들어가는 값은 원래대로 되돌리고 건수로 알림."""
        from measurement_ocr_v2 import apply_column_like, excel_columns, UNASSIGNED
        import measurement_ocr_v2 as m
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            results = self.three(Path(d))
            real = m.excel_columns
            calls = []

            def stubborn(rs, t=None):        # C's first value never lands (as if another value took the column)
                out = real(rs, t)
                calls.append(1)
                if len(calls) > 1:
                    out[(2, 0)] = UNASSIGNED
                return out
            with mock.patch.object(m, "excel_columns", stubborn):
                applied, skipped, _ = apply_column_like(results, None, 0, range(3))
            self.assertEqual(skipped, 1)
            self.assertNotIn((2, 0), [(i, j) for i, j, _l in applied])
            self.assertEqual(results[2].detections[0].user_column, "")

    def review(self, root, results, index):
        import tkinter as tk
        import display_measurement_automator_v2 as ui
        app = ui.ReviewDialog.__new__(ui.ReviewDialog)
        app.window, app.results, app.template, app.group_order = root, results, None, ["length"]
        app.summary_var, app.hint_var = tk.StringVar(root), tk.StringVar(root)
        app.current_result_index, app.current_detection_index = index, 0
        for name in ("_refresh_detection_tree", "_refresh_image_tree", "_draw_preview", "_apply_group_order"):
            setattr(app, name, lambda *a, **k: None)
        return app

    def test_edit_window_offers_and_applies_the_batch(self):
        """[값 수정] 창: ‘나머지 이미지의 같은 순서 값에도 적용 (열 미배정 1개)’ 체크 → 적용 시 C 값도 같은 열."""
        import tkinter as tk
        import display_measurement_automator_v2 as ui
        from measurement_ocr_v2 import excel_columns
        from unittest import mock
        seen = {}

        class Fake:
            def __init__(self, parent, **kw):
                seen.update(kw)
                self.result = (kw["point_name"], kw["value"], kw["unit"])
                self.column, self.apply_all = "높이 1", True
        with tempfile.TemporaryDirectory() as d:
            results = self.three(Path(d))
            root = tk.Tk()
            root.withdraw()
            try:
                app = self.review(root, results, 1)
                with mock.patch.object(ui, "MeasurementEditDialog", Fake):
                    app._edit_detection()
                self.assertEqual(seen.get("others"), 1)
                self.assertEqual(excel_columns(results, None)[(2, 0)], "높이 1")
                self.assertIn("1개", app.hint_var.get())
            finally:
                root.destroy()

    def test_edit_window_without_the_check_changes_only_that_value(self):
        import tkinter as tk
        import display_measurement_automator_v2 as ui
        from measurement_ocr_v2 import excel_columns, UNASSIGNED
        from unittest import mock

        class Fake:
            def __init__(self, parent, **kw):
                self.result = (kw["point_name"], kw["value"], kw["unit"])
                self.column, self.apply_all = "높이 1", False
        with tempfile.TemporaryDirectory() as d:
            results = self.three(Path(d))
            root = tk.Tk()
            root.withdraw()
            try:
                app = self.review(root, results, 1)
                with mock.patch.object(ui, "MeasurementEditDialog", Fake):
                    app._edit_detection()
                where = excel_columns(results, None)
                self.assertEqual((where[(1, 0)], where[(2, 0)]), ("높이 1", UNASSIGNED))
            finally:
                root.destroy()

    def test_image_columns_button_sets_the_rest(self):
        """[현재 이미지 열 배정을 기준으로 설정]: A를 보며 누르면 B·C 미배정이 모두 풀리고 알림에 건수."""
        import tkinter as tk
        import display_measurement_automator_v2 as ui
        from measurement_ocr_v2 import unassigned_counts
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            results = self.three(Path(d))
            root = tk.Tk()
            root.withdraw()
            try:
                app = self.review(root, results, 0)
                with mock.patch.object(ui.messagebox, "showinfo") as info:
                    app._set_column_template()
                self.assertEqual(unassigned_counts(results, None), {})
                self.assertIn("6개", info.call_args[0][1])
            finally:
                root.destroy()

    def test_review_screen_has_the_button(self):
        source = (Path(__file__).resolve().parent.parent / "modules/ocr/display_measurement_automator_v2.py").read_text("utf-8")
        self.assertTrue("현재 이미지 열 배정을 기준으로 설정" in source)


class ColumnKept284(unittest.TestCase):
    """작업방 #284 (쥬드님 실사용): 높이 3개 중 ‘높이 3’이 열 미배정이면 높이 3으로 바꿀 수 없고, 높이 3인 값도 확인만 하면
    다시 열 미배정이 됨.  원인: 그 열을 처음 여는 이미지에서 확정하면 아직 없는 열이라며 미배정으로 돌리거나 번호가 바뀜."""

    def shot(self, d, name, ys, x=500):
        return result(picture(d / f"{name}.png", 40), [(100 * (n + 1) + 1, "nm", x, y) for n, y in enumerate(ys)])

    def screen(self, results, steps, template=None):
        """The real review screen.  steps: (image, value, column | None = as shown) for [값 수정] → 적용, or
        (image, value, 'toggle') for [값 사용 전환].  Returns (the reviewed results, what the list showed after each
        step for that value: (Excel 열, 상태), the hint)."""
        import tkinter as tk
        import display_measurement_automator_v2 as ui
        from unittest import mock
        root = tk.Tk()
        root.geometry("1320x850")
        shown = []
        try:
            page = tk.Frame(root)
            page.grid(sticky="nsew")
            app = ui.ReviewDialog(page, results, template, on_accept=lambda _r: None)
            root.update()
            for i, j, column in steps:
                app.image_tree.selection_set(str(i))
                root.update()
                value = str(100 * (j + 1) + 1)       # the list puts values set to 사용 안 함 last: found by value
                row = next(n for n, x in enumerate(app.results[i].detections) if x.value_text == value)
                app.detection_tree.selection_set(str(row))
                root.update()

                class Dialog:
                    def __init__(self, parent, **kw):
                        self.result = (kw["point_name"], kw["value"], kw["unit"])
                        self.column = column or kw["column"]
                        assert self.column in (*kw["columns"], ui.UNASSIGNED), (self.column, kw["columns"])

                if column == "toggle":
                    app._toggle_detection()
                else:
                    with mock.patch.object(ui, "MeasurementEditDialog", Dialog):
                        app._edit_detection()
                root.update()
                row = next(n for n, x in enumerate(app.results[i].detections) if x.value_text == value)
                shown.append((app.detection_tree.set(str(row), "excel"), app.detection_tree.set(str(row), "status")))
            return app.results, shown, app.hint_var.get()
        finally:
            root.destroy()

    def columns(self, results, i, template=None):
        from measurement_ocr_v2 import excel_columns
        where = excel_columns(results, template)
        return [where[(i, j)] for j, _d in sorted(enumerate(results[i].detections), key=lambda p: p[1].numeric_value)]

    H123 = ["높이 1", "높이 2", "높이 3"]

    def test_confirming_as_shown_keeps_the_column(self):
        """확인만 눌러도(열은 그대로) 상태는 정상, Excel 열은 그대로 — 한 장뿐일 때와, 기준 이미지에 높이가 2개뿐일 때."""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            for others in ([], [self.shot(d, "A", (200, 400))]):
                for order in ((2,), (1,), (0,), (2, 1, 0)):
                    results = [*others, self.shot(d, "B", (200, 400, 600))]
                    i = len(others)
                    results[i].detections[2].review_required = True
                    done, shown, _ = self.screen(results, [(i, j, None) for j in order])
                    self.assertEqual(shown, [(self.H123[j], "정상") for j in order], (i, order))
                    self.assertEqual(self.columns(done, i), self.H123, (i, order))

    def test_an_unassigned_height_can_be_sent_to_height_3_and_stays(self):
        """열 미배정 → ‘높이 3’ 선택 → 다시 확인 → 사용 전환 두 번 → 저장·재개봉: 모두 높이 3."""
        from measurement_ocr_v2 import export_excel, UNASSIGNED
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            for name, ys in (("기준에 높이 2개", (200, 400)), ("기준에 높이 3개", (200, 400, 600))):
                out = d / f"{name}.xlsx"
                results = [self.shot(d, "A", ys), self.shot(d, "B", (200, 400, 600) if len(ys) == 2 else (200, 400, 800))]
                if len(ys) == 2:                         # B's values sit elsewhere: none has a column
                    results[1] = self.shot(d, "B", (600, 750, 900))
                self.assertEqual(self.columns(results, 1)[2], UNASSIGNED, name)
                done, shown, _ = self.screen(results, [(1, 2, "높이 3"), (1, 2, None), (1, 2, "toggle"), (1, 2, "toggle"),
                                                       (1, 0, "높이 1"), (1, 1, "높이 2"), (1, 2, None)])
                self.assertEqual([s for s, _ in shown], ["높이 3", "높이 3", shown[2][0], "높이 3", "높이 1", "높이 2",
                                                         "높이 3"], name)
                self.assertEqual(shown[-1][1], "정상")
                export_excel(done, out)
                heads, rows, _states = sheet_rows(out)
                self.assertEqual([rows["B.png"][f"높이 {n} (nm)"] for n in (1, 2, 3)], [101, 201, 301], name)
                self.assertNotIn(UNASSIGNED, heads, name)

    def test_use_switched_off_and_on_puts_the_value_back(self):
        """[값 사용 전환] 두 번: 확인하지 않은 값도 제 순서·제 열로 돌아옴 (수정 전: 맨 뒤로 가 높이 2와 3이 서로 바뀜)."""
        with tempfile.TemporaryDirectory() as d:
            for j in range(3):
                done, shown, _ = self.screen([self.shot(Path(d), "A", (200, 400, 600))], [(0, j, "toggle")] * 2)
                self.assertEqual((shown[1][0], self.columns(done, 0)), (self.H123[j], self.H123))

    def test_a_value_switched_off_on_the_screen_keeps_its_place_for_the_batch(self):
        """Dot #155를 실제 [값 사용 전환] 단추로: B의 212를 끄고 A 기준 일괄 적용 → 313은 높이 3 (수정 전: 화면이 끈 값을 맨
        뒤로 보내 313이 높이 2로 저장)."""
        from measurement_ocr_v2 import apply_column_like
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            results = [self.shot(d, "A", (200, 400, 600)), self.shot(d, "B", (600, 750, 900))]
            done, _, _ = self.screen(results, [(1, 1, "toggle")])
            apply_column_like(done, None, 0, range(3))
            self.assertEqual(self.columns(done, 1), ["높이 1", "", "높이 3"])

    def test_a_kept_number_does_not_follow_the_other_values(self):
        """높이 3으로 확인한 값은 같은 이미지의 다른 값을 사용 안 함으로 바꿔도 높이 3."""
        with tempfile.TemporaryDirectory() as d:
            done, shown, _ = self.screen([self.shot(Path(d), "A", (200, 400, 600))], [(0, 2, None), (0, 0, "toggle")])
            self.assertEqual(self.columns(done, 0)[2], "높이 3")

    def test_close_heights_are_not_mixed_up(self):
        """3 % 떨어진 두 높이: 높이 3을 확인해도 옆의 높이 2 열로 들어가지 않음."""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            for order in ((2, 1, 0), (1, 2, 0), (2, 0, 1)):
                results = [self.shot(d, "A", (200, 400, 430))]
                self.assertEqual(self.columns(results, 0), self.H123)
                done, shown, _ = self.screen(results, [(0, j, None) for j in order])
                self.assertEqual([s for s, _ in shown], [self.H123[j] for j in order])
                self.assertEqual(self.columns(done, 0), self.H123, order)

    def test_a_close_neighbour_does_not_take_over_when_the_column_is_gone(self):
        """B의 높이 3(430)을 정한 뒤 A의 430을 사용 안 함: B의 값은 높이 3 그대로 — 30 px 옆 A의 400(높이 2) 열로 가지 않음."""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            results = [self.shot(d, "A", (200, 400, 430)), self.shot(d, "B", (200, 400, 430))]
            done, _, _ = self.screen(results, [(1, 2, "높이 3"), (0, 2, "toggle")])
            self.assertEqual(self.columns(done, 0)[:2], self.H123[:2])
            self.assertEqual(self.columns(done, 1)[2], "높이 3")

    def test_every_save_decides_afresh(self):
        """미배정으로 저장된 뒤 기준 이미지를 빼면 다시 정해짐 — 이전 저장의 ‘열 미배정’ 사유·확인 필요가 남지 않음."""
        from measurement_ocr_v2 import assign_export_columns
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            a, b = self.shot(d, "A", (200, 400, 600)), self.shot(d, "B", (600, 750, 900))
            assign_export_columns([a, b], None)
            self.assertTrue(all("열 미배정" in x.note and x.review_required for x in b.detections))
            a.selected = False
            assign_export_columns([a, b], None)
            self.assertEqual([(x.note, x.review_required) for x in b.detections], [("", False)] * 3)

    def test_confirming_one_value_of_a_moved_image_keeps_the_others(self):
        """치수가 함께 이동한 이미지(모호: 첫 값이 A의 둘째 자리): 하나를 확인해도 나머지 값의 열이 풀리지 않고, 나머지는 여전히
        확인 필요."""
        from measurement_ocr_v2 import export_excel
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            results = [self.shot(d, "A", (200, 300)), self.shot(d, "B", (300, 400))]
            self.assertEqual(self.columns(results, 1), self.H123[:2])
            done, _, _ = self.screen(results, [(1, 0, None)])
            self.assertEqual(self.columns(done, 1), self.H123[:2])
            export_excel(done, d / "측정.xlsx")
            _, _, states = sheet_rows(d / "측정.xlsx")
            self.assertNotEqual(next(s for s in states if s["수치"] == 201 and s["행 ID"] == states[-1]["행 ID"])["상태"],
                                "승인")

    def test_the_newest_choice_takes_the_column_and_says_so(self):
        """이미 다른 값에 정해 둔 열을 고르면 새로 고른 값이 갖고, 넘겨준 값은 확인 필요 + 안내."""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            results = [self.shot(d, "A", (200, 400, 600)), self.shot(d, "B", (600, 750, 900))]
            done, shown, hint = self.screen(results, [(1, 1, "높이 3"), (1, 2, "높이 3")])
            self.assertEqual([s for s, _ in shown], ["높이 3", "높이 3"])
            self.assertNotEqual(self.columns(done, 1)[1], "높이 3")
            self.assertTrue(next(x for x in done[1].detections if x.value_text == "201").review_required)
            self.assertIn("201", hint)

    def real_window(self, results, steps):
        """steps: (image, value text, column | None = as shown, all images?) through the real [값 수정] window: its
        Excel 열 list and its [적용] button.  Returns what the list shows at the end — per image
        {value: (Excel 열, 상태)} — and the hint after each step."""
        import tkinter as tk
        from tkinter import ttk
        import display_measurement_automator_v2 as ui
        root = tk.Tk()
        root.geometry("1320x850")
        try:
            page = tk.Frame(root)
            page.grid(sticky="nsew")
            app = ui.ReviewDialog(page, results, None, on_accept=lambda _r: None)
            root.update()

            def inside(widget):
                return [widget, *(x for child in widget.winfo_children() for x in inside(child))]

            def show(i, value):
                app.image_tree.selection_set(str(i))
                root.update()
                app.detection_tree.selection_set(
                    str(next(n for n, x in enumerate(app.results[i].detections) if x.value_text == value)))
                root.update()

            hints, failed = [], []
            for i, value, column, everywhere in steps:
                show(i, value)

                def answer():
                    window = next(w for w in inside(root) if isinstance(w, tk.Toplevel) and w.title() == "측정값 수정")
                    try:
                        parts = inside(window)
                        if column:
                            box = next(w for w in parts if isinstance(w, ttk.Combobox) and "높이 1" in w["values"])
                            box.current(box["values"].index(column))
                        for tick in (w for w in parts if isinstance(w, ttk.Checkbutton)):
                            if tick.instate(["selected"]) != everywhere:
                                tick.invoke()
                        next(w for w in parts if isinstance(w, ttk.Button) and w["text"] == "적용").invoke()
                    except Exception as exc:
                        failed.append(exc)
                        window.destroy()

                root.after(300, answer)
                app.hint_var.set("")
                app._edit_detection()
                root.update()
                self.assertEqual(failed, [])
                hints.append(app.hint_var.get())
            seen = []
            for i, r in enumerate(app.results):
                show(i, r.detections[0].value_text)
                seen.append({x.value_text: (app.detection_tree.set(str(n), "excel"), app.detection_tree.set(str(n), "status"))
                             for n, x in enumerate(r.detections)})
            return app.results, seen, hints
        finally:
            root.destroy()

    def heights(self, d):
        """A 101·202·303, B 111·212·313: the same three places."""
        return [result(picture(d / f"{n}.png", 40 + 20 * k), [(v + 10 * k, "nm", 500, y)
                                                              for v, y in ((101, 200), (202, 400), (303, 600))])
                for k, n in enumerate("AB")]

    def approved(self, done, out):
        """The values the saved and reopened Excel calls 승인."""
        from measurement_ocr_v2 import export_excel
        export_excel(done, out)
        _, _, states = sheet_rows(out)
        return {str(s["수치"]) for s in states if s["상태"] == "승인"}

    def test_dot291_the_programs_own_value_gives_up_the_column_too(self):
        """Dot #291: 아무것도 확인하지 않은 A의 303을 높이 2로 → 높이 2에 있던 202는 높이 3으로 조용히 승인되지 않고 확인 필요.
        먼저 202를 확인해 둔 경우도 같음.  B의 값도 다른 열에 승인으로 들어가지 않음."""
        with tempfile.TemporaryDirectory() as d:
            for k, first in enumerate(([], [(0, "202", None, False)])):
                folder = Path(d) / str(k)
                folder.mkdir()
                done, seen, hints = self.real_window(self.heights(folder), [*first, (0, "303", "높이 2", False)])
                self.assertEqual(seen[0]["303"], ("높이 2", "정상"))
                self.assertEqual(seen[0]["101"], ("높이 1", "정상"))
                self.assertEqual(seen[0]["202"][1], "확인 필요")
                self.assertNotEqual(seen[0]["202"][0], "높이 2")
                self.assertIn("202", hints[-1])
                where = dict(zip(("111", "212", "313"), self.H123))
                approved = self.approved(done, folder / "측정.xlsx")
                self.assertIn("303", approved)
                self.assertNotIn("202", approved)
                for value, column in where.items():
                    if seen[1][value][0] != column:
                        self.assertNotEqual(seen[1][value][1], "정상", value)
                        self.assertNotIn(value, approved)
                        self.assertIn("열 확인 필요", next(x.note for x in done[1].detections if x.value_text == value))

    def test_dot291_left_out_of_the_comparison_average(self):
        """넘겨준 값(202)은 정상·불량 비교의 평균에도 들어가지 않음."""
        import tag_compare
        with tempfile.TemporaryDirectory() as d:
            results = self.heights(Path(d))
            results[0].tag, results[1].tag = "정상", "불량"
            done, _, _ = self.real_window(results, [(0, "303", "높이 2", False)])
            compared = tag_compare.compare(done, None)
            self.assertNotIn(202, [item.normal_mean for item in compared.items])
            before = tag_compare.compare(results, None)
            self.assertEqual(len(before.items), 3)

    def test_dot291_undone_or_given_to_all_images_is_approved_again(self):
        """잘못 고른 열을 되돌리면 그 이미지의 확인 필요가 풀리고, 같은 순서 값에 함께 적용한 이미지의 값도 정상."""
        with tempfile.TemporaryDirectory() as d:
            _, seen, _ = self.real_window(self.heights(Path(d)), [(0, "303", "높이 2", False), (0, "303", "높이 3", False)])
            self.assertEqual(seen[0], dict(zip(("101", "202", "303"), ((h, "정상") for h in self.H123))))
        with tempfile.TemporaryDirectory() as d:
            _, seen, _ = self.real_window(self.heights(Path(d)), [(0, "303", "높이 2", False), (0, "303", None, True)])
            self.assertEqual((seen[0]["303"], seen[1]["313"]), (("높이 2", "정상"), ("높이 2", "정상")))
            self.assertEqual((seen[0]["202"][1], seen[1]["212"][1]), ("확인 필요", "확인 필요"))

    def test_dot291_a_free_height_3_moves_nothing_else(self):
        """대조: 비어 있는 높이 3을 고르면 다른 값의 열·상태는 그대로."""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            results = [self.shot(d, "A", (200, 400)), self.shot(d, "B", (200, 400, 700))]
            _, seen, _ = self.real_window(results, [(1, "301", "높이 3", False)])
            self.assertEqual(seen, [{"101": ("높이 1", "정상"), "201": ("높이 2", "정상")},
                                    {"101": ("높이 1", "정상"), "201": ("높이 2", "정상"), "301": ("높이 3", "정상")}])

    def test_a_named_value_confirmed_stays_in_its_named_column(self):
        with tempfile.TemporaryDirectory() as d:
            results = [self.shot(Path(d), "A", (200, 400, 600))]
            results[0].detections[2].point_name = "CD1"
            done, shown, _ = self.screen(results, [(0, 2, None)])
            self.assertEqual(shown, [("CD1", "정상")])


class OthersKept336(unittest.TestCase):
    """작업방 #336 (쥬드님 실PC): ① 높이 1~3 중 ‘확인 필요’ 값 하나를 [값 수정]으로 적용하면 같은 이미지의 다른 높이(높이 2)가
    열 미배정으로 바뀜. ② ‘확인 필요’ 값(단위가 읽히지 않은 값)을 고쳐 적용하면 그 이미지의 Excel 열이 모두 사라짐.
    원인: 고친 값이 들어가며 그 이미지의 자동 배정이 처음부터 다시 돌아, 위치가 덜 맞는 이미지는 통째로 미배정이 됨.
    고친 값 말고 다른 값은 화면에서 보던 열을 그대로 지켜야 함."""

    def review(self, results, i, value, new_value=None, unit=None, column=None):
        """The real review screen: select `value` of image i, [값 수정] → 적용 (the edit window answered as given).
        Returns {value: Excel 열} of image i as the list shows it before and after, and the reviewed results (the
        screen works on its own copy)."""
        import tkinter as tk
        import display_measurement_automator_v2 as ui
        from unittest import mock
        root = tk.Tk()
        root.geometry("1320x850")
        try:
            page = tk.Frame(root)
            page.grid(sticky="nsew")
            app = ui.ReviewDialog(page, results, None, on_accept=lambda _r: None)
            root.update()

            def listed():
                from measurement_ocr_v2 import excel_columns
                where = excel_columns(app.results, None)
                return {x.value_text: where[(i, j)] for j, x in enumerate(app.results[i].detections)}

            app.image_tree.selection_set(str(i))
            root.update()
            before = listed()
            app.detection_tree.selection_set(
                str(next(n for n, x in enumerate(app.results[i].detections) if x.value_text == value)))
            root.update()

            class Dialog:
                def __init__(self, parent, **kw):
                    self.result = (kw["point_name"], new_value or kw["value"], unit or kw["unit"])
                    self.column = column or kw["column"]
                    assert self.column in (*kw["columns"], ui.UNASSIGNED), (self.column, kw["columns"])

            with mock.patch.object(ui, "MeasurementEditDialog", Dialog):
                app._edit_detection()
            root.update()
            return before, listed(), app.results
        finally:
            root.destroy()

    def test_confirming_one_height_keeps_the_other_heights_columns(self):
        """① A는 높이 2개, B는 3개 — B의 ‘확인 필요’ 값을 보이는 열 그대로 확인 → B의 다른 높이는 열이 그대로."""
        from measurement_ocr_v2 import UNASSIGNED
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            results = [result(picture(d / "A.png", 40), [(100, "nm", 500, 90), (200, "nm", 500, 440)]),
                       result(picture(d / "B.png", 60), [(110, "nm", 500, 90), (210, "nm", 500, 490, True),
                                                          (310, "nm", 500, 840)])]
            before, after, results = self.review(results, 1, "210", new_value="211")
            self.assertEqual(before["310"], "높이 2")                       # the fixture: 310 is in a column
            self.assertEqual((before["110"], after["211"]), (UNASSIGNED, before["210"]))
            self.assertEqual(after["310"], before["310"], (before, after))
            moved = next(x for x in results[1].detections if x.value_text == "110")
            if after["110"] != UNASSIGNED:                 # an unplaced value that now got a column is not approved
                self.assertTrue(moved.review_required, (after, moved.note))
                self.assertIn("열 확인 필요", moved.note)

    def test_fixing_a_value_with_no_unit_keeps_every_other_column(self):
        """② B의 셋째 값은 단위를 읽지 못한 ‘확인 필요’ 값 — nm로 고쳐 적용해도 B의 높이 1·높이 2는 그대로 남고, 저장한
        Excel에도 그 열로 들어감. 고친 값은 [값 수정]에서 ‘높이 3’을 고르면 그 열로."""
        from measurement_ocr_v2 import export_excel, UNASSIGNED
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)

            def fresh():
                return [result(picture(d / "A.png", 40), [(100, "nm", 500, 300), (200, "nm", 500, 450),
                                                          (300, "nm", 500, 700)]),
                        result(picture(d / "B.png", 60), [(110, "nm", 500, 300), (210, "nm", 500, 450),
                                                          (310, "", 500, 850, True)])]

            before, after, results = self.review(fresh(), 1, "310", unit="nm")
            self.assertEqual((before["110"], before["210"]), ("높이 1", "높이 2"))
            self.assertEqual((after["110"], after["210"]), ("높이 1", "높이 2"), after)
            export_excel(results, d / "측정.xlsx")
            heads, rows, _states = sheet_rows(d / "측정.xlsx")
            self.assertEqual([rows["B.png"][h] for h in ("높이 1 (nm)", "높이 2 (nm)")], [110, 210])

            _, after, _ = self.review(results, 1, "310", column="높이 3")      # then 높이 3 for the fixed value
            self.assertEqual(after, {"110": "높이 1", "210": "높이 2", "310": "높이 3"})
            self.assertNotIn(UNASSIGNED, after.values())

    real_window, approved = ColumnKept284.real_window, ColumnKept284.approved

    def saved(self, done, out):
        """({image: {'높이 n': value}}, the 평균 row's {'높이 n': value}) of the saved and reopened Excel, and what it approves."""
        from openpyxl import load_workbook
        approved = self.approved(done, out)
        heads, rows, _ = sheet_rows(out)
        columns = [h for h in heads if h and h.startswith("높이 ")]
        average = next(r for r in load_workbook(out, data_only=True)["측정 데이터"].iter_rows(min_row=2, values_only=True)
                       if r[0] == "평균")
        pick = lambda row: {h.removesuffix(" (nm)"): row[h] for h in columns if row[h] is not None}  # noqa: E731
        return {n: pick(r) for n, r in rows.items()}, pick(dict(zip(heads, average))), approved

    def test_dot338_a_confirming_as_shown_moves_no_value_of_that_image(self):
        """Dot #338 재현 A: B의 302를 보이는 높이 2 그대로 적용 → 손대지 않은 301은 높이 1 그대로(높이 3 정상이 되지 않음).
        미배정이던 303이 열을 얻으면 확인 필요 + 안내, Excel의 승인·평균에 들어가지 않음."""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            results = [result(picture(d / "A.png", 40), [(101, "nm", 500, 280), (102, "nm", 500, 430)]),
                       result(picture(d / "B.png", 60), [(301, "nm", 500, 80), (302, "nm", 500, 230, True),
                                                          (303, "nm", 500, 280)])]
            done, seen, hints = self.real_window(results, [(1, "302", None, False)])
            self.assertEqual(seen[1]["302"], ("높이 2", "정상"))
            self.assertEqual(seen[1]["301"][0], "높이 1", seen)
            self.assertNotEqual(seen[1]["303"][1], "정상", seen)
            self.assertIn("1개", hints[-1])
            self.assertEqual(seen[0], {"101": ("높이 1", "정상"), "102": ("높이 2", "정상")})
            rows, average, approved = self.saved(done, d / "측정.xlsx")
            self.assertEqual((rows["B.png"]["높이 1"], rows["B.png"]["높이 2"]), (301, 302))
            self.assertEqual(approved, {"101", "102", "302"})      # 301 waited for a check (moved together): it still does
            # no number: 301 and 303 wait for a check, and the two 높이 2 sit too far apart (230 · 430)
            self.assertEqual(average, {"높이 1": "값 확인 필요", "높이 2": "위치 확인 필요", "높이 3": "값 확인 필요"})

    def test_dot338_b_confirming_as_shown_moves_no_value_of_another_image(self):
        """Dot #338 재현 B: B의 210, 이어서 110을 보이는 열 그대로 적용 → 손대지 않은 A의 100은 높이 1 그대로 승인되고
        높이 3 평균은 확인한 110뿐."""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            results = [result(picture(d / "A.png", 40), [(100, "nm", 500, 90), (200, "nm", 500, 440)]),
                       result(picture(d / "B.png", 60), [(110, "nm", 500, 90), (210, "nm", 500, 490, True),
                                                          (310, "nm", 500, 840)])]
            done, seen, _ = self.real_window(results, [(1, "210", None, False), (1, "110", None, False)])
            self.assertEqual(seen[0], {"100": ("높이 1", "정상"), "200": ("높이 2", "정상")})
            self.assertEqual((seen[1]["110"], seen[1]["310"][0]), (("높이 3", "정상"), "높이 2"))
            rows, average, approved = self.saved(done, d / "측정.xlsx")
            self.assertEqual(rows["A.png"], {"높이 1": 100, "높이 2": 200})
            self.assertEqual(rows["B.png"]["높이 3"], 110)
            self.assertEqual(average["높이 3"], 110)          # not 105 = (100 + 110) / 2
            self.assertLessEqual({"100", "200", "110"}, approved)

    def test_dot338_a_kept_column_is_not_a_confirmation(self):
        """프로그램이 지켜 준 열은 사용자의 확정이 아님: 저장 때 확인 필요가 되던 값(치수가 함께 이동)과 열이 바뀌어 확인 필요가
        된 값은, 이어서 다른 값의 열을 골라도 확인 필요 그대로 — 그 값을 직접 확인해야 풀림."""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            results = [result(picture(d / "A.png", 40), [(101, "nm", 500, 280), (102, "nm", 500, 430)]),
                       result(picture(d / "B.png", 60), [(301, "nm", 500, 80), (302, "nm", 500, 230, True),
                                                          (303, "nm", 500, 280)])]
            steps = [(1, "302", None, False), (1, "302", "새 열로 보내기", False)]
            done, seen, _ = self.real_window(results, steps)
            self.assertEqual((seen[1]["301"], seen[1]["303"][1]), (("높이 1", "확인 필요"), "확인 필요"), seen)
            self.assertFalse({"301", "303"} & self.approved(done, d / "측정.xlsx"))
            done, seen, _ = self.real_window(results, [*steps, (1, "301", None, False)])
            self.assertEqual(seen[1]["301"], ("높이 1", "정상"))
            self.assertIn("301", self.approved(done, d / "측정2.xlsx"))

    def moved_pair(self, d):
        """B's three places sit 100 px lower than A's (moved together), one line spacing: 110 and 210 stand on A's 높이 2 · 3,
        so the move is not sure and the column rule asks for a check of all of B."""
        return [result(picture(d / "A.png", 40), [(100, "nm", 500, 200), (200, "nm", 500, 300), (300, "nm", 500, 400)]),
                result(picture(d / "B.png", 60), [(110, "nm", 500, 300), (210, "nm", 500, 400, True),
                                                  (310, "nm", 500, 500)])]

    def test_349_the_screen_shows_the_check_the_save_asks_for(self):
        """작업방 #349 (쥬드님 실PC): ‘확인 필요’를 모두 정상으로 바꿔 저장했는데 평균이 ‘값 확인 필요’, 다시 열면 일부가 다시
        ‘확인 필요’.  원인: 치수가 함께 이동한 값에 저장 때 붙는 확인 필요를 화면이 ‘정상’으로 보여 줌.  화면에 보인 상태 =
        저장·다시 연 뒤 상태, 화면의 ‘확인 필요’를 모두 확인하면 평균이 숫자."""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            wait = "확인 필요"
            done, seen, _ = self.real_window(self.moved_pair(d), [(1, "210", None, False)])
            self.assertEqual(seen[1], {"110": ("높이 1", wait), "210": ("높이 2", "정상"), "310": ("높이 3", wait)})
            _, average, _ = self.saved(done, d / "일부.xlsx")
            self.assertEqual(average, {"높이 1": "값 확인 필요", "높이 2": 205, "높이 3": "값 확인 필요"})
            self.assertEqual(self.real_window(done, [])[1], seen)          # opened again after the save: nothing changed

            steps = [(1, value, None, False) for value in ("110", "210", "310")]
            done, seen, _ = self.real_window(self.moved_pair(d), steps)
            self.assertEqual({state for r in seen for _column, state in r.values()}, {"정상"})
            _, average, _ = self.saved(done, d / "전부.xlsx")
            self.assertEqual(average, {"높이 1": 105, "높이 2": 205, "높이 3": 305})
            self.assertEqual(self.real_window(done, [])[1], seen)

    def test_349_counts_and_the_question_before_saving_include_it(self):
        """이미지 목록·요약·저장 전 물음의 ‘확인 필요’ 개수도 저장될 상태와 같음 (수정 전: 정상 · 0개 · 묻지 않음)."""
        import tkinter as tk
        import display_measurement_automator_v2 as ui
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            results = self.moved_pair(Path(d))
            results[1].detections[1].review_required = False
            root = tk.Tk()
            try:
                page = tk.Frame(root)
                page.grid()
                app = ui.ReviewDialog(page, results, None, on_accept=lambda _r: None)
                self.assertEqual([app._image_state(i) for i in (0, 1)], ["정상", "확인 필요"])
                self.assertIn("확인 필요 3개", app.summary_var.get())
            finally:
                root.destroy()
            app = ui.MeasurementAutomatorApp.__new__(ui.MeasurementAutomatorApp)
            app.results, app.template, app.root, app.output_dir = results, None, None, d
            app.excel_image_cell, app._review = (lambda: None), (lambda: None)
            with mock.patch.object(ui.messagebox, "askyesno", return_value=False) as ask, \
                    mock.patch.object(ui.filedialog, "asksaveasfilename", return_value=""):
                app._export()
            self.assertEqual(ask.call_count, 1)
            self.assertIn("확인 필요 값이 3개", ask.call_args[0][1])

    def test_349_an_applied_value_that_still_waits_says_why(self):
        """단위를 고쳐 적용한 값이 새 열을 얻어 아직 ‘확인 필요’면 할 일을 알려 줌 — 한 번 더 적용하면 정상."""
        import tkinter as tk
        import display_measurement_automator_v2 as ui
        from unittest import mock

        class Dialog:
            def __init__(self, parent, **kw):
                self.result, self.column = (kw["point_name"], kw["value"], "nm"), kw["column"]

        with tempfile.TemporaryDirectory() as d:
            root = tk.Tk()
            try:
                page = tk.Frame(root)
                page.grid()
                # B moved by 250 px, its 210 on A's 높이 3: not a sure move, so the column 310 gets waits for a check
                results = [result(picture(Path(d) / "A.png", 40), [(100, "nm", 500, 200), (200, "nm", 500, 400),
                                                                   (300, "nm", 500, 650)]),
                           result(picture(Path(d) / "B.png", 60), [(110, "nm", 500, 450), (210, "nm", 500, 650, True),
                                                                   (310, "", 500, 900)])]
                app = ui.ReviewDialog(page, results, None, on_accept=lambda _r: None)
                app._show_result(1)
                for state, said in (("확인 필요", True), ("정상", False)):
                    app.current_detection_index = next(
                        n for n, x in enumerate(app.results[1].detections) if x.value_text == "310")
                    app.hint_var.set("")
                    with mock.patch.object(ui, "MeasurementEditDialog", Dialog):
                        app._edit_detection()
                    self.assertEqual(app._status(app.current_detection_index), state)
                    self.assertEqual("확인 필요" in app.hint_var.get(), said, app.hint_var.get())
            finally:
                root.destroy()

    def test_the_save_rule_places_the_rest_beside_a_chosen_value(self):
        """#284의 저장 규칙 자체(화면이 열을 지켜 주는 것과 별개): 함께 이동한 이미지에서 한 값의 열을 정하면 나머지도 제 열."""
        from measurement_ocr_v2 import column_choices, excel_columns
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            results = [result(picture(d / f"{n}.png", 40), [(101, "nm", 500, y), (201, "nm", 500, y + 280)])
                       for n, y in (("A", 200), ("B", 300))]
            choices, current = column_choices(results, None, 1, 0)
            results[1].detections[0].user_column = next(key for key, label in choices if label == current)
            self.assertEqual([excel_columns(results)[(1, j)] for j in (0, 1)], ["높이 1", "높이 2"])


class SureMove357(unittest.TestCase):
    """작업방 #357 (쥬드님 결정 A안): 치수선이 함께 이동했어도 확실하면 정상 + 메모, 모호하면 확인 필요."""

    A = [(100, "nm", 500, 200), (200, "nm", 500, 400), (300, "nm", 500, 650)]

    def placed(self, d, points, first=None):
        """The second image's values as the review screen and the Excel have them: [(Excel 열, 상태)]."""
        from measurement_ocr_v2 import excel_states
        results = [result(picture(d / "A.png", 40), first or self.A), result(picture(d / "B.png", 60), points)]
        states = excel_states(results)
        return [states[(1, j)] for j in range(len(points))], results

    def test_a_sure_move_is_normal_with_a_note_and_in_the_average(self):
        from measurement_ocr_v2 import export_excel
        from openpyxl import load_workbook
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            states, results = self.placed(d, [(110, "nm", 570, 245), (210, "nm", 570, 445), (310, "nm", 570, 695)])
            self.assertEqual(states, [("높이 1", "정상"), ("높이 2", "정상"), ("높이 3", "정상")])
            export_excel(results, d / "측정.xlsx")
            self.assertTrue(all("함께 이동" in x.note and "유지 확인" in x.note for x in results[1].detections))
            _, rows, saved = sheet_rows(d / "측정.xlsx")
            self.assertEqual({s["상태"] for s in saved}, {"승인"})
            average = next(r for r in load_workbook(d / "측정.xlsx", data_only=True)["측정 데이터"].iter_rows(values_only=True)
                           if r[0] == "평균")
            self.assertEqual([v for v in average if isinstance(v, (int, float))], [105, 205, 305])

    def test_a_value_that_needs_a_check_itself_still_does(self):
        with tempfile.TemporaryDirectory() as d:
            states, _ = self.placed(Path(d), [(110, "nm", 570, 245), (210, "nm", 570, 445, True), (310, "nm", 570, 695)])
            self.assertEqual([s for _c, s in states], ["정상", "확인 필요", "정상"])

    def test_an_unsure_move_is_asked(self):
        even = [(100, "nm", 500, 200), (200, "nm", 500, 400), (300, "nm", 500, 600)]
        cases = {
            "one place further down fits as well as no move": (even, [(110, "nm", 500, 400), (210, "nm", 500, 600),
                                                                     (310, "nm", 500, 800)]),
            "two of three: two matchings": (even, [(110, "nm", 500, 300), (210, "nm", 500, 500)]),
            "one value is no evidence of a move": (self.A[:1], [(110, "nm", 500, 400)]),
            "a value left out by the move stands on a column": ([(101, "nm", 500, 280), (102, "nm", 500, 430)], [
                (301, "nm", 500, 80), (302, "nm", 500, 230), (303, "nm", 500, 280)]),
        }
        with tempfile.TemporaryDirectory() as d:
            for name, (first, points) in cases.items():
                with self.subTest(name):
                    states, _ = self.placed(Path(d), points, first)
                    self.assertEqual({s for _c, s in states}, {"확인 필요"}, states)

    # Dot #364: B moved by about (+100, -40); its 110 and 210 alone fit A's 높이 2 · 3 better than their own columns
    A364 = [(100, "nm", 500, 392), (200, "nm", 500, 520), (300, "nm", 500, 707)]
    B364 = [(110, "nm", 600, 326), (210, "nm", 600, 506), (310, "nm", 600, 680)]
    SURE = {"110": ("높이 1", "정상"), "210": ("높이 2", "정상"), "310": ("높이 3", "정상")}

    def pair364(self, d, first=None, second=None):
        return [result(picture(d / "A.png", 40), first or self.A364), result(picture(d / "B.png", 60), second or self.B364)]

    def through_the_app(self, results, switch, out):
        """The real tool: [후보·값 검토] → each (image, value) of switch: [값 사용 전환] → [검토 완료] → [Excel 저장] →
        the review opened again.  Returns what the list shows per image {value: (Excel 열, 상태)} after each switch,
        at the end and opened again, the question before the save ('' when none) and the reviewed results."""
        import tkinter as tk
        from tkinter import ttk
        from unittest import mock
        import display_measurement_automator_v2 as ui

        def press(widget, text):
            for child in widget.winfo_children():
                if isinstance(child, ttk.Button) and child["text"] == text:
                    child.invoke()
                    return True
                if press(child, text):
                    return True
            return False

        root = tk.Tk()
        root.geometry("1320x850")
        try:
            page = tk.Frame(root)
            page.grid(sticky="nsew")
            app = ui.MeasurementAutomatorApp(page, output_dir=out.parent)
            app.results = results

            def listed():
                review, seen = app.review_page, []
                for i, r in enumerate(review.results):
                    review.image_tree.selection_set(str(i))
                    root.update()
                    seen.append({x.value_text: (review.detection_tree.set(str(n), "excel"),
                                                review.detection_tree.set(str(n), "status"))
                                 for n, x in enumerate(r.detections) if x.included})
                return seen

            app._review()
            root.update()
            steps = [listed()]
            for i, value in switch:
                review = app.review_page
                review.image_tree.selection_set(str(i))
                root.update()
                review.detection_tree.selection_set(
                    str(next(n for n, x in enumerate(review.results[i].detections) if x.value_text == value)))
                root.update()
                self.assertTrue(press(review.window, "값 사용 전환"))
                steps.append(listed())
            self.assertTrue(press(app.review_page.window, "검토 완료"))
            with mock.patch.object(ui.messagebox, "askyesno", side_effect=lambda title, *_a, **_k: title != "저장 완료") as ask, \
                    mock.patch.object(ui.filedialog, "asksaveasfilename", return_value=str(out)):
                app.export_button.configure(state="normal")
                app.export_button.invoke()
            asked = next((c.args[1] for c in ask.call_args_list if c.args[0] == "확인 필요 값 존재"), "")
            app._review()
            root.update()
            self.assertEqual(listed(), steps[-1])          # opened again after the save: the same columns and states
            return steps, asked, app.results
        finally:
            root.destroy()

    saved, approved = OthersKept336.saved, OthersKept336.approved

    def test_dot364_a_value_switched_off_leaves_no_other_value_approved_elsewhere(self):
        """Dot #364: B의 310만 사용 제외 → 110·210이 높이 2·3에 정상으로 승인되지 않음 (수정 전: 저장 경고 없이 평균 155·255).
        다시 켜면 모두 제 열에 정상."""
        from measurement_ocr_v2 import file_sha256
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            pair = self.pair364(d)
            before = [file_sha256(r.path) for r in pair]
            steps, asked, done = self.through_the_app(pair, [(1, "310")], d / "끔.xlsx")
            self.assertEqual(steps[0][1], self.SURE)
            self.assertEqual({s for _c, s in steps[1][1].values()}, {"확인 필요"}, steps[1])
            self.assertIn("확인 필요 값이 2개", asked)
            _, average, approved = self.saved(done, d / "끔2.xlsx")
            self.assertEqual(approved, {"100", "200", "300"})
            self.assertEqual(average, {"높이 1": 100, "높이 2": "값 확인 필요", "높이 3": "값 확인 필요"})
            self.assertEqual(self.saved_file(d / "끔.xlsx"), self.saved_file(d / "끔2.xlsx"))

            steps, asked, done = self.through_the_app(self.pair364(d), [(1, "310"), (1, "310")], d / "켬.xlsx")
            self.assertEqual((steps[2][1], asked), (self.SURE, ""))
            _, average, _ = self.saved(done, d / "켬2.xlsx")
            self.assertEqual(average, {"높이 1": 105, "높이 2": 205, "높이 3": 305})
            self.assertEqual([file_sha256(r.path) for r in pair], before)

    @staticmethod
    def saved_file(out):
        """What the Excel written by the tool's own button says: (rows, states)."""
        _, rows, states = sheet_rows(out)
        return ([{k: v for k, v in r.items() if str(k).startswith("높이 ")} for r in rows.values()],
                [(s["수치"], s["상태"]) for s in states])

    def test_dot364_a_value_never_read_is_the_same(self):
        """처음부터 310이 읽히지 않아 값이 둘뿐인 B도 같음."""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            steps, asked, done = self.through_the_app(self.pair364(d, second=self.B364[:2]), [], d / "누락.xlsx")
            self.assertEqual({s for _c, s in steps[0][1].values()}, {"확인 필요"}, steps)
            self.assertIn("확인 필요 값이 2개", asked)
            _, average, approved = self.saved(done, d / "누락2.xlsx")
            self.assertEqual(approved, {"100", "200", "300"})
            self.assertEqual(average, {"높이 1": 100, "높이 2": "값 확인 필요", "높이 3": "값 확인 필요"})

    def test_dot364_values_missing_in_the_first_image_or_in_both(self):
        """기준 이미지에서 빠졌거나, 두 이미지에서 서로 다른 값을 꺼서 개수만 같아진 경우도 정상으로 승인하지 않음.
        뒤 이미지도 모호한 이동이 새로 연 열을 근거로 삼지 않음."""
        from measurement_ocr_v2 import excel_states, switch_use
        wait = {"확인 필요"}

        def states(results, i):
            return {s for (n, _j), (c, s) in excel_states(results).items() if n == i and c}

        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            pair = self.pair364(d)
            switch_use(pair[0], pair[0].detections[0])
            switch_use(pair[1], pair[1].detections[2])
            self.assertEqual(states(pair, 1), wait)                       # 200 · 300 against 110 · 210
            switch_use(pair[1], pair[1].detections[2])
            switch_use(pair[1], pair[1].detections[0])
            self.assertEqual(states(pair, 1), {"정상"})                    # the same place switched off in both: sure
            # the first image has no 300 (of 200 · 400 · 650): the second opens a column, the third fits all three
            short = self.pair364(d, self.A[1:], [(110, "nm", 570, 245), (210, "nm", 570, 445), (310, "nm", 570, 695)])
            third = result(picture(d / "C.png", 80), [(120, "nm", 575, 250), (220, "nm", 575, 450), (320, "nm", 575, 700)])
            shown = excel_states([*short, third])
            self.assertEqual({s for (i, _j), (c, s) in shown.items() if i and c in ("높이 1", "높이 2")}, wait, shown)
            self.assertEqual(states([*short, third], 2), wait)

    def test_dot364_a_column_the_user_chose_against_the_move(self):
        """사용자가 110을 높이 3으로 정하면 남은 210·310은 그 이동과 어긋나므로 높이 1·2에 정상으로 승인되지 않음."""
        from measurement_ocr_v2 import column_choices, excel_states
        with tempfile.TemporaryDirectory() as d:
            pair = self.pair364(Path(d), [(100 * k, "nm", 500, 200 * k) for k in (1, 2, 3)],
                                [(100 * k + 10, "nm", 570, 200 * k + 45) for k in (1, 2, 3)])
            self.assertEqual({s for _c, s in excel_states(pair).values()}, {"정상"})
            choices, _ = column_choices(pair, None, 1, 0)
            pair[1].detections[0].user_column = next(key for key, label in choices if label == "높이 3")
            states = excel_states(pair)
            self.assertEqual(states[(1, 0)], ("높이 3", "정상"))
            self.assertEqual({states[(1, j)][1] for j in (1, 2)}, {"확인 필요"}, states)

    def test_dot364_a_stray_reading_switched_off_does_not_spoil_a_sure_move(self):
        """대조: 잘못 읽힌 값을 끄고 나면 완전하고 유일한 이동은 그대로 정상 + 메모."""
        from measurement_ocr_v2 import excel_states, switch_use
        moved, stray = [(110, "nm", 570, 245), (210, "nm", 570, 445), (310, "nm", 570, 695)], (999, "nm", 200, 850)
        with tempfile.TemporaryDirectory() as d:
            for first, second in ((self.A, [*moved, stray]), ([*self.A, stray], moved), ([*self.A, stray], [*moved, stray])):
                pair = self.pair364(Path(d), first, second)
                for r in pair:
                    for x in r.detections:
                        if x.value_text == "999":
                            switch_use(r, x)
                states = excel_states(pair)
                self.assertEqual([states[(1, j)] for j in range(3)], list(self.SURE.values()))

    # Dot #366: three places 200 px apart.  A lacks the third, B (moved by +70, +45) the first, C has all of them
    A366 = [(100, "nm", 500, 200), (200, "nm", 500, 400)]
    B366 = [(210, "nm", 570, 445), (310, "nm", 570, 645)]
    C366 = [(120, "nm", 500, 200), (220, "nm", 500, 400), (320, "nm", 500, 600)]

    def images366(self, d, order="ABC", **points):
        return [result(picture(d / f"{n}.png", 40 + 20 * "ABC".index(n)), points.get(n) or getattr(self, n + "366"))
                for n in order]

    def test_dot366_a_later_complete_image_reopens_an_earlier_move(self):
        """Dot #366: 뒤의 C가 높이 3을 열면 앞의 B(210·310)는 높이 1·2에 정상으로 승인되지 않음 (수정 전: 저장 경고 없이 평균
        143.3 · 243.3 · 320).  C를 먼저 넣어도 B는 승인되지 않음.  화면 = 저장 = 다시 연 뒤, 원본은 그대로."""
        from measurement_ocr_v2 import UNASSIGNED, file_sha256
        wait = "값 확인 필요"
        for order, columns, question, expected in (
                ("ABC", {"높이 1", "높이 2"}, "확인 필요 값이 2개", {"높이 1": wait, "높이 2": wait, "높이 3": 320}),
                ("CAB", {UNASSIGNED}, "열 미배정 2개", {"높이 1": 110, "높이 2": 210, "높이 3": 320})):
            with self.subTest(order), tempfile.TemporaryDirectory() as d:
                d = Path(d)
                images = self.images366(d, order)
                before = [file_sha256(r.path) for r in images]
                steps, asked, done = self.through_the_app(images, [], d / "측정.xlsx")    # opened again: the same
                shown = dict(zip(order, steps[0]))
                self.assertEqual({s for _c, s in shown["B"].values()}, {"확인 필요"}, shown)
                self.assertEqual({c for c, _s in shown["B"].values()}, columns, shown)
                self.assertEqual({s for n in "AC" for _c, s in shown[n].values()}, {"정상"}, shown)
                self.assertIn(question, asked)
                _, average, approved = self.saved(done, d / "측정2.xlsx")
                self.assertEqual(approved, {"100", "200", "120", "220", "320"})
                self.assertEqual(average, expected)
                self.assertEqual(self.saved_file(d / "측정.xlsx"), self.saved_file(d / "측정2.xlsx"))
                self.assertEqual([file_sha256(r.path) for r in images], before)

    def test_dot366_a_later_value_that_fits_no_column_counts_too(self):
        """C가 새 열을 열지 못하고 열 미배정으로 남아도(함께 이동해 맞춤이 둘, 또는 가운데 값이 빠짐) 열 밖의 자리를 보여 주므로 같음."""
        from measurement_ocr_v2 import excel_states
        with tempfile.TemporaryDirectory() as d:
            for name, c in (("moved like B", [(120, "nm", 570, 245), (220, "nm", 570, 445), (320, "nm", 570, 645)]),
                            ("without the second", [self.C366[0], self.C366[2]])):
                for order in ("ABC", "ACB"):
                    with self.subTest(name, order=order):
                        states = excel_states(self.images366(Path(d), order, C=c))
                        b = order.index("B")
                        self.assertEqual({states[(b, j)][1] for j in (0, 1)}, {"확인 필요"}, states)

    def test_dot366_what_the_user_chose_and_complete_moves_stay(self):
        """대조: 사용자가 B의 열을 제 뜻(높이 2 · 3)으로 정하면 그대로 정상·평균에 들어가고, 세 이미지가 모두 완전하면 이동해도 정상 + 메모."""
        from measurement_ocr_v2 import column_choices, excel_states
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            images = self.images366(d)
            for j, wanted in ((1, "높이 3"), (0, "높이 2")):
                choices, _ = column_choices(images, None, 1, j)
                images[1].detections[j].user_column = next(key for key, label in choices if label == wanted)
            states = excel_states(images)
            self.assertEqual([states[(1, j)] for j in (0, 1)], [("높이 2", "정상"), ("높이 3", "정상")])
            _, average, _ = self.saved(images, d / "정함.xlsx")
            self.assertEqual(average, {"높이 1": 110, "높이 2": 210, "높이 3": 315})

            full = self.images366(d, A=[*self.A366, (300, "nm", 500, 600)], B=[(110, "nm", 570, 245), *self.B366])
            self.assertEqual({s for _c, s in excel_states(full).values()}, {"정상"})
            _, average, _ = self.saved(full, d / "완전.xlsx")
            self.assertEqual(average, {"높이 1": 110, "높이 2": 210, "높이 3": 310})
            self.assertTrue(all("함께 이동" in x.note and "유지 확인" in x.note for x in full[1].detections))

    # Dot #368: three places in truth, one missing in every image: A and C lack the first, B (moved) the third
    A368 = [(200, "nm", 500, 525), (300, "nm", 500, 656)]
    B368 = [(110, "nm", 539, 475), (210, "nm", 539, 614)]
    C368 = [(220, "nm", 470, 557), (320, "nm", 470, 668)]

    def test_dot368_one_value_missing_in_every_image(self):
        """Dot #368: 세 이미지가 모두 두 값이면 개수가 같아도 완전하다는 근거가 아님 (수정 전: 6값 모두 정상, 저장 물음 없이 평균
        176.7 · 276.7).  이동한 B만 확인 필요·평균 제외.  어느 순서든 다른 자리의 값이 한 열에 함께 승인되지 않음."""
        from measurement_ocr_v2 import excel_states, file_sha256
        wait, points = "값 확인 필요", dict(A=self.A368, B=self.B368, C=self.C368)
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            images = self.images366(d, **points)
            before = [file_sha256(r.path) for r in images]
            steps, asked, done = self.through_the_app(images, [], d / "측정.xlsx")        # opened again: the same
            self.assertEqual([{s for _c, s in shown.values()} for shown in steps[0]], [{"정상"}, {"확인 필요"}, {"정상"}])
            self.assertIn("확인 필요 값이 2개", asked)
            _, average, approved = self.saved(done, d / "측정2.xlsx")
            self.assertEqual(approved, {"200", "300", "220", "320"})
            self.assertEqual(average, {"높이 1": wait, "높이 2": wait})
            self.assertEqual(self.saved_file(d / "측정.xlsx"), self.saved_file(d / "측정2.xlsx"))
            self.assertEqual([file_sha256(r.path) for r in images], before)
            place = {"110": 1, "200": 2, "210": 2, "220": 2, "300": 3, "320": 3}
            for order in ("ABC", "ACB", "BAC", "BCA", "CAB", "CBA"):
                with self.subTest(order):
                    images, together = self.images366(d, order, **points), {}
                    for (i, j), (column, state) in excel_states(images).items():
                        if state == "정상":
                            together.setdefault(column, set()).add(place[images[i].detections[j].value_text])
                    self.assertTrue(all(len(places) == 1 for places in together.values()), together)

    def test_dot368_switching_values_off_and_on(self):
        """세 값이 다 있을 때는 정상 + 메모, 이미지마다 하나씩 꺼서 둘씩 남으면 B는 확인 필요, 다시 켜면 정상."""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            full = dict(A=[(100, "nm", 500, 400), (200, "nm", 500, 525), (300, "nm", 500, 656)],
                        B=[(110, "nm", 570, 445), (210, "nm", 570, 570), (310, "nm", 570, 701)],
                        C=[(120, "nm", 500, 400), (220, "nm", 500, 525), (320, "nm", 500, 656)])
            off = [(0, "100"), (1, "310"), (2, "120")]
            steps, asked, _ = self.through_the_app(self.images366(d, **full), off, d / "끔.xlsx")
            self.assertEqual(steps[0][1], self.SURE)
            self.assertEqual({s for _c, s in steps[-1][1].values()}, {"확인 필요"}, steps[-1])
            self.assertIn("확인 필요", asked)
            steps, asked, done = self.through_the_app(self.images366(d, **full), off + off, d / "켬.xlsx")
            self.assertEqual((steps[-1][1], asked), (self.SURE, ""))
            _, average, _ = self.saved(done, d / "켬2.xlsx")
            self.assertEqual(average, {"높이 1": 110, "높이 2": 210, "높이 3": 310})

    def test_dot368_what_the_user_chose_and_what_did_not_move_stay(self):
        """대조: 사용자가 정한 열은 두 값이어도 정상·평균에 들어가고, 움직이지 않은 두 값도 정상.  기준 순서(템플릿)는 한 이미지에서
        읽힌 값일 뿐이므로 두 값의 이동을 확정하는 근거가 아님."""
        from measurement_ocr_v2 import column_choices, create_template_from_result, excel_states
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            images = self.images366(d, A=self.A368, B=self.B368, C=self.C368)
            for j, wanted in enumerate(("높이 1", "높이 2")):
                choices, _ = column_choices(images, None, 1, j)
                images[1].detections[j].user_column = next(key for key, label in choices if label == wanted)
            self.assertEqual({s for _c, s in excel_states(images).values()}, {"정상"})
            _, average, _ = self.saved(images, d / "정함.xlsx")
            self.assertEqual({k: round(v, 3) for k, v in average.items()}, {"높이 1": 176.667, "높이 2": 276.667})

            still = self.images366(d, "AC", A=self.A368, C=self.A368)
            self.assertEqual({s for _c, s in excel_states(still).values()}, {"정상"})

            images = self.images366(d, A=self.A368, B=self.B368, C=self.C368)
            states = excel_states(images, create_template_from_result(images[0]))
            self.assertEqual({states[(1, j)][1] for j in (0, 1)}, {"확인 필요"}, states)

    def test_dot368_three_values_left_of_four(self):
        """네 자리 중 하나가 빠져 세 값이 맞아도, #364 · #366의 근거(빠진 값 · 꺼 둔 값 · 뒤 이미지의 새 자리)는 그대로 봄."""
        from measurement_ocr_v2 import column_choices, excel_states, switch_use

        def states(images, i):
            return {s for (n, _j), (_c, s) in excel_states(images).items() if n == i}

        def row(value, x, y, gone=()):
            return [(100 * k + value, "nm", x, y + 150 * k) for k in (1, 2, 3, 4) if k not in gone]

        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            a, b, c = row(0, 500, 100, (4,)), row(10, 570, 145, (1,)), row(20, 500, 100)
            self.assertEqual(states(self.images366(d, A=a, B=b, C=c), 1), {"확인 필요"})                  # a new column
            self.assertEqual(states(self.images366(d, A=a, B=b, C=row(20, 570, 145)), 1), {"확인 필요"})  # fits none
            uneven = [(100, "nm", 500, 150), (200, "nm", 500, 300), (300, "nm", 500, 500), (400, "nm", 500, 780)]
            moved = [(v + 10, u, x + 70, y + 45) for v, u, x, y in uneven]
            self.assertEqual(states(self.images366(d, "AB", A=uneven, B=moved), 1), {"정상"})
            self.assertEqual(states(self.images366(d, "AB", A=uneven, B=moved[:3]), 1), {"확인 필요"})     # one missing
            pair = self.images366(d, "AB", A=row(0, 500, 100), B=row(10, 570, 145))
            switch_use(pair[0], pair[0].detections[0])
            switch_use(pair[1], pair[1].detections[3])
            self.assertEqual({s for (n, j), (_c, s) in excel_states(pair).items()
                              if n == 1 and pair[1].detections[j].included}, {"확인 필요"})             # switched off
            pair = self.images366(d, "AB", A=row(0, 500, 100), B=row(10, 570, 145))
            choices, _ = column_choices(pair, None, 1, 0)
            pair[1].detections[0].user_column = next(key for key, label in choices if label == "높이 4")
            shown = excel_states(pair)
            self.assertEqual(shown[(1, 0)], ("높이 4", "정상"))
            self.assertEqual({shown[(1, j)][1] for j in (1, 2, 3)}, {"확인 필요"}, shown)                # against the user's


class CutReadings354(unittest.TestCase):
    """작업방 #354 (쥬드님): 신뢰도 1.00·0.99인 값이 ‘확인 필요’.  원인: 큰 사진을 나눠 읽는 타일의 경계에 앞이 잘린 조각(‘228.65’의
    ‘8.65’)이 온전한 판독과 다른 값으로 비교됨.  잘린 조각만 비교에서 빼고, 실제로 다른 판독은 그대로 확인 필요."""

    WHOLE = (470, 80, "228.65 nm")      # x, width, text — over the edge (x = 512) of the tile that reads the piece

    def merged(self, *readings):
        """readings: (x, width, text, cut at a tile's left edge) in one line → [(value, unit, state, note)]."""
        from measurement_ocr_v2 import (Box, ImageScanResult, OCRAttempt, _merge_full_image_attempts,
                                        drop_cut_readings, parse_measurement_items)
        items = []
        for x, width, text, cut in readings:
            for p in parse_measurement_items(text):
                items.append((Box(x, 300, width, 20), OCRAttempt(
                    text, .99, "contrast", p.value_text, p.unit, p.point_name, p.item_index, p.label, cut_left=cut)))
        out = ImageScanResult(Path("x.png"), "1", 1, 1280, 960)
        _merge_full_image_attempts(out, drop_cut_readings(items))
        return [(d.value_text, d.unit, d.status, d.note) for d in out.detections]

    def states(self, *readings):
        return [row[:3] for row in self.merged(*readings)]

    def test_a_piece_cut_by_a_tile_is_no_second_opinion(self):
        whole, right = (*self.WHOLE, False), [("228.65", "nm", "정상")]
        for piece in ("8.65 nm", "3.65 nm", ".65 nm"):        # cut between two digits, or through one (8 read as 3)
            for order in ((whole, whole, (512, 38, piece, True)), ((512, 38, piece, True), whole, whole)):
                with self.subTest(piece=piece, first=order[0][2]):
                    self.assertEqual(self.states(*order), right)

    def test_a_reading_that_really_differs_is_still_asked(self):
        whole, piece = (*self.WHOLE, False), (512, 38, "8.65 nm", True)
        cases = {
            "not cut by a tile (a line read as a digit)": (whole, whole, (512, 38, "8.65 nm", False)),
            "the piece shows another digit": (whole, whole, (512, 38, "8.85 nm", True)),
            "the whole number was read only once": (whole, piece),
            "a whole reading without that digit as well": (whole, whole, piece, (478, 72, "28.65 nm", False)),
        }
        for name, readings in cases.items():
            with self.subTest(name):
                rows = self.states(*readings)
                self.assertEqual(rows[0][2], "확인 필요", rows)

    def test_another_number_beside_it_is_never_dropped(self):
        """잘리지 않은 이웃 값(같은 줄의 H2)과 다른 줄의 값은 버리지 않음."""
        from measurement_ocr_v2 import Box, OCRAttempt, drop_cut_readings
        line = "H1 = 123.4 nm  H2 = 23.4 nm"
        whole = [(Box(300, 300, 270, 20), OCRAttempt(line, .99, m, "123.4", "nm", "H1", 0, "H1")) for m in ("raw", "nolines")]
        beside = (Box(512, 300, 58, 20), OCRAttempt("23.4 nm", .99, "contrast", "23.4", "nm", "", 0, "", cut_left=True))
        self.assertIn(beside, drop_cut_readings([*whole, beside]))
        far = (Box(512, 400, 58, 20), OCRAttempt("3.4 nm", .99, "contrast", "3.4", "nm", "", 0, "", cut_left=True))
        self.assertIn(far, drop_cut_readings([*whole, far]))

    def test_real_ocr_values_over_a_tile_edge_are_normal(self):
        """실제 OCR: 1280×960 사진에서 타일 경계(x = 512)에 걸친 값 — 수정 전 신뢰도 1.00에 ‘앞자리 불일치 — 확인 필요’."""
        from PIL import ImageDraw
        from benchmark_regressions import test_font
        from measurement_ocr_v2 import ImageIdentity, RapidOCREngine, scan_image
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "edge.png"
            image = Image.new("RGB", (1280, 960), (105, 105, 105))
            draw, color = ImageDraw.Draw(image), (255, 230, 20)
            wanted = {"246.47": 180, "331.04": 600}
            for value, y in wanted.items():
                draw.line((420, y, 680, y), fill=color, width=2)
                for x in (420, 680):
                    draw.line((x, y - 12, x, y + 12), fill=color, width=2)
                draw.text((480, y - 30), value + " nm", font=test_font(22), fill=color)
            image.save(path)
            engine, cut = RapidOCREngine(), []
            read = engine.detect_full_image

            def watched(*a, **k):
                items = read(*a, **k)
                cut.extend(x.text for _box, x in items if x.cut_left)
                return items

            engine.detect_full_image = watched
            done = scan_image(ImageIdentity(path, "1", 1), engine)
        self.assertTrue(cut, "the fixture: a tile cut a value")
        self.assertEqual({x.value_text: x.status for x in done.included_detections}, dict.fromkeys(wanted, "정상"),
                         [(x.value_text, x.confidence, x.note) for x in done.detections])


class SharedCopy286(unittest.TestCase):
    """쥬드님 #286: 공유받은 사람이 두 장 겹쳐 비교를 열 때 ‘[Errno 2] No such file or directory’. 배포 파일만 다른 폴더에
    복사한 프로그램을 따로 띄워, 정상일 때 열리는지와 프로그램 파일이 없어졌을 때 무엇을 하라고 알려 주는지 확인."""

    CHILD = """
import json, os, shutil, sys, tempfile
from pathlib import Path
app, work, scenario = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
sys.path.insert(0, str(app))
import tkinter as tk
from tkinter import messagebox
said = []
messagebox.showerror = lambda title, text, **k: said.append(text)
from suite.core import Project, start_problem
from suite.ui import Hub
root = tk.Tk()
hub = Hub(root, work / 'store')
case = Project.create(work / 'store', '공유')
originals = work / '원본'
originals.mkdir()
for n in ('A_Normal.png', 'B_Defect.png'):
    shutil.copy2(app / 'checks/samples/Comparison' / n, originals / n)
case.add_inputs(sorted(originals.iterdir()))
hub.reload_projects(case.id)
root.update()
tempfile.tempdir = str(work / 'temp')
out = {'before': start_problem()}
if scenario == 'folder':
    shutil.rmtree(app / 'modules' / 'comparison')
elif scenario == 'helper':
    (app / 'modules/comparison/pair_compare.py').unlink()
elif scenario == 'case':
    Hub.guard(hub, lambda: (_ for _ in ()).throw(ValueError('첫 줄\\n둘째 줄')))
out['after'] = start_problem()
tempfile.tempdir = str(app.parent)
out['in_temp'] = start_problem()
if scenario != 'case':
    hub.guard(lambda: hub.choose_tool(next(t for t in hub.tools if t.id == 'comparison')))
root.update()
pair = hub.active.app.pair if hub.active else None
out.update(said=said, status=hub.status.get(), pair=[p.path.name for p in (pair.a, pair.b) if p] if pair else None)
Path(sys.argv[4]).write_text(json.dumps(out, ensure_ascii=False), 'utf-8')
os._exit(0)
"""

    def shared(self, scenario):
        import os
        import shutil
        import subprocess
        with tempfile.TemporaryDirectory() as t:
            t = Path(t).resolve()
            app, work = t / "받은 사람 PC" / "AnalysisSuite", t / "work"
            for folder in ("modules", "suite", "checks/samples/Comparison"):
                shutil.copytree(ROOT / folder, app / folder, ignore=shutil.ignore_patterns("__pycache__"))
            (work / "temp").mkdir(parents=True)
            names = [p.relative_to(app).as_posix() for top in ("modules", "suite") for p in (app / top).rglob("*") if p.is_file()]
            (app / "checks/release_files.json").write_text(json.dumps(dict.fromkeys(names, "")), "utf-8")
            (work / "child.py").write_text(self.CHILD, "utf-8")
            done = subprocess.run([sys.executable, "-X", "utf8", str(work / "child.py"), str(app), str(work), scenario, str(work / "out.json")],
                                  capture_output=True, timeout=120, cwd=work,
                                  env=dict(os.environ, LOCALAPPDATA=str(work / "local"), ANALYSIS_PRELAUNCH="0"))
            self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace")[-2000:])
            return json.loads((work / "out.json").read_text("utf-8"))

    def test_a_complete_copy_in_another_folder_opens_with_the_two_images(self):
        r = self.shared("complete")
        self.assertEqual((r["said"], r["before"], r["after"]), ([], "", ""))
        self.assertEqual(sorted(r["pair"]), ["A_Normal.png", "B_Defect.png"])
        self.assertIn("임시 폴더에서 실행 중", r["in_temp"])
        self.assertIn("AnalysisSuite_Windows_x64.exe", r["in_temp"])

    def test_a_program_file_gone_after_the_start_says_what_to_do(self):
        for scenario, gone in (("folder", "panel.py"), ("helper", "pair_compare.py")):
            with self.subTest(scenario):
                r = self.shared(scenario)
                self.assertIsNone(r["pair"])
                self.assertEqual(len(r["said"]), 1)
                for words in ("프로그램 파일이 없어졌습니다", gone, "AnalysisSuite_Windows_x64.exe", "다시 채워집니다", "오류 내용"):
                    self.assertIn(words, r["said"][0])
                self.assertNotIn("\n", r["status"])
                self.assertEqual(r["before"], "")
                self.assertIn("없습니다", r["after"])      # the next start says it at once

    def test_a_document_system_view_folder_is_said_at_the_start(self):
        """공유받은 PC의 실제 위치: …\\Documents\\DCTM\\view\\…\\AnalysisSuite."""
        from unittest import mock
        from suite import core
        with tempfile.TemporaryDirectory() as t, mock.patch("tempfile.gettempdir", return_value=str(Path(t) / "temp")):
            for place, said in (("DCTM/view/AnalysisSuite_v0.1/AnalysisSuite", True), ("dctm/View/AnalysisSuite", True),
                                ("DCTM/보관/AnalysisSuite", False), ("view/AnalysisSuite", False)):
                with self.subTest(place), mock.patch.object(core, "BASE", Path(t) / "Documents" / place):
                    self.assertEqual("보기용 폴더" in core.start_problem(), said)

    def test_other_errors_keep_their_own_words(self):
        r = self.shared("case")
        self.assertEqual((r["said"], r["status"]), (["첫 줄\n둘째 줄"], "첫 줄"))


class WorkFolder149(unittest.TestCase):
    """뮤즈 149-3 ②: 작업(분석 건)은 프로그램 폴더 밖 이 PC·이 Windows 사용자 폴더에 있음 — 허브에 위치를 보이고,
    프로그램 폴더 안을 고르면 경고 (새 버전으로 바꾸면 사라지고, 풀린 폴더째 공유하면 작업이 함께 넘어감)."""

    def setUp(self):
        import tkinter as tk
        from unittest import mock
        from suite.ui import Hub
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.prefs = self.dir / "prefs"
        self.patches = [mock.patch("suite.ui.user_dir", return_value=self.prefs),
                        mock.patch("suite.core.user_dir", return_value=self.prefs)]
        for p in self.patches:
            p.start()
        self.root = tk.Tk()
        self.root.withdraw()
        self.hub = Hub(self.root, self.dir / "store")
        self.root.update()

    def tearDown(self):
        from unittest import mock
        with mock.patch("tkinter.messagebox.askyesno", return_value=True):
            self.hub.request_close()
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_hub_shows_where_the_work_is_kept(self):
        text = self.hub.store_text.get()
        self.assertIn("작업 폴더", text)
        self.assertIn(str(self.dir / "store"), text)
        self.assertIn("프로그램 파일에는 들어가지 않", text)

    def test_a_folder_inside_the_program_asks_first_and_no_keeps_the_old_one(self):
        from unittest import mock
        from suite.core import BASE
        inside = BASE / "modules"
        before = self.hub.store
        with mock.patch("tkinter.filedialog.askdirectory", return_value=str(inside)), \
                mock.patch("tkinter.messagebox.askyesno", return_value=False) as ask:
            self.hub.change_store()
        self.assertEqual(ask.call_count, 1)
        self.assertIn("프로그램 폴더", ask.call_args[0][1])
        self.assertEqual(self.hub.store, before)        # (Windows: the temp path may be the 8.3 short name)
        self.assertFalse((self.prefs / "settings.json").exists())

    def test_yes_uses_it_and_the_hub_keeps_warning(self):
        from unittest import mock
        from suite.core import BASE
        inside = self.dir / "fake_program" / "work"
        inside.mkdir(parents=True)
        with mock.patch("suite.ui.inside_program", side_effect=lambda f: Path(f).resolve().is_relative_to(
                (self.dir / "fake_program").resolve())), \
                mock.patch("tkinter.filedialog.askdirectory", return_value=str(inside)), \
                mock.patch("tkinter.messagebox.askyesno", return_value=True):
            self.hub.change_store()
            self.assertEqual(self.hub.store, inside.resolve())
            self.assertIn("프로그램 폴더 안", self.hub.store_text.get())
        self.assertTrue((self.prefs / "settings.json").exists())

    def test_a_folder_outside_the_program_is_used_without_asking(self):
        from unittest import mock
        other = self.dir / "elsewhere"
        other.mkdir()
        with mock.patch("tkinter.filedialog.askdirectory", return_value=str(other)), \
                mock.patch("tkinter.messagebox.askyesno") as ask:
            self.hub.change_store()
        ask.assert_not_called()
        self.assertEqual(self.hub.store, other.resolve())
        self.assertIn(str(other.resolve()), self.hub.store_text.get())
        self.assertNotIn("프로그램 폴더 안", self.hub.store_text.get())

    def test_no_version_of_the_installed_program_can_hold_the_work(self):
        """Dot #295: the single EXE's program folder, earlier versions included, is refused — for both programs."""
        from unittest import mock
        before = self.hub.store
        with mock.patch("suite.core.user_dir", return_value=self.dir / "AnalysisSuite"):
            for product in ("AnalysisSuite", "RunTAT"):
                inside = self.dir / product / "program" / "0123456789ab" / "work"
                inside.mkdir(parents=True)
                with self.subTest(product), mock.patch("tkinter.filedialog.askdirectory", return_value=str(inside)), \
                        mock.patch("tkinter.messagebox.askyesno", return_value=True) as ask, \
                        mock.patch("tkinter.messagebox.showwarning") as said:
                    self.hub.change_store()
                    ask.assert_not_called()
                    self.assertIn("보관할 수 없습니다", said.call_args[0][1])
                    self.assertEqual(self.hub.store, before)
                    self.assertFalse((self.prefs / "settings.json").exists())

    def test_work_already_in_an_old_version_opens_and_is_told_to_move(self):
        from unittest import mock
        from suite.core import Project
        old = self.dir / "AnalysisSuite" / "program" / "0123456789ab" / "work"
        case = Project.create(old, "시료 1")
        with mock.patch("suite.core.user_dir", return_value=self.dir / "AnalysisSuite"):
            self.hub.store = old
            self.hub.show_store()
            self.hub.reload_projects()
            self.assertEqual([p.id for p in self.hub.projects], [case.id])
            self.assertIn("복사한 뒤 [보관 폴더 변경]", self.hub.store_text.get())
            with mock.patch("tkinter.filedialog.askdirectory", return_value="") as ask:
                self.hub.change_store()
            self.assertEqual(Path(ask.call_args[1]["initialdir"]), Path.home() / "Documents")

    def test_the_whole_warning_is_readable_at_every_window_width(self):
        """피클 #299: what to do stands at the end of the warning and was cut off at the right edge."""
        from unittest import mock
        label = self.hub.store_label
        self.root.deiconify()
        long = self.dir / "AnalysisSuite" / "program" / "0123456789ab" / ("보관 폴더 " * 8).strip() / "work"
        for rule in ("inside_installed", "inside_program"):
            with mock.patch("suite.ui.inside_installed", return_value=rule == "inside_installed"), \
                    mock.patch("suite.ui.inside_program", return_value=True):
                self.hub.store = long
                self.hub.show_store()
            first, warning = self.hub.store_text.get().split("\n")
            self.assertTrue(first.endswith(str(long)))
            # Dot #301: ⚠ 아이콘이 들어가면 글꼴에 따라 그 줄 전체가 그려지지 않고 줄바꿈 폭도 깨짐 → 일반 글자 '주의:'
            self.assertTrue(warning.startswith("주의:") and "[보관 폴더 변경]" in warning, warning)
            self.assertFalse(any(ord(ch) > 0xFFFF or 0x2600 <= ord(ch) <= 0x27BF for ch in warning), warning)
            heights = []
            for width in (1320, 1000, 1320):        # narrower, and wide again
                self.root.geometry(f"{width}x700")
                for _ in range(5):
                    self.root.update()
                with self.subTest(rule, width=width):
                    self.assertLessEqual(label.winfo_reqwidth(), label.winfo_width())
                    self.assertLessEqual(label.winfo_reqheight(), label.winfo_height())
                heights.append(label.winfo_height())
            self.assertEqual(heights[0], heights[2])

    def test_inside_program_rule(self):
        from suite.core import BASE, inside_program
        self.assertTrue(inside_program(BASE))
        self.assertTrue(inside_program(BASE / "modules" / "x"))
        self.assertFalse(inside_program(self.dir))
