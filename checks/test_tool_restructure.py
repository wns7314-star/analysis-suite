"""도구 재편 (뮤즈 지시 2026-12-16, 시안 2026-12-14) — 단계별 수용 검사.

단계 1 메뉴 재편: 허브 첫 카드가 두 장 겹쳐 비교이고 측정 데이터 분석 카드가 없으며, 기존 분석 건이 오류 없이 열린다.
단계 2 태그·패널 번호: 이미지마다 1클릭으로 [정상]/[불량]이 찍히고(다시 누르면 해제, 반대를 누르면 교체, 여러 장 한 번에),
같은 패널이면 패널 번호로 짝, 다르면 비움. 짝이 애매하면(같은 번호에 정상 또는 불량이 여럿) 경고. 파일명 제안은 표시만(자동 지정 없음).
태그·패널 번호는 저장 파일에 남고 다시 열면 복원. Excel에 구분·패널 열, 태그 없는 기존 흐름의 Excel은 지금과 같음.
단계 3 비교표: 태그 단 이미지로 평균(n)·차이(불량−정상)·변화율이 자동 계산(정상 2장·불량 1장 손계산과 같음), 확인 필요 값은
제외 개수와 함께, 같은 패널 쌍 차이 평균 보조 줄, 주의 배지(표본 적음 등). 결과 화면은 결론 한 줄 → 박스플롯 → 대표 이미지
→ 상세 표 → 주의 배지 순. 전문 용어(p·CI·Δ) 없이.
단계 4 기준·판정: 항목마다 허용 차이 ± 또는 규격 하한/상한을 넣으면 판정이 색과 문구로(기준 이내 초록 / 기준 초과
(+x 넘음) 빨강), 넣지 않으면 판정 없이 숫자만(‘기준 없음 — 숫자만 표시’). 지난 기준은 이 PC에 항목명+단위로 기억되어
‘지난번 기준’ 표시와 함께 불러와짐(그대로 두면 적용, 지우면 기준 없음). 기준을 바꾸면 바로 다시 계산.
단계 5 Excel·기록·허브: 태그를 단 Excel에는 ‘정상·불량 비교표’ 시트(화면 비교표와 같은 수치 — 확정값, 결론·주의·비고)와
막대그래프(정상 vs 불량 평균)가 있고, 태그가 없으면 시트도 기록도 없다(지금과 같음). 저장하면 비교표기록.json이 남고
허브 요약에 그 결론 한 줄, 결과 목록에서 열 수 있다. 구 그룹비교기록이 있는 건은 기존 결론 유지, 둘 다 있으면 최신이 대표.
단계 6 1페이지 요약: 비교 화면의 [1페이지 요약] 한 번으로 A4 한 장 HTML — 제목·날짜, 결론(기준 초과 강조), 비교표
축소판(화면과 같은 수치), 대표 이미지(정상 1·불량 1, 두 장 겹쳐 비교 캡처가 있으면 그것), 주의 배지, EDS 비교가 있으면
성분 차이 한 줄. 통합보고서(Excel)·PPT에도 같은 내용의 비교표 섹션.
단계 7 차이 영역: 두 장 겹쳐 비교 화면에서 [다르게 보이는 영역 표시]를 켜면 정렬된 두 장의 차이 윤곽과 면적률이
나오고, 민감도를 바꾸면 따라 바뀌며(위치를 옮기면 다시 계산), 캡처를 저장할 수 있다. ‘차이 있음’ 판정이 아니라
‘다르게 보이는 영역’임과 ‘정렬 상태에 따라 면적률이 달라질 수 있습니다’를 함께 적는다. 캡처는 1페이지 요약 대표 이미지.
단계 8 코드 정리: 여러 장 측정값 비교의 통계 판정 엔진(9종 상태·p·CI)과 측정 데이터 분석 도구 본체를 지우고, 옛 기록만
읽기 전용으로 남긴다(허브 ‘이전 측정 데이터 분석 기록 있음’·파일 열기·통합보고서/PPT 옛 기록, 구 그룹비교 결론). 메뉴·화면·
가이드 어디에도 p·CI·Δ 판정 문구가 없다. 설치본 예제 확인은 측정값 자동 읽기의 정상·불량 비교표 예제로 바뀐다.
"""
import json
import os
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def tk_root():
    import tkinter as tk
    root = tk.Tk()
    root.geometry("1400x900")
    return root


class MenuRestructure(unittest.TestCase):
    """단계 1: 메뉴·허브 순서."""

    def tearDown(self):
        import gc
        gc.collect()        # Tk 객체를 주 스레드에서 정리 (다른 스레드의 GC가 지우면 Tcl_AsyncDelete로 멈춤)

    def test_modules_order_and_titles(self):
        from suite.core import discover
        tools, errors = discover()
        self.assertEqual(errors, [])
        shown = [t.id for t in tools if not t.hidden]
        # Run · TAT 현황은 별도 프로그램(run_tat.py)으로 나감 (쥬드님 #277): 메뉴에 없음
        # 현미경 다른 점 찾기(시험판, 작업방 #404)는 맨 뒤에 더해짐: 기존 도구의 순서와 단계는 그대로
        self.assertEqual(shown, ["comparison", "ocr", "eds", "metrology", "image", "pattern_compare"])
        titles = {t.id: t.title for t in tools}
        self.assertEqual(titles["comparison"], "두 장 겹쳐 비교")
        comparison = next(t for t in tools if t.id == "comparison")
        self.assertNotIn("여러 장", comparison.description)
        # 단계 8: 측정 데이터 분석 도구는 삭제됨 — 메뉴에 나오지 않고(숨김 항목으로도 없음),
        # 옛 기록은 CleanupStage8 검사가 읽기 전용으로 계속 확인한다
        self.assertNotIn("statistics_tool", [t.id for t in tools])

    def test_hub_cards_and_menu(self):
        from suite import case_results
        from suite.core import Project
        from suite.ui import Hub
        self.assertEqual([tool for _group, tool in case_results.STEPS],
                         ["comparison", "ocr", "eds", "metrology", "image"])
        with tempfile.TemporaryDirectory() as t:
            root = tk_root()
            try:
                hub = Hub(root, Path(t))
                case = Project.create(t, "재편")
                hub.reload_projects(case.id)
                root.update()
                self.assertEqual(list(hub.step_cards), ["comparison", "ocr", "eds", "metrology", "image"])
                self.assertEqual(hub.step_cards["comparison"][1].cget("text"), "두 장 겹쳐 비교")
                self.assertNotIn("statistics_tool", hub.step_cards)
                menu = [i for g in hub.tool_tree.get_children() for i in hub.tool_tree.get_children(g)]
                self.assertEqual(menu[0], "comparison")
                self.assertEqual(menu[-1], "pattern_compare")
                self.assertNotIn("statistics_tool", menu)
                self.assertNotIn("runtat", menu)
                self.assertFalse(hub.tool_tree.exists("statistics_tool"))
                # 단계 8 뒤에는 숨김 도구가 없음 — 숨김(hidden) 도구는 여전히 메뉴에 안 나오는지 가짜 도구로 확인
                import dataclasses
                from unittest.mock import patch
                from suite import core
                real = core.discover()
                hidden = dataclasses.replace(real[0][0], id="hidden_tool", hidden=True)
                with patch("suite.ui.discover", return_value=(real[0] + [hidden], real[1])):
                    hub.reload_tools()
                self.assertFalse(hub.tool_tree.exists("hidden_tool"))
            finally:
                root.destroy()

    def test_an_old_case_with_old_records_opens_without_errors(self):
        """측정 데이터 분석·여러 장 비교 기록이 있는 기존 분석 건: 허브가 오류 없이 열리고 옛 결론은 그대로 남음."""
        from suite import case_results
        from suite.core import Project
        from suite.ui import Hub
        with tempfile.TemporaryDirectory() as t:
            case = Project.create(t, "옛 건")
            old = case.output_dir("statistics_tool") / "20261201_090000"
            old.mkdir(parents=True)
            (old / "재현기록.json").write_text(json.dumps({"chart": {}, "rows": 3}, ensure_ascii=False), "utf-8")
            status = case_results.case_status(case)
            self.assertTrue(status["statistics_tool"]["done"])
            # 단계 8(뮤즈 83·132번): 결론 순서에서는 빠지고, 옛 기록은 ‘있음’으로 계속 보임 (보호 의도: 옛 건이 오류 없이 열리고
            # 옛 기록이 사라지지 않음 — 결론 순서에 남아 있는지 대신 표시를 확인)
            self.assertNotIn("statistics_tool", case_results.CONCLUSION_ORDER)
            self.assertEqual(status["statistics_tool"]["summary"], "이전 측정 데이터 분석 기록 있음 (1건)")
            root = tk_root()
            try:
                hub = Hub(root, Path(t))
                hub.reload_projects(case.id)
                root.update()
                hub.update_progress()
                root.update()
                self.assertNotIn("진행 현황을 읽지 못했습니다", hub.status.get())
                self.assertFalse(hub.status.get().startswith("등록 오류"))
                # 피클 #139 권장 A: 옛 기록 ‘있음’이 허브 화면(진행 줄)에 실제로 보임 — case_status 문자열만으로는 못 잡았음
                self.assertIn("이전 측정 데이터 분석 기록 있음 (1건)", hub.counts.get())
            finally:
                root.destroy()

    def test_a_case_without_old_records_shows_no_old_record_note(self):
        from suite.core import Project
        from suite.ui import Hub
        with tempfile.TemporaryDirectory() as t:
            case = Project.create(t, "새 건")
            root = tk_root()
            try:
                hub = Hub(root, Path(t))
                hub.reload_projects(case.id)
                root.update()
                hub.update_progress()
                self.assertNotIn("이전 측정 데이터 분석", hub.counts.get())
                self.assertIn("완료 단계 0/5", hub.counts.get())
            finally:
                root.destroy()

    def test_comparison_opens_as_one_two_image_screen(self):
        """비교 도구는 탭 없이 두 장 겹쳐 비교 한 화면 (수정 전: 여러 장 측정값 비교가 첫 탭)."""
        import tkinter as tk
        from tkinter import ttk
        sys.path[:0] = [str(ROOT / "modules" / "comparison"), str(ROOT / "modules" / "metrology")]
        import panel as comparison_panel
        from suite.core import Project
        with tempfile.TemporaryDirectory() as t:
            case = Project.create(t, "두 장")
            root = tk_root()
            try:
                app = comparison_panel.build_panel(root, case, None)
                root.update()
                self.assertTrue(hasattr(app, "pair"))
                self.assertFalse(hasattr(app, "group"))

                def notebooks(widget):
                    found = [widget] if isinstance(widget, ttk.Notebook) else []
                    for child in widget.winfo_children():
                        found += notebooks(child)
                    return found

                texts = [nb.tab(i, "text") for nb in notebooks(root) for i in range(nb.index("end"))]
                self.assertFalse(any("여러 장" in x for x in texts), texts)
                app.close_panel()
            finally:
                root.destroy()

    def test_roles_are_set_on_the_two_image_screen(self):
        """뮤즈 결정 (A): A·B 옆 [정상]/[불량] — 선택 사항(안 누르면 A/B 비교), 사용자가 눌러야 정해지고, 다시 누르면 풀림,
        다시 열어도 남음. 정상끼리면 정상·불량 비교가 아님."""
        import tkinter as tk
        from PIL import Image
        sys.path[:0] = [str(ROOT / "modules" / "comparison"), str(ROOT / "modules" / "metrology")]
        import pair_panel
        from suite.core import Project
        with tempfile.TemporaryDirectory() as t:
            case = Project.create(t, "역할")
            files = []
            for name in ("one", "two"):
                path = Path(t) / f"{name}.png"
                Image.new("RGB", (320, 240), (90, 90, 90)).save(path)
                files.append(path)
            case.add_inputs(files)
            root = tk_root()
            try:
                frame = tk.Frame(root); frame.pack(fill="both", expand=True)
                p = pair_panel.PairPanel(frame, case); root.update()
                self.assertEqual(p.model["difference"], "B − A")
                self.assertFalse(p.role_vars[("a", "normal")].get())
                self.assertIn("A·B로 비교", p.note_roles)
                p.set_role("a", "normal"); p.set_role("b", "defect"); root.update()
                self.assertTrue(p.model["confirmed"])
                self.assertEqual((p.titles["a"].cget("text"), p.titles["b"].cget("text")), ("정상 A", "불량 B"))
                self.assertTrue(p.role_vars[("b", "defect")].get())
                self.assertEqual(p.note_roles, "")
                p.close(); frame.destroy()
                frame = tk.Frame(root); frame.pack(fill="both", expand=True)
                again = pair_panel.PairPanel(frame, case); root.update()            # reopened: still what the user said
                self.assertTrue(again.model["confirmed"])
                again.set_role("b", "defect"); root.update()                         # pressed again: not known
                self.assertFalse(again.model["confirmed"])
                self.assertEqual(again.titles["b"].cget("text"), "B (역할 미확인)")
                again.set_role("b", "normal"); root.update()                          # two normals: never a defect comparison
                self.assertEqual(again.model["difference"], "B − A")
                again.close()
            finally:
                root.destroy()

    def test_comparison_guide_is_about_the_two_image_screen(self):
        guide = json.loads((ROOT / "modules" / "comparison" / "guide.json").read_text("utf-8"))
        text = json.dumps(guide, ensure_ascii=False)
        steps = json.dumps(guide["steps"], ensure_ascii=False) + guide["example"]
        self.assertNotIn("여러 장 측정값 비교", text)
        self.assertNotIn("여러 장", steps)
        self.assertIn("두 장", text)
        for old in ("Δ", "신뢰구간", "독립 단위", "경향"):
            self.assertNotIn(old, text)



# ---------------------------------------------------------------- 단계 2: 태그·패널 번호 (측정값 자동 읽기)

def ocr_paths():
    for p in (ROOT / "modules" / "ocr", ROOT / "modules" / "ocr" / "tests"):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))


def scan_result(path, value=101.0, shade=120):
    """A read image with one height (synthetic): the file exists, so it can go in an Excel."""
    from PIL import Image
    ocr_paths()
    from measurement_ocr_v2 import MeasurementDetection, ImageScanResult, Box, file_sha256
    Image.new("RGB", (1000, 800), (shade, shade, shade)).save(path)
    d = MeasurementDetection(f"{path.stem}-1", Box(460, 390, 80, 20), 1000, 800, order=1,
                             value_text=f"{value:g}", unit="nm", confidence=.99)
    return ImageScanResult(path, path.stem, 1, 1000, 800, detections=[d], source_sha256=file_sha256(path))


