"""PDF capture → offline OCR → EDS table.  Fictional report images in the usual layouts."""
import base64
import io
import os
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import eds_ocr  # noqa: E402
from app_server import Application  # noqa: E402
from eds_engine import parse_table  # noqa: E402

FONTS = [r"C:\Windows\Fonts\arial.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
FONT = next((f for f in FONTS if os.path.exists(f)), None)


def ocr_available():
    try:
        eds_ocr.engine()
        return True
    except Exception:
        return False


def capture(title, header, rows, widths, size=15, scale=1.0):
    """Draw a report table like a PDF capture and return it as a data URL."""
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.truetype(FONT, size)
    line = int(size * 2.0)
    lines = header if isinstance(header[0], list) else [header]
    width, height = sum(widths) + 40, 70 + line * (len(lines) + len(rows)) + 30
    im = Image.new("RGB", (width, height), "white")
    d = ImageDraw.Draw(im)
    d.text((20, 18), title, font=font, fill="black")
    y = 60
    for row in lines + rows:
        x = 20
        for w, v in zip(widths, row):
            d.text((x + 6, y + line // 4), str(v), font=font, fill="black")
            x += w
        y += line
        d.line((20, y, width - 20, y), fill="#BBBBBB", width=1)
    if scale != 1:
        im = im.resize((int(width * scale), int(height * scale)))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def item(x0, y0, text, w=60, h=20, score=0.99):
    return (x0, y0, x0 + w, y0 + h, text, score)


class TableReading(unittest.TestCase):
    """The table logic on OCR boxes, without running OCR."""

    def test_header_columns_are_matched_by_position(self):
        items = [item(0, 0, "Element"), item(100, 0, "Line Type"), item(200, 0, "Wt%"), item(300, 0, "Wt% Sigma"),
                 item(400, 0, "Atomic %"),
                 item(0, 30, "Si"), item(100, 30, "K series"), item(200, 30, "46.74"), item(300, 30, "0.31"),
                 item(400, 30, "33.33"),
                 item(0, 60, "0"), item(100, 60, "K series"), item(200, 60, "53.26"), item(300, 60, "0.40"),
                 item(400, 60, "66.67"),
                 item(0, 90, "Total:"), item(200, 90, "100.00"), item(400, 90, "100.00")]
        r = eds_ocr.read_table(items)
        self.assertEqual([(x["element"], x["mass"], x["norm_atomic"]) for x in r["rows"]],
                         [("Si", 46.74, 33.33), ("O", 53.26, 66.67)])
        self.assertEqual(r["mode"], "advanced")
        self.assertEqual(parse_table(r["text"])["rows"][0]["element"], "Si")  # the box accepts the text as is

    def test_no_header_skips_atomic_number_and_confusions(self):
        items = [item(0, 0, "Iron"), item(70, 0, "26"), item(140, 0, "K-series"), item(210, 0, "70.12"),
                 item(280, 0, "70.69"), item(350, 0, "66.57"),
                 item(0, 30, "AI"), item(70, 30, "13"), item(140, 30, "K-series"), item(210, 30, "29.88"),
                 item(280, 30, "29.31"), item(350, 30, "33.43")]
        r = eds_ocr.read_table(items)
        self.assertEqual([x["element"] for x in r["rows"]], ["Fe", "Al"])
        self.assertEqual((r["rows"][0]["mass"], r["rows"][0]["norm_mass"], r["rows"][0]["norm_atomic"]),
                         (70.12, 70.69, 66.57))
        self.assertTrue(any("머리글" in w for w in r["warnings"]))
        self.assertTrue(any("확인이 필요한 행" in w and "Al" in w for w in r["warnings"]))

    def test_comma_decimal_duplicates_and_nothing_found(self):
        r = eds_ocr.read_table([item(0, 0, "Si"), item(80, 0, "46,74"), item(0, 30, "Si"), item(80, 30, "1,00")])
        self.assertEqual(r["rows"][0]["mass"], 46.74)
        self.assertTrue(any("두 번" in w for w in r["warnings"]))
        with self.assertRaises(eds_ocr.OCRError):
            eds_ocr.read_table([item(0, 0, "SEM image"), item(100, 0, "x5000")])

    def test_bad_image_data(self):
        for bad in ("", "data:text/plain;base64,aGVsbG8=", "data:image/png;base64,!!!", "data:image/png;base64,aGVsbG8="):
            with self.assertRaises(eds_ocr.OCRError):
                eds_ocr.decode_image(bad)


@unittest.skipUnless(FONT and ocr_available(), "OCR 엔진 또는 글꼴 없음")
class CaptureOCR(unittest.TestCase):
    def check(self, url, expected):
        r = eds_ocr.read_image(url)
        got = {x["element"]: x for x in r["rows"]}
        self.assertEqual(set(got), set(expected), r["lines"])
        for e, values in expected.items():
            for field, v in zip(("mass", "norm_mass", "norm_atomic"), values):
                if v is not None:
                    self.assertAlmostEqual(got[e][field], v, places=2, msg=(e, field, r["lines"]))
        return r

    def test_four_column_report(self):
        rows = [["O", "30.12", "30.75", "38.86"], ["Si", "33.45", "34.15", "24.59"], ["Al", "18.20", "18.58", "13.92"],
                ["Na", "6.31", "6.44", "5.67"], ["C", "9.87", "10.08", "16.96"], ["Total", "97.95", "100.00", "100.00"]]
        url = capture("Spectrum 1", ["Element", "Mass Conc./%", "Norm. mass Conc./%", "Norm. atomic Conc./%"], rows,
                      [140, 190, 230, 240])
        r = self.check(url, {r[0]: tuple(float(v) for v in r[1:]) for r in rows[:-1]})
        self.assertEqual(r["mode"], "advanced")

    def test_oxford_style(self):
        rows = [["C", "K series", "4.47", "0.01202", "4.81", "0.08", "16.48"],
                ["O", "K series", "20.80", "0.05593", "22.37", "0.37", "57.52"],
                ["In", "L series", "60.40", "0.16238", "64.95", "1.08", "23.27"],
                ["Sn", "L series", "7.32", "0.01968", "7.87", "0.13", "2.73"]]
        url = capture("Spectrum 3", ["Element", "Line Type", "Apparent Concentration", "k Ratio", "Wt%", "Wt% Sigma",
                                     "Atomic %"], rows, [110, 110, 220, 110, 90, 120, 110], size=14)
        self.check(url, {r[0]: (float(r[4]), None, float(r[6])) for r in rows})

    def test_bruker_names_and_two_line_header(self):
        rows = [["Iron", "26", "K-series", "70.12", "70.69", "66.57", "1.40"],
                ["Chromium", "24", "K-series", "18.03", "18.18", "18.38", "0.36"],
                ["Oxygen", "8", "K-series", "2.10", "2.12", "6.96", "0.04"]]
        url = capture("Spectrum: point2", [["El", "AN", "Series", "unn. C", "norm. C", "Atom. C", "Error (1 Sigma)"],
                                           ["", "", "", "[wt.%]", "[wt.%]", "[at.%]", "[wt.%]"]],
                      rows, [120, 60, 110, 110, 110, 110, 160], size=14)
        self.check(url, {"Fe": (70.12, 70.69, 66.57), "Cr": (18.03, 18.18, 18.38), "O": (2.10, 2.12, 6.96)})

    def test_small_capture_without_header(self):
        rows = [["O", "46.10"], ["Si", "32.40"], ["Na", "7.80"], ["Mg", "2.40"], ["Al", "1.30"]]
        url = capture("Point 4", ["", ""], rows, [90, 110], size=14, scale=0.8)
        r = self.check(url, {e: (float(v), None, None) for e, v in rows})
        self.assertEqual(r["mode"], "simple")

    def test_server_route(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            app = Application(d)
            url = capture("EDS", ["Element", "Weight%", "Atomic%"], [["O", "53.26", "66.67"], ["Si", "46.74", "33.33"]],
                          [110, 110, 110])
            r = app.route("ocr_image", {"image": url})
            self.assertEqual([x["element"] for x in r["rows"]], ["O", "Si"])
            self.assertTrue(r["text"].startswith("Element\t"))
            app.store.close()


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(ocr_available(), "RapidOCR not installed")
class OCRProcess(unittest.TestCase):
    """The capture is read in a separate process; a reading that never ends is stopped."""

    def test_job_progress_result_and_time_limit(self):
        import time
        from unittest import mock
        import ocr_service
        url = capture("EDS", ["Element", "Weight%", "Atomic%"], [["O", "53.26", "66.67"], ["Si", "46.74", "33.33"]],
                      [110, 110, 110])
        service = ocr_service.OCRService()
        try:
            job = service.start(url)["job"]
            first = service.status(job)
            self.assertIn(first["state"], ("running", "done"))
            self.assertEqual(first["limit"], ocr_service.FIRST_LIMIT)
            deadline = time.monotonic() + 120
            while service.status(job)["state"] == "running":
                self.assertLess(time.monotonic(), deadline)
                time.sleep(.2)
            done = service.status(job)
            self.assertEqual(done["state"], "done", done)
            self.assertIn("Si", done["result"]["text"])
            self.assertEqual(service.limit(), ocr_service.LIMIT)          # engine loaded: shorter limit now
            # A worker that hangs: the job ends with a clear message, the next reading works again.
            with mock.patch.dict(os.environ, {"EDS_OCR_TEST_DELAY": "30"}), mock.patch.object(ocr_service, "LIMIT", 2):
                service._stop()
                service.ready = True
                job = service.start(url)["job"]
                deadline = time.monotonic() + 30
                while service.status(job)["state"] == "running":
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(.2)
                late = service.status(job)
            self.assertEqual(late["state"], "error")
            self.assertIn("2초 안에 끝나지 않아", late["error"])
            self.assertIsNone(service.process)
            self.assertIn("Si", service.read(url)["text"])
            # Closing the box cancels: the page stops waiting at once.
            job = service.start(url)["job"]
            service.cancel(job)
            self.assertEqual(service.status(job), {"state": "error", "seconds": service.status(job)["seconds"],
                                                   "limit": service.status(job)["limit"], "error": "취소했습니다."})
        finally:
            service.close()


class OCRHelperEnds(unittest.TestCase):
    def test_helper_ends_when_the_program_that_started_it_is_gone(self):
        """No OCR helper is left running (holding the log) after EDS closes, even if EDS is killed."""
        import subprocess, sys, time, json, tempfile
        from pathlib import Path
        here = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as t:
            out = Path(t) / "pid.json"
            code = ("import sys,json,os;sys.path.insert(0,%r);import ocr_service as s;s.SERVICE._start();"
                    "open(%r,'w').write(json.dumps(s.SERVICE.process.pid));os._exit(0)") % (str(here), str(out))
            subprocess.run([sys.executable, "-c", code], check=True, timeout=60)
            pid = json.loads(out.read_text())
            end = time.monotonic() + 15
            while time.monotonic() < end:
                import ocr_worker
                if not ocr_worker.alive(pid):
                    break
                time.sleep(0.3)
            import ocr_worker
            self.assertFalse(ocr_worker.alive(pid))
