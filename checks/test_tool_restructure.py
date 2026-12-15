"""도구 재편 (뮤즈 지시 2026-12-16, 시안 2026-12-14) — 단계별 수용 검사.

단계 1 메뉴 재편: 허브 첫 카드가 두 장 겹쳐 비교이고 측정 데이터 분석 카드가 없으며, 기존 분석 건이 오류 없이 열린다.
"""
import json
import os
import sys
import tempfile
import unittest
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

    def test_modules_order_and_titles(self):
        from suite.core import discover
        tools, errors = discover()
        self.assertEqual(errors, [])
        shown = [t.id for t in tools if not t.hidden]
        self.assertEqual(shown, ["comparison", "ocr", "eds", "metrology", "image"])
        titles = {t.id: t.title for t in tools}
        self.assertEqual(titles["comparison"], "두 장 겹쳐 비교")
        comparison = next(t for t in tools if t.id == "comparison")
        self.assertNotIn("여러 장", comparison.description)
        # the measurement-analysis module stays installed (old records, read only) but is not offered
        self.assertTrue(next(t for t in tools if t.id == "statistics_tool").hidden)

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
                self.assertNotIn("statistics_tool", menu)
                self.assertFalse(hub.tool_tree.exists("statistics_tool"))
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
            self.assertIn("statistics_tool", [t for t in case_results.CONCLUSION_ORDER])
            root = tk_root()
            try:
                hub = Hub(root, Path(t))
                hub.reload_projects(case.id)
                root.update()
                hub.update_progress()
                root.update()
                self.assertNotIn("진행 현황을 읽지 못했습니다", hub.status.get())
                self.assertFalse(hub.status.get().startswith("등록 오류"))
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


if __name__ == "__main__":
    unittest.main()