class TagRules(unittest.TestCase):
    """단계 2: 태그·짝·경고 규칙 (화면·저장이 같은 규칙을 씀)."""

    def test_filename_suggestion_is_only_a_suggestion(self):
        ocr_paths()
        import image_tags as it
        cases = {"N1_정상.png": "정상", "panel3_NG.tif": "불량", "Normal_02.jpg": "정상", "nor-1.png": "정상",
                 "defect_a.png": "불량", "불량부 2.png": "불량", "sample.png": "", "정상_불량.png": "",
                 "SNG01.png": "", "minor.png": "", "OK_NG_정상.png": ""}
        for name, want in cases.items():
            self.assertEqual(it.suggest_from_name(name), want, name)

    def test_panel_numbers(self):
        ocr_paths()
        import image_tags as it
        self.assertEqual(it.normalize_panel(" 03 "), "3")
        self.assertEqual(it.normalize_panel(""), "")
        for bad in ("abc", "-1", "0", "1.5"):
            with self.assertRaises(ValueError):
                it.normalize_panel(bad)

    def test_counts_pairs_and_ambiguous_panels(self):
        from types import SimpleNamespace as R
        ocr_paths()
        import image_tags as it
        rows = [R(tag="정상", panel="3", selected=True), R(tag="불량", panel="3", selected=True),
                R(tag="정상", panel="4", selected=True), R(tag="정상", panel="4", selected=True),
                R(tag="불량", panel="4", selected=True), R(tag="불량", panel="5", selected=True),
                R(tag="불량", panel="5", selected=True), R(tag="", panel="", selected=True),
                R(tag="정상", panel="", selected=True), R(tag="불량", panel="9", selected=False)]
        self.assertEqual(it.summary(rows), "정상 4장 · 불량 4장 · 미지정 1장")
        self.assertEqual(it.pairs(rows), {"3": (0, 1)})
        self.assertEqual(it.warnings(rows), ["패널 4에 정상이 2장입니다 — 번호를 확인하세요",
                                             "패널 5에 불량이 2장입니다 — 번호를 확인하세요"])
        self.assertEqual([it.panel_label(rows, i) for i in range(len(rows))],
                         ["패널 3 · 쌍", "패널 3 · 쌍", "패널 4 · 확인", "패널 4 · 확인", "패널 4 · 확인",
                          "패널 5 · 확인", "패널 5 · 확인", "", "", "패널 9"])
        self.assertEqual(it.summary([]), "정상 0장 · 불량 0장 · 미지정 0장")


