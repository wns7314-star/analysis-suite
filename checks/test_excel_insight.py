"""데이터 리포트: structure reading, findings, the three report formats and the screen.

Uses the fictional workbooks from insight_samples.py, each with planted facts.
"""
from __future__ import annotations

import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
TOOL = BASE / "modules" / "excel_insight"
for folder in (BASE, TOOL, BASE / "checks"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import insight_analyze as engine  # noqa: E402
import insight_data as data  # noqa: E402
import insight_report as report  # noqa: E402
from insight_samples import make_all  # noqa: E402

_FILES = {}
_DIR = None


def samples():
    global _DIR
    if not _FILES:
        _DIR = tempfile.TemporaryDirectory()
        _FILES.update(make_all(Path(_DIR.name)))
    return _FILES


def kinds(ds):
    return {c.name: c.kind for c in ds.columns}


class StructureReading(unittest.TestCase):
    def test_title_rows_percent_cells_and_total_row(self):
        ds = data.load(samples()["production"])
        self.assertEqual(ds.header_row, 4)
        k = kinds(ds)
        self.assertEqual(k["일자"], data.DATE)
        self.assertEqual(k["라인"], data.CATEGORY)
        self.assertEqual(k["제품"], data.CATEGORY)  # '14인치' is a label, not a number
        self.assertEqual(k["불량률"], data.RATE)
        self.assertEqual(ds.col("생산수량").agg, data.SUM)
        self.assertEqual(ds.col("불량률").agg, data.MEAN)
        self.assertTrue(all(v is None or v < 20 for v in ds.col("불량률").values), "% cells are read as percent")
        self.assertTrue(any("합계" in n for n in ds.notes))

    def test_months_as_columns_become_rows(self):
        ds = data.load(samples()["sales"])
        self.assertTrue(ds.reshaped)
        self.assertEqual(ds.rows, 72)  # 6 product groups x 12 months, 합계 column and row dropped
        self.assertIn("매출 (백만원)", kinds(ds))
        self.assertEqual(ds.col("매출 (백만원)").unit, "백만원")

    def test_survey_scales_yes_no_and_memo(self):
        ds = data.load(samples()["survey"])
        k = kinds(ds)
        self.assertEqual(k["응답번호"], data.IDENT)
        self.assertEqual(ds.col("만족도(1~5)").agg, data.MEAN)
        self.assertNotEqual(ds.col("만족도(1~5)").unit, "1~5")
        self.assertEqual(k["의견"], data.TEXT)

    def test_messy_cells_are_cleaned_and_counted(self):
        ds = data.load(samples()["inventory"])
        qty = ds.col("재고수량")
        self.assertEqual(qty.kind, data.NUMBER)
        self.assertEqual(qty.unit, "EA")
        self.assertEqual(qty.bad, 1)  # '확인중'
        self.assertEqual(ds.col("단가(원)").agg, data.MEAN)
        self.assertEqual(kinds(ds)["입고일"], data.DATE)
        self.assertFalse(data.duplicate_rows(ds))  # only the code repeats, not the whole row
        quality = " ".join(engine.analyze(ds).quality)
        self.assertIn("M-1003", quality)
        self.assertIn("확인중", quality)

    def test_user_override_is_applied(self):
        path = samples()["production"]
        ds = data.load(path, overrides={"라인": data.SKIP, "가동률(%)": data.NUMBER})
        self.assertEqual(ds.col("라인").kind, data.SKIP)
        self.assertFalse(ds.col("라인").auto)
        result = engine.analyze(ds)
        self.assertFalse(any("라인" in f.key for f in result.findings))

    def test_csv_and_bad_files(self):
        with tempfile.TemporaryDirectory() as d:
            csv = Path(d) / "실적.csv"
            csv.write_bytes("일자,팀,건수\n".encode("cp949") + "".join(
                f"2026-{m:02d}-{day:02d},{'가나다'[day % 3]}팀,{m * 10 + day}\n" for m in range(1, 7)
                for day in range(1, 11)).encode("cp949"))
            ds = data.load(csv)
            self.assertEqual(kinds(ds), {"일자": data.DATE, "팀": data.CATEGORY, "건수": data.NUMBER})
            self.assertTrue(any(f.kind == engine.TREND for f in engine.analyze(ds).findings))
            empty = Path(d) / "빈.xlsx"
            import openpyxl
            openpyxl.Workbook().save(empty)
            with self.assertRaises(ValueError):
                data.load(empty)


class Findings(unittest.TestCase):
    def headlines(self, name):
        return [f.headline for f in engine.analyze(data.load(samples()[name])).top]

    def test_production_planted_facts(self):
        top = " | ".join(self.headlines("production"))
        self.assertIn("‘C’(2.5%)", top)  # line C has about double the defect rate
        self.assertIn("감소", top)  # November drop
        self.assertIn("‘B’의 2026년 9월", top)  # line B September spike
        self.assertIn("2026-09-15", top)  # abnormal single value

    def test_sales_dip_and_shares(self):
        top = " | ".join(self.headlines("sales"))
        self.assertIn("‘모니터 패널’의 2026년 8월 값이 앞뒤 월보다", top)
        self.assertIn("증가 추세", top)
        self.assertIn("‘IT’ 53.3%, ‘차량’ 46.7%입니다", top)  # two groups: no '가장 크고/작습니다'

    def test_survey_yes_rate_and_hours(self):
        top = " | ".join(self.headlines("survey"))
        self.assertIn("‘AI 활용’", top)
        self.assertIn("‘16h’", top)

    def test_random_data_is_not_overstated(self):
        result = engine.analyze(data.load(samples()["inventory"]))
        joined = " | ".join(f.headline for f in result.findings)
        self.assertNotIn("앞뒤 월보다", joined)  # one or two rows per month are not spikes
        price = next(f for f in result.findings if f.key == "trend:단가(원)")
        self.assertIn("우연", price.headline)
        compare = next(f for f in result.findings if f.key == "compare:자재명:단가(원)")
        self.assertIn("뚜렷한 차이로 보기는 어렵습니다", compare.headline)

    def test_top_findings_are_limited_and_charted(self):
        for name in samples():
            result = engine.analyze(data.load(samples()[name]))
            self.assertLessEqual(len(result.top), 5)
            self.assertLessEqual(sum(f.kind == engine.OUTLIER for f in result.top), 1)
            charts = report.charts_for(result)
            for f in result.findings:
                if f.chart:
                    self.assertTrue(charts[f.key].startswith(b"\x89PNG"), f.key)


class Reports(unittest.TestCase):
    def test_three_formats_share_one_name(self):
        from openpyxl import load_workbook
        from pptx import Presentation

        result = engine.analyze(data.load(samples()["production"]))
        charts = report.charts_for(result)
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            html = report.write_html(result, out, charts)
            xlsx = report.write_xlsx(result, out, charts)
            pptx = report.write_pptx(result, out, charts)
            self.assertEqual(len({p.stem for p in (html, xlsx, pptx)}), 1)
            text = html.read_text("utf-8")
            self.assertIn("data:image/png;base64,", text)
            self.assertNotIn("http://", text.replace("http://www.w3.org", ""))  # self-contained, no network
            self.assertIn(result.top[0].headline, text)
            book = load_workbook(xlsx)
            self.assertEqual(book.sheetnames, ["요약", "분석 결과", "열 구조", "정리된 데이터"])
            self.assertEqual(book["정리된 데이터"].max_row, result.dataset.rows + 1)
            with zipfile.ZipFile(xlsx) as z:
                self.assertTrue(any(n.startswith("xl/media/") for n in z.namelist()))
            deck = Presentation(pptx)
            self.assertEqual(len(deck.slides), 2 + len(result.top))  # summary, one per finding, quality
            titles = [s.shapes[0].text_frame.text for s in deck.slides]
            self.assertTrue(all(any(sh.has_text_frame and sh.text_frame.text.startswith("결론 · ") for sh in s.shapes) for s in deck.slides))
            self.assertTrue(all(titles), titles)


class Screen(unittest.TestCase):
    def test_open_change_kind_and_export(self):
        import tkinter as tk

        import importlib.util

        from suite import theme
        spec = importlib.util.spec_from_file_location("excel_insight_panel", TOOL / "panel.py")
        panel = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(panel)  # other tools also have a 'panel' module

        def wait(cond, timeout=60):
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                root.update()
                if cond():
                    return
                time.sleep(0.02)
            raise AssertionError("작업 대기시간 초과")

        with tempfile.TemporaryDirectory() as d:
            settings = Path(d) / "settings"
            settings.mkdir()
            old = panel.user_dir
            panel.user_dir = lambda: settings
            root = tk.Tk()
            theme.apply(root)
            app = panel.InsightApp(root)
            try:
                app.load(samples()["production"])
                wait(lambda: app.result is not None and not app.busy)
                self.assertEqual(len(app.top_rows), len(app.result.top))
                self.assertIn("핵심", app.status.get())
                self.assertEqual(str(app.export_buttons[0].cget("state")), "normal")
                # The user says '라인' is not a grouping; the screen re-analyses and remembers it.
                i = next(i for i, c in enumerate(app.dataset.columns) if c.name == "라인")
                app.columns.selection_set(str(i))
                root.update()
                app.kind.set(data.SKIP)
                app.change_kind()
                wait(lambda: not app.busy and app.dataset.col("라인").kind == data.SKIP)
                self.assertIn(data.SKIP, str(panel.load_settings()))
                app.out_dir = Path(d) / "out"
                panel.messagebox.askyesno = lambda *a, **k: False
                app.export(["html", "xlsx", "pptx"])
                wait(lambda: not app.busy and "저장 완료" in app.status.get())
                self.assertEqual(sorted(p.suffix for p in app.out_dir.iterdir()), [".html", ".pptx", ".xlsx"])
                # Opening the same file again applies the saved column choice.
                app.load(samples()["production"])
                wait(lambda: not app.busy and app.result is not None)
                self.assertEqual(app.dataset.col("라인").kind, data.SKIP)
                # 분석 조건 that leave no rows: a clear message, and the window can still be fixed.
                from insight_guide import Guide
                app.guide = Guide(filters=[{"col": "제품", "op": "포함", "values": ["없는 제품"]}])
                app.result = None
                app.rerun()
                wait(lambda: not app.busy and app.events.empty() and "조건을 고쳐" in app.status.get())
                self.assertIsNotNone(app.dataset)
                self.assertEqual(str(app.guide_button.cget("state")), "normal")
                app.guide = Guide(title="점검", targets={"불량률": {"op": "이하", "value": 1.5}})
                app.rerun()
                wait(lambda: not app.busy and app.result is not None and app.result.guide is not None
                     and app.result.guide.title == "점검")
                self.assertEqual(app.result.top[0].kind, "목표", [(f.kind, f.score, f.headline) for f in app.result.top])
                self.assertIn("목표", app.guide_text.cget("text"))
                app.load(samples()["production"])  # saved conditions come back with the file
                wait(lambda: not app.busy and app.result is not None)
                self.assertEqual(app.guide.title, "점검")
            finally:
                panel.user_dir = old
                app.close_panel()
                root.destroy()


if __name__ == "__main__":
    unittest.main()


class UserConditions(unittest.TestCase):
    """분석 조건: what the user tells the program overrides the automatic reading."""

    def guide(self, **kw):
        from insight_guide import Guide
        return Guide(**kw)

    def test_conditions_choose_rows(self):
        path = samples()["production"]
        full = data.load(path)
        g = self.guide(filters=[{"col": "라인", "op": "제외", "values": ["D"]},
                                {"col": "일자", "op": "기간", "values": ["2026-07-01", ""]},
                                {"col": "생산수량", "op": "이상", "values": ["100"]}])
        ds = data.load(path, guide=g)
        self.assertLess(ds.rows, full.rows)
        self.assertEqual(ds.total_rows, full.rows)
        self.assertNotIn("D", set(ds.col("라인").values))
        self.assertTrue(all(d >= __import__("datetime").date(2026, 7, 1) for d in map(data.as_day, ds.col("일자").values)))
        self.assertTrue(ds.notes[0].startswith("분석 조건 적용"))
        self.assertIn("D", ds.choices["라인"])  # the dialog still offers every value
        only = data.load(path, guide=self.guide(filters=[{"col": "라인", "op": "포함", "values": ["A", "b"]}]))
        self.assertEqual(set(only.col("라인").values), {"A", "B"})
        with self.assertRaises(ValueError):
            data.load(path, guide=self.guide(filters=[{"col": "라인", "op": "포함", "values": ["없는 라인"]}]))

    def test_header_row_and_sum_or_mean(self):
        path = samples()["production"]
        ds = data.load(path, guide=self.guide(header_row=4, agg={"생산수량": data.MEAN}))
        self.assertEqual(ds.header_row, 4)
        self.assertEqual(ds.col("생산수량").agg, data.MEAN)
        wrong = data.load(path, guide=self.guide(header_row=5))  # the user can force a row, even a wrong one
        self.assertEqual(wrong.header_row, 5)
        with self.assertRaises(ValueError):
            data.load(path, guide=self.guide(header_row=5000))

    def test_targets_direction_and_focus(self):
        path = samples()["production"]
        g = self.guide(measures=["불량률", "생산수량"], categories=["제품"],
                       better={"불량률": "낮을수록 좋음", "생산수량": "높을수록 좋음"},
                       targets={"불량률": {"op": "이하", "value": 1.5}, "생산수량": {"op": "이상", "value": 200000}})
        result = engine.analyze(data.load(path, guide=g), g)
        self.assertEqual([m.name for m in result.measures], ["불량률", "생산수량"])
        self.assertEqual(result.categories[0].name, "제품")
        first = result.top[0]
        self.assertEqual(first.kind, engine.TARGET)
        self.assertIn("목표(1.5% 이하)를 넘었습니다", first.headline)
        monthly = next(f for f in result.findings if f.key == "target:생산수량")
        self.assertIn("목표 밖", monthly.headline)  # a sum target is checked per month
        self.assertEqual(monthly.table[0][0], "월")
        drop = next(f for f in result.findings if f.key == "trend:생산수량")
        self.assertIn("(악화)", drop.headline)
        compare = next(f for f in result.findings if f.key == "compare:제품:불량률")
        self.assertTrue(compare.details[0].startswith("낮을수록 좋음 지표라"))
        charts = report.charts_for(result)
        self.assertTrue(charts["target:불량률"].startswith(b"\x89PNG"))

    def test_time_off_and_old_settings(self):
        from insight_guide import NONE, Guide
        g = self.guide(time=NONE)
        result = engine.analyze(data.load(samples()["production"], guide=g), g)
        self.assertFalse(any(f.kind == engine.TREND for f in result.findings))
        old = Guide.from_dict({"라인": data.SKIP})  # saved before 분석 조건 existed
        self.assertEqual(old.kinds, {"라인": data.SKIP})
        self.assertEqual(Guide.from_dict(g.to_dict()), g)
        self.assertTrue(Guide().empty)

    def test_reports_show_conditions(self):
        from pptx import Presentation
        g = self.guide(title="하반기 생산 점검", purpose="불량률 목표 관리 확인",
                       filters=[{"col": "라인", "op": "제외", "values": ["D"]}],
                       targets={"불량률": {"op": "이하", "value": 1.5}})
        result = engine.analyze(data.load(samples()["production"], guide=g), g)
        with tempfile.TemporaryDirectory() as d:
            html = report.write_html(result, Path(d)).read_text("utf-8")
            self.assertIn("<title>하반기 생산 점검</title>", html)
            self.assertIn("목적 · 불량률 목표 관리 확인", html)
            self.assertIn("분석 조건 (사용자 지정)", html)
            deck = Presentation(report.write_pptx(result, Path(d)))
            self.assertEqual(deck.slides[0].shapes[0].text_frame.text, "하반기 생산 점검")
            last = " ".join(sh.text_frame.text for sh in deck.slides[-1].shapes if sh.has_text_frame)
            self.assertIn("‘라인’이(가) D인 행 제외", last)
            from openpyxl import load_workbook
            book = load_workbook(report.write_xlsx(result, Path(d)))
            texts = [c.value for row in book["요약"].iter_rows() for c in row if c.value]
            self.assertIn("분석 조건 (사용자 지정)", texts)
