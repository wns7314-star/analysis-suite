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

    def test_no_header_is_not_filled_by_number_order(self):
        """Header cut off: elements are read, numbers are NOT put into Mass/Norm by their order."""
        items = [item(0, 0, "Iron"), item(70, 0, "26"), item(140, 0, "K-series"), item(210, 0, "70.12"),
                 item(280, 0, "70.69"), item(350, 0, "66.57"),
                 item(0, 30, "AI"), item(70, 30, "13"), item(140, 30, "K-series"), item(210, 30, "29.88"),
                 item(280, 30, "29.31"), item(350, 30, "33.43")]
        r = eds_ocr.read_table(items)
        self.assertEqual([x["element"] for x in r["rows"]], ["Fe", "Al"])
        self.assertEqual([(x["mass"], x["norm_mass"], x["norm_atomic"]) for x in r["rows"]], [(None, None, None)] * 2)
        self.assertTrue(r["unresolved"])
        self.assertEqual(r["text"], "")
        self.assertEqual([(c["role"], c["note"]) for c in r["columns"]][0], (None, "원자번호로 보임"))   # 26, 13 = Z: a hint
        self.assertEqual([c["values"] for c in r["columns"][1:]], [[70.12, 29.88], [70.69, 29.31], [66.57, 33.43]])
        self.assertTrue(any("숫자 순서로 채우지 않았" in w for w in r["warnings"]))
        self.assertTrue(any("확인이 필요한 행" in w and "Al" in w for w in r["warnings"]))
        # the user names the columns: only then do the values go in
        cols = [dict(c) for c in r["columns"]]
        for c, role in zip(cols[1:], ("mass", "norm_mass", "norm_atomic")):
            c["role"] = role
        a = eds_ocr.assemble(r["elements"], cols)
        self.assertEqual((a["rows"][0]["mass"], a["rows"][0]["norm_mass"], a["rows"][0]["norm_atomic"]), (70.12, 70.69, 66.57))
        self.assertTrue(a["text"].startswith("Element\tMass\tNorm. mass\tNorm. atomic\nFe\t70.12\t70.69\t66.57"))

    def test_comma_decimal_duplicates_and_nothing_found(self):
        r = eds_ocr.read_table([item(0, 0, "Si"), item(80, 0, "46,74"), item(0, 30, "Si"), item(80, 30, "1,00")])
        self.assertEqual(r["columns"][0]["values"], [46.74, 1.0])
        self.assertIsNone(r["rows"][0]["mass"])
        self.assertTrue(any("두 번" in w for w in r["warnings"]))
        with self.assertRaises(eds_ocr.OCRError):
            eds_ocr.read_table([item(0, 0, "SEM image"), item(100, 0, "x5000")])