class ReviewScreenTags(unittest.TestCase):
    """단계 2: 후보·값 검토 화면 — 1클릭 태그, 일괄 지정, 패널 번호, 짝·경고, 파일명 제안(표시만)."""

    def setUp(self):
        import tkinter as tk
        from unittest.mock import patch
        ocr_paths()
        import display_measurement_automator_v2 as gui
        self.gui = gui
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        d = Path(self.temp.name)
        self.results = [scan_result(d / "A_정상.png", 101), scan_result(d / "B.png", 103),
                        scan_result(d / "C_NG.png", 130)]
        self.root = tk_root()
        self.addCleanup(self.root.destroy)
        for target in (patch.object(tk.Misc, "wait_window", return_value=None),
                       patch.object(gui.messagebox, "showinfo", return_value="ok")):
            target.start()
            self.addCleanup(target.stop)
        self.dialog = gui.ReviewDialog(self.root, self.results, None)
        self.root.update()

    def click(self, row, column):
        tree = self.dialog.image_tree
        tree.see(str(row))
        self.root.update()
        x, y, w, h = tree.bbox(str(row), column)
        tree.event_generate("<Button-1>", x=x + w // 2, y=y + h // 2)
        tree.event_generate("<ButtonRelease-1>", x=x + w // 2, y=y + h // 2)
        self.root.update()

    def cell(self, row, column):
        return self.dialog.image_tree.set(str(row), column)

    def test_one_click_tags_toggle_and_replace(self):
        dialog = self.dialog
        self.assertEqual(dialog.tag_summary_var.get(), "정상 0장 · 불량 0장 · 미지정 3장")
        self.click(1, "normal")                                              # one click: tagged
        self.assertEqual(dialog.results[1].tag, "정상")
        self.assertIn("정상", self.cell(1, "normal"))
        self.assertEqual(dialog.tag_summary_var.get(), "정상 1장 · 불량 0장 · 미지정 2장")
        self.click(1, "normal")                                              # the same again: cleared
        self.assertEqual(dialog.results[1].tag, "")
        self.click(1, "normal"); self.click(1, "defect")                     # the other one: replaced
        self.assertEqual(dialog.results[1].tag, "불량")
        self.assertNotEqual(self.cell(1, "normal"), self.cell(1, "defect"))
        self.assertEqual(self.results[1].tag, "")                            # the tool's results only on 검토 완료

    def test_filename_suggestion_is_shown_never_applied(self):
        dialog = self.dialog
        self.assertEqual([r.tag for r in dialog.results], ["", "", ""])
        self.assertIn("?", self.cell(0, "normal"))                          # ‘정상?’ beside A_정상.png
        self.assertIn("?", self.cell(2, "defect"))
        self.assertNotIn("?", self.cell(1, "normal") + self.cell(1, "defect"))
        dialog.image_tree.selection_set("0"); dialog.image_tree.focus("0"); self.root.update()
        self.assertIn("파일명", dialog.tag_hint_var.get())
        self.click(0, "normal")
        self.assertEqual(dialog.results[0].tag, "정상")
        self.assertNotIn("?", self.cell(0, "normal"))

    def test_several_images_at_once(self):
        dialog = self.dialog
        dialog.image_tree.selection_set(("0", "2")); self.root.update()
        dialog.tag_buttons["불량"].invoke(); self.root.update()
        self.assertEqual([r.tag for r in dialog.results], ["불량", "", "불량"])
        dialog.tag_buttons["정상"].invoke(); self.root.update()
        self.assertEqual([r.tag for r in dialog.results], ["정상", "", "정상"])
        dialog.tag_buttons["정상"].invoke(); self.root.update()             # all already 정상: pressed again clears
        self.assertEqual([r.tag for r in dialog.results], ["", "", ""])

    def test_panel_numbers_pair_and_warn(self):
        dialog = self.dialog
        self.click(0, "normal"); self.click(2, "defect")
        for row in (0, 2):
            dialog.image_tree.selection_set(str(row)); dialog.image_tree.focus(str(row)); self.root.update()
            dialog.panel_var.set("3"); dialog.panel_apply_button.invoke(); self.root.update()
        self.assertEqual((dialog.results[0].panel, dialog.results[2].panel), ("3", "3"))
        self.assertEqual(self.cell(0, "panel"), "패널 3 · 쌍")
        self.assertEqual(self.cell(2, "panel"), "패널 3 · 쌍")
        self.assertEqual(self.cell(1, "panel"), "")                          # empty = another panel
        self.assertEqual(dialog.tag_warning_var.get(), "")
        self.click(1, "normal")
        dialog.image_tree.selection_set("1"); dialog.image_tree.focus("1"); self.root.update()
        dialog.panel_var.set("3"); dialog.panel_apply_button.invoke(); self.root.update()
        self.assertIn("패널 3에 정상이 2장입니다", dialog.tag_warning_var.get())
        self.assertEqual(self.cell(2, "panel"), "패널 3 · 확인")              # never paired at random
        dialog.panel_var.set("abc"); dialog.panel_apply_button.invoke(); self.root.update()
        self.assertEqual(dialog.results[1].panel, "3")                       # not a number: not taken
        self.assertIn("숫자", dialog.tag_hint_var.get())
        dialog.panel_clear_button.invoke(); self.root.update()
        self.assertEqual(dialog.results[1].panel, "")
        self.assertEqual(dialog.tag_warning_var.get(), "")

    def test_next_defect_gets_the_panel_as_a_suggestion_only(self):
        dialog = self.dialog
        self.click(0, "normal"); self.click(2, "defect")
        dialog.image_tree.selection_set("0"); dialog.image_tree.focus("0"); self.root.update()
        dialog.panel_var.set("7"); dialog.panel_apply_button.invoke(); self.root.update()
        self.assertEqual(dialog.results[2].panel, "")
        dialog.image_tree.selection_set("2"); dialog.image_tree.focus("2"); self.root.update()
        self.assertIn("7", dialog.tag_hint_var.get())
        self.assertEqual(dialog.panel_var.get(), "7")                        # offered in the box…
        self.assertEqual(dialog.results[2].panel, "")                        # …taken only when applied
        dialog.panel_apply_button.invoke(); self.root.update()
        self.assertEqual(self.cell(2, "panel"), "패널 7 · 쌍")

    def test_tags_reach_the_tool_on_accept(self):
        self.click(0, "normal")
        self.dialog._accept()
        self.assertEqual(self.dialog.results[0].tag, "정상")


class TagsSavedAndRestored(unittest.TestCase):
    """단계 2: 태그·패널 번호는 저장 파일(Excel 구분·패널 열 + 이미지_태그.json)에 남고 다시 열면 복원."""

    def heads_and_rows(self, out):
        from openpyxl import load_workbook
        sheet = load_workbook(out)["측정 데이터"]
        heads = [c.value for c in sheet[1]]
        rows = [dict(zip(heads, r)) for r in sheet.iter_rows(min_row=2, values_only=True) if r[0] != "평균"]
        return heads, rows

    def test_excel_has_tag_columns_and_untagged_excel_is_as_before(self):
        ocr_paths()
        from measurement_ocr_v2 import export_excel
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            results = [scan_result(d / "n1.png", 101), scan_result(d / "d1.png", 130)]
            for compact in (True, False):
                for cell in (None, (17, 80)):
                    plain = d / f"plain_{compact}_{cell}.xlsx"
                    export_excel(results, plain, overwrite=True, compact=compact, image_cell=cell)
                    heads, rows = self.heads_and_rows(plain)
                    self.assertNotIn("구분", heads)
                    self.assertNotIn("패널", heads)
                    results[0].tag, results[0].panel = "정상", "3"
                    results[1].tag = "불량"
                    tagged = d / f"tagged_{compact}_{cell}.xlsx"
                    export_excel(results, tagged, overwrite=True, compact=compact, image_cell=cell)
                    theads, trows = self.heads_and_rows(tagged)
                    self.assertEqual([h for h in theads if h not in ("구분", "패널")], heads)   # nothing else moves
                    self.assertEqual(theads[-3:], ["구분", "패널", "행 ID"])
                    self.assertEqual([(r["구분"], r["패널"]) for r in trows], [("정상", "3"), ("불량", None)])
                    for a, b in zip(rows, trows):                                            # the values unchanged
                        self.assertEqual({k: v for k, v in a.items() if k != "측정 이미지"},
                                         {k: v for k, v in b.items() if k not in ("구분", "패널", "측정 이미지")})
                    results[0].tag = results[0].panel = results[1].tag = ""

    def test_hub_never_reads_the_tag_column_as_a_value(self):
        from suite import case_results
        self.assertIn("구분", case_results.OCR_META)
        self.assertIn("패널", case_results.OCR_META)

    def test_reopened_tool_restores_tags_and_panels(self):
        import tkinter as tk
        from unittest.mock import patch
        ocr_paths()
        import display_measurement_automator_v2 as gui
        import image_tags as it
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            out = d / "out"; out.mkdir()
            paths = [d / "n1.png", d / "d1.png", d / "x.png"]
            root = tk_root()
            try:
                with patch.object(tk.Misc, "wait_window", return_value=None):
                    app = gui.MeasurementAutomatorApp(root, output_dir=out)
                    app.results = [scan_result(p, 100 + k) for k, p in enumerate(paths)]
                    dialog = gui.ReviewDialog(root, app.results, None)
                    dialog.results[0].tag, dialog.results[0].panel = "정상", "2"
                    dialog.results[1].tag, dialog.results[1].panel = "불량", "2"
                    dialog._accept()
                    app._apply_review(dialog)
                self.assertTrue((out / it.TAG_FILE).exists())
                app.root.update()
                fresh = gui.MeasurementAutomatorApp(root, output_dir=out)     # opened again, read again
                fresh.events.put(("done", [scan_result(p, 100 + k) for k, p in enumerate(paths[:2])]
                                  + [scan_result(paths[2], 102, shade=40)]))
                fresh._poll_events()
                self.assertEqual([(r.tag, r.panel) for r in fresh.results], [("정상", "2"), ("불량", "2"), ("", "")])
                self.assertIn("태그", fresh.status_var.get())
                # an original replaced since it was tagged: its tag is not put on the new picture
                scan_result(paths[0], 100, shade=200)
                again = gui.MeasurementAutomatorApp(root, output_dir=out)
                again.events.put(("done", [scan_result(paths[0], 100, shade=200), scan_result(paths[1], 101)]))
                again._poll_events()
                self.assertEqual([(r.tag, r.panel) for r in again.results], [("", ""), ("불량", "2")])
            finally:
                root.destroy()

    def test_ocr_guide_explains_tags(self):
        guide = json.loads((ROOT / "modules" / "ocr" / "guide.json").read_text("utf-8"))
        text = json.dumps(guide["steps"], ensure_ascii=False)
        self.assertIn("[정상]", text)
        self.assertIn("[불량]", text)
        self.assertIn("패널 번호", text)


class PairScreenTidy(unittest.TestCase):
    """단계 2 (피클 단계 1 메모 N1·N2): 두 장 겹쳐 비교 윗줄."""

    def open_pair(self, size):
        import tkinter as tk
        from PIL import Image
        sys.path[:0] = [str(ROOT / "modules" / "comparison"), str(ROOT / "modules" / "metrology")]
        import pair_panel
        from suite.core import Project
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        case = Project.create(t.name, "윗줄")
        files = []
        for name in ("one", "two"):
            path = Path(t.name) / f"{name}_긴_파일_이름_정상부_측정용_이미지.png"
            Image.new("RGB", (320, 240), (90, 90, 90)).save(path)
            files.append(path)
        case.add_inputs(files)
        root = tk.Tk()
        root.geometry(size)
        self.addCleanup(root.destroy)
        frame = tk.Frame(root); frame.pack(fill="both", expand=True)
        p = pair_panel.PairPanel(frame, case)
        root.update()
        self.addCleanup(p.close)
        return root, p

    def test_n1_save_button_stays_whole_when_roles_are_not_known(self):
        """피클 N1: 허브 기본 창 1320×850, 역할 미확인 — 윗줄이 넘쳐 [비교 저장]이 ‘비교 ㅈ’로 잘림(수정 전 85px 중 44px)."""
        import tkinter as tk
        from PIL import Image
        from suite.core import Project
        from suite.ui import Hub
        with tempfile.TemporaryDirectory() as t:
            case = Project.create(t, "윗줄")
            files = []
            for name in ("one", "two"):
                path = Path(t) / f"{name}_긴_파일_이름_정상부_측정용_이미지.png"
                Image.new("RGB", (320, 240), (90, 90, 90)).save(path)
                files.append(path)
            case.add_inputs(files)
            root = tk.Tk()
            root.geometry("1320x850")
            try:
                hub = Hub(root, Path(t))
                hub.reload_projects(case.id)
                root.update()
                hub.choose_tool(next(x for x in hub.tools if x.id == "comparison"))
                for _ in range(5):
                    root.update()
                p = hub.active.app.pair
                self.assertFalse(p.model["confirmed"])
                button = p.save_button
                # whatever the fonts (they differ between PCs): the button takes its room first, so it is never the
                # one squeezed when the row runs short
                self.assertIs(button.master.pack_slaves()[0], button)
                self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth())
                self.assertLessEqual(button.winfo_x() + button.winfo_width(), button.master.winfo_width())
                # nothing cut at 1320 wide. A smaller screen (the Windows CI desktop) keeps the window narrower than
                # asked; the hub's side list is fixed, so the row gets every pixel the window lacks — count them back.
                lacking = max(0, 1320 - root.winfo_width())
                self.assertLessEqual(button.master.winfo_reqwidth(), button.master.winfo_width() + lacking,
                                     f"창 {root.winfo_width()}px · 윗줄 {button.master.winfo_width()}px")
            finally:
                root.destroy()

    def test_n2_role_buttons_look_like_buttons(self):
        from tkinter import ttk
        root, p = self.open_pair("1400x900")

        def toggles(widget):
            found = [widget] if isinstance(widget, ttk.Checkbutton) and widget.cget("text") in ("정상", "불량") else []
            for child in widget.winfo_children():
                found += toggles(child)
            return found

        found = toggles(p.frame)
        self.assertEqual(len(found), 4)
        for w in found:
            self.assertNotEqual(str(w.cget("style")), "Toolbutton")   # a flat word: read as a label, not a control



# ---------------------------------------------------------------- 단계 3: 정상·불량 비교표

def tagged(path, value, tag="", panel="", review=False, selected=True, unit="nm"):
    r = scan_result(path, value)
    r.tag, r.panel, r.selected = tag, panel, selected
    d = r.detections[0]
    d.unit = unit
    if review:
        d.review_required = True
        d.note = "신뢰도 낮음 · 확인 필요"
    return r


class ComparisonTable(unittest.TestCase):
    """단계 3: 비교표 계산 (손계산과 같아야 함). 합성 자료."""

    def setUp(self):
        ocr_paths()
        import tag_compare
        self.tc = tag_compare
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.d = Path(self.temp.name)

    def base(self):
        d = self.d
        return [tagged(d / "N1.png", 101, "정상"), tagged(d / "N2.png", 104, "정상"),
                tagged(d / "D1.png", 130, "불량"),
                tagged(d / "U.png", 999),                                   # no tag: not in the table
                tagged(d / "X.png", 500, "정상", selected=False)]          # not used: not in the table

    def test_two_normals_one_defect_match_the_hand_calculation(self):
        out = self.tc.compare(self.base())
        self.assertTrue(out.ready)
        (item,) = out.items
        self.assertEqual((item.label, item.unit), ("높이 1", "nm"))
        self.assertEqual((item.normal.n, item.defect.n), (2, 1))
        self.assertAlmostEqual(item.normal.mean, 102.5)                  # (101 + 104) / 2
        self.assertAlmostEqual(item.defect.mean, 130.0)
        self.assertAlmostEqual(item.diff, 27.5)                           # 130 − 102.5
        self.assertAlmostEqual(item.pct, 27.5 / 102.5 * 100)              # +26.83 %
        self.assertEqual(item.conclusion, "높이 1: 정상 102.5 → 불량 130 nm (+27.5, +26.8%)")
        self.assertEqual((out.normal_images, out.defect_images), (2, 1))
        self.assertIn("⚠ 표본 적음: 정상 2장 · 불량 1장 — 경향 참고용입니다", out.badges)
        for word in ("p값", "p =", "CI", "신뢰구간", "Δ", "유의"):
            self.assertNotIn(word, " ".join(out.badges + [i.conclusion for i in out.items]))

    def test_values_to_check_are_left_out_and_counted(self):
        rows = self.base() + [tagged(self.d / "N3.png", 200, "정상", review=True)]
        out = self.tc.compare(rows)
        (item,) = out.items
        self.assertEqual(item.normal.n, 2)
        self.assertAlmostEqual(item.normal.mean, 102.5)                  # 200 (확인 필요) not in the mean
        self.assertEqual(item.normal.excluded, 1)
        self.assertEqual(item.note, "확인 필요 1개 제외")
        self.assertIn("⚠ 확인 필요 값 1개를 빼고 계산했습니다", out.badges)

    def test_same_panel_pairs_get_their_own_line(self):
        d = self.d
        rows = [tagged(d / "N1.png", 101, "정상", "1"), tagged(d / "D1.png", 130, "불량", "1"),
                tagged(d / "N2.png", 104, "정상", "2"), tagged(d / "D2.png", 135, "불량", "2"),
                tagged(d / "N3.png", 102, "정상", "3"), tagged(d / "N4.png", 103, "정상", "3"),
                tagged(d / "D3.png", 140, "불량", "3")]                     # panel 3 is ambiguous: no pair
        out = self.tc.compare(rows)
        (item,) = out.items
        self.assertEqual(item.pairs, 2)
        self.assertAlmostEqual(item.pair_diff, 30.0)                      # (29 + 31) / 2
        self.assertEqual(item.pair_line, "같은 패널 쌍 차이 평균 +30 (2쌍)")
        self.assertIn("⚠ 같은 패널 쌍 2쌍 포함 — 쌍 차이 평균도 함께 보세요", out.badges)
        self.assertIn("⚠ 패널 3에 정상이 2장입니다 — 쌍 계산에서 뺐습니다", out.badges)

    def test_spread_in_plain_words(self):
        d = self.d

        def phrase(normal, defect):
            rows = [tagged(d / f"n{k}.png", v, "정상") for k, v in enumerate(normal)] + \
                   [tagged(d / f"d{k}.png", v, "불량") for k, v in enumerate(defect)]
            return self.tc.compare(rows).items[0].spread

        self.assertEqual(phrase([100, 101, 102], [130, 131, 132]), "차이가 뚜렷해요")
        self.assertEqual(phrase([100, 104, 108, 112], [106, 110, 114, 118]), "차이는 작아요")
        self.assertEqual(phrase([100, 110, 120], [105, 115, 125]), "겹쳐서 뚜렷하지 않아요")
        self.assertEqual(phrase([100], [130, 131]), "장수가 적어 퍼짐은 비교하지 않았어요")

    def test_unbalanced_counts_and_no_tags(self):
        d = self.d
        rows = [tagged(d / f"n{k}.png", 100 + k, "정상") for k in range(6)] + [tagged(d / "d.png", 130, "불량")]
        self.assertIn("⚠ 정상·불량 장수 차이가 큽니다 (정상 6장 · 불량 1장)", self.tc.compare(rows).badges)
        empty = self.tc.compare([tagged(d / "a.png", 1), tagged(d / "b.png", 2, "정상")])
        self.assertFalse(empty.ready)
        self.assertEqual(empty.message, "이미지에 [정상]/[불량]을 표시하면 비교표가 자동으로 만들어집니다")
        self.assertEqual(empty.items, [])

    def test_mixed_units_are_not_averaged(self):
        d = self.d
        rows = [tagged(d / "n1.png", 101, "정상"), tagged(d / "n2.png", 0.104, "정상", unit="µm"),
                tagged(d / "d1.png", 130, "불량")]
        (item,) = self.tc.compare(rows).items
        self.assertIsNone(item.diff)
        self.assertIn("단위", item.conclusion)
        # 다츠 단계 3 검토: no number may stand for the mixed values anywhere (101 nm and 0.104 µm gave ‘50.55 (2)’)
        self.assertIsNone(item.normal_mean)
        self.assertIsNone(item.defect_mean)
        self.assertIsNone(item.pct)
        self.assertIsNone(item.pair_diff)
        self.assertEqual((item.normal.n, item.defect.n), (2, 1))           # the image counts still show


class ComparisonScreen(unittest.TestCase):
    """단계 3: 결과 화면 — 결론 한 줄 → 박스플롯 → 대표 이미지 → 상세 표 → 주의 배지."""

    def setUp(self):
        import tkinter as tk
        ocr_paths()
        import compare_view
        self.cv = compare_view
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        d = Path(self.temp.name)
        self.rows = [tagged(d / "N1.png", 101, "정상"), tagged(d / "N2.png", 104, "정상"),
                     tagged(d / "D1.png", 130, "불량"), tagged(d / "N3.png", 200, "정상", review=True)]
        self.root = tk_root()
        self.addCleanup(self.root.destroy)
        self.frame = tk.Frame(self.root)
        self.frame.pack(fill="both", expand=True)

    def test_order_numbers_plot_images_and_badges(self):
        view = self.cv.ComparisonView(self.frame, self.rows)
        self.root.update()
        self.assertEqual(view.section_order(), ["결론", "그래프", "대표 이미지", "상세 표", "주의"])
        self.assertEqual(view.conclusion_texts(), ["높이 1: 정상 102.5 → 불량 130 nm (+27.5, +26.8%)"])
        canvas = view.plot
        self.assertTrue(canvas.find_withtag("normal_point") and canvas.find_withtag("defect_point"))
        self.assertEqual(len(canvas.find_withtag("normal_point")), 2)     # one dot per image (확인 필요 제외)
        texts = [canvas.itemcget(i, "text") for i in canvas.find_all() if canvas.type(i) == "text"]
        self.assertTrue(any("장수가 적어" in t or "뚜렷" in t or "작아요" in t for t in texts), texts)
        self.assertEqual(len(view.thumbs), 2)                               # 정상 1장 · 불량 1장
        rows = [view.table.item(i, "values") for i in view.table.get_children()]
        # 단계 4 added 기준·판정 after these seven cells; the numbers and the note are checked as before
        self.assertIn(("높이 1", "nm", "102.5 (2)", "130 (1)", "+27.5", "+26.8%", "확인 필요 1개 제외"),
                      [tuple(str(x) for x in r)[:7] for r in rows])
        badges = view.badge_texts()
        self.assertIn("⚠ 표본 적음: 정상 2장 · 불량 1장 — 경향 참고용입니다", badges)
        self.assertIn("⚠ 확인 필요 값 1개를 빼고 계산했습니다", badges)
        shown = " ".join(view.conclusion_texts() + badges + texts)
        for word in ("p값", "CI", "신뢰구간", "Δ", "유의확률"):
            self.assertNotIn(word, shown)

    def test_mixed_units_show_no_number_in_the_table(self):
        """다츠 단계 3 검토(56번): 높이에 정상 101 nm·0.104 µm, 불량 130 nm — 결론은 ‘평균 없음’인데 상세 표는
        정상 50.55 (2)를 보였음. 표의 평균·차이·변화율·쌍 평균 모두 수치 없음, 장수만."""
        d = Path(self.temp.name)
        rows = [tagged(d / "m1.png", 101, "정상", "1"), tagged(d / "m2.png", 0.104, "정상", unit="µm"),
                tagged(d / "m3.png", 130, "불량", "1")]
        view = self.cv.ComparisonView(self.frame, rows)
        self.root.update()
        self.assertIn("단위", view.conclusion_texts()[0])
        values = [tuple(str(x) for x in view.table.item(i, "values")) for i in view.table.get_children()]
        self.assertEqual(len(values), 1)                                       # no pair line with a number either
        item, _unit, normal, defect, diff, pct, note = values[0][:7]       # 단계 4: 기준·판정 cells follow
        self.assertEqual((item, normal, defect, diff, pct), ("높이 1", "— (2)", "— (1)", "—", "—"))
        self.assertIn("단위", note)
        for cell in values[0]:
            self.assertNotIn("50.55", cell)

    def test_details_start_folded(self):
        """뮤즈 결정(60번, 승인 목업): 상세 표는 항목 수와 상관없이 접힌 채 시작 — 결론 한 줄과 박스플롯이 먼저.
        (단계 3 처음 구현은 6항목 이하면 펼쳐 시작했음)"""
        view = self.cv.ComparisonView(self.frame, self.rows)
        self.root.update()
        self.assertFalse(view.details_open())                               # one item: still folded
        self.assertFalse(view.table_box.winfo_ismapped())
        view.toggle_details(); self.root.update()
        self.assertTrue(view.details_open())
        self.assertTrue(view.table_box.winfo_ismapped())
        view.toggle_details(); self.root.update()
        self.assertFalse(view.details_open())

    def test_without_tags_only_the_one_line(self):
        for r in self.rows:
            r.tag = ""
        view = self.cv.ComparisonView(self.frame, self.rows)
        self.root.update()
        self.assertEqual(view.conclusion_texts(), ["이미지에 [정상]/[불량]을 표시하면 비교표가 자동으로 만들어집니다"])
        self.assertIsNone(view.plot)

    def test_the_tool_opens_it(self):
        import tkinter as tk
        from unittest.mock import patch
        import display_measurement_automator_v2 as gui
        with patch.object(tk.Misc, "wait_window", return_value=None):
            app = gui.MeasurementAutomatorApp(self.root)
            self.assertEqual(str(app.compare_button.cget("state")), "disabled")
            app.events.put(("done", self.rows))
            app._poll_events()
            self.assertEqual(str(app.compare_button.cget("state")), "normal")
            app.compare_button.invoke()
            self.root.update()
            self.assertEqual(app.compare_view.conclusion_texts()[0],
                             "높이 1: 정상 102.5 → 불량 130 nm (+27.5, +26.8%)")


@contextmanager
def opened_reviews():
    """The review screens opened meanwhile."""
    from unittest.mock import patch
    import display_measurement_automator_v2 as gui
    made, build = [], gui.ReviewDialog.__init__

    def init(self, *a, **k):
        made.append(self)
        build(self, *a, **k)
    with patch.object(gui.ReviewDialog, "__init__", init):
        yield made


class ReviewPreviewZoom(unittest.TestCase):
    """쥬드님 #277: 확인 필요 값을 파일을 따로 열지 않고 원본 미리보기에서 휠로 확대해 확인."""

    def setUp(self):
        import gc
        import tkinter as tk
        from unittest.mock import patch
        self.addCleanup(gc.collect)        # last: the window's objects are freed on this thread
        self.addCleanup(lambda: self.__dict__.update(dialog=None, root=None))
        ocr_paths()
        import display_measurement_automator_v2 as gui
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        d = Path(self.temp.name)
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        target = patch.object(tk.Misc, "wait_window", return_value=None)
        target.start()
        self.addCleanup(target.stop)
        self.dialog = gui.ReviewDialog(self.root, [scan_result(d / "A.png", 101), scan_result(d / "B.png", 103)], None)
        self.root.update()
        self.root.update()

    def wheel(self, notches, x, y):
        c = self.dialog.canvas
        for _ in range(abs(notches)):
            if self.root.tk.call("tk", "windowingsystem") == "x11":
                c.event_generate("<Button-4>" if notches > 0 else "<Button-5>", x=x, y=y)
            else:
                c.event_generate("<MouseWheel>", delta=120 if notches > 0 else -120, x=x, y=y)
        self.root.update()

    def test_wheel_enlarges_at_the_pointer_and_goes_back(self):
        d = self.dialog
        start = d._preview_map
        box = d.results[0].detections[0].box
        x, y = (round(start[k + 1] + v * start[0]) for k, v in enumerate((box.cx, box.cy)))
        under = ((x - start[1]) / start[0], (y - start[2]) / start[0])
        self.wheel(1, x, y)
        self.assertAlmostEqual(d._preview_map[0] / start[0], 1.1)
        self.wheel(11, x, y)
        scale, left, top = d._preview_map
        w, h = d._preview_size()
        image = d._preview_source(d.results[0].path)
        for at, offset, length, seen, point in ((x, left, image.width, w, under[0]), (y, top, image.height, h, under[1])):
            if offset < -1e-6 and offset + length * scale > seen + 1e-6:       # not stopped by the picture's edge
                self.assertAlmostEqual((at - offset) / scale, point, delta=2)
        self.assertLessEqual(d._photo.width(), w + 2 * scale + 2)               # only the part in view is drawn
        self.assertRegex(d.fit_button.cget("text"), r"3\.\d배")
        self.assertTrue(d.fit_button.winfo_ismapped())
        d.canvas.event_generate("<Button-1>", x=round(left + box.cx * scale), y=round(top + box.cy * scale))
        self.root.update()
        self.assertEqual(d.current_detection_index, 0)                          # boxes are still picked where they are drawn
        self.wheel(-20, 5, 5)
        self.assertEqual(d._preview_map, start)
        self.assertFalse(d.fit_button.winfo_ismapped())
        self.wheel(4, x, y)
        d.fit_button.invoke()
        self.assertEqual(d._preview_map, start)

    def test_the_picture_has_room_in_the_hub(self):
        """1320×850 허브에서 미리보기 높이가 60px뿐이라 확대해도 볼 수 없었음 — 단추는 모두 창 안에."""
        from suite.core import Project
        from suite.ui import Hub
        from tkinter import ttk
        from unittest.mock import patch
        import tkinter as tk
        folder = Path(self.temp.name) / "허브"
        Project.create(folder, "검토")
        root = tk.Tk()
        try:
            hub = Hub(root, folder)
            root.geometry("1320x850+0+0")
            root.update()
            hub.tool_tree.selection_set("ocr")
            root.update()
            app = hub.active.app
            app.load_example()
            with opened_reviews() as made:
                app._review()
                for _ in range(4):
                    root.update()
            d = made[0]
            self.assertGreaterEqual(d.canvas.winfo_height(), 160)
            edge = d.canvas.winfo_rootx() + d.canvas.winfo_width() + 4

            def buttons(w):
                return [w] * isinstance(w, ttk.Button) + [b for c in w.winfo_children() for b in buttons(c)]
            for b in buttons(d.canvas.master.master):
                if b.winfo_ismapped():
                    self.assertLessEqual(b.winfo_rootx() + b.winfo_width(), edge, b.cget("text"))
        finally:
            with patch("tkinter.messagebox.askyesno", return_value=True):
                hub.request_close()
            hub = app = d = root = made = None

    def test_drag_next_image_and_a_value_out_of_sight(self):
        from types import SimpleNamespace
        d = self.dialog
        start = d._preview_map
        self.wheel(15, *(v // 2 for v in d._preview_size()))
        before = d._preview_map
        d._pan_start(SimpleNamespace(x=50, y=50))
        d._pan_move(SimpleNamespace(x=30, y=42))
        self.assertAlmostEqual(d._preview_map[1] - before[1], -20)
        self.assertAlmostEqual(d._preview_map[2] - before[2], -8)
        d._pan_move(SimpleNamespace(x=9999, y=9999))                             # never lost: stops at the picture's corner
        self.assertEqual(d._preview_map[1:], (0.0, 0.0))
        box = d.results[0].detections[0].box
        d._centre = (0.0, 0.0) if box.cx > 200 else (1e6, 1e6)
        d._draw_preview()
        d.detection_tree.selection_set("0")
        self.root.update()
        scale, left, top = d._preview_map
        w, h = d._preview_size()
        self.assertTrue(0 <= left + box.cx * scale <= w and 0 <= top + box.cy * scale <= h)
        d.image_tree.selection_set("1")
        self.root.update()
        self.assertEqual((d.current_result_index, d._preview_map), (1, start))   # another image starts whole


class ReviewListFits(unittest.TestCase):
    """단계 3 (피클 단계 2 메모 V1·V2·V3): 검토 화면 왼쪽 목록."""

    def setUp(self):
        import tkinter as tk
        from unittest.mock import patch
        ocr_paths()
        import display_measurement_automator_v2 as gui
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        d = Path(self.temp.name)
        rows = [tagged(d / "패널3_정상부_측정_긴파일이름_01.png", 101, "정상", "3"),
                tagged(d / "패널3_불량부_측정_긴파일이름_02.png", 130, "불량", "3")]
        self.root = tk.Tk()
        self.root.geometry("1320x850+0+0")
        self.addCleanup(self.root.destroy)
        for target in (patch.object(tk.Misc, "wait_window", return_value=None),):
            target.start()
            self.addCleanup(target.stop)
        self.dialog = gui.ReviewDialog(self.root, rows, None)
        self.dialog.window.geometry("1280x820+0+0")
        for _ in range(3):
            self.root.update()

    def test_v1_file_name_is_seen(self):
        tree = self.dialog.image_tree
        box = tree.bbox("0", "file")
        self.assertTrue(box, "파일명 칸이 목록 밖")
        x, _y, w, _h = box
        self.assertLessEqual(x + min(w, 60), tree.winfo_width())             # at least the start of the name shows
        self.assertTrue(self.dialog.image_xscroll.winfo_ismapped())          # and the rest can be scrolled to

    def test_v2_pair_word_is_whole(self):
        import tkinter.font as tkfont
        tree = self.dialog.image_tree
        font = tkfont.nametofont("TkDefaultFont")
        try:
            from tkinter import ttk
            name = ttk.Style().lookup("Treeview", "font")
            if name:
                font = tkfont.nametofont(name) if str(name).startswith("Tk") else tkfont.Font(font=name)
        except Exception:
            pass
        self.assertEqual(tree.set("0", "panel"), "패널 3 · 쌍")
        self.assertLessEqual(font.measure("패널 99 · 확인") + 12, int(tree.column("panel", "width")))

    def test_v3_help_text_wraps_inside_the_list(self):
        label = self.dialog.tag_hint_label
        self.assertLessEqual(int(float(str(label.cget("wraplength")))), label.master.winfo_width())



# ---------------------------------------------------------------- 단계 4: 기준 입력·판정

class CriteriaJudgement(unittest.TestCase):
    """단계 4: 판정 규칙 (허용 차이 ± · 규격 하한/상한 · 기준 없음). 합성 자료."""

    def setUp(self):
        ocr_paths()
        import tag_compare
        self.tc = tag_compare
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        d = Path(self.temp.name)
        self.rows = [tagged(d / "N1.png", 101, "정상"), tagged(d / "N2.png", 104, "정상"),
                     tagged(d / "D1.png", 130, "불량")]
        (self.item,) = self.tc.compare(self.rows).items

    def test_tolerance(self):
        tc, item = self.tc, self.item
        ok = tc.judge(item, tc.Criterion.tolerance(30))
        self.assertEqual((ok.level, ok.text), ("ok", "기준 이내"))
        self.assertEqual(ok.color, tc.OK_COLOR)
        over = tc.judge(item, tc.Criterion.tolerance(20))
        self.assertEqual((over.level, over.text), ("over", "기준 초과 (+7.5 넘음)"))    # 27.5 − 20
        self.assertEqual(over.color, tc.OVER_COLOR)
        self.assertEqual(tc.conclusion(item, tc.Criterion.tolerance(20)),
                         "높이 1: 정상 102.5 → 불량 130 nm (+27.5, +26.8%) · 기준 ±20 초과")
        self.assertEqual(tc.conclusion(item, tc.Criterion.tolerance(30)),
                         "높이 1: 정상 102.5 → 불량 130 nm (+27.5, +26.8%) · 기준 ±30 이내")
        lower = self.tc.compare([tagged(Path(self.temp.name) / "a.png", 130, "정상"),
                                 tagged(Path(self.temp.name) / "b.png", 100, "불량")]).items[0]
        self.assertEqual(tc.judge(lower, tc.Criterion.tolerance(20)).text, "기준 초과 (-10 넘음)")   # −30 vs ±20

    def test_spec_range(self):
        tc, item = self.tc, self.item
        j = tc.judge(item, tc.Criterion.range(100, 120))
        self.assertEqual(j.level, "over")
        self.assertEqual((j.normal_ok, j.normal_ng, j.defect_ok, j.defect_ng), (2, 0, 0, 1))
        self.assertEqual(j.text, "규격 밖 1장 — 정상 OK 2 · NG 0 / 불량 OK 0 · NG 1")
        self.assertEqual([self.rows[i].path.name for i in j.ng_rows], ["D1.png"])
        self.assertEqual(tc.conclusion(item, tc.Criterion.range(100, 120)),
                         "높이 1: 정상 102.5 → 불량 130 nm (+27.5, +26.8%) · 규격 100~120 밖 1장")
        inside = tc.judge(item, tc.Criterion.range(100, 140))
        self.assertEqual((inside.level, inside.text), ("ok", "모두 규격 이내 — 정상 OK 2 · 불량 OK 1"))
        only_low = tc.judge(item, tc.Criterion.range(102, None))           # 하한만: 101 is below
        self.assertEqual((only_low.normal_ng, only_low.defect_ng), (1, 0))

    def test_no_criterion_shows_numbers_only(self):
        tc, item = self.tc, self.item
        j = tc.judge(item, None)
        self.assertEqual((j.level, j.text, j.color), ("none", "기준 없음 — 숫자만 표시", tc.NONE_COLOR))
        self.assertEqual(tc.conclusion(item, None), "높이 1: 정상 102.5 → 불량 130 nm (+27.5, +26.8%)")

    def test_mixed_units_are_not_judged(self):
        d = Path(self.temp.name)
        item = self.tc.compare([tagged(d / "m1.png", 101, "정상"), tagged(d / "m2.png", 0.1, "정상", unit="µm"),
                                tagged(d / "m3.png", 130, "불량")]).items[0]
        j = self.tc.judge(item, self.tc.Criterion.tolerance(5))
        self.assertEqual(j.level, "none")
        self.assertIn("단위", j.text)

    def test_no_usable_value_no_judgement(self):
        """다츠 단계 4 검토(73번 ②): 정상 101·불량 130이 둘 다 ‘확인 필요’ — 규격 90~150에 ‘모두 규격 이내 — 정상 OK 0 ·
        불량 OK 0’과 머리 ‘· 규격 90~150 이내’가 나왔음. 값이 없으면 판정 없음."""
        d = Path(self.temp.name)
        (item,) = self.tc.compare([tagged(d / "r1.png", 101, "정상", review=True),
                                   tagged(d / "r2.png", 130, "불량", review=True)]).items
        for crit in (self.tc.Criterion.range(90, 150), self.tc.Criterion.tolerance(5)):
            j = self.tc.judge(item, crit)
            self.assertEqual((j.level, j.text, j.color), ("none", "판정할 값 없음", self.tc.NONE_COLOR))
            self.assertEqual(j.ng_rows, [])
            self.assertNotIn("이내", self.tc.conclusion(item, crit))
            self.assertNotIn("규격", self.tc.conclusion(item, crit))

    def test_criterion_values_are_kept_exactly(self):
        """다츠 단계 4 검토(73번 ①): 27.499가 표시·저장 복원에서 27.5로 바뀌면 판정이 뒤집힘."""
        tc = self.tc
        self.assertEqual(tc.Criterion.tolerance(27.499).describe(), "±27.499")
        self.assertEqual(tc.Criterion.range(100.00001, 129.99999).describe(), "100.00001~129.99999")
        self.assertEqual(tc.exact(20.0), "20")
        self.assertEqual(tc.exact(27.499), "27.499")
        self.assertEqual(tc.conclusion(self.item, tc.Criterion.tolerance(27.499)),
                         "높이 1: 정상 102.5 → 불량 130 nm (+27.5, +26.8%) · 기준 ±27.499 초과")

    def test_what_the_user_types(self):
        tc = self.tc
        self.assertEqual(tc.parse_criterion("tolerance", "±0.05"), tc.Criterion.tolerance(0.05))
        self.assertEqual(tc.parse_criterion("tolerance", " 3 "), tc.Criterion.tolerance(3))
        self.assertIsNone(tc.parse_criterion("tolerance", ""))
        self.assertEqual(tc.parse_criterion("range", "", "2.6"), tc.Criterion.range(None, 2.6))
        for bad in (("tolerance", "abc"), ("tolerance", "-1"), ("tolerance", "0"), ("range", "3", "2")):
            with self.assertRaises(ValueError):
                tc.parse_criterion(*bad)


class CriteriaMemory(unittest.TestCase):
    """단계 4: 지난 기준 기억 — 이 PC 전체, 항목명+단위."""

    def test_saved_by_item_name_and_unit(self):
        ocr_paths()
        import tag_compare as tc
        with tempfile.TemporaryDirectory() as t:
            store = tc.CriteriaStore(Path(t) / "기준.json")
            store.set("높이 1", "nm", tc.Criterion.tolerance(0.05))
            store.set("각도 1", "°", tc.Criterion.range(87, 89))
            again = tc.CriteriaStore(Path(t) / "기준.json")
            self.assertEqual(again.get("높이 1", "nm"), tc.Criterion.tolerance(0.05))
            self.assertEqual(again.get("각도 1", "°"), tc.Criterion.range(87, 89))
            self.assertIsNone(again.get("높이 1", "µm"))                       # another unit: another item
            again.set("높이 1", "nm", None)                                     # cleared: no criterion next time
            self.assertIsNone(tc.CriteriaStore(Path(t) / "기준.json").get("높이 1", "nm"))


def on_top(widget):
    """The widget is what a click at its centre reaches (not hidden under another one)."""
    widget.update()
    x = widget.winfo_rootx() + widget.winfo_width() // 2
    y = widget.winfo_rooty() + widget.winfo_height() // 2
    return widget.winfo_containing(x, y) is widget


class CriteriaScreen(unittest.TestCase):
    """단계 4: 비교 화면의 기준 칸 — 넣으면 바로 판정, 지우면 숫자만, 다시 열면 ‘지난번 기준’."""

    def setUp(self):
        import tkinter as tk
        ocr_paths()
        import compare_view
        import tag_compare
        self.cv, self.tc = compare_view, tag_compare
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        d = Path(self.temp.name)
        self.store = Path(self.temp.name) / "기준.json"
        self.rows = [tagged(d / "N1.png", 101, "정상"), tagged(d / "N2.png", 104, "정상"),
                     tagged(d / "D1.png", 130, "불량")]
        self.root = tk_root()
        self.addCleanup(self.root.destroy)

    def open(self):
        import tkinter as tk
        frame = tk.Frame(self.root)
        frame.pack(fill="both", expand=True)
        view = self.cv.ComparisonView(frame, self.rows, criteria_file=self.store)
        self.root.update()
        return frame, view

    def test_typing_a_criterion_judges_at_once(self):
        _f, view = self.open()
        row = view.criteria["높이 1"]
        self.assertEqual(row.judgement_text(), "기준 없음 — 숫자만 표시")
        self.assertEqual(view.conclusion_texts(), ["높이 1: 정상 102.5 → 불량 130 nm (+27.5, +26.8%)"])
        self.assertTrue(row.tol_box.winfo_ismapped() and on_top(row.tol_entry))   # the ± box can be typed in
        self.assertFalse(row.range_box.winfo_ismapped())
        row.mode.set("tolerance"); row.value.set("20"); self.root.update()
        self.assertEqual(row.judgement_text(), "기준 초과 (+7.5 넘음)")
        self.assertEqual(str(row.judgement.cget("foreground")), self.tc.OVER_COLOR)
        self.assertEqual(view.conclusion_texts(), ["높이 1: 정상 102.5 → 불량 130 nm (+27.5, +26.8%) · 기준 ±20 초과"])
        table = [tuple(str(x) for x in view.table.item(i, "values")) for i in view.table.get_children()]
        self.assertEqual(table[0][-2:], ("±20", "기준 초과 (+7.5 넘음)"))
        row.value.set("30"); self.root.update()
        self.assertEqual(row.judgement_text(), "기준 이내")
        self.assertEqual(str(row.judgement.cget("foreground")), self.tc.OK_COLOR)
        row.value.set(""); self.root.update()                                  # cleared: numbers only
        self.assertEqual(row.judgement_text(), "기준 없음 — 숫자만 표시")
        self.assertEqual(view.conclusion_texts(), ["높이 1: 정상 102.5 → 불량 130 nm (+27.5, +26.8%)"])
        row.value.set("abc"); self.root.update()                               # not a number: said, not judged
        self.assertIn("숫자", row.judgement_text())

    def test_spec_range_and_ng_images(self):
        _f, view = self.open()
        row = view.criteria["높이 1"]
        row.mode.set("range"); row.low.set("100"); row.high.set("120"); self.root.update()
        self.assertTrue(row.range_box.winfo_ismapped() and on_top(row.low_entry))
        self.assertFalse(row.tol_box.winfo_ismapped())
        self.assertEqual(row.judgement_text(), "규격 밖 1장 — 정상 OK 2 · NG 0 / 불량 OK 0 · NG 1")
        self.assertEqual(str(row.ng_button.cget("state")), "normal")
        self.assertEqual(row.ng_names(), ["D1.png"])
        row.high.set("140"); self.root.update()
        self.assertEqual(str(row.ng_button.cget("state")), "disabled")

    def test_last_criterion_comes_back_marked(self):
        frame, view = self.open()
        row = view.criteria["높이 1"]
        self.assertEqual(row.recalled_text(), "")
        row.mode.set("tolerance"); row.value.set("20"); self.root.update()
        frame.destroy()
        _f, again = self.open()                                                # opened again (same PC)
        row = again.criteria["높이 1"]
        self.assertEqual((row.mode.get(), row.value.get()), ("tolerance", "20"))
        self.assertEqual(row.recalled_text(), "지난번 기준")
        self.assertEqual(row.judgement_text(), "기준 초과 (+7.5 넘음)")       # left as it is: applied
        row.value.set("25"); self.root.update()                                 # changed: the new one, no mark
        self.assertEqual(row.recalled_text(), "")
        row.value.set(""); self.root.update()
        _f.destroy()
        _f2, third = self.open()
        self.assertEqual(third.criteria["높이 1"].value.get(), "")             # cleared: none next time
        self.assertEqual(third.criteria["높이 1"].judgement_text(), "기준 없음 — 숫자만 표시")

    def test_reopened_criterion_keeps_its_exact_value(self):
        """다츠 단계 4 검토(73번 ①): 허용 차이 27.499 → ‘기준 초과 (+0.001 넘음)’. 다시 열면 칸이 27.5가 되어 ‘기준 이내’로
        뒤집혔음. 두 방식 모두 경계값이 다시 열어도 그대로여야 함."""
        frame, view = self.open()
        row = view.criteria["높이 1"]
        row.mode.set("tolerance"); row.value.set("27.499"); self.root.update()
        self.assertEqual(row.judgement_text(), "기준 초과 (+0.001 넘음)")
        frame.destroy()
        frame, again = self.open()
        row = again.criteria["높이 1"]
        self.assertEqual(row.value.get(), "27.499")
        self.assertEqual(row.judgement_text(), "기준 초과 (+0.001 넘음)")
        self.assertEqual(row.recalled_text(), "지난번 기준")
        row.mode.set("range"); row.low.set("100.00001"); row.high.set("129.99999"); self.root.update()
        self.assertEqual(row.judgement_text(), "규격 밖 1장 — 정상 OK 2 · NG 0 / 불량 OK 0 · NG 1")
        frame.destroy()
        _f, third = self.open()
        row = third.criteria["높이 1"]
        self.assertEqual((row.low.get(), row.high.get()), ("100.00001", "129.99999"))
        self.assertEqual(row.judgement_text(), "규격 밖 1장 — 정상 OK 2 · NG 0 / 불량 OK 0 · NG 1")

    def test_no_usable_value_on_screen(self):
        """다츠 단계 4 검토(73번 ②): 머리·판정·색·NG 버튼이 모두 ‘판정 없음’으로 맞음."""
        import tkinter as tk
        d = Path(self.temp.name)
        self.rows = [tagged(d / "r1.png", 101, "정상", review=True), tagged(d / "r2.png", 130, "불량", review=True)]
        _f, view = self.open()
        row = view.criteria["높이 1"]
        row.mode.set("range"); row.low.set("90"); row.high.set("150"); self.root.update()
        self.assertEqual(row.judgement_text(), "판정할 값 없음")
        self.assertEqual(str(row.judgement.cget("foreground")), self.tc.NONE_COLOR)
        self.assertEqual(str(row.ng_button.cget("state")), "disabled")
        self.assertNotIn("규격", view.conclusion_texts()[0])
        table = [tuple(str(x) for x in view.table.item(i, "values")) for i in view.table.get_children()]
        self.assertEqual(table[0][-1], "판정할 값 없음")

    def test_screen_order_stays(self):
        _f, view = self.open()
        self.assertEqual(view.section_order(), ["결론", "그래프", "대표 이미지", "상세 표"] +
                         (["주의"] if view.badge_texts() else []))



# ---------------------------------------------------------------- 단계 5: Excel 비교표 · 비교표기록.json · 허브

SHEET = "정상·불량 비교표"


def stage5_rows(d):
    """정상 2장(패널 1 쌍 포함) · 불량 2장(1장은 확인 필요) — 쌍 줄·제외 개수·배지가 모두 나오는 합성 자료."""
    return [tagged(d / "N1.png", 101, "정상", panel="1"), tagged(d / "N2.png", 104, "정상"),
            tagged(d / "D1.png", 130, "불량", panel="1"), tagged(d / "D2.png", 140, "불량", review=True),
            tagged(d / "U.png", 999)]


def comparison_sheet(path):
    """(제목 아래 줄들, 표 머리, 표 줄들) — 표는 ‘항목’ 머리 줄부터 빈 줄 전까지."""
    from openpyxl import load_workbook
    book = load_workbook(path, data_only=False)
    sheet = book[SHEET]
    rows = [list(r) for r in sheet.iter_rows(values_only=True)]
    start = next(i for i, r in enumerate(rows) if r and r[0] == "항목")
    end = next((i for i in range(start + 1, len(rows)) if not any(v is not None for v in rows[i][:11])), len(rows))
    return book, rows, rows[start], rows[start + 1:end]


def sheet_texts(rows):
    return [str(v) for r in rows for v in r[:1] if v is not None]


class ComparisonExcel(unittest.TestCase):
    """단계 5: 저장한 Excel에 비교표 시트와 막대그래프 — 화면 비교표와 같은 수치."""

    def setUp(self):
        ocr_paths()
        import tag_compare
        self.tc = tag_compare
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.d = Path(self.temp.name)

    def export(self, rows, name="out.xlsx", criteria=None, **kw):
        from measurement_ocr_v2 import export_excel
        return export_excel(rows, self.d / name, overwrite=True, criteria=criteria, **kw)

    def test_sheet_after_measurements_with_a_bar_chart(self):
        import re
        import zipfile
        out = self.export(stage5_rows(self.d)).output_path
        book, _rows, head, _table = comparison_sheet(out)
        self.assertEqual(book.sheetnames[:2], ["측정 데이터", SHEET])     # right after the values, the rest as before
        self.assertEqual(book.sheetnames[2:], [n for n in book.sheetnames[2:] if n != SHEET])
        self.assertEqual(head[:11], ["항목", "단위", "정상 평균", "정상 (장)", "불량 평균", "불량 (장)",
                                     "차이 (불량−정상)", "변화율 (%)", "비고", "기준", "판정"])
        with zipfile.ZipFile(out) as z:
            names = z.namelist()
            charts = [n for n in names if re.fullmatch(r"xl/charts/chart\d+\.xml", n)]
            self.assertEqual(len(charts), 1)
            chart = z.read(charts[0]).decode("utf-8")
            self.assertIn("<c:barChart>", chart)
            self.assertIn('<c:barDir val="col"/>', chart)
            self.assertEqual(chart.count("<c:ser>"), 2)                    # 정상 vs 불량 평균
            self.assertIn(SHEET, chart)                                     # drawn from the comparison sheet
            sheet_xml = z.read("xl/worksheets/sheet2.xml").decode("utf-8")
            self.assertIn("<drawing ", sheet_xml)                          # and placed on it
        from measurement_ocr_v2 import verify_xlsx
        verify_xlsx(out)

    def test_numbers_are_fixed_values_not_formulas(self):
        out = self.export(stage5_rows(self.d)).output_path
        _b, _rows, _h, table = comparison_sheet(out)
        first = table[0]
        self.assertEqual(first[:8], ["높이 1", "nm", 102.5, 2, 130, 1, 27.5, 26.8])
        for v in first[2:8]:
            self.assertFalse(isinstance(v, str) and v.startswith("="))
        self.assertEqual(first[8], "확인 필요 1개 제외")
        self.assertEqual(table[1][:8], ["  └ 같은 패널 쌍", "nm", None, None, None, None, 29, None])
        self.assertEqual(table[1][8], "차이 평균 · 1쌍")

    def test_sheet_equals_the_screen(self):
        """화면 비교표와 Excel 수치가 같음 — 결론·표·주의 모두. 기준 ±20(이 PC 기억)도 같게."""
        import tkinter as tk
        import compare_view
        store = self.d / "기준.json"
        self.tc.CriteriaStore(store).set("높이 1", "nm", self.tc.Criterion.tolerance(20))
        rows = stage5_rows(self.d)
        root = tk_root()
        try:
            frame = tk.Frame(root)
            frame.pack(fill="both", expand=True)
            view = compare_view.ComparisonView(frame, rows, criteria_file=store)
            root.update()
            screen = [tuple(str(x) for x in view.table.item(i, "values")) for i in view.table.get_children()]
            conclusions, badges = view.conclusion_texts(), view.badge_texts()
        finally:
            root.destroy()
        out = self.export(rows, criteria=self.tc.CriteriaStore(store)).output_path
        _b, all_rows, _h, table = comparison_sheet(out)
        tc = self.tc

        def as_screen(r):
            if r[2] is None and r[4] is None and r[0].strip().startswith("└"):
                return (r[0], r[1], "", "", tc.signed(r[6]), "", r[8] or "", r[9] or "", r[10] or "")
            return (r[0], r[1], f"{tc.num(r[2])} ({r[3]})", f"{tc.num(r[4])} ({r[5]})", tc.signed(r[6]),
                    f"{r[7]:+.1f}%" if r[7] is not None else "—", r[8] or "", r[9] or "", r[10] or "")
        self.assertEqual([as_screen(r) for r in table], screen)
        self.assertEqual(screen[0][-2:], ("±20", "기준 초과 (+7.5 넘음)"))   # 27.5 − 20 (확인 필요 140은 빼고)
        texts = sheet_texts(all_rows)
        for line in conclusions + badges:
            self.assertIn(line, texts)
        self.assertEqual(conclusions, ["높이 1: 정상 102.5 → 불량 130 nm (+27.5, +26.8%) · 기준 ±20 초과"])
        notes = " ".join(texts)
        self.assertIn("확인 필요 1개", notes)                               # 비고: 무엇을 빼고 계산했는지
        self.assertIn("같은 패널 쌍 1쌍", notes)
        self.assertIn("수식이 아닌", notes)

    def test_mixed_units_leave_the_means_empty(self):
        d = self.d
        rows = [tagged(d / "a.png", 101, "정상"), tagged(d / "b.png", 0.104, "정상", unit="µm"),
                tagged(d / "c.png", 130, "불량")]
        out = self.export(rows).output_path
        _b, _rows, _h, table = comparison_sheet(out)
        self.assertEqual(table[0][2], None)
        self.assertEqual(table[0][6], None)
        self.assertIn("단위가 섞여 평균 없음", table[0][8])

    def test_untagged_or_one_sided_excel_is_as_before(self):
        from openpyxl import load_workbook
        d = self.d
        plain = [tagged(d / "a.png", 101), tagged(d / "b.png", 130)]
        one_side = [tagged(d / "c.png", 101, "정상"), tagged(d / "e.png", 130, "정상")]
        for name, rows in (("plain.xlsx", plain), ("one.xlsx", one_side)):
            summary = self.export(rows, name=name)
            self.assertNotIn(SHEET, load_workbook(summary.output_path).sheetnames)
            self.assertIsNone(summary.comparison_record)
        self.assertEqual(sorted(p.name for p in d.iterdir() if p.is_dir()), [])   # no record folder


    def test_guide_tells_where_the_sheet_and_record_go(self):
        guide = json.loads((ROOT / "modules" / "ocr" / "guide.json").read_text("utf-8"))
        text = json.dumps(guide["steps"], ensure_ascii=False)
        self.assertIn("‘정상·불량 비교표’ 시트", text)
        self.assertIn("막대그래프", text)
        self.assertIn("비교 기록", text)


class ComparisonRecord(unittest.TestCase):
    """단계 5: 저장하면 분석 건 results/ocr/ 아래 비교표기록.json — 화면·Excel과 같은 내용."""

    def test_record_next_to_the_excel(self):
        ocr_paths()
        import tag_compare as tc
        from measurement_ocr_v2 import export_excel
        from suite.core import Project
        with tempfile.TemporaryDirectory() as t:
            case = Project.create(t, "비교표")
            d = Path(t) / "img"; d.mkdir()
            store = Path(t) / "기준.json"
            tc.CriteriaStore(store).set("높이 1", "nm", tc.Criterion.range(100, 135))
            out = case.output_dir("ocr") / "측정값.xlsx"
            summary = export_excel(stage5_rows(d), out, overwrite=True, criteria=tc.CriteriaStore(store))
            path = summary.comparison_record
            self.assertEqual(path.name, "비교표기록.json")
            self.assertTrue(path.resolve().is_relative_to(case.output_dir("ocr").resolve()))
            rec = json.loads(path.read_text("utf-8"))
            self.assertEqual((rec["schema"], rec["kind"]), (1, "tag_table"))
            self.assertEqual(rec["excel"], str(summary.output_path))
            self.assertEqual((rec["normal_images"], rec["defect_images"]), (2, 1))
            self.assertEqual([(x["file"], x["tag"], x["panel"]) for x in rec["tags"]],
                             [("N1.png", "정상", "1"), ("N2.png", "정상", ""), ("D1.png", "불량", "1"),
                              ("D2.png", "불량", "")])
            (item,) = rec["items"]
            self.assertEqual((item["label"], item["unit"]), ("높이 1", "nm"))
            self.assertAlmostEqual(item["normal_mean"], 102.5)
            self.assertAlmostEqual(item["defect_mean"], 130)
            self.assertAlmostEqual(item["diff"], 27.5)
            self.assertAlmostEqual(item["pct"], 27.5 / 102.5 * 100)
            self.assertEqual((item["normal_n"], item["defect_n"], item["excluded"], item["pairs"]), (2, 1, 1, 1))
            self.assertEqual(item["criterion"], {"kind": "range", "tol": None, "low": 100.0, "high": 135.0,
                                                 "text": "100~135"})
            self.assertEqual(item["judgement"], {"level": "ok", "text": "모두 규격 이내 — 정상 OK 2 · 불량 OK 1"})
            self.assertEqual(item["conclusion"], "높이 1: 정상 102.5 → 불량 130 nm (+27.5, +26.8%) · 규격 100~135 이내")
            self.assertTrue(any("확인 필요 값 1개" in b for b in rec["badges"]))
            self.assertEqual(rec["headline"], item["conclusion"])
            self.assertIn(path, [p for p, _tool, _w in case.results()])          # 허브 결과 목록에서 열 수 있음

    def test_saving_again_replaces_the_record(self):
        ocr_paths()
        from measurement_ocr_v2 import export_excel
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            first = export_excel(stage5_rows(d), d / "a.xlsx", overwrite=True).comparison_record
            rows = stage5_rows(d)
            rows[1].tag = ""
            second = export_excel(rows, d / "a.xlsx", overwrite=True).comparison_record
            self.assertEqual(first, second)
            self.assertEqual(json.loads(second.read_text("utf-8"))["normal_images"], 1)
            self.assertEqual([p.name for p in second.parent.iterdir()], ["비교표기록.json"])   # no temp left

    def test_the_tool_saves_with_this_pcs_criteria_and_reports_both_files(self):
        import tkinter as tk
        from unittest.mock import patch
        ocr_paths()
        import display_measurement_automator_v2 as gui
        import tag_compare as tc
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            store = d / "기준.json"
            tc.CriteriaStore(store).set("높이 1", "nm", tc.Criterion.tolerance(30))
            saved = []
            root = tk_root()
            try:
                app = gui.MeasurementAutomatorApp(root, output_dir=d, on_export=saved.append)
                app.results = stage5_rows(d)
                for r in app.results:
                    for det in r.detections:
                        det.review_required = False if r.path.name != "D2.png" else det.review_required
                with patch.object(gui, "default_criteria_file", return_value=store), \
                        patch.object(gui.filedialog, "asksaveasfilename", return_value=str(d / "저장.xlsx")), \
                        patch.object(gui.messagebox, "askyesno", return_value=True) as ask, \
                        patch.object(gui, "open_path") as opened:
                    app._export()
                self.assertEqual([Path(p).name for p in saved], ["저장.xlsx", "비교표기록.json"])
                _b, _rows, _h, table = comparison_sheet(d / "저장.xlsx")
                self.assertEqual(table[0][9:11], ["±30", "기준 이내"])
                message = ask.call_args_list[-1].args[1]
                self.assertIn("비교표", message)                     # 저장 완료 창이 비교표 시트와 기록도 알려줌
                self.assertIn(str(Path(saved[1])), message)
                opened.assert_called_once()
            finally:
                root.destroy()


class RecordFollowsTheExcel(unittest.TestCase):
    """단계 5 보완 (다츠 94번): 같은 파일 이름에 비교표 없이 다시 저장하면 옛 비교표기록은 현재 결론이 아니다.
    옛 기록 파일은 지우지 않고(저장 데이터 보존) ‘지난 기록’으로 표시, 허브는 지금 Excel과 맞는 기록만 쓴다.
    다른 파일 이름의 기록은 그대로."""

    def setUp(self):
        ocr_paths()
        from suite.core import Project
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.case = Project.create(self.temp.name, "덮어쓰기")
        self.img = Path(self.temp.name) / "img"
        self.img.mkdir()

    def save(self, name, rows):
        from measurement_ocr_v2 import export_excel
        return export_excel(rows, self.case.output_dir("ocr") / name, overwrite=True)

    def defects_off(self):
        rows = stage5_rows(self.img)
        for r in rows:
            if r.tag == "불량":
                r.selected = False
        return rows

    def test_overwrite_without_a_table_retires_the_old_record(self):
        from openpyxl import load_workbook
        from suite import case_results
        first = self.save("측정값.xlsx", stage5_rows(self.img))
        record = first.comparison_record
        self.assertTrue(case_results.case_status(self.case)["comparison"]["done"])
        again = self.save("측정값.xlsx", self.defects_off())
        self.assertIsNone(again.comparison_record)
        self.assertNotIn(SHEET, load_workbook(again.output_path).sheetnames)
        self.assertTrue(record.exists())                                    # 저장 데이터는 지우지 않음
        data = json.loads(record.read_text("utf-8"))
        self.assertFalse(data["current"])
        self.assertIn("비교표 없이 다시 저장", data["retired"])
        self.assertEqual(case_results.table_records(self.case), [])
        status = case_results.case_status(self.case)
        self.assertFalse(status["comparison"]["done"])
        self.assertNotIn("+27.5", status["comparison"]["summary"])

    def test_retired_record_stays_retired_when_the_excel_is_gone(self):
        """덮어쓴 뒤 Excel을 지워도(대조할 수 없어도) ‘지난 기록’은 현재 결론으로 돌아오지 않음."""
        from suite import case_results
        record = self.save("측정값.xlsx", stage5_rows(self.img)).comparison_record
        self.save("측정값.xlsx", self.defects_off()).output_path.unlink()
        self.assertTrue(record.exists())
        self.assertEqual(case_results.table_records(self.case), [])

    def test_saving_the_table_again_makes_it_current_again(self):
        from suite import case_results
        self.save("측정값.xlsx", stage5_rows(self.img))
        self.save("측정값.xlsx", self.defects_off())
        again = self.save("측정값.xlsx", stage5_rows(self.img))
        self.assertTrue(json.loads(again.comparison_record.read_text("utf-8"))["current"])
        self.assertEqual([r["_path"] for r in case_results.table_records(self.case)], [again.comparison_record])

    def test_excel_changed_elsewhere_is_not_believed(self):
        """다른 방법으로 같은 Excel이 바뀌었으면(기록의 SHA-256과 다름) 그 기록은 현재 결론으로 쓰지 않음."""
        from suite import case_results
        from measurement_ocr_v2 import export_excel
        first = self.save("측정값.xlsx", stage5_rows(self.img))
        export_excel([tagged(self.img / "z.png", 5)], self.temp.name + "/x.xlsx", overwrite=True)
        first.output_path.write_bytes((Path(self.temp.name) / "x.xlsx").read_bytes())
        self.assertEqual(case_results.table_records(self.case), [])
        self.assertTrue(first.comparison_record.exists())

    def test_other_files_keep_their_records(self):
        from suite import case_results
        kept = self.save("A.xlsx", stage5_rows(self.img)).comparison_record
        self.save("B.xlsx", stage5_rows(self.img))
        self.save("B.xlsx", self.defects_off())
        self.assertEqual([r["_path"] for r in case_results.table_records(self.case)], [kept])
        self.assertTrue(case_results.case_status(self.case)["comparison"]["summary"].startswith("높이 1: 정상 102.5"))

    def test_moved_record_and_excel_still_count(self):
        """Excel을 옮겼거나 지웠으면 대조할 수 없어 기록을 그대로 씀 (지금까지와 같음)."""
        from suite import case_results
        first = self.save("측정값.xlsx", stage5_rows(self.img))
        first.output_path.unlink()
        self.assertEqual([r["_path"] for r in case_results.table_records(self.case)], [first.comparison_record])


class HubComparisonTable(unittest.TestCase):
    """단계 5: 허브 요약에 비교표 결론 한 줄 — 구 그룹비교 기록 건은 기존 결론 유지, 둘 다 있으면 최신이 대표."""

    def setUp(self):
        ocr_paths()
        from suite.core import Project
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.case = Project.create(self.temp.name, "허브")
        self.img = Path(self.temp.name) / "img"
        self.img.mkdir()

    def old_group(self, stamp, headline="높이 차이 있음 (옛 여러장 비교)"):
        folder = self.case.output_dir("comparison") / stamp
        folder.mkdir()
        (folder / "그룹비교기록.json").write_text(json.dumps(
            {"kind": "group", "conclusion": {"headline": headline}}, ensure_ascii=False), "utf-8")
        return folder

    def table(self):
        from measurement_ocr_v2 import export_excel
        return export_excel(stage5_rows(self.img), self.case.output_dir("ocr") / "측정값.xlsx",
                            overwrite=True).comparison_record

    def age(self, folder, seconds):
        for p in [folder, *folder.rglob("*")]:
            st = p.stat()
            os.utime(p, (st.st_atime - seconds, st.st_mtime - seconds))

    def test_table_conclusion_in_the_hub_summary(self):
        from suite import case_results
        record = self.table()
        status = case_results.case_status(self.case)
        self.assertTrue(status["comparison"]["done"])
        self.assertEqual(status["comparison"]["summary"], "높이 1: 정상 102.5 → 불량 130 nm (+27.5, +26.8%)")
        self.assertEqual([r["_path"] for r in case_results.table_records(self.case)], [record])
        self.assertIn(("comparison", status["comparison"]["summary"]),
                      case_results.conclusions(status))

    def test_old_group_record_keeps_its_conclusion(self):
        from suite import case_results
        self.old_group("20261201_090000")
        self.assertEqual(case_results.case_status(self.case)["comparison"]["summary"],
                         "높이 차이 있음 (옛 여러장 비교)")

    def test_newer_table_leads_and_the_old_group_is_secondary(self):
        from suite import case_results
        self.age(self.old_group("20261201_090000"), 3600)
        self.table()
        summary = case_results.case_status(self.case)["comparison"]["summary"]
        self.assertTrue(summary.startswith("높이 1: 정상 102.5 → 불량 130 nm (+27.5, +26.8%)"), summary)
        self.assertIn("보조", summary)
        self.assertIn("높이 차이 있음 (옛 여러장 비교)", summary)

    def test_newer_group_leads_and_the_table_is_secondary(self):
        from suite import case_results
        self.table()
        self.age(self.case.output_dir("ocr"), 3600)
        self.old_group("20261202_090000")
        summary = case_results.case_status(self.case)["comparison"]["summary"]
        self.assertTrue(summary.startswith("높이 차이 있음 (옛 여러장 비교)"), summary)
        self.assertIn("보조", summary)
        self.assertIn("높이 1: 정상 102.5", summary)

    def test_broken_record_is_ignored(self):
        from suite import case_results
        folder = self.case.output_dir("ocr") / "비교표_깨짐"
        folder.mkdir()
        (folder / "비교표기록.json").write_text("{깨짐", "utf-8")
        self.assertEqual(case_results.table_records(self.case), [])
        self.assertFalse(case_results.case_status(self.case)["comparison"]["done"])



# ---------------------------------------------------------------- 단계 6: 1페이지 요약 · 통합보고서·PPT 비교표 섹션

def html_table(html):
    """The summary's comparison table: [[cells]] of each body row, tags stripped."""
    import re
    body = re.search(r'<table class="table">(.*?)</table>', html, re.S).group(1)
    rows = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S):
        cells = [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S)]
        rows.append([c.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">") for c in cells])
    return rows


