"""User-facing flow added in 2026-12: progress overview, photo + value ledger,
combined case report, OCR -> direct measurement hand-off and DIDOV verdicts."""
from __future__ import annotations
import os
os.environ.setdefault('ANALYSIS_PRELAUNCH','0')  # hubs in checks start EDS only when a check asks for it

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1]
for folder in (BASE, BASE / "modules" / "statistics_tool", BASE / "modules" / "image", BASE / "checks"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from PIL import Image  # noqa: E402

from suite import case_results  # noqa: E402
from suite.core import Project  # noqa: E402


def wait(condition, root, timeout=20):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        root.update()
        if condition():
            return
        time.sleep(0.02)
    raise AssertionError("작업 대기시간 초과")


def fake_ocr_workbook(path, rows, sources=None, states=None, row_ids=True):
    """Same layout as the OCR tool's compact export (측정 데이터 sheet, 판독 상태 — every reading 승인 unless
    states {(row index, header): (state, reason)} says otherwise, states=False for an export without it — and
    원본 식별 when sources are given: name -> the original read, recorded with its SHA-256 as the OCR tool does;
    a 행 ID in every row as the OCR tool writes it, row_ids=False for an export from before row IDs)."""
    import hashlib
    import xlsxwriter

    with xlsxwriter.Workbook(str(path)) as book:
        sheet = book.add_worksheet("측정 데이터")
        one = book.add_format({"num_format": "0.0"})
        two = book.add_format({"num_format": "0.00"})
        for col, name in enumerate(["시료번호", "파일명", "H1 (nm)", "Top-W (µm)"] + (["행 ID"] if row_ids else [])):
            sheet.write(0, col, name)
        for r, (sample, name, h1, top) in enumerate(rows, 1):
            sheet.write(r, 0, sample)
            sheet.write(r, 1, name)
            if row_ids:
                sheet.write(r, 4, f"R{r:04d}-fake")
            if h1 is not None:
                sheet.write_number(r, 2, h1, one)
            if top is not None:
                sheet.write_number(r, 3, top, two)
        sheet.write(len(rows) + 1, 0, "평균")
        if states is not False:
            marks = book.add_worksheet("판독 상태")
            for col, name in enumerate(["측정 데이터 행", "열 머리글", "판독 ID", "수치", "단위", "상태", "사유"]
                                       + (["행 ID"] if row_ids else [])):
                marks.write(0, col, name)
            line = 1
            for r, (sample, name, h1, top) in enumerate(rows, 1):
                for header, value, unit in (("H1 (nm)", h1, "nm"), ("Top-W (µm)", top, "µm")):
                    if value is None:
                        continue
                    state, why = (states or {}).get((r - 1, header), ("승인", ""))
                    marks.write_number(line, 0, r + 1)
                    marks.write(line, 1, header)
                    if sources:
                        src = Path(sources[name]) if not isinstance(sources, (list, tuple)) else Path(sources[r - 1])
                        rid = f"{src.resolve()}|{hashlib.sha256(src.read_bytes()).hexdigest()}|d{line}"
                    else:
                        rid = f"{name}|d{line}"
                    marks.write(line, 2, rid)
                    marks.write_number(line, 3, value)
                    marks.write(line, 4, unit)
                    marks.write(line, 5, state)
                    marks.write(line, 6, why)
                    if row_ids:
                        marks.write(line, 7, f"R{r:04d}-fake")
                    line += 1
        if sources:
            ident = book.add_worksheet("원본 식별")
            for col, name in enumerate(["측정 데이터 행", "시료번호", "파일명", "원본 경로", "원본 SHA-256(판독 시점)", "프레임",
                                        "상태"] + (["행 ID"] if row_ids else [])):
                ident.write(0, col, name)
            for r, (sample, name, *_rest) in enumerate(rows, 1):
                src = Path(sources[name]) if not isinstance(sources, (list, tuple)) else Path(sources[r - 1])
                ident.write_number(r, 0, r + 1)
                ident.write(r, 1, sample)
                ident.write(r, 2, src.name)
                ident.write(r, 3, str(src.resolve()))
                ident.write(r, 4, hashlib.sha256(src.read_bytes()).hexdigest())
                ident.write_number(r, 5, 1)
                ident.write(r, 6, "판독 완료")
                if row_ids:
                    ident.write(r, 7, f"R{r:04d}-fake")


def make_case(root, *, ocr=True, didov=False, eds=False):
    case = Project.create(root, "패널 이물 A-01")
    images = []
    for name in ("LotA_01.png", "LotA_02.png", "LotB_01.png"):
        path = root / name
        Image.new("RGB", (64, 30), "#444444").save(path)
        images.append(path)
    case.add_inputs(images)
    if ocr:
        fake_ocr_workbook(case.output_dir("ocr") / "측정값.xlsx",
                          [("LotA", "LotA_01.png", 428.0, None), ("LotA", "LotA_02.png", None, 2.35),
                           ("LotB", "LotB_01.png", 431.5, None)], {p.name: p for p in images})
    if didov:
        from test_data_analysis import paired
        from data_charts import choices, render
        from data_report import export

        r = paired()
        kind = choices(r)[0]
        export(case, r, render(r, kind), kind)
    if eds:
        data = {"schema": 1, "comparisons": [{
            "sample_id": "d1",
            "rows": [{"element": "Si", "presence": "common", "mass": {"normal": 46.7, "defect": 42.1, "delta": -4.6}},
                     {"element": "Fe", "presence": "defect_only", "mass": {"normal": None, "defect": 10.0, "delta": None}}],
            "max_common_delta": {"element": "Si", "mass": {"delta": -4.6}},
            "analysis": {"candidates": [{"material": {"name": "SiO₂계"}, "score": 88.0}]}}]}
        (case.output_dir("eds") / "EDS_comparison_result.json").write_text(json.dumps(data, ensure_ascii=False), "utf-8")
    return case, images


class Verdicts(unittest.TestCase):
    def test_modes_match_analysis_module(self):
        import data_stats
        import data_verdict

        self.assertEqual(
            data_stats.MODES,
            (data_verdict.DIST, data_verdict.GROUP, data_verdict.PAIR, data_verdict.CORR,
             data_verdict.TIME, data_verdict.MAP, data_verdict.CROSS, data_verdict.MATRIX),
        )

    def test_known_answers(self):
        from data_verdict import verdict, CLEAR, CALM, HOLD
        from test_data_analysis import dataset, run, paired
        from data_stats import GROUP, DIST

        v = verdict(paired())
        self.assertEqual((v["level"], v["label"]), (CLEAR, "차이 있음"))
        self.assertIn("-20 nm (95% CI", v["headline"])
        self.assertIn("대응 t", v["headline"])
        self.assertIn("기준 차이 있음", v["headline"])
        same = run(dataset(["설비", "Y"], [("A", 100), ("A", 104), ("A", 99), ("B", 101), ("B", 99), ("B", 103)]),
                   GROUP, ["Y"], x="설비", independent=True)
        self.assertIn(verdict(same)["label"], ("Δ 미설정", "Δ 확인 필요"))   # no confirmed Δ: no verdict
        same = run(dataset(["설비", "Y"], [("A", 100), ("A", 104), ("A", 99), ("B", 101), ("B", 99), ("B", 103)]),
                   GROUP, ["Y"], x="설비", independent=True, delta="10")
        self.assertEqual(verdict(same)["level"], CALM)
        not_independent = run(dataset(["설비", "Y"], [("A", 100), ("A", 101), ("B", 104), ("B", 105)]), GROUP, ["Y"], x="설비")
        self.assertEqual(verdict(not_independent)["level"], HOLD)
        spec = run(dataset(["P", "Y"], [(i, v) for i, v in enumerate([100, 101, 99, 106, 100, 94])]),
                   DIST, ["Y"], LSL="95", USL="105")
        v = verdict(spec)
        self.assertEqual(v["label"], "규격 이탈 있음")
        self.assertIn("2개", v["headline"])


class CaseResults(unittest.TestCase):
    def test_status_next_step_and_partial_report(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            empty = Project.create(root, "빈 건")
            status = case_results.case_status(empty)
            self.assertFalse(any(s["done"] for s in status.values()))
            self.assertIn("원본 파일", case_results.next_step(empty, status))
            case, _ = make_case(root, ocr=True, eds=True)
            status = case_results.case_status(case)
            self.assertTrue(status["ocr"]["done"])
            self.assertEqual(status["ocr"]["summary"], "이미지 3장 · 측정 항목 2개")
            self.assertIn("SiO₂계", status["eds"]["summary"])
            self.assertFalse(status["image"]["done"])
            self.assertIn("통합 보고서", case_results.next_step(case, status))
            self.assertIn("사진 대장", case_results.next_step(case, status))
            report = case_results.build_report(case, {"ocr": "측정값 자동 읽기"})
            from openpyxl import load_workbook

            book = load_workbook(report)
            # Only steps with results get a sheet.
            self.assertEqual(book.sheetnames, ["요약", "사진·측정값", "측정값 (OCR)", "EDS"])
            ledger = book["사진·측정값"]
            self.assertEqual([c.value for c in ledger[2]][:5], ["시료", "사진", "파일명", "H1 (nm)", "Top-W (µm)"])
            self.assertEqual(ledger["D3"].value, 428.0)
            self.assertEqual(ledger["D3"].number_format, "0.0")
            self.assertEqual(ledger["E4"].value, 2.35)
            self.assertEqual(len(ledger._images), 3)
            summary = [[c.value for c in row] for row in book["요약"].iter_rows(min_row=3, max_row=20)]
            self.assertIn(["측정", "측정값 자동 읽기", "완료", "이미지 3장 · 측정 항목 2개"], summary)
            eds = [[c.value for c in row][:4] for row in book["EDS"].iter_rows()]
            self.assertIn(["Fe", "미입력", 10.0, "미입력"], eds)
            self.assertEqual(report.parent, case.output_dir("report"))

    def test_company_pptx_layout(self):
        from pptx import Presentation
        from suite.case_pptx import build_pptx

        with tempfile.TemporaryDirectory() as d:
            case, _ = make_case(Path(d), ocr=True, eds=True, didov=True)
            path = build_pptx(case, purpose="이물 원인 확인")
            deck = Presentation(path)
            titles, purposes = [], []
            for slide in deck.slides:
                self.assertFalse(any(sh.shape_type == 1 and sh.fill.type == 3 for sh in slide.shapes))  # no gradient band
                title_run = slide.shapes[0].text_frame.paragraphs[0].runs[0]
                self.assertEqual((str(title_run.font.color.rgb), title_run.font.bold), ("000000", True))
                self.assertEqual(slide.shapes[0].top, 0)
                texts = [sh.text_frame.text for sh in slide.shapes if sh.has_text_frame and sh.text_frame.text]
                titles.append(texts[0])
                purposes.append(next(t for t in texts if t.startswith("결론 · ")))
            self.assertEqual(titles, ["패널 이물 A-01 분석 결과 요약", "사진·측정값", "측정값 (자동 읽기)",
                                      "EDS 성분 비교 · 불량부 d1", "측정 데이터 분석 · CD (nm)"])
            self.assertTrue(purposes[0].startswith("결론 · [차이 있음]"), purposes[0])
            self.assertIn("목적 · 이물 원인 확인", purposes[0])
            self.assertTrue(purposes[-1].startswith("결론 · [차이 있음]"))
            pictures = [sh for sh in deck.slides[1].shapes if sh.shape_type == 13]
            self.assertEqual(len(pictures), 3)
            self.assertEqual(path.suffix, ".pptx")

    def test_didov_result_in_report(self):
        with tempfile.TemporaryDirectory() as d:
            case, _ = make_case(Path(d), ocr=False, didov=True)
            status = case_results.case_status(case)
            self.assertTrue(status["statistics_tool"]["summary"].startswith("[차이 있음]"))
            from openpyxl import load_workbook

            book = load_workbook(case_results.build_report(case))
            self.assertIn("데이터 분석", book.sheetnames)
            self.assertNotIn("측정값 (OCR)", book.sheetnames)
            self.assertTrue(str(book["데이터 분석"]["A2"].value).startswith("[차이 있음]"))
            html = next(case.output_dir("statistics_tool").glob("*/분석보고서.html")).read_text("utf-8")
            self.assertIn("판단 요약", html)

    def test_image_excel_with_values_in_same_workbook(self):
        import excel_image_organizer_final_ux as organizer
        from openpyxl import load_workbook

        with tempfile.TemporaryDirectory() as d:
            case, images = make_case(Path(d))
            out = Path(d) / "사진대장.xlsx"
            summary = organizer.create_excel(images, out, extend_workbook=case_results.ledger_extension(case))
            self.assertEqual(summary.inserted_count, 3)
            book = load_workbook(out)
            self.assertIn("사진·측정값", book.sheetnames)
            self.assertEqual(book["사진·측정값"]["D5"].value, 431.5)
            plain = Path(d) / "사진만.xlsx"
            organizer.create_excel(images, plain)
            self.assertNotIn("사진·측정값", load_workbook(plain).sheetnames)
            with tempfile.TemporaryDirectory() as e:
                bare, _ = make_case(Path(e), ocr=False)
                self.assertIsNone(case_results.ledger_extension(bare))


class NoReferenceCycles(unittest.TestCase):
    def test_image_panel_is_freed_without_garbage_collector(self):
        """Tk objects must be freed on the main thread, not later by the cyclic GC
        (which may run on a worker thread and abort Tcl)."""
        import gc
        import importlib.util
        import tkinter as tk
        import weakref

        with tempfile.TemporaryDirectory() as d:
            case, _ = make_case(Path(d))
            spec = importlib.util.spec_from_file_location("flow_image_adapter", BASE / "modules" / "image" / "adapter.py")
            adapter = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(adapter)
            context = json.loads(case.context(type("T", (), {"id": "image"})()).read_text("utf-8"))
            enabled = gc.isenabled()
            gc.disable()
            try:
                root = tk.Tk()
                app = adapter.build(context, root)
                self.assertTrue(app.values_check.instate(["!disabled"]))
                ref = weakref.ref(app)
                for token in root.tk.splitlist(root.tk.call("after", "info")):
                    root.after_cancel(token)
                root.destroy()
                del app, root
                self.assertIsNone(ref())
            finally:
                if enabled:
                    gc.enable()


class HubFlow(unittest.TestCase):
    def test_step_menu_cards_report_and_ocr_to_measurement(self):
        import tkinter as tk
        from suite.ui import Hub

        with tempfile.TemporaryDirectory() as d:
            root_dir = Path(d)
            case, images = make_case(root_dir, eds=True)
            root = tk.Tk()
            hub = Hub(root, root_dir)
            try:
                hub.reload_projects(case.id)
                root.update()
                groups = [hub.tool_tree.item(i, "text") for i in hub.tool_tree.get_children()]
                # 도구 재편 단계 1 (2026-12-16): 비교(두 장 겹쳐 비교)가 맨 앞, 측정 데이터 분석 메뉴 없음
                self.assertEqual([g.split()[-1] for g in groups], ["비교", "측정", "성분", "정리"])
                self.assertTrue(hub.tool_tree.item("ocr", "text").startswith("✓"))
                self.assertFalse(hub.tool_tree.item("image", "text").startswith("✓"))
                self.assertEqual(hub.metrics[2].get(), "2/5")   # 단계 수 6 → 5 (측정 데이터 분석 메뉴 제외)
                self.assertEqual(str(hub.report_button.cget("state")), "normal")
                # Group rows are labels, not tools.
                hub.tool_tree.selection_set("group:정리")
                root.update()
                self.assertIsNone(hub.active)
                # Image tool offers the values option because OCR values are saved.
                hub.open_in_tool("image")
                root.update()
                app = hub.active.app
                self.assertIn("instate", dir(app.values_check))
                self.assertTrue(app.values_check.instate(["!disabled"]))
                self.assertIn("이미지 3장", app.values_hint.cget("text"))
                # OCR list -> direct measurement of the selected image.
                hub.open_in_tool("ocr")
                root.update()
                ocr = hub.active.app
                target = images[2]
                index = [p.name for p in ocr.paths].index(target.name)
                ocr.path_tree.selection_set(str(index))
                ocr.measure_button.invoke()
                wait(lambda: hub.active.tool.id == "metrology" and hub.active.app.path is not None, root)
                self.assertEqual(hub.active.app.path.name, target.name)
                self.assertEqual(hub.tool_tree.selection(), ("metrology",))
                # Combined report from the overview.
                hub.show_overview()
                with patch("tkinter.messagebox.askyesno", return_value=False), \
                        patch("suite.ui.ask_report_options", return_value=(["xlsx", "pptx"], "이물 원인 확인")):
                    hub.report_button.invoke()
                reports = sorted(p.suffix for p in case.output_dir("report").glob("통합보고서_*"))
                self.assertEqual(reports, [".pptx", ".xlsx"])
                with patch("suite.ui.ask_report_options", return_value=None):
                    hub.report_button.invoke()
                self.assertEqual(len(list(case.output_dir("report").glob("통합보고서_*"))), 2)
                self.assertIn("통합 보고서", [hub.result_tree.item(i, "values")[1] for i in hub.result_tree.get_children()])
            finally:
                with patch("tkinter.messagebox.askyesno", return_value=True):
                    hub.request_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)


class Warmup(unittest.TestCase):
    """The tools' libraries load in the background so the first switch to a tool is fast."""

    def test_libraries_load_in_background(self):
        import subprocess
        code = ("import sys, threading; sys.path.insert(0, sys.argv[1]);"
                "from suite import warmup; t = warmup.start(); assert warmup.start() is None; t.join(120);"
                "import onnxruntime;"
                "print(warmup.state['finished'], len(warmup.state['done']), warmup.state['failed'],"
                " 'tkinter' in sys.modules)")
        out = subprocess.run([sys.executable, "-c", code, str(BASE)], capture_output=True, text=True, timeout=180)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(out.stdout.startswith("True "), out.stdout)
        self.assertIn("[]", out.stdout)          # every library loaded
        self.assertTrue(out.stdout.rstrip().endswith("False"), out.stdout)  # no Tk touched off the window thread
