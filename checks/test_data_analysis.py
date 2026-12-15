"""Known-answer tests for local measurement data analysis, including the live hub panel."""

import base64
import csv
import hashlib
import io
import json
import math
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import os
os.environ.setdefault('ANALYSIS_PRELAUNCH','0')  # hubs in checks start EDS only when a check asks for it

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE), str(BASE / "modules/statistics_tool")]
from suite.boot import setup_runtime

setup_runtime()
from suite.core import Project
from data_input import Table, read_table, role, sheets, json_records
from data_stats import analyze, DIST, GROUP, PAIR, CORR, MATRIX, TIME, MAP, CROSS
from data_charts import render, choices
from data_report import export
from PIL import Image
from openpyxl import Workbook
from scipy import stats

SAMPLES = BASE / "checks/samples/DIDOV"


def dataset(cols, rows):
    return Table(
        cols,
        [dict(zip(cols, map(str, row))) for row in rows],
        ["표!" + str(i + 2) for i in range(len(rows))],
        {"file": "fixture"},
        [],
    )


def run(t, mode=DIST, ys=("Y",), **options):
    config = {
        "mode": mode,
        "ys": list(ys),
        "id": "",
        "filters": {},
        "roles": {},
        "unit": "",
        "independent": False,
        "paired": mode == PAIR,          # these checks state the paired design themselves (the screen asks the user)
    }
    config.update(options)
    return analyze(t, config)


def paired(**extra):
    """The paired example with the Δ a user set (±5 nm); paired(delta="") leaves Δ to the suggestion."""
    extra.setdefault("delta", "5")
    return run(
        read_table(SAMPLES / "paired.csv", ["데이터"]),
        PAIR,
        ["CD (nm)"],
        id="Panel ID",
        lot="Lot ID",
        x="구분",
        unit="nm",
        LSL="90",
        **extra,
    )