class OnePageSummary(unittest.TestCase):
    """단계 6: 버튼 한 번으로 A4 한 장 — 결론·비교표·대표 이미지·주의 배지, 기준 초과 항목 강조."""

    def setUp(self):
        ocr_paths()
        import tag_compare
        import one_page
        self.tc, self.op = tag_compare, one_page
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.d = Path(self.temp.name)

    def two_items(self):
        """높이 1 (기준 ±20 → 초과) · 폭 1 (기준 ±50 → 이내)."""
        from measurement_ocr_v2 import MeasurementDetection, Box
        rows = stage5_rows(self.d)
        for k, r in enumerate(rows):
            r.detections.append(MeasurementDetection(f"{r.path.stem}-2", Box(100, 100, 80, 20), 1000, 800, order=2,
                                                     value_text=f"{200 + k * 3:g}", unit="nm", confidence=.99))
        return rows

    def criteria(self):
        store = self.tc.CriteriaStore(self.d / "기준.json")
        store.set("높이 1", "nm", self.tc.Criterion.tolerance(20))
        return store

    def data(self, rows=None, store=None):
        rows = rows if rows is not None else self.two_items()
        result = self.tc.compare(rows)
        return self.tc.record(result, rows, self.tc.criteria_for(store))

    def test_one_a4_page_in_order(self):
        import re
        rows = self.two_items()
        html = self.op.build(self.data(rows, self.criteria()), title="시료 A #001", date="2026-12-16")
        self.assertIn("@page { size: A4", html)
        self.assertIn("<h1>시료 A #001</h1>", html)
        self.assertIn("2026-12-16", html)
        order = [html.index(f'class="{c}"') for c in ("conclusions", "table", "pictures", "badges")]
        self.assertEqual(order, sorted(order))                         # 결론 → 표 → 대표 이미지 → 주의
        self.assertEqual(len(re.findall(r'<img src="data:image/', html)), 2)   # 한 파일에 담김, 정상 1 · 불량 1
        self.assertIn("정상 · N1.png", html)
        self.assertIn("불량 · D1.png", html)
        self.assertIn("확인 필요 값 1개를 빼고 계산했습니다", html)
        words = re.sub(r'src="data:image/[^"]+"', "", html)
        for word in ("p값", "신뢰구간", "Δ", "CI"):
            self.assertNotIn(word, words)

    def test_over_items_stand_out(self):
        import re
        html = self.op.build(self.data(store=self.criteria()), title="A", date="2026-12-16")
        lines = re.findall(r'<li class="(over|plain)">(.*?)</li>', html, re.S)
        self.assertEqual([c for c, _t in lines], ["over", "plain"])
        self.assertIn("기준 ±20 초과", lines[0][1])
        self.assertIn("기준 초과", lines[0][1].split("</b>")[0])           # 머리에 굵게 ‘기준 초과’ 표시
        table = html_table(html)
        self.assertIn('class="over"', html.split('<table class="table">')[1].split("</tr>")[1])   # 표의 그 줄도
        self.assertEqual(table[0], ["항목", "정상 평균 (장)", "불량 평균 (장)", "차이 (불량−정상)", "변화율", "기준", "판정"])

    def test_numbers_equal_the_screen(self):
        import tkinter as tk
        import compare_view
        rows = self.two_items()
        store = self.d / "기준.json"
        self.criteria()
        root = tk_root()
        try:
            frame = tk.Frame(root)
            frame.pack(fill="both", expand=True)
            view = compare_view.ComparisonView(frame, rows, criteria_file=store)
            root.update()
            screen = [tuple(str(x) for x in view.table.item(i, "values")) for i in view.table.get_children()]
            html = self.op.build(view.summary_data(), title="A", date="2026-12-16")
            conclusions = view.conclusion_texts()
        finally:
            root.destroy()
        # 쌍 줄은 화면의 비고(‘차이 평균 · N쌍’)를 이름 칸에 함께 적는다 (피클 #115 ①) — 숫자는 화면 그대로
        expect = [[r[0].strip() + (f" · {r[6]}" if r[0].strip().startswith("└") else ""), r[2], r[3], r[4], r[5],
                   r[7], r[8]] for r in screen]
        self.assertEqual(html_table(html)[1:], expect)
        for line in conclusions:
            self.assertIn(line, html)

    def test_overlay_capture_replaces_the_pair_and_eds_line(self):
        import re
        cap = self.d / "나란히.png"
        from PIL import Image
        Image.new("RGB", (1600, 600), (90, 90, 90)).save(cap)
        html = self.op.build(self.data(), title="A", date="2026-12-16",
                             capture=("같은 위치 두 장 비교 · N1.png / D1.png", cap),
                             eds="EDS 성분 비교 · 가장 큰 변화 Cu +3.20%p (불량부 D1)")
        self.assertEqual(len(re.findall(r'<img src="data:image/', html)), 1)
        self.assertIn("같은 위치 두 장 비교 · N1.png / D1.png", html)
        self.assertNotIn("정상 · N1.png", html)
        self.assertIn('class="eds"', html)
        self.assertIn("가장 큰 변화 Cu +3.20%p", html)

    def test_big_pictures_are_made_small(self):
        import base64
        import io
        import re
        from PIL import Image
        rows = self.two_items()
        Image.new("RGB", (4000, 3000), (120, 120, 120)).save(rows[0].path)
        html = self.op.build(self.data(rows), title="A", date="2026-12-16")
        first = re.search(r'<img src="data:image/(?:png|jpeg);base64,([^"]+)"', html).group(1)
        with Image.open(io.BytesIO(base64.b64decode(first))) as im:
            self.assertLessEqual(max(im.size), 900)

    def test_missing_picture_is_said_not_hidden(self):
        rows = self.two_items()
        data = self.data(rows)
        rows[0].path.unlink()
        html = self.op.build(data, title="A", date="2026-12-16")
        self.assertIn("이미지를 열 수 없음 · N1.png", html)

    def test_text_is_escaped(self):
        html = self.op.build(self.data(), title="<b>A & B</b>", date="2026-12-16")
        self.assertIn("<h1>&lt;b&gt;A &amp; B&lt;/b&gt;</h1>", html)
        self.assertNotIn("<b>A & B</b>", html)


    def test_guide_tells_about_the_summary(self):
        guide = json.loads((ROOT / "modules" / "ocr" / "guide.json").read_text("utf-8"))
        text = json.dumps(guide["steps"], ensure_ascii=False)
        self.assertIn("[1페이지 요약]", text)
        self.assertIn("A4 한 장", text)