class ColumnsByNameAndPlace(unittest.TestCase):
    """The table from the report: Element | At. No. | Netto | Mass[%] | Mass Norm.[%] | Atom[%] | abs. error | rel. error."""
    HEAD = ["Elemest", "At. No.", "Netto", "Mass[%]", "Mass Norm.[%]", "Atom[%]", "abs. error[%](1 sigma)",
            "rel. error[%](1 sigma)"]
    X = [0, 90, 160, 240, 320, 430, 520, 660]
    W = [60, 55, 50, 60, 95, 55, 120, 120]
    ROWS = [["Si", "14", "1845", "40", "42.5", "30", "0.31", "0.4"], ["O", "8", "2210", "35", "37.2", "45.5", "0.42", "1.2"],
            ["C", "6", "512", "19.1", "20.3", "24.5", "0.25", "1.3"]]
    WANT = [("Si", 40, 42.5, 30), ("O", 35, 37.2, 45.5), ("C", 19.1, 20.3, 24.5)]

    def table(self, head, rows, xs, ws, head_items=None):
        out = head_items if head_items is not None else [item(x, 0, h, w=w) for x, h, w in zip(xs, head, ws) if h]
        for n, r in enumerate(rows, 1):
            out += [item(x + w - 8 * len(v) if v[0].isdigit() else x, 30 * n + 10, v, w=8 * len(v)) for x, w, v in zip(xs, ws, r)]
        return out

    def got(self, r):
        return [(x["element"], x["mass"], x["norm_mass"], x["norm_atomic"]) for x in r["rows"]]

    def test_reported_table_and_misread_header(self):
        r = eds_ocr.read_table(self.table(self.HEAD, self.ROWS, self.X, self.W))
        self.assertEqual(self.got(r), self.WANT)                       # not 1845 / 40 / 42.5
        self.assertFalse(r["unresolved"])
        self.assertEqual([c["role"] for c in r["columns"]], ["skip", "skip", "mass", "norm_mass", "norm_atomic", "skip", "skip"])
        self.assertEqual(r["mode"], "advanced")

    def test_header_boxes_run_together_and_wrapped(self):
        # OCR joins neighbouring headers into one box, and the [%] lines sit below
        head = [item(0, -10, "Elemest", w=60), item(90, -10, "At. No. Netto", w=120), item(240, -10, "Mass Mass Norm.", w=175),
                item(430, -10, "Atom", w=40), item(520, -10, "abs. error", w=120), item(660, -10, "rel. error", w=120),
                item(240, 8, "[%]", w=25), item(320, 8, "[%]", w=25), item(430, 8, "[%]", w=25), item(520, 8, "(1 sigma) [%]", w=120),
                item(660, 8, "(1 sigma) [%]", w=120)]
        r = eds_ocr.read_table(self.table(None, self.ROWS, self.X, self.W, head_items=head))
        self.assertEqual(self.got(r), self.WANT)
        # several names in one box on a single line (before: Mass 42.5 / Norm 42.5 / Atom missing)
        head = [item(0, 0, "Element", w=60), item(90, 0, "At. No. Netto Mass[%]", w=210),
                item(320, 0, "Mass Norm.[%] Atom[%]", w=165), item(520, 0, "abs. error[%](1 sigma) rel. error[%](1 sigma)", w=260)]
        r = eds_ocr.read_table(self.table(None, self.ROWS, self.X, self.W, head_items=head))
        self.assertEqual(self.got(r), self.WANT)

    def test_element_column_not_first_and_columns_reordered(self):
        order = [5, 0, 4, 3, 2]                                     # Atom, Element, Mass Norm, Mass, Netto
        head = [self.HEAD[k] for k in order]
        rows = [[r[k] for k in order] for r in self.ROWS]
        xs, ws = [0, 90, 170, 290, 370], [55, 60, 95, 60, 50]
        r = eds_ocr.read_table(self.table(head, rows, xs, ws))
        self.assertEqual(self.got(r), self.WANT)

    def test_no_mass_column_is_not_copied(self):
        head, rows = ["Element", "Mass Norm.[%]", "Atom[%]"], [[r[0], r[4], r[5]] for r in self.ROWS]
        r = eds_ocr.read_table(self.table(head, rows, [0, 90, 200], [60, 95, 55]))
        self.assertEqual(self.got(r), [(e, None, b, c) for e, a, b, c in self.WANT])
        self.assertIn("Element\tMass\tNorm. mass\tNorm. atomic\nSi\t\t42.5\t30", r["text"])

    def test_cut_or_unclear_headers_leave_values_out(self):
        # header cut off on the right: the Atom column has no name → it is left out, not guessed
        head = ["Element", "Mass[%]", "Mass Norm.[%]", ""]
        rows = [[r[0], r[3], r[4], r[5]] for r in self.ROWS]
        r = eds_ocr.read_table(self.table(head, rows, [0, 90, 170, 290], [60, 60, 95, 55]))
        self.assertEqual(self.got(r), [(e, a, b, None) for e, a, b, c in self.WANT])
        self.assertTrue(r["unresolved"])
        self.assertEqual([c["values"] for c in r["columns"] if c["role"] is None], [[30, 45.5, 24.5]])
        # two columns with the same name: neither is trusted
        head = ["Element", "Wt%", "Wt%"]
        r = eds_ocr.read_table(self.table(head, [[x[0], x[3], x[4]] for x in self.ROWS], [0, 90, 170], [60, 60, 60]))
        self.assertEqual([c["role"] for c in r["columns"]], [None, None])
        self.assertTrue(all(x["mass"] is None for x in r["rows"]))

    def test_concentrations_equal_to_atomic_numbers_keep_their_headers(self):
        """Si·O·Fe·Te: At. No. 14·8·26·52 and Mass, Norm. mass also 14·8·26·52 %: only At. No. is left out."""
        rows = [["Si", "14", "14", "14", "30"], ["O", "8", "8", "8", "40"], ["Fe", "26", "26", "26", "20"], ["Te", "52", "52", "52", "10"]]
        head = ["Element", "At. No.", "Mass[%]", "Mass Norm.[%]", "Atom[%]"]
        xs, ws = [0, 90, 170, 260, 380], [60, 55, 60, 95, 55]
        r = eds_ocr.read_table(self.table(head, rows, xs, ws))
        self.assertEqual([(c["header"], c["role"]) for c in r["columns"]],
                         [("At. No.", "skip"), ("Mass[%]", "mass"), ("Mass Norm.[%]", "norm_mass"), ("Atom[%]", "norm_atomic")])
        self.assertEqual(self.got(r), [("Si", 14, 14, 30), ("O", 8, 8, 40), ("Fe", 26, 26, 20), ("Te", 52, 52, 10)])
        self.assertFalse(r["unresolved"])
        # Atom column with a single readable cell that happens to equal the atomic number (26 for Fe)
        rows2 = [["Si", "14", "40", "42.5", ""], ["O", "8", "35", "37.2", ""], ["Fe", "26", "19.1", "20.3", "26"]]
        items = self.table(head, [[c or "x" for c in r] for r in rows2], xs, ws)
        items = [it for it in items if it[4] != "x"]
        r = eds_ocr.read_table(items)
        self.assertEqual([c["role"] for c in r["columns"]], ["skip", "mass", "norm_mass", "norm_atomic"])
        self.assertEqual(r["rows"][2]["norm_atomic"], 26)
        # no At. No. column but the Mass values equal the atomic numbers: kept as named, the user is asked to check
        r = eds_ocr.read_table(self.table(["Element", "Mass[%]", "Atom[%]"], [[x[0], x[2], x[4]] for x in rows],
                                          [0, 90, 170], [60, 60, 55]))
        self.assertEqual([c["role"] for c in r["columns"]], ["mass", "norm_atomic"])
        self.assertEqual([x["mass"] for x in r["rows"]], [14, 8, 26, 52])
        self.assertTrue(r["columns"][0]["check"])
        self.assertTrue(r["unresolved"])
        self.assertTrue(any("원자번호와 같" in w for w in r["warnings"]))
        # no header at all: numbers equal to the atomic numbers are only a hint, not a decision
        r = eds_ocr.read_table(self.table(["", "", ""], [[x[0], x[1], x[4]] for x in rows], [0, 90, 170], [60, 55, 55]))
        self.assertEqual([(c["role"], c["note"]) for c in r["columns"]], [(None, "원자번호로 보임"), (None, "")])
        self.assertTrue(r["unresolved"])

    def test_plain_two_column_and_excel_text(self):
        r = eds_ocr.read_table(self.table(["Element", "Wt%"], [["O", "53.26"], ["Si", "46.74"]], [0, 90], [60, 60]))
        self.assertEqual(self.got(r), [("O", 53.26, None, None), ("Si", 46.74, None, None)])
        self.assertEqual(r["mode"], "simple")
        t = parse_table("Element\tMass\tNorm. mass\tNorm. atomic\nSi\t40\t42.5\t30\nO\t35\t37.2\t45.5")
        self.assertEqual([(x["element"], x["mass"], x["norm_mass"], x["norm_atomic"]) for x in t["rows"]][0][0], "Si")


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
        """No header: elements and the number column are read, but the column is not assumed to be Mass."""
        rows = [["O", "46.10"], ["Si", "32.40"], ["Na", "7.80"], ["Mg", "2.40"], ["Al", "1.30"]]
        url = capture("Point 4", ["", ""], rows, [90, 110], size=14, scale=0.8)
        r = eds_ocr.read_image(url)
        self.assertEqual(r["elements"], [e for e, _ in rows], r["lines"])
        self.assertTrue(r["unresolved"])
        self.assertEqual(r["columns"][0]["values"], [float(v) for _, v in rows])
        self.assertTrue(all(x["mass"] is None for x in r["rows"]))

    def reported(self, head, rows, widths, **kw):
        from PIL import Image, ImageDraw, ImageFont
        size = kw.get("size", 15)
        font = ImageFont.truetype(FONT, size)
        lines = max(h.count("\n") + 1 for h in head)
        lh, rh = int(size * 1.25), int(size * 1.9)
        hh = lh * lines + 10
        width, height = sum(widths) + 40, 60 + hh + rh * len(rows) + 20
        im = Image.new("RGB", (width, height), "white")
        d = ImageDraw.Draw(im)
        d.text((20, 18), "Spectrum 1", font=font, fill="black")
        x = 20
        for w, h in zip(widths, head):
            parts = h.split("\n")
            ty = 50 + (hh - lh * len(parts)) // 2
            for part in parts:
                d.text((x + 5, ty), part, font=font, fill="black")
                ty += lh
            x += w
        y = 50 + hh
        d.line((20, y, width - 20, y), fill="#888")
        for r in rows:
            x = 20
            for w, v in zip(widths, r):
                tw = d.textlength(v, font=font)
                if v:
                    d.text((x + w - tw - 14 if v[0].isdigit() else x + 14, y + rh // 4), v, font=font, fill="black")
                x += w
            y += rh
            d.line((20, y, width - 20, y), fill="#ccc")
        buf = io.BytesIO()
        im.save(buf, "PNG")
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()

    ESPRIT = [["Si", "14", "1845", "40", "42.5", "30", "0.31", "0.4"], ["O", "8", "2210", "35", "37.2", "45.5", "0.42", "1.2"],
              ["C", "6", "512", "19.1", "20.3", "24.5", "0.25", "1.3"]]
    WANT = {"Si": (40, 42.5, 30), "O": (35, 37.2, 45.5), "C": (19.1, 20.3, 24.5)}

    def exact(self, url, want):
        r = eds_ocr.read_image(url)
        got = {x["element"]: (x["mass"], x["norm_mass"], x["norm_atomic"]) for x in r["rows"]}
        self.assertEqual(got, want, r["lines"])
        return r

    def test_reported_table_wrapped_header(self):
        head = ["Element", "At. No.", "Netto", "Mass\n[%]", "Mass Norm.\n[%]", "Atom\n[%]", "abs. error [%]\n(1 sigma)",
                "rel. error [%]\n(1 sigma)"]
        r = self.exact(self.reported(head, self.ESPRIT, [110, 70, 80, 80, 110, 80, 130, 130]), self.WANT)
        self.assertFalse(r["unresolved"])

    def test_reported_table_tight_one_line_header(self):
        head = ["Element", "At. No.", "Netto", "Mass[%]", "Mass Norm.[%]", "Atom[%]", "abs. error[%](1 sigma)",
                "rel. error[%](1 sigma)"]
        self.exact(self.reported(head, self.ESPRIT, [70, 62, 58, 70, 112, 66, 170, 170]), self.WANT)

    def test_reported_table_element_second_and_reordered(self):
        head = ["At. No.", "Element", "Atom\n[%]", "Mass Norm.\n[%]", "Mass\n[%]", "Netto"]
        rows = [[r[1], r[0], r[5], r[4], r[3], r[2]] for r in self.ESPRIT]
        self.exact(self.reported(head, rows, [80, 100, 80, 110, 80, 80]), self.WANT)

    def test_concentrations_equal_to_atomic_numbers_in_a_capture(self):
        """PNG: Si·O·Fe·Te, At. No. 14·8·26·52 and Mass, Norm. mass also 14·8·26·52 %: only At. No. is left out."""
        rows = [["Si", "14", "1520", "14", "14", "21"], ["O", "8", "2210", "8", "8", "21"], ["Fe", "26", "812", "26", "26", "20"],
                ["Te", "52", "410", "52", "52", "17"]]
        head = ["Element", "At. No.", "Netto", "Mass\n[%]", "Mass Norm.\n[%]", "Atom\n[%]"]
        r = self.exact(self.reported(head, rows, [110, 70, 80, 80, 110, 80]),
                       {"Si": (14, 14, 21), "O": (8, 8, 21), "Fe": (26, 26, 20), "Te": (52, 52, 17)})
        self.assertEqual([c["role"] for c in r["columns"]], ["skip", "skip", "mass", "norm_mass", "norm_atomic"])
        self.assertFalse(r["unresolved"])

    def test_reported_table_without_mass_and_without_header(self):
        rows = [[r[0], r[4], r[5]] for r in self.ESPRIT]
        self.exact(self.reported(["Element", "Mass Norm. [%]", "Atom [%]"], rows, [100, 140, 100]),
                   {k: (None, v[1], v[2]) for k, v in self.WANT.items()})
        r = self.exact(self.reported([""] * 8, self.ESPRIT, [110, 70, 80, 80, 110, 80, 130, 130]),
                       {k: (None, None, None) for k in self.WANT})
        self.assertTrue(r["unresolved"])
        self.assertEqual(r["text"], "")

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