class MeasurementAnalysis(unittest.TestCase):
    def test_csv_pair_known_answer(self):
        r = paired()
        m = dict(r["metrics"])
        self.assertEqual(
            (r["effect"], r["chart"]["unit"], m["완전한 쌍"], m["독립 단위 수"], r["chart"]["n"]),
            (-20, "nm", 6, 6, 24),
        )
        self.assertEqual(r["chart"]["pairs"][0], [100, 80])
        self.assertEqual(m["규격 이탈 / 유효 원시값"], "12 / 24")
        self.assertEqual(m["규격 이탈률 차이(%p) · 불량 − 정상"], 100)
        self.assertAlmostEqual(r["ci"][1] + r["ci"][0], -40)
        self.assertAlmostEqual(r["p"], stats.t.sf(20 / math.sqrt(8 / 6), 5) * 2)

    def test_excel_layouts_and_ids(self):
        p = SAMPLES / "multi_header.xlsx"
        self.assertEqual(len(sheets(p)), 3)
        t = read_table(p, ["Lot A", "Lot B"], 2, 2)
        self.assertEqual(t.columns, ["Panel ID", "CD / 왼쪽 (nm)", "CD / 오른쪽 (nm)"])
        self.assertEqual([x["Panel ID"] for x in t.rows], ["001", "002", "003", "004", "005", "006"])
        self.assertEqual(len(t.log), 2)
        self.assertEqual(t.origins[0], "Lot A!5")
        r = run(t, DIST, t.columns[1:], wide=True, id="Panel ID")
        self.assertEqual(dict(r["metrics"])["집계 후 분석점 수"], 6)
        self.assertEqual(r["chart"]["n"], 12)
        with self.assertRaises(ValueError):
            read_table(p, ["Lot A", "설비 목록"], 2, 2)
        with self.assertRaises(ValueError):
            read_table(p, ["Lot A"], 20, 1)
        self.assertEqual(len(read_table(p, ["Lot A"], 2, 2, 5, 5).rows), 1)

    def test_merged_body_stays_missing(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "data.xlsx"
            b = Workbook()
            w = b.active
            w.append(["ID", "A", "B"])
            w.append([1, 7, None])
            w.merge_cells("B2:C2")
            b.save(f)
            self.assertEqual(read_table(f, [w.title], 1).rows[0]["B"], "")

    def test_encodings_and_delimiters(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "한글.csv"
            for enc in ("cp949", "utf-16", "utf-8-sig"):
                f.write_bytes("Panel ID;두께 (nm)\n0001;23\n".encode(enc))
                t = read_table(f, ["데이터"])
                self.assertEqual(t.rows[0]["Panel ID"], "0001")

    def test_sparse_and_zero_and_filter(self):
        t = dataset(
            ["X", "Y"],
            [("A", ""), ("A", "ND"), ("A", "측정 실패"), ("A", 0), ("A", "숫자오류"), ("B", 40)],
        )
        r = run(t, filters={"X": "A"})
        self.assertEqual(dict(r["metrics"])["평균"], 0)
        self.assertEqual(
            r["excluded"], {"필터 제외": 1, "빈칸": 1, "미검출": 1, "측정 실패": 1, "숫자 형식 오류": 1}
        )
        self.assertEqual(len(r["trace"]), 1)

    def test_units_and_specs_require_clarity(self):
        t = dataset(["Y", "U"], [(0.1, "µm"), (99, "nm")])
        r = run(t, unitcol="U", unit="µm", LSL=".1")
        self.assertEqual(r["chart"]["spec"]["LSL"], 100)
        self.assertEqual(r["chart"]["unit"], "nm")
        with self.assertRaisesRegex(ValueError, "단위"):
            run(t, unitcol="U", LSL="100")
        t.rows[0]["U"] = "°"
        with self.assertRaisesRegex(ValueError, "단위"):
            run(t, unitcol="U")
        t.rows[0].update(Y="12 nm", U="°")
        with self.assertRaisesRegex(ValueError, "충돌"):
            run(t, unitcol="U")

    def test_empty_and_invalid_spec(self):
        t = dataset(["Y", "X"], [(1, "A"), (3, "B")])
        for params in [dict(filters={"X": "C"}), dict(LSL="8", USL="2"), dict(LSL="2", Target="1")]:
            with self.assertRaises(ValueError):
                run(t, **params)

    def test_dist_ignores_unneeded_x(self):
        t = dataset(["Y", "X", "ID"], [(1, "A", "p"), (3, "", "p")])
        self.assertEqual(dict(run(t, id="ID", x="X")["metrics"])["평균"], 2)

    def test_pair_missing_and_sparse(self):
        t = dataset(["X", "Y", "ID"], [("불량", 80, "P"), ("정상", 100, "P"), ("정상", 90, "Q")])
        with self.assertRaisesRegex(ValueError, "대응 키"):
            run(t, PAIR, x="X")
        r = run(t, PAIR, x="X", id="ID")
        self.assertEqual(r["effect"], -20)
        self.assertIsNone(r["p"])
        self.assertEqual(dict(r["metrics"])["짝이 빠진 단위"], 1)

    def test_confounding_and_repeated_subjects(self):
        t = dataset(
            ["X", "Y", "ID", "Lot"],
            [("A", 11, "P1", "L1"), ("A", 13, "P2", "L1"), ("B", 18, "P3", "L2"), ("B", 17, "P4", "L2")],
        )
        r = run(t, GROUP, x="X", id="ID", lot="Lot")
        self.assertIsNone(r["p"])
        self.assertTrue(any("완전히" in v for v in r["notes"]))
        t.rows[2]["ID"] = "P1"
        self.assertIsNone(run(t, GROUP, x="X", id="ID")["p"])

    def test_welch_and_goal(self):
        t = dataset(
            ["X", "Y"], [("A", i) for i in (1, 2, 3, 4, 5)] + [("B", i) for i in (4, 6, 8, 10, 12)]
        )
        r = run(t, GROUP, x="X", independent=True, goal="작게")
        self.assertEqual(r["effect"], 5)
        self.assertEqual(dict(r["metrics"])["관측 평균 기준 후보 조건"], "A")
        self.assertAlmostEqual(
            r["p"], stats.ttest_ind([1, 2, 3, 4, 5], [4, 6, 8, 10, 12], equal_var=False).pvalue
        )
        self.assertIsNone(run(t, GROUP, x="X")["p"])

    def test_omnibus_multiple(self):
        t = dataset(["X", "Y"], [(g, j + i * 5) for i, g in enumerate("ABC") for j in range(4)])
        r = run(t, GROUP, x="X", independent=True, posthoc=True)
        self.assertLess(r["p"], 0.02)
        ps = [p for k, p in r["metrics"] if "보정 p" in k]     # every pair, corrected for the family of 3
        self.assertEqual(len(ps), 3)
        self.assertTrue(all(0 <= p <= 1 for p in ps))
        self.assertIn("Tukey", r["test"]["correction"])
        self.assertEqual(len(r["test"]["pairs"]), 3)
        self.assertTrue(all(len(x["ci95"]) == 2 for x in r["test"]["pairs"]))

    def test_correlation_and_constant(self):
        t = dataset(["X", "Y"], [(i, i * i) for i in range(1, 8)])
        self.assertAlmostEqual(
            run(t, CORR, x="X", independent=True, correlation="Spearman")["effect"], 1
        )
        self.assertLess(run(t, CORR, x="X", independent=True)["effect"], 1)
        for row in t.rows:
            row["Y"] = "1"
        self.assertIsNone(run(t, CORR, x="X", independent=True)["p"])

    def test_matrix_and_composition(self):
        t = dataset(["A", "B", "C"], [(1, 2, 0), (2, 4, 1), (3, 6, 2), (4, "", 4)])
        r = run(t, MATRIX, ["A", "B", "C"], independent=True)
        self.assertEqual(r["chart"]["matrix"][0][1], [1, 3])
        self.assertEqual(r["chart"]["matrix"][0][0][1], 4)
        for label in ["Mass%", "Normalized atomic [%]", "wt%", "원자%"]:
            with self.assertRaisesRegex(ValueError, "조성"):
                run(dataset(["X", label], [(1, 2)]), CORR, [label], x="X")

    def test_time_and_two_one_sided_capability(self):
        t = read_table(SAMPLES / "process.csv", ["데이터"])
        base = dict(x="순서", id="Panel ID", stable=True, normal=True, unit="nm")
        r = run(t, TIME, ["CD (nm)"], **base, LSL="95", USL="105")
        v = [float(z["CD (nm)"]) for z in t.rows]
        sigma = sum(abs(a - b) for a, b in zip(v, v[1:])) / (29 * 1.128)
        m = dict(r["metrics"])
        self.assertAlmostEqual(m["Cp"], 10 / (6 * sigma))
        self.assertAlmostEqual(m["Cpk"], m["Cp"])
        for side, name in [("USL", "Cpu"), ("LSL", "Cpl")]:
            metrics = dict(
                run(t, TIME, ["CD (nm)"], **base, **{side: "105" if side == "USL" else "95"})["metrics"]
            )
            self.assertIn(name, metrics)
            self.assertNotIn("Cp", metrics)
            self.assertNotIn("Cpk", metrics)
        base["stable"] = False
        self.assertNotIn("Cpu", dict(run(t, TIME, ["CD (nm)"], **base, USL="105")["metrics"]))

    def test_subgroups_and_dates(self):
        t = dataset(
            ["날짜", "Y", "ID"],
            [(f"2026-01-{j:02}", 100 + k / 2, f"{j}-{k}") for j in range(1, 27) for k in [-1, 0, 1]],
        )
        r = run(t, TIME, x="날짜", id="ID", subgroup=True, stable=True, normal=True, USL="105")
        self.assertEqual(choices(r)[0], "X̄-R")
        self.assertAlmostEqual(dict(r["metrics"])["Cpu"], 5 / (3 / 1.693))
        self.assertTrue(r["chart"]["dates"])

    def test_map_shared_range_and_real_coordinates(self):
        t = dataset(
            ["X", "좌표Y", "Y", "ID"],
            [(1, 3, 1, "P1"), (2, 4, 5, "P1"), (1, 3, 7, "P2"), (2, 4, 20, "P2")],
        )
        for k in ["P1", "P2"]:
            r = run(t, MAP, x="X", ycoord="좌표Y", id="ID", filters={"ID": k})
            self.assertEqual(r["chart"]["color_range"], [1, 20])
            self.assertEqual(len(r["chart"]["points"]), 2)
        with self.assertRaisesRegex(ValueError, "패널"):
            run(t, MAP, x="X", ycoord="좌표Y", id="ID")

    def test_cross_denominators(self):
        t = dataset(["X", "Y"], [("A", "불량"), ("A", "정상"), ("A", "정상"), ("B", "불량")])
        r = run(t, CROSS, x="X")
        self.assertEqual(r["tables"][0][:4], ["A", "불량", 1, 3])
        self.assertAlmostEqual(r["tables"][0][4], 100 / 3)
        self.assertEqual(len(r["trace"]), 4)

    def test_ocr_real_export_shape(self):
        import importlib.util

        sys.path.insert(0, str(BASE / "modules/ocr"))
        from measurement_ocr_v2 import scan_images, export_excel
        from PIL import ImageDraw, ImageFont

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            im = Image.new("RGB", (480, 180), "#444444")
            ImageDraw.Draw(im).text(
                (45, 50), "167.5 nm", font=ImageFont.load_default(size=32), fill="white"
            )
            f = root / "01-01.png"
            im.save(f)
            o = root / "ocr.xlsx"
            export_excel(scan_images([f]), o)
            self.assertIn("측정 데이터", sheets(o))
            t = read_table(o, ["측정 데이터"])
            self.assertEqual(len(t.rows), 1)
            self.assertTrue(any("요약" in why for _, _, why in t.log))

    def test_legacy_json_deduplicated(self):
        m = dict(mode="CD", axis="가로", unit="nm", points=[[0, 0], [100, 0]], value=100)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)
            f = path / "record.json"
            f.write_text(
                json.dumps(
                    dict(
                        source_path="01.png", source_sha256="A" * 64, frame_1based=1, measurements=[m, m]
                    )
                )
            )
            t = json_records([f])
            self.assertEqual(len(t.rows), 1)
            self.assertEqual(len(t.log), 1)
            c = path / "compare.json"
            side = lambda value, sha: dict(
                image="01.png", sha256=sha * 64, frame=1, measurement=dict(m, value=value)
            )
            c.write_text(json.dumps(dict(normal=side(100, "A"), defect=side(80, "B"), delta=-20)))
            t = json_records([c, c])
            self.assertEqual(len(t.rows), 2)
            self.assertEqual(
                run(t, PAIR, ["측정값"], x="구분", id="쌍 ID", unitcol="단위")["effect"], -20
            )
            with self.assertRaisesRegex(ValueError, "중복"):
                json_records([c, f])

    def test_read_actual_metrology_and_comparison_exports(self):
        from types import SimpleNamespace

        sys.path[:0] = [str(BASE / "modules/metrology"), str(BASE / "modules/comparison")]
        from measure_math import MODES, AXES, Scale
        from measure_io import export as export_geometry
        from comparison_data import save_report

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            case = Project.create(root, "측정 연계")
            sides = []
            images = []
            records = []
            for i, cd in enumerate((100, 80)):
                image = Image.new("RGB", (190, 140), ("white", "gray")[i])
                images.append(image)
                file = root / f"image{i}.png"
                image.save(file)
                sha = hashlib.sha256(file.read_bytes()).hexdigest()
                scale = Scale.make("bar", [(0, 0), (100, 0)], 100, "nm")
                state = SimpleNamespace(
                    scale=scale,
                    dirty=False,
                    rows=[(next(iter(MODES)), AXES[0], [(10, 20), (10 + cd, 20)])],
                    footer={},
                )
                fileout = export_geometry(case, file, 0, sha, image, state) / "측정기록.json"
                records.append(fileout)
                m = json.loads(fileout.read_text("utf-8"))["measurements"][0]
                sides.append(
                    dict(
                        image=str(file),
                        sha256=sha,
                        frame=1,
                        size_px=image.size,
                        pin=None,
                        record=str(fileout),
                        calibration=scale.record(),
                        row_number=1,
                        measurement=m,
                    )
                )
            self.assertEqual(
                run(json_records(records), DIST, ["측정값"], unitcol="단위")["chart"]["n"], 2
            )
            out = save_report(case, sides, images, "같은 패널 위치 비교") / "비교기록.json"
            r = run(json_records([out]), PAIR, ["측정값"], x="구분", id="쌍 ID", unitcol="단위")
            self.assertEqual(r["effect"], -20)
            self.assertEqual(r["chart"]["n"], 2)

    def test_condition_axis_units(self):
        t = dataset(["X (µm)", "Y"], [("100 nm", 1), ("0.3 µm", 3), (0.5, 5)])
        r = run(t, CORR, x="X (µm)", independent=True)
        self.assertEqual(r["chart"]["axis_units"], {"X (µm)": "nm"})
        self.assertAlmostEqual(r["effect"], 1)
        self.assertEqual([v[0] for v in r["chart"]["points"]], [100, 300, 500])

    def test_role_and_mixed_measure_identity(self):
        self.assertEqual(role("Panel ID", ["0001"])[0], "식별자")
        self.assertEqual(role("변화율 (%)", ["10"])[0], "파생값")
        t = dataset(["항목", "Y"], [("두께", 1), ("CD", 2)])
        with self.assertRaisesRegex(ValueError, "한 항목"):
            run(t, roles={"항목": "측정항목"})
        self.assertEqual(run(t, roles={"항목": "측정항목"}, filters={"항목": "CD"})["chart"]["n"], 1)

    def test_outlier_sensitivity_trace(self):
        t = dataset(["Y"], [(v,) for v in (1, 2, 3, 3, 4, 100)])
        r = run(t)
        m = dict(r["metrics"])
        self.assertEqual(m["IQR 표시 수(집계점)"], 1)
        self.assertAlmostEqual(m["표시점 제외 후 평균"], 2.6)
        self.assertTrue(any(o == "표!7" and "IQR" in why for o, k, why in r["log"]))

    def test_chart_encodings(self):
        t = dataset(["X", "Y", "Z", "G"], [(i, i * i, i + 2, "A" if i < 7 else "B") for i in range(14)])
        cases = [
            run(t),
            run(t, GROUP, x="G", independent=True),
            paired(),
            run(t, CORR, x="X", independent=True),
            run(t, MATRIX, ["Y", "Z"]),
            run(t, TIME, x="X", stable=True, independent=True),
            run(t, MAP, x="X", ycoord="Z"),
            run(t, CROSS, ["G"], x="X"),
        ]
        for r in cases:
            for kind in choices(r):
                with self.subTest(kind=kind):
                    im = Image.open(io.BytesIO(render(r, kind)))
                    self.assertEqual(im.size, (750, 325))
                    self.assertGreater(len(im.convert("L").getcolors(256)), 20)

    def test_question_recommendations(self):
        from data_stats import suggest

        t = dataset(["설비", "순서", "CD (nm)", "두께 (nm)"], [("A", 1, 110, 22), ("B", 2, 100, 30)])
        roles = {k: role(k, [r[k] for r in t.rows])[0] for k in t.columns}
        self.assertEqual(suggest(t, roles, "설비별 두께 차이"), (GROUP, "설비", "", ["두께 (nm)"]))
        self.assertEqual(suggest(t, roles, "CD 시간순 추이")[0], TIME)
        self.assertEqual(suggest(t, roles, "상관행렬")[0], MATRIX)

    def test_configured_anova_and_diagnostics(self):
        t = dataset(
            ["X", "Y"], [(g, i * 5 + j * (1 + i)) for i, g in enumerate("ABC") for j in range(6)]
        )
        for name in ("일원 ANOVA", "Welch ANOVA"):
            r = run(t, GROUP, x="X", independent=True, grouptest=name)
            self.assertIn(name, r["method"])
            self.assertLess(r["p"], 0.05)
            self.assertIn("등분산성 참고 · Brown–Forsythe p", dict(r["metrics"]))

    def test_mixed_clock_and_product_specs(self):
        with self.assertRaisesRegex(ValueError, "순번"):
            run(dataset(["시간", "Y"], [("2026-01-01", 1), (5, 2)]), TIME, x="시간")
        with self.assertRaisesRegex(ValueError, "제품"):
            run(dataset(["제품", "Y"], [("A", 1), ("B", 2)]), USL="3")

    def test_photo_ledger_detected(self):
        with tempfile.TemporaryDirectory() as d:
            from PIL import Image

            sys.path.insert(0, str(BASE / "modules/image"))
            from excel_image_organizer_final_ux import create_excel

            f = Path(d) / "1-01.png"
            Image.new("RGB", (80, 80), "white").save(f)
            book = f.with_suffix(".xlsx")
            create_excel([f], book)
            with self.assertRaisesRegex(ValueError, "사진 대장"):
                read_table(book, [sheets(book)[0]])

    def test_report_matches_chart_and_atomicity(self):
        r = paired()
        kind = choices(r)[0]
        png = render(r, kind)
        with tempfile.TemporaryDirectory() as d:
            case = Project.create(Path(d), "재현용 <분석>")
            folder = export(case, r, png, kind)
            rec = json.loads((folder / "재현기록.json").read_text("utf-8"))
            self.assertEqual(rec["effect"], -20)
            self.assertEqual(rec["chart"]["pairs"][0], [100, 80])
            out = (folder / "분석보고서.html").read_text("utf-8")
            self.assertIn(base64.b64encode(png).decode(), out)
            self.assertIn("재현용 &lt;분석&gt;", out)
            self.assertEqual(len(case.results()), 6)
            self.assertIn("-20", (folder / "분석표.csv").read_text("utf-8-sig"))
            with patch("data_report.json.dumps", side_effect=ValueError("저장 실패")), self.assertRaises(
                ValueError
            ):
                export(case, r, png, kind)
            self.assertEqual(list(case.output_dir("statistics_tool").iterdir()), [folder])


class MeasurementPanel(unittest.TestCase):
    def test_live_workflow_reset_and_isolation(self):
        import tkinter as tk
        from suite.ui import Hub

        def wait(fn, who=None):
            stop = time.monotonic() + 35
            while time.monotonic() < stop:
                root.update()
                if fn():
                    return
                time.sleep(0.02)
            self.fail((who or app).status.get())

        with tempfile.TemporaryDirectory() as d:
            path = Path(d)
            case = Project.create(path, "측정 검증")
            original = SAMPLES / "paired.csv"
            case.add_inputs([original])
            other = Project.create(path, "독립 분석")
            root = tk.Tk()
            hub = Hub(root, path)
            hub.reload_projects(case.id)
            root.update()

            def select(tool):
                if hub.tool_tree.exists(tool):
                    hub.tool_tree.selection_set(tool)
                else:   # 도구 재편 단계 1: 측정 데이터 분석은 메뉴에서 빠짐 — 같은 세션을 직접 열어 확인
                    hub.choose_tool(next(t for t in hub.tools if t.id == tool))
                root.update()
                self.assertEqual(hub.active.tool.id, tool)
                return hub.active.app

            try:
                app = select("statistics_tool")
                app.runbutton.invoke()
                wait(lambda: app.table is not None or not app.busy)
                self.assertIsNotNone(app.table, app.status.get())
                wait(lambda: not app.busy)
                # the same Panel ID on both sides is not taken for the same panel: the user confirms the paired design
                self.assertNotEqual(app.var["mode"].get(), PAIR)
                app.var["paired"].set(True)
                app.pairing_changed()
                self.assertEqual(app.var["mode"].get(), PAIR)
                app.runbutton.invoke()
                app.cancel()
                self.assertFalse(app.busy)
                app.runbutton.invoke()
                wait(lambda: not app.busy)
                self.assertIsNotNone(app.result, app.status.get())
                self.assertEqual(app.result["effect"], -20)
                self.assertEqual([app.tabs.tab(t, "text") for t in app.tabs.tabs()],
                                 ["설정", "결과", "세부 근거 (전문가용)"])
                self.assertEqual(app.tabs.index("current"), 1)
                self.assertEqual(len(app.stage_tabs.tabs()), 5)
                define = app.frames[0][2].get("1.0", "end")
                self.assertIn("원본 파일 · paired.csv", define)
                self.assertNotIn("{", define)  # plain Korean, not the raw record
                self.assertEqual(app.badge.cget("text"), "Δ 확인 필요")   # a suggested Δ: estimate only
                self.assertIn("20 nm", app.headline.cget("text"))
                self.assertEqual(app.question.get(), "자동 추천")
                self.assertEqual(app.simple_y.get(), "CD (nm)")
                self.assertFalse(app.advanced.winfo_ismapped())
                app.chartvar.set("쌍별 차이")
                app.redraw()
                app.savebutton.invoke()
                self.assertEqual(len(case.results()), 6)
                select("image")
                self.assertIs(select("statistics_tool"), app)
                self.assertEqual(app.result["effect"], -20)
                hub.help_button.invoke()
                root.update()
                self.assertIn("정상·불량 비교", hub.guide.body.get("1.0", "end"))
                hub.guide.back.invoke()
                hub.reload_projects(other.id)
                root.update()
                other_app = select("statistics_tool")
                self.assertFalse(other_app.files)
                other_app.try_example()  # '예제로 해보기': a bundled table, not registered in the case
                wait(lambda: other_app.table is not None and not other_app.busy, other_app)
                self.assertTrue(other_app.source.get().startswith("예제 · "))
                self.assertEqual(other_app.simple_y.get(), "CD (nm)")
                self.assertEqual(other.inputs(), [])
                other_app.example = None
                other_app.files = {}
                self.assertEqual(other.results(), [])
                hub.reload_projects(case.id)
                root.update()
                self.assertIs(select("statistics_tool"), app)
                with patch("tkinter.messagebox.askyesno", return_value=True):
                    hub.reset_button.invoke()
                fresh = select("statistics_tool")
                self.assertIsNone(fresh.result)
                self.assertEqual(case.results(), [])  # 작업 화면 초기화 starts the case over
                self.assertEqual(case.inputs(), [])
                self.assertTrue(original.exists())  # the original file itself is never touched
                self.assertTrue(any((case.folder / "초기화 전 보관").rglob("분석보고서.html")))
            finally:
                with patch("tkinter.messagebox.askyesno", return_value=True):
                    hub.request_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