class OnePageMemos(unittest.TestCase):
    """단계 7과 함께 (뮤즈 120번): 피클 #115 비차단 메모 ①~④."""

    def setUp(self):
        ocr_paths()
        import tag_compare
        import one_page
        self.tc, self.op = tag_compare, one_page
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.d = Path(self.temp.name)

    def data(self, rows, store=None):
        return self.tc.record(self.tc.compare(rows), rows, self.tc.criteria_for(store))

    def test_1_pair_row_says_what_it_is(self):
        html = self.op.build(self.data(stage5_rows(self.d)), title="A", date="2026-12-17")
        pair = [r for r in html_table(html) if r[0].startswith("└")]
        self.assertEqual(len(pair), 1)
        self.assertEqual(pair[0][0], "└ 같은 패널 쌍 · 차이 평균 · 1쌍")
        self.assertEqual(pair[0][3], "+29")

    def test_2_badge_and_text_are_apart(self):
        import re
        store = self.tc.CriteriaStore(self.d / "기준.json")
        store.set("높이 1", "nm", self.tc.Criterion.tolerance(20))
        html = self.op.build(self.data(stage5_rows(self.d), store), title="A", date="2026-12-17")
        line = re.search(r'<li class="over">(.*?)</li>', html, re.S).group(1)
        self.assertTrue(re.sub(r"<[^>]+>", "", line).startswith("기준 초과 높이 1:"))   # 복사·화면 읽기에서도 띄어 씀

    def test_3_many_items_stay_on_one_page(self):
        from measurement_ocr_v2 import MeasurementDetection, Box
        rows = stage5_rows(self.d)
        for r in rows:
            for k in range(2, 11):                           # 항목 10개
                r.detections.append(MeasurementDetection(f"{r.path.stem}-{k}", Box(10 * k, 100, 8, 8), 1000, 800,
                                                         order=k, value_text="100", unit="nm", confidence=.99))
        data = self.data(rows)
        self.assertEqual(len(data["items"]), 10)
        html = self.op.build(data, title="A", date="2026-12-17")
        items = [r for r in html_table(html)[1:] if not r[0].startswith("└")]
        self.assertEqual(len(items), self.op.MAX_ITEMS)
        self.assertEqual(self.op.MAX_ITEMS, 8)
        self.assertIn(f"항목 10개 중 8개만 표시 — 전체는 Excel ‘정상·불량 비교표’ 시트", html)
        self.assertLessEqual(html.count('<li class="'), self.op.MAX_ITEMS)

    def test_3_over_items_come_first_when_cut(self):
        from measurement_ocr_v2 import MeasurementDetection, Box
        rows = stage5_rows(self.d)
        for r in rows:
            for k in range(2, 11):
                value = "100" if k != 10 or r.tag != "불량" else "190"
                r.detections.append(MeasurementDetection(f"{r.path.stem}-{k}", Box(10 * k, 100, 8, 8), 1000, 800,
                                                         order=k, value_text=value, unit="nm", confidence=.99))
        result = self.tc.compare(rows)
        last = result.items[-1]
        store = self.tc.CriteriaStore(self.d / "기준.json")
        store.set(last.label, "nm", self.tc.Criterion.tolerance(5))
        html = self.op.build(self.data(rows, store), title="A", date="2026-12-17")
        self.assertIn(last.label, [r[0] for r in html_table(html)[1:]])    # 잘려도 기준 초과 항목은 남음

    def test_4_reversed_roles_keep_the_words(self):
        import json as _json
        from PIL import Image
        from suite import case_results
        from suite.core import Project
        case = Project.create(self.d, "역순")
        ov = case.output_dir("comparison") / "20261217_100000"
        ov.mkdir()
        Image.new("RGB", (40, 20)).save(ov / "나란히.png")
        sys.path[:0] = [str(ROOT / "modules" / "comparison"), str(ROOT / "modules" / "metrology")]
        import pair_compare
        roles = pair_compare.role_model({"a": "defect", "b": "normal"})
        (ov / "겹쳐비교기록.json").write_text(_json.dumps({"kind": "overlay", "a": {"file": "D1.png"},
                                                         "b": {"file": "N1.png"}, "roles": roles}), "utf-8")
        capture, _eds = case_results.one_page_extras(case)
        self.assertIn("불량 A", capture[0])
        self.assertIn("정상 B", capture[0])
        self.assertIn("D1.png", capture[0])


