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
        # 단계 8: 분석 엔진이 없어 옛 형식의 기록(재현기록.json)을 그대로 둔다 — 허브·보고서는 읽기만 함
        from test_tool_restructure import OLD_RECORD
        old = case.output_dir("statistics_tool") / "20261201_090000"
        old.mkdir(parents=True)
        (old / "재현기록.json").write_text(json.dumps(OLD_RECORD, ensure_ascii=False), "utf-8")
    if eds:
        data = {"schema": 1, "comparisons": [{
            "sample_id": "d1",
            "rows": [{"element": "Si", "presence": "common", "mass": {"normal": 46.7, "defect": 42.1, "delta": -4.6}},
                     {"element": "Fe", "presence": "defect_only", "mass": {"normal": None, "defect": 10.0, "delta": None}}],
            "max_common_delta": {"element": "Si", "mass": {"delta": -4.6}},
            "analysis": {"candidates": [{"material": {"name": "SiO₂계"}, "score": 88.0}]}}]}
        (case.output_dir("eds") / "EDS_comparison_result.json").write_text(json.dumps(data, ensure_ascii=False), "utf-8")
    return case, images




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
                                      "EDS 성분 비교 · 불량부 d1", "측정 데이터 분석 · CD"])   # 단계 8: 옛 기록(OLD_RECORD)의 y 이름 그대로
            # 단계 8: 측정 데이터 분석은 결론 순서에서 빠짐 — 첫 장 결론은 EDS, 옛 기록 슬라이드는 저장된 그대로
            self.assertTrue(purposes[0].startswith("결론 · 불량부 1개 비교"), purposes[0])
            self.assertIn("목적 · 이물 원인 확인", purposes[0])
            self.assertTrue(purposes[-1].startswith("결론 · [요약] CD"), purposes[-1])
            pictures = [sh for sh in deck.slides[1].shapes if sh.shape_type == 13]
            self.assertEqual(len(pictures), 3)
            self.assertEqual(path.suffix, ".pptx")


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
                self.assertEqual([g.split()[-1] for g in groups], ["비교", "측정", "성분", "정리", "기타"])  # 기타: 현미경 다른 점 찾기 시험판 (#404) · Run · TAT 현황은 별도 프로그램 (#277)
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


class BackgroundGivesWay62(unittest.TestCase):
    """이슈 #62: 첫 실행 직후 미리 불러오기·EDS 준비가 파일 추가·이미지 변경과 겹쳐 느려지지 않음."""

    def test_nothing_new_is_loaded_while_the_user_works_and_it_goes_on_afterwards(self):
        import gc
        import tkinter as tk
        from types import SimpleNamespace
        from suite import warmup
        from suite.ui import Hub
        loaded = []

        def slow(name):
            loaded.append(name)
            time.sleep(.1)
            return SimpleNamespace()
        had = getattr(warmup.start, "thread", None)
        if had is not None:
            had.join(120)
        with tempfile.TemporaryDirectory() as d, \
                patch.object(warmup, "LIBRARIES", tuple(f"lib{n}" for n in range(12))), \
                patch.object(warmup, "state", dict(done=[], failed=[], finished=False)), \
                patch.object(warmup, "importlib", SimpleNamespace(import_module=slow)), \
                patch.object(Hub, "WARMUP_IDLE", .5), patch.object(Hub, "PREPARE_IDLE", 1), \
                patch.object(Hub, "prepare_tools", autospec=True) as eds:
            root = tk.Tk()
            hub = Hub(root, Path(d))
            case = Project.create(Path(d), "시료")
            hub.reload_projects(case.id)

            def pump(seconds, press=False):
                end = time.monotonic() + seconds
                while time.monotonic() < end:
                    if press:
                        root.event_generate("<ButtonPress-1>", x=5, y=5)
                    root.update()
                    time.sleep(.02)
            try:
                end = time.monotonic() + 20
                while len(loaded) < 2 and time.monotonic() < end:
                    pump(.02)
                self.assertGreaterEqual(len(loaded), 2)
                pump(.4, press=True)                    # the library being loaded is let finish
                before = len(loaded)
                self.assertLess(before, 12)
                pump(1.5, press=True)
                self.assertEqual(len(loaded), before)
                self.assertTrue(gc.isenabled())         # not left off while it waits
                eds.assert_not_called()
                end = time.monotonic() + 30
                while not eds.called and time.monotonic() < end:
                    pump(.05)
                self.assertEqual(loaded, [f"lib{n}" for n in range(12)])      # each once, in order
                self.assertTrue(eds.called and gc.isenabled())
            finally:
                hub.request_close()


class SlowFiles62(unittest.TestCase):
    """이슈 #62: 원본이 네트워크에 있거나 보안 프로그램이 끼어 파일 확인이 느려도 화면이 되풀이해 멈추지 않음."""

    def test_the_regular_look_never_stops_the_window_and_still_sees_a_lost_file(self):
        import threading
        import tkinter as tk
        from suite.ui import Hub
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "사진").mkdir()
            files = [d / "사진" / f"{n}.png" for n in range(5)]
            for f in files:
                Image.new("L", (40, 30), 9).save(f)
            root = tk.Tk()
            hub = Hub(root, d / "work")
            case = Project.create(d / "work", "시료")
            try:
                hub.reload_projects(case.id)
                hub.add_paths(files)
                root.update()
                real, looks = Path.is_file, []

                def slow(path, *a, **k):
                    if path.parent.name == "사진":
                        looks.append(threading.current_thread() is threading.main_thread())
                        time.sleep(.05)
                    return real(path, *a, **k)

                def wait(check):
                    end = time.monotonic() + 20
                    while not check() and time.monotonic() < end:
                        root.update()
                        time.sleep(.01)
                    self.assertTrue(check())
                with patch.object(Path, "is_file", slow), patch.object(root, "focus_displayof", lambda: root):
                    root.after_cancel(hub.poll_timer)
                    hub._poll()
                    wait(lambda: len(looks) == 5 and not hub.looking)
                    self.assertFalse(any(looks))            # nothing changed: the window's thread looked at no file
                    files[2].unlink()
                    root.after_cancel(hub.poll_timer)
                    hub._poll()
                    wait(lambda: hub.input_tree.item("2", "values")[1] == "경로 확인")
            finally:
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
