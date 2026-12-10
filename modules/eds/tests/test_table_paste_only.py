"""EDS input takes tables only (Excel text paste or CSV).  Image capture/OCR paste was removed on 2026-12-10:
reading a PDF capture reliably needs a different OCR engine, so the program no longer offers it."""
import importlib.util
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from app_server import Application  # noqa: E402
from eds_engine import InputError, parse_table  # noqa: E402


class CaptureIsGone(unittest.TestCase):
    def test_capture_modules_are_removed(self):
        for name in ("eds_ocr", "ocr_service", "ocr_worker"):
            self.assertFalse((HERE / f"{name}.py").exists(), name)
            self.assertIsNone(importlib.util.find_spec(name), name)

    def test_ocr_routes_are_gone(self):
        with tempfile.TemporaryDirectory() as d:
            app = Application(d)
            try:
                for action in ("ocr_image", "ocr_start", "ocr_status", "ocr_cancel", "ocr_warm"):
                    with self.assertRaises(Exception, msg=action):
                        app.route(action, {"image": "data:image/png;base64,AAAA", "job": "x"})
                self.assertEqual(app.route("parse", {"text": "Element\tMass\nSi\t46.74\nO\t53.26"})["rows"][0]["element"], "Si")
            finally:
                app.store.close()
            self.assertNotIn("ocr_service", sys.modules)

    def test_page_has_no_capture_box(self):
        page = "\n".join((HERE / "web" / n).read_text("utf-8") for n in ("app.js", "compare.js", "index.html"))
        for gone in ("setupCapture", "ocrJob", "ocr_start", "ocr_status", "capture-box", "capture-preview",
                     "dialog.capture", "dataURLBlob", "이미지 파일 열기", "표·캡처 붙여넣기", "PDF 캡처 이미지"):
            self.assertNotIn(gone, page, gone)
        self.assertIn('<button id="paste-btn">표 붙여넣기</button>', page)
        self.assertIn('<button data-action="paste">표 붙여넣기</button>', page)
        self.assertIn("setupPasteBox('#paste-dialog','#paste-text')", page)
        self.assertIn("setupPasteBox('#cmp-paste-dialog','#cmp-paste-text')", page)
        guide = (HERE / "guide.json").read_text("utf-8")
        self.assertNotIn("캡처 도구", guide)
        self.assertIn("표 붙여넣기", guide)

    def test_one_refusal_path_for_every_picture(self):
        """브라우저 붙여넣기의 이미지와 PC 클립보드의 이미지는 같은 함수로 거절되고, 안내 문구로 분기하지 않음."""
        page = (HERE / "web" / "app.js").read_text("utf-8")
        self.assertEqual(page.count("dialog.refusePicture=why=>"), 1)
        self.assertIn("if(imageOnly(ev)){ev.preventDefault();dialog.refusePicture('page');return}", page)
        self.assertIn("if(d.kind==='image'){if(dialog?.refusePicture)dialog.refusePicture('clipboard')", page)
        refuse = page[page.index("dialog.refusePicture=why=>"):].split("\n", 1)[0]
        self.assertIn("text.value=''", refuse)                          # the table it held can no longer be applied
        self.assertIn("dialog.newWork(", refuse)                        # an earlier answer still coming is dropped
        self.assertNotIn("message.includes", page)
        self.assertNotIn("d.message===", page)

    def test_clipboard_takes_text_and_refuses_a_picture(self):
        import clipboard_read
        self.assertFalse(hasattr(clipboard_read, "_image_url"))
        self.assertNotIn("ImageGrab", (HERE / "clipboard_read.py").read_text("utf-8"))
        with mock.patch.object(clipboard_read.os, "name", "nt"):
            with mock.patch.object(clipboard_read, "_windows_text", return_value=(True, "Si\t46.74\r\nO\t53.26", ["UNICODETEXT"])):
                self.assertEqual(clipboard_read.read_clipboard()["kind"], "text")
            with mock.patch.object(clipboard_read, "_windows_text", return_value=(True, "", ["DIB", "PNG"])):
                r = clipboard_read.read_clipboard()
                self.assertEqual(r["kind"], "image")                 # a capture: its own kind, not ‘empty’
                self.assertIn("이미지(캡처)는 붙여넣을 수 없습니다", r["message"])
            with mock.patch.object(clipboard_read, "_windows_text",
                                   return_value=(True, "Si\t40\r\nO\t60", ["UNICODETEXT", "DIB", "PNG"])):
                self.assertEqual(clipboard_read.read_clipboard()["kind"], "text")   # Excel: text and picture → text
            with mock.patch.object(clipboard_read, "_windows_text", return_value=(True, "", [])):
                self.assertEqual(clipboard_read.read_clipboard()["kind"], "empty")
            with mock.patch.object(clipboard_read, "_windows_text", return_value=(True, "", ["Rich Text Format"])):
                self.assertEqual(clipboard_read.read_clipboard()["kind"], "empty")
            with mock.patch.object(clipboard_read, "_windows_text", return_value=(False, "", [])):
                self.assertEqual(clipboard_read.read_clipboard()["kind"], "blocked")


class TablesStillWork(unittest.TestCase):
    """The table paths that stay: Excel text paste and CSV, both through parse_table."""

    def test_excel_text_paste(self):
        t = parse_table("Element\tMass\tNorm. mass\tNorm. atomic\nSi\t40\t42.5\t30\nO\t35\t37.2\t45.5")
        self.assertEqual([(x["element"], x["mass"], x["norm_mass"], x["norm_atomic"]) for x in t["rows"]],
                         [("Si", 40, 42.5, 30), ("O", 35, 37.2, 45.5)])
        self.assertEqual(t["mode"], "advanced")

    def test_report_headers_still_named_by_their_words(self):
        t = parse_table("Element\tWt%\tAtomic %\nSi\t46.74\t33.33\nO\t53.26\t66.67")
        self.assertEqual([(x["element"], x["mass"], x["norm_atomic"]) for x in t["rows"]], [("Si", 46.74, 33.33), ("O", 53.26, 66.67)])
        with self.assertRaises(InputError):
            parse_table("Element\tWt%\tWeight%\nSi\t46.74\t46.74")          # two columns with one meaning: asked

    def test_csv_file_text(self):
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "eds.csv"
            path.write_text("﻿Element,Mass,Norm Mass,Norm Atomic\r\nSi,47,47,33.4\r\nO,53,53,66.6\r\n", encoding="utf-8")
            app = Application(d)
            try:
                r = app.route("parse", {"text": path.read_text("utf-8")})
            finally:
                app.store.close()
        self.assertEqual(r["mode"], "advanced")
        self.assertEqual([(x["element"], x["mass"]) for x in r["rows"]], [("Si", 47), ("O", 53)])


if __name__ == "__main__":
    unittest.main()