class OnePageButton(unittest.TestCase):
    """단계 6: 비교 화면의 [1페이지 요약] — 저장·열기·허브 결과 등록, 분석 건이면 겹쳐 비교 캡처·EDS 한 줄도."""

    def setUp(self):
        ocr_paths()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.d = Path(self.temp.name)

    def test_button_on_the_comparison_screen(self):
        import tkinter as tk
        import compare_view
        asked = []
        root = tk_root()
        try:
            frame = tk.Frame(root)
            frame.pack(fill="both", expand=True)
            view = compare_view.ComparisonView(frame, stage5_rows(self.d), on_summary=asked.append)
            root.update()
            self.assertEqual(view.summary_button.cget("text"), "1페이지 요약")
            self.assertEqual(str(view.summary_button.cget("state")), "normal")
            view.summary_button.invoke()
            self.assertEqual(asked, [view])
            empty = compare_view.ComparisonView(tk.Frame(root), [tagged(self.d / "u.png", 1)], on_summary=asked.append)
            self.assertEqual(str(empty.summary_button.cget("state")), "disabled")    # 태그가 없으면 꺼짐
        finally:
            root.destroy()

    def test_the_tool_saves_opens_and_registers_it(self):
        import json as _json
        import tkinter as tk
        from unittest.mock import patch
        import display_measurement_automator_v2 as gui
        from suite.core import Project
        case = Project.create(self.d, "시료 B")
        out = case.output_dir("ocr")
        img = self.d / "img"; img.mkdir()
        # 같은 분석 건의 두 장 겹쳐 비교 캡처와 EDS 비교 결과
        ov = case.output_dir("comparison") / "20261216_100000"; ov.mkdir()
        from PIL import Image
        Image.new("RGB", (800, 300), (60, 60, 60)).save(ov / "나란히.png")
        (ov / "겹쳐비교기록.json").write_text(_json.dumps({"kind": "overlay", "a": {"file": "N1.png"},
                                                         "b": {"file": "D1.png"}}), "utf-8")
        (case.output_dir("eds") / "eds_comparison.json").write_text(_json.dumps({"comparisons": [
            {"sample_id": "D1", "rows": [{"element": "Cu", "presence": "both", "mass": {"delta": 3.2}}]}]}), "utf-8")
        saved = []
        root = tk_root()
        try:
            app = gui.MeasurementAutomatorApp(root, output_dir=out, on_export=saved.append, project_name="시료 B",
                                              project_dir=case.folder)
            app.results = stage5_rows(img)
            with patch.object(gui, "default_criteria_file", return_value=self.d / "기준.json"), \
                    patch.object(gui, "open_path") as opened:
                app._open_compare()
                root.update()
                app.compare_view.summary_button.invoke()
            self.assertEqual(len(saved), 1, "1페이지 요약이 허브 결과에 등록되어야 함")
            path = Path(saved[0])
            self.assertEqual(path.parent, out)
            self.assertTrue(path.name.startswith("1페이지요약_") and path.suffix == ".html")
            opened.assert_called_once_with(path)
            html = path.read_text("utf-8")
            self.assertIn("<h1>시료 B</h1>", html)
            self.assertIn("같은 위치 두 장 비교", html)                       # 겹쳐 비교 캡처가 대표 이미지
            self.assertIn("Cu +3.20%p", html)                                 # EDS 성분 차이 한 줄
            self.assertIn("1페이지 요약", app.status_var.get())
        finally:
            root.destroy()


class ReportTableSection(unittest.TestCase):
    """단계 6: 통합보고서(Excel)·PPT에 비교표 섹션 — 비교표 기록의 결론·표·주의 그대로. 기록이 없으면 섹션 없음."""

    def setUp(self):
        ocr_paths()
        from suite.core import Project
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.case = Project.create(self.temp.name, "보고서")
        self.img = Path(self.temp.name) / "img"
        self.img.mkdir()

    def save_table(self):
        import tag_compare as tc
        from measurement_ocr_v2 import export_excel
        store = tc.CriteriaStore(Path(self.temp.name) / "기준.json")
        store.set("높이 1", "nm", tc.Criterion.tolerance(20))
        return export_excel(stage5_rows(self.img), self.case.output_dir("ocr") / "측정값.xlsx", overwrite=True,
                            criteria=store)

    def test_excel_report_has_the_table(self):
        from openpyxl import load_workbook
        from suite import case_results
        self.save_table()
        book = load_workbook(case_results.build_report(self.case))
        self.assertIn("정상·불량 비교표", book.sheetnames)
        texts = [str(v) for row in book["정상·불량 비교표"].iter_rows(values_only=True) for v in row if v is not None]
        self.assertIn("높이 1: 정상 102.5 → 불량 130 nm (+27.5, +26.8%) · 기준 ±20 초과", " ".join(texts))
        self.assertIn("기준 초과 (+7.5 넘음)", texts)
        self.assertIn("102.5 (2)", texts)
        self.assertTrue(any("확인 필요 값 1개" in t for t in texts))

    def test_pptx_has_the_table(self):
        from pptx import Presentation
        from suite import case_pptx
        self.save_table()
        deck = Presentation(case_pptx.build_pptx(self.case))
        slides = []
        for slide in deck.slides:
            parts = []
            for shape in slide.shapes:
                if shape.has_text_frame:
                    parts.append(shape.text_frame.text)
                if getattr(shape, "has_table", False) and shape.has_table:
                    parts += [c.text for r in shape.table.rows for c in r.cells]
            slides.append(" | ".join(parts))
        found = [t for t in slides if "정상·불량 비교표" in t]
        self.assertEqual(len(found), 1, "PPT에 비교표 슬라이드 한 장")
        text = found[0]
        self.assertIn("기준 ±20 초과", text)
        self.assertIn("기준 초과 (+7.5 넘음)", text)
        self.assertIn("102.5 (2)", text)
        self.assertIn("확인 필요 값 1개", text)

    def test_no_record_no_section(self):
        from openpyxl import load_workbook
        from pptx import Presentation
        from suite import case_pptx, case_results
        book = load_workbook(case_results.build_report(self.case))
        self.assertNotIn("정상·불량 비교표", book.sheetnames)
        deck = Presentation(case_pptx.build_pptx(self.case))
        self.assertFalse(any("정상·불량 비교표" in shape.text_frame.text for s in deck.slides for shape in s.shapes
                             if shape.has_text_frame))



# ---------------------------------------------------------------- 단계 7: 차이 영역 표시 (두 장 겹쳐 비교)

def region_images(folder, blob=(150, 90, 40, 40), size=(320, 240)):
    """A: 회색 바탕에 무늬(정렬용) · B: 같은 그림에 밝은 네모 하나 더 — 다르게 보이는 영역은 그 네모 하나."""
    from PIL import Image, ImageDraw
    a = Image.new("RGB", size, (90, 90, 90))
    d = ImageDraw.Draw(a)
    for k in range(0, size[0], 40):
        d.rectangle((k + 5, 20, k + 15, 60), fill=(160, 160, 160))
    b = a.copy()
    x, y, w, h = blob
    ImageDraw.Draw(b).rectangle((x, y, x + w - 1, y + h - 1), fill=(240, 240, 240))
    pa, pb = Path(folder) / "정상_A.png", Path(folder) / "불량_B.png"
    a.save(pa)
    b.save(pb)
    return pa, pb


class RegionRules(unittest.TestCase):
    """단계 7: 차이 영역 계산 — 윤곽·면적률·민감도 (합성 자료)."""

    def setUp(self):
        sys.path[:0] = [str(ROOT / "modules" / "comparison"), str(ROOT / "modules" / "metrology")]
        import pair_compare
        self.pc = pair_compare
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.a_path, self.b_path = region_images(self.temp.name)
        self.a = self.pc.open_picture(self.a_path)
        self.b = self.pc.open_picture(self.b_path)

    def region(self, sensitivity, offset=(0.0, 0.0)):
        return self.pc.region(self.a, self.b, 1.0, offset, sensitivity)

    def test_area_ratio_matches_the_blob(self):
        r = self.region(70)
        compared = 320 * int(240 * (1 - self.pc.FOOTER))
        self.assertAlmostEqual(r.percent, 40 * 40 / compared * 100, delta=0.6)     # ≈ 2.6 %
        self.assertEqual(r.threshold, self.pc.sensitivity_threshold(70))

    def test_outline_is_the_edge_not_the_inside(self):
        import numpy as np
        r = self.region(70)
        line = np.asarray(r.outline) > 0
        self.assertTrue(line[90:130, 145:195].any())                 # 네모 둘레에 선
        self.assertFalse(line[105:115, 165:175].any())               # 네모 한가운데는 비움(윤곽만)
        self.assertFalse(line[:80, :].any() and line[150:180, :].any())

    def test_sensitivity_moves_the_area(self):
        from PIL import Image, ImageDraw
        faint = Image.open(self.b_path).convert("RGB")
        ImageDraw.Draw(faint).rectangle((20, 120, 59, 159), fill=(120, 120, 120))   # 옅은 차이(밝기 30)
        faint.save(self.b_path)
        self.b = self.pc.open_picture(self.b_path)
        low, high = self.region(30), self.region(95)
        self.assertLess(low.percent, high.percent)                   # 민감도를 올리면 옅은 차이까지 잡힘
        self.assertGreater(self.pc.sensitivity_threshold(30), self.pc.sensitivity_threshold(95))

    def test_alignment_changes_the_area(self):
        self.assertNotAlmostEqual(self.region(70).percent, self.region(70, (6.0, 0.0)).percent, places=2)

    def test_words(self):
        self.assertEqual(self.pc.ALIGN_CAUTION, "정렬 상태에 따라 면적률이 달라질 수 있습니다")
        self.assertIn("다르게 보이는 영역", self.pc.REGION_NOTE)
        self.assertIn("판정이 아", self.pc.REGION_NOTE)
        text = self.pc.region_caption(2.6, 70)
        self.assertIn("다르게 보이는 영역 2.6%", text)
        for word in ("p값", "신뢰구간", "Δ", "차이 있음"):
            self.assertNotIn(word, text + self.pc.REGION_NOTE + self.pc.ALIGN_CAUTION)


class RegionEdge(unittest.TestCase):
    """단계 7 보완 (Dot 125번): 같은 그림을 옮겨 겹치면 다르게 보이는 영역은 0 — 겹치지 않은 검은 바탕이 경계로 번지면 안 됨."""

    def setUp(self):
        from PIL import Image
        sys.path[:0] = [str(ROOT / "modules" / "comparison"), str(ROOT / "modules" / "metrology")]
        import pair_compare
        self.pc = pair_compare
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        d = Path(self.temp.name)
        for name in ("a.png", "b.png"):
            Image.new("RGB", (320, 240), (220, 220, 220)).save(d / name)
        self.a = self.pc.open_picture(d / "a.png")
        self.b = self.pc.open_picture(d / "b.png")

    def test_same_picture_moved_is_zero(self):
        import numpy as np
        for offset in ((20.0, 0.0), (-13.0, 7.0), (20.5, 3.3)):
            for sens in (70, 90, 99):
                r = self.pc.region(self.a, self.b, 1.0, offset, sens)
                self.assertEqual(round(r.percent, 1), 0.0, (offset, sens, r.percent))
                self.assertFalse((np.asarray(r.outline) > 0).any(), (offset, sens))

    def test_real_difference_at_the_edge_is_still_found(self):
        from PIL import Image, ImageDraw
        d = Path(self.temp.name)
        b = Image.new("RGB", (320, 240), (220, 220, 220))
        ImageDraw.Draw(b).rectangle((20, 40, 59, 79), fill=(40, 40, 40))   # 겹친 부분의 왼쪽 끝 가까이 진짜 차이
        b.save(d / "b.png")
        self.b = self.pc.open_picture(d / "b.png")
        r = self.pc.region(self.a, self.b, 1.0, (20.0, 0.0), 90)            # B의 그 네모는 A의 x 40~79에 옴
        self.assertGreater(r.percent, 1.5)

    def test_capture_and_summary_say_zero(self):
        import json as _json
        from PIL import Image
        from suite.core import Project
        from suite import case_results
        case = Project.create(self.temp.name, "같은 그림")
        folder, r = self.pc.save_capture(case, self.a, self.b, 1.0, (20.0, 0.0), 90)
        rec = _json.loads((folder / self.pc.CAPTURE_RECORD).read_text("utf-8"))
        self.assertEqual(round(rec["changed_percent"], 1), 0.0)
        capture, _eds = case_results.one_page_extras(case)
        self.assertIn("다르게 보이는 영역 0.0%", capture[0])


class RegionScreen(unittest.TestCase):
    """단계 7: 두 장 겹쳐 비교 화면 — 토글·민감도·면적률·캡처 저장, 1페이지 요약 대표 이미지로 연결."""

    def setUp(self):
        import gc
        import tkinter as tk
        from unittest.mock import patch
        sys.path[:0] = [str(ROOT / "modules" / "comparison"), str(ROOT / "modules" / "metrology")]
        import pair_panel
        from suite.core import Project
        self.addCleanup(gc.collect)          # Tk objects freed here, on the main thread (not in a reader thread)
        # the synthetic pictures have no scale bar: no slow OCR reader thread outliving the window
        footer = patch.object(pair_panel.pc, "footer_scale", lambda image, found=None: None)
        footer.start()
        self.addCleanup(footer.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.case = Project.create(self.temp.name, "차이 영역")
        img = Path(self.temp.name) / "img"
        img.mkdir()
        self.case.add_inputs(list(region_images(img)))
        self.root = tk_root()
        self.addCleanup(self.root.destroy)
        frame = tk.Frame(self.root)
        frame.pack(fill="both", expand=True)
        self.p = pair_panel.PairPanel(frame, self.case)
        self.addCleanup(self.p.close)
        self.root.update()
        self.p.ratio, self.p.offset = 1.0, (0.0, 0.0)
        self.p.update_alignment()
        self.root.update()

    def red(self, view):
        import numpy as np
        pic = np.asarray(self.p.views[view].last_image.convert("RGB")).astype(int)
        return int(((pic[..., 0] > 200) & (pic[..., 1] < 80) & (pic[..., 2] < 80)).sum())

    def test_off_by_default_then_toggle_shows_outline_and_area(self):
        p = self.p
        self.assertFalse(p.region_on.get())
        self.assertEqual(str(p.capture_button.cget("state")), "disabled")
        self.assertEqual(p.region_text.get(), "")
        before = self.red("a")
        p.region_toggle.invoke()
        self.root.update()
        self.assertTrue(p.region_on.get())
        self.assertGreater(self.red("a"), before)                             # 윤곽(빨강)이 그려짐
        self.assertRegex(p.region_text.get(), r"^다르게 보이는 영역 \d+\.\d%")
        self.assertIn("정렬 상태에 따라 면적률이 달라질 수 있습니다", p.region_caution.cget("text"))
        self.assertIn("판정이 아", p.region_caution.cget("text"))
        self.assertEqual(str(p.capture_button.cget("state")), "normal")
        for mode in ("겹쳐 보기", "밀어 보기", "차이 강조"):                   # 어느 보기에서나 윤곽
            p.mode.set(mode); p.mode_changed(); self.root.update()
            self.assertGreater(self.red("o"), 0, mode)
        p.region_toggle.invoke(); self.root.update()
        self.assertEqual(p.region_text.get(), "")
        self.assertEqual(str(p.capture_button.cget("state")), "disabled")

    def test_sensitivity_and_moving_follow(self):
        import re
        p = self.p
        p.region_toggle.invoke(); self.root.update()

        def pct():
            return float(re.search(r"(\d+\.\d)%", p.region_text.get()).group(1))
        start = pct()
        p.sensitivity.set(99); p.sensitivity_changed(); self.root.update()
        self.assertGreaterEqual(pct(), start)
        self.assertIn("민감도 99", p.region_text.get())
        p.sensitivity.set(70); p.sensitivity_changed(); self.root.update()
        self.assertEqual(pct(), start)
        p.nudge(6, 0); self.root.update()                                     # 위치를 옮기면 다시 계산
        self.assertNotEqual(pct(), start)

    def test_capture_is_saved_and_leads_the_one_page_summary(self):
        import json as _json
        from suite import case_results
        p = self.p
        p.region_toggle.invoke(); self.root.update()
        shown = p.region_text.get()
        folder = p.save_capture()
        self.assertIsNotNone(folder)
        self.assertTrue(folder.resolve().is_relative_to(self.case.output_dir("comparison").resolve()))
        self.assertTrue((folder / "차이영역_캡처.png").is_file())
        rec = _json.loads((folder / "차이영역캡처.json").read_text("utf-8"))
        self.assertEqual(rec["kind"], "region_capture")
        self.assertEqual(f"다르게 보이는 영역 {rec['changed_percent']:.1f}%", shown.split(" · ")[0])
        self.assertEqual(rec["sensitivity"], 70)
        self.assertEqual(rec["caution"], "정렬 상태에 따라 면적률이 달라질 수 있습니다")
        self.assertIn("캡처", p.status.get())
        capture, _eds = case_results.one_page_extras(self.case)
        self.assertIsNotNone(capture)
        self.assertEqual(capture[1], folder / "차이영역_캡처.png")
        self.assertIn("다르게 보이는 영역", capture[0])
        self.assertIn("정렬 상태에 따라 면적률이 달라질 수 있습니다", capture[0])

    def test_capture_wins_over_an_older_side_by_side(self):
        import os as _os
        from suite import case_results
        p = self.p
        p.region_toggle.invoke(); self.root.update()
        cap = p.save_capture()
        for x in [cap, *cap.iterdir()]:
            st = x.stat(); _os.utime(x, (st.st_atime - 3600, st.st_mtime - 3600))
        p.save()                                                               # 나중에 저장한 보통 비교(나란히.png)
        capture, _eds = case_results.one_page_extras(self.case)
        self.assertEqual(capture[1], cap / "차이영역_캡처.png")               # 캡처가 있으면 캡처가 대표

    def test_toolbar_rows_still_fit(self):
        p = self.p
        row = p.region_toggle.master
        self.assertIsNot(row, p.save_button.master)                            # 새 줄: 윗줄·도구 줄은 그대로
        self.assertLessEqual(row.winfo_reqwidth(), max(row.winfo_width(), 1) + 400)


class RegionGuide(unittest.TestCase):
    def test_guide_explains_the_region(self):
        guide = json.loads((ROOT / "modules" / "comparison" / "guide.json").read_text("utf-8"))
        text = json.dumps(guide, ensure_ascii=False)
        for words in ("[다르게 보이는 영역 표시]", "민감도", "정렬 상태에 따라 면적률이 달라질 수 있습니다"[:14], "[캡처 저장]",
                      "차이 판정이 아니라"):
            self.assertIn(words, text)


class SideBySideFont(unittest.TestCase):
    """피클 #115 메모: 나란히.png 위쪽 이름표의 한글이 깨짐 — 한글 글꼴이 있으면 그것으로."""

    def test_korean_font_is_used_when_available(self):
        sys.path[:0] = [str(ROOT / "modules" / "comparison"), str(ROOT / "modules" / "metrology")]
        import pair_compare
        font = pair_compare.label_font(20)
        if pair_compare.korean_font_path() is None:
            self.skipTest("이 PC에 한글 글꼴 없음")
        self.assertGreater(font.getbbox("정상")[2], 0)
        self.assertNotEqual(font.getmask("정").getbbox(), font.getmask("상").getbbox())



# ---------------------------------------------------------------- 단계 8: 코드 정리 (옛 기록은 읽기 전용)

OLD_RECORD = {"chart": {"mode": "기술 요약", "y": "CD", "unit": "nm", "n": 6}, "config": {"question": "분포 보기"},
              "metrics": [["평균", 101.2]], "notes": [], "tables": []}

JARGON = ("p값", "p =", "p=", "p<", "신뢰구간", "95% CI", " CI", "Δ", "경향", "차이 불명확", "유의확률", "유의하")


class CleanupStage8(unittest.TestCase):

    def test_engines_are_gone_and_old_record_readers_stay(self):
        gone = ["modules/statistics_tool/" + n for n in ("panel.py", "data_input.py", "data_stats.py", "data_charts.py",
                                                         "data_report.py", "guide.json", "module.json", "examples")]
        gone += ["modules/comparison/group_compare.py", "modules/comparison/group_panel.py", "suite/inference.py"]
        for rel in gone:
            self.assertFalse((ROOT / rel).exists(), rel)
        for rel in ("modules/statistics_tool/data_verdict.py", "suite/plain.py"):
            self.assertTrue((ROOT / rel).is_file(), rel)
        source_list = ROOT / "SOURCE_FILES.txt"      # 저장소에만 있음 (설치본에는 위의 파일 부재 확인으로 충분)
        if source_list.is_file():
            listed = source_list.read_text("utf-8")
            for rel in gone:
                self.assertNotIn(rel, listed)

    def test_no_statistics_tool_in_the_menu_or_the_conclusions(self):
        from suite import case_results
        from suite.core import discover
        tools = discover()[0]
        self.assertNotIn("statistics_tool", [t.id for t in tools])
        self.assertNotIn("statistics_tool", case_results.CONCLUSION_ORDER)

    def test_old_statistics_record_is_read_only(self):
        from openpyxl import load_workbook
        from pptx import Presentation
        from suite import case_pptx, case_results
        from suite.core import Project
        with tempfile.TemporaryDirectory() as t:
            case = Project.create(t, "옛 분석")
            old = case.output_dir("statistics_tool") / "20261201_090000"
            old.mkdir(parents=True)
            rec = old / "재현기록.json"
            rec.write_text(json.dumps(OLD_RECORD, ensure_ascii=False), "utf-8")
            before = rec.read_bytes()
            status = case_results.case_status(case)
            self.assertEqual(status["statistics_tool"]["summary"], "이전 측정 데이터 분석 기록 있음 (1건)")
            self.assertNotIn("statistics_tool", [k for k in case_results.CONCLUSION_ORDER])
            self.assertIn(rec, [p for p, _tool, _w in case.results()])            # 결과 목록에서 파일 열기
            self.assertIn("데이터 분석", load_workbook(case_results.build_report(case)).sheetnames)   # 옛 기록 표시 유지
            deck = Presentation(case_pptx.build_pptx(case))
            self.assertTrue(any("측정 데이터 분석" in sh.text_frame.text for sl in deck.slides for sh in sl.shapes
                                if sh.has_text_frame))
            self.assertEqual(rec.read_bytes(), before)                             # 지우거나 고치지 않음

    def test_no_verdict_jargon_on_menus_or_guides(self):
        from suite.core import discover
        tools = [t for t in discover()[0] if not t.hidden]
        texts = []
        for tool in tools:
            texts += [tool.title, getattr(tool, "description", "") or ""]
            guide = ROOT / "modules" / tool.id / "guide.json"
            if guide.is_file():
                texts.append(json.dumps(json.loads(guide.read_text("utf-8")), ensure_ascii=False))
        joined = "\n".join(texts)
        for word in JARGON + ("도구 재편 진행 중",):
            self.assertNotIn(word, joined, word)

    def test_no_verdict_jargon_on_the_new_screens(self):
        for rel in ("modules/comparison/pair_panel.py", "modules/comparison/pair_compare.py",
                    "modules/ocr/compare_view.py", "modules/ocr/tag_compare.py", "modules/ocr/one_page.py",
                    "modules/comparison/panel.py"):
            text = (ROOT / rel).read_text("utf-8")
            strings = " ".join(__import__("re").findall(r"'[^'\n]*'|\"[^\"\n]*\"", text))
            for word in ("p값", "신뢰구간", "95% CI", "Δ", "차이 불명확", "유의확률"):
                self.assertNotIn(word, strings, (rel, word))

    def test_overlay_screen_still_reads_the_old_normal_defect_lists(self):
        """옛 여러 장 비교에서 정한 정상부·불량부 목록(.여러장비교_작업.json)은 두 장 겹쳐 비교가 계속 읽음 (엔진 없이)."""
        import gc
        import tkinter as tk
        from unittest.mock import patch
        sys.path[:0] = [str(ROOT / "modules" / "comparison"), str(ROOT / "modules" / "metrology")]
        import pair_panel
        from suite.core import Project
        self.addCleanup(gc.collect)
        footer = patch.object(pair_panel.pc, "footer_scale", lambda image, found=None: None)
        footer.start()
        self.addCleanup(footer.stop)
        with tempfile.TemporaryDirectory() as t:
            case = Project.create(t, "옛 목록")
            img = Path(t) / "img"
            img.mkdir()
            a, b = region_images(img)
            case.add_inputs([a, b])
            state = case.output_dir("comparison") / ".여러장비교_작업.json"
            state.write_text(json.dumps({"schema": 1, "entries": [{"path": str(a), "side": "normal"},
                                                                  {"path": str(b), "side": "defect"}]}), "utf-8")
            root = tk_root()
            try:
                frame = tk.Frame(root)
                frame.pack(fill="both", expand=True)
                p = pair_panel.PairPanel(frame, case)
                root.update()
                self.assertEqual(p.file_sides(), ["normal", "defect"])
                p.close()
            finally:
                root.destroy()

    def test_start_page_has_no_removed_tools_or_verdict_wording(self):
        """피클 #139 권장 B: 배포본 시작하기.html에 삭제된 두 도구 사용법과 p값 판정 안내가 남지 않음."""
        page = (ROOT / "시작하기.html").read_text("utf-8")
        for word in JARGON + ("여러 장 측정값 비교", "Welch", "Kruskal", "ANOVA", "t-검정", "판단 요약",
                              "무엇을 알고 싶나요", "분석 요청", "DIDOV/", "6개 단계", "측정 데이터 분석</td>"):
            self.assertNotIn(word, page, word)
        for still in ("두 장 겹쳐 비교", "측정값 자동 읽기", "정상·불량 비교표", "1페이지 요약", "이전 측정 데이터 분석 기록"):
            self.assertIn(still, page, still)

    def test_old_many_image_records_keep_the_confirmed_one_as_the_headline(self):
        """옛 여러 장 비교 기록(읽기 전용): 나중의 관찰 기록이 먼저 확정된 판정을 가리지 않음 (전 GroupScreen b2 검사의 기록 쪽 보호)."""
        from suite import case_results
        confirmed = {"saved": "2026-01-01", "observed_only": False}
        observed = {"saved": "2026-01-02", "observed_only": True}
        self.assertIs(case_results.representative_group([confirmed, observed]), confirmed)
        self.assertIs(case_results.representative_group([observed]), observed)
        self.assertIsNone(case_results.representative_group([]))

    def test_package_example_is_the_comparison_table(self):
        """설치본 확인(--check-examples): 첫 분석 건·두 번째 분석 건에서 측정값 자동 읽기 예제가 비교표를 만든다."""
        import gc
        import tkinter as tk
        from suite import boot
        self.addCleanup(gc.collect)
        with tempfile.TemporaryDirectory() as t:
            out = Path(t) / "examples.json"
            root = tk.Tk()
            try:
                boot.check_examples(root, out)
            except SystemExit:          # 실패해도 기록은 남음 — 아래 단언이 어느 값이 틀렸는지 보여 준다
                pass
            data = json.loads(out.read_text("utf-8"))
        self.assertNotEqual(data["first"]["case_id"], data["second"]["case_id"])
        for key in ("first", "second"):
            v = data[key]
            self.assertEqual(v["active_case"], v["case_id"])
            self.assertEqual((v["rows"], len(v["columns"])), (8, 3))      # 이미지 8장 · 항목 3개
            self.assertTrue(v["file"].endswith("정상불량_비교표_예제.json"))
            self.assertTrue(v["file"].startswith(str(ROOT)))
            self.assertEqual(v["normal"], 4)
            self.assertEqual(v["defect"], 4)
            self.assertTrue(v["conclusion"].startswith("높이 1: 정상 "))
            self.assertEqual(set(v["pair"]), {"A_Normal.png", "B_Defect.png"})      # #286: 두 장 겹쳐 비교도 열림
        self.assertTrue(data["ok"])


if __name__ == "__main__":
    unittest.main()
