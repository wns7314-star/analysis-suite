"""How a difference is judged (2026-12-09 review): estimate with its interval first, the test chosen by rule and
written with its reason, the family corrected, Δ and a three-way verdict, the clustered unit counted — in the
normal/defect comparison tool and the measurement analysis tool alike.  Virtual data only."""
from __future__ import annotations
import os
os.environ.setdefault('ANALYSIS_PRELAUNCH', '0')

import sys
import tempfile
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
for folder in (BASE, BASE / "modules" / "statistics_tool", BASE / "modules" / "comparison", BASE / "modules" / "metrology",
               BASE / "checks"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from suite import inference as inf  # noqa: E402


class Rules(unittest.TestCase):
    def test_estimate_interval_and_three_way_verdict(self):
        a, b = [100, 101, 99, 100.5, 100.2], [110, 111, 109, 110.4, 110.1]
        r = inf.compare_two(a, b, delta=2, unit="nm")
        self.assertEqual((r["method"], r["estimate"]), ("웰치 t", "평균 차이"))
        self.assertLess(r["ci95"][0], r["effect"])
        self.assertLess(r["effect"], r["ci95"][1])
        self.assertLess(r["ci95"][1] - r["ci95"][0], 3)
        self.assertGreater(r["ci95"][1] - r["ci95"][0], r["ci90"][1] - r["ci90"][0])   # 95% wider than 90%
        self.assertEqual(r["verdict"], inf.DIFFERENT)
        same = inf.compare_two(a, [100.3, 100.1, 99.8, 100.6, 100.0], delta=2, unit="nm")
        self.assertEqual(same["verdict"], inf.EQUIVALENT)
        wide = inf.compare_two([90, 100, 110], [95, 105, 115], delta=2, unit="nm")
        self.assertEqual(wide["verdict"], inf.INCONCLUSIVE)        # not significant ≠ the same
        self.assertEqual(inf.compare_two(a, b, unit="nm")["verdict"], inf.NO_DELTA)   # no Δ, no equivalence

    def test_small_samples_give_wide_intervals(self):
        r3 = inf.compare_two([100, 102, 98], [101, 103, 99], delta=2, unit="nm")
        r10 = inf.compare_two([100, 102, 98, 101, 99, 100.5, 101.5, 98.5, 100.2, 99.8],
                              [101, 103, 99, 102, 100, 101.5, 102.5, 99.5, 101.2, 100.8], delta=2, unit="nm")
        self.assertGreater(r3["ci95"][1] - r3["ci95"][0], 2 * (r10["ci95"][1] - r10["ci95"][0]))
        self.assertEqual(r3["verdict"], inf.INCONCLUSIVE)

    def test_rule_switches_and_its_reason(self):
        r = inf.compare_two([100, 101, 99, 100.5, 100.2, 180], [110, 111, 109, 110.4, 110.2, 109.8], delta=2, unit="nm")
        self.assertEqual((r["method"], r["estimate"]), ("만-휘트니 U", "중앙값 차이"))
        self.assertIn("극단값", r["reason"])
        self.assertEqual(r["bootstrap"], dict(B=inf.BOOT, seed=inf.SEED, interval="percentile", statistic="중앙값 차이"))
        again = inf.compare_two([100, 101, 99, 100.5, 100.2, 180], [110, 111, 109, 110.4, 110.2, 109.8], delta=2, unit="nm")
        self.assertEqual(r["ci95"], again["ci95"])                  # fixed seed: the same interval every time
        p = inf.compare_two([1, 2, 3, 4], [2, 3.3, 5, 5.6], paired=True, delta=1, unit="nm")
        self.assertEqual(p["method"], "대응 t")
        self.assertEqual(p["design"]["n_pairs"], 4)

    def test_many_groups_and_corrections(self):
        m = inf.compare_many({"A": [10, 11, 9, 10.5, 10.2], "B": [12, 13, 11, 12.5, 12.2], "C": [10.1, 10.4, 9.8, 10.2, 10]},
                             delta=1, unit="nm")
        self.assertIn("Tukey", m["correction"])
        self.assertEqual(len(m["pairs"]), 3)
        by = {(x["a"], x["b"]): x for x in m["pairs"]}
        self.assertEqual(by[("A", "B")]["verdict"], inf.DIFFERENT)
        self.assertEqual(by[("A", "C")]["verdict"], inf.EQUIVALENT)
        k = inf.compare_many({"A": [1] * 9 + [91], "B": [10] * 9 + [11], "C": [5] * 5 + [15] * 5}, unit="nm")
        self.assertEqual(k["method"], "Kruskal–Wallis")
        self.assertTrue(all(x["p"] >= x["p_raw"] for x in k["pairs"]))      # Holm never lowers a p value
        self.assertEqual(inf.adjust([0.01, 0.04, 0.03], "holm"), [0.03, 0.06, 0.06])
        self.assertEqual(inf.adjust([0.01, 0.04, 0.03], "bh"), [0.03, 0.04, 0.04])

    def test_rates_and_clusters(self):
        r = inf.compare_rates(3, 100, 12, 100, delta=5)
        self.assertEqual(r["unit"], "%p")
        self.assertTrue(r["ci95"][0] < 9 < r["ci95"][1])
        self.assertEqual(inf.cluster_means([1, 3, 10, 12], ["L1", "L1", "L2", "L2"]), {"L1": 2.0, "L2": 11.0})

    def test_conclusion_lint(self):
        r = inf.compare_two([90, 100, 110], [95, 105, 115], delta=2, unit="nm")
        good = inf.sentence("CD", r)
        self.assertEqual(inf.lint(good, [r]), [])
        self.assertIn("비유의를 차이 없음으로 씀", inf.lint("유의하지 않으므로 차이가 없다", [r]))
        self.assertIn("p값만 있고 효과크기·신뢰구간이 없음", inf.lint("CD p = 0.4 nm", [r]))
        rank = inf.compare_two([1] * 9 + [91], [10] * 10, unit="nm")
        self.assertIn("순위 검정을 평균 문구로 씀", inf.lint("조건에 따라 평균이 다름 95% CI nm", [rank]))
        fake = dict(r, delta=None, verdict=inf.EQUIVALENT)
        self.assertIn("Δ 없이 동등성 판정", inf.lint(inf.sentence("CD", r), [fake]))
        self.assertIn("단위가 없음", inf.lint("CD 차이 +5 (95% CI 1 ~ 9)", [r]))
        self.assertIn("보정 없이 여러 항목을 각각 단정", inf.lint("CD 차이 있음 95% CI nm", [r], family=3))


class ComparisonTool(unittest.TestCase):
    def entries(self, t, normal, defect):
        from test_comparison import entry
        es = [entry("normal", f"정상_{i}.png", [(v, "nm", 400, 120), (w, "nm", 700, 400)], t) for i, (v, w) in enumerate(normal)]
        es += [entry("defect", f"불량_{i}.png", [(v, "nm", 400, 120), (w, "nm", 700, 400)], t) for i, (v, w) in enumerate(defect)]
        return es

    def test_headline_carries_everything_and_passes_lint(self):
        import group_compare as gc
        with tempfile.TemporaryDirectory() as t:
            es = self.entries(t, [(150.2, 301.4), (149.1, 298.7), (151.6, 303.0)],
                              [(150.8, 341.2), (149.7, 338.5), (151.1, 345.9)])
            items, values, _ = gc.align(es)
            results, c = gc.analyze(es, items, values, {}, {}, {items[0]["id"]: 3.0})
            for part in ("차이 있음", "95% CI", "웰치 t", "보정 후", "Δ ±", "nm"):
                self.assertIn(part, c["headline"])
            notes = " ".join(c["notes"])
            for part in ("분석 단위: 이미지 1장", "짝지음 없음", "Holm", "판정 규칙"):
                self.assertIn(part, notes)
            self.assertEqual(inf.lint(c["headline"], [r for r in results if r["level"] == "diff"], family=2,
                                      corrected=True), [])
            cd = results[0]
            self.assertEqual((cd["delta"], cd["delta_note"]), (3.0, "사용자 지정"))
            self.assertIn("제안값", results[1]["delta_note"])
            for line in c["lines"]:
                for words, why in inf.BANNED:
                    self.assertNotIn(words, line, why)

    def test_correction_can_turn_a_raw_difference_into_inconclusive(self):
        import group_compare as gc
        r1 = dict(gc.compare_item("A", "nm", [10, 10.4, 9.6, 10.2], [11.0, 11.6, 10.6, 11.2], (), 0.3, "사용자 지정"),
                  order=1, key="T1", id="a")
        self.assertEqual(r1["level"], "diff")
        results = [r1] + [dict(gc.compare_item(n, "nm", [10, 11, 9, 10.5], [10.2, 10.9, 9.4, 10.4], (), 5, "사용자 지정"),
                               order=k, key=f"T{k}", id=n) for k, n in enumerate("BCDEFGHIJ", 2)]
        gc.correct(results)
        self.assertGreaterEqual(r1["p_adj"], 0.05)
        self.assertLess(r1["p"], 0.05)
        self.assertEqual(r1["level"], "unclear")                    # 10 items at once: not a difference any more
        self.assertIn("Holm 보정 후", r1["basis"])


    def test_excel_and_slides_carry_the_same_conclusion_and_intervals(self):
        import group_compare as gc
        from suite import case_results as cr
        from suite.case_pptx import build_pptx
        from suite.core import Project
        from openpyxl import load_workbook
        from pptx import Presentation
        with tempfile.TemporaryDirectory() as t:
            project = Project.create(t, "대조")
            es = self.entries(t, [(150.2, 301.4), (149.1, 298.7), (151.6, 303.0)],
                              [(150.8, 341.2), (149.7, 338.5), (151.1, 345.9)])
            items, values, ref = gc.align(es)
            folder, results, c = gc.save_report(project, es, items, values, {}, {}, ref, {items[1]["id"]: 15.0})
            own = load_workbook(folder / "정상불량_측정값_비교.xlsx")
            self.assertEqual(own["결론"]["A3"].value, c["headline"])
            heads = [x.value for x in own["항목별 비교"][1]]
            row = dict(zip(heads, [x.value for x in own["항목별 비교"][3]]))
            depth = results[1]
            self.assertAlmostEqual(row["95% CI 하한"], depth["ci95"][0], places=9)
            self.assertAlmostEqual(row["95% CI 상한"], depth["ci95"][1], places=9)
            self.assertEqual((row["Δ (±)"], row["판정"]), (15, "차이 있음"))
            design = {r[0].value: r[1].value for r in own["분석 설계"].iter_rows()}
            self.assertIn("Holm", design["다중 비교 보정"])
            self.assertIn(inf.VERSION, design["도구 버전"])
            case_sheet = load_workbook(cr.build_report(project))["정상·불량 여러장 비교"]
            cells = " ".join(str(x.value) for r in case_sheet.iter_rows() for x in r if x.value is not None)
            self.assertIn(c["headline"], cells)
            want = f"[{cr._fmt(depth['ci95'][0], 2)}, {cr._fmt(depth['ci95'][1], 2)}]"
            self.assertIn(want, cells)
            texts = []
            for slide in Presentation(build_pptx(project)).slides:
                for sh in slide.shapes:
                    if sh.has_text_frame:
                        texts.append(sh.text_frame.text)
                    if getattr(sh, "has_table", False) and sh.has_table:
                        texts += [" | ".join(x.text for x in r.cells) for r in sh.table.rows]
            joined = "\n".join(texts)
            self.assertIn(c["headline"], joined)
            self.assertIn(want, joined)
            self.assertIn("±15 · 차이 있음", joined)


class AnalysisTool(unittest.TestCase):
    def test_two_groups_estimate_ci_delta_and_record(self):
        from test_data_analysis import dataset, run
        from data_stats import GROUP
        from data_verdict import verdict
        rows = [(f"N{i}", "정상", v) for i, v in enumerate([100, 101, 99, 100.5, 100.2])]
        rows += [(f"D{i}", "불량", v) for i, v in enumerate([110, 111, 109, 110.4, 110.1])]
        t = dataset(["ID", "구분", "CD (nm)"], rows)
        r = run(t, GROUP, ["CD (nm)"], x="구분", id="ID", independent=True, unit="nm", delta="2")
        self.assertEqual(r["test"]["method"], "웰치 t")
        self.assertEqual((r["test"]["delta"], r["test"]["delta_note"]), (2.0, "사용자 지정"))
        self.assertEqual(r["test"]["verdict"], inf.DIFFERENT)
        self.assertEqual(r["test"]["correction"], "없음 (비교 1개)")
        v = verdict(r)
        self.assertEqual(v["label"], "차이 있음")
        for part in ("95% CI", "웰치 t", "Δ ±2 nm 기준 차이 있음"):
            self.assertIn(part, v["headline"])
        self.assertEqual(inf.lint(v["headline"], [dict(r["test"], effect=r["effect"], unit="nm", p=r["p"])]), [])
        r = run(t, GROUP, ["CD (nm)"], x="구분", id="ID", independent=True, unit="nm", delta="20")
        self.assertEqual(verdict(r)["label"], "실무적으로 동등")

    def test_lot_assigned_condition_counts_lots(self):
        from test_data_accuracy import StatisticsInput
        from test_data_analysis import run
        from data_stats import GROUP
        r = run(StatisticsInput().lots(), GROUP, ["Y"], x="설비", id="패널", lot="Lot", independent=True, delta="1")
        self.assertEqual((r["test"]["unit"], r["test"]["n_units"]), ("Lot", 4))
        self.assertEqual(r["test"]["verdict"], inf.INCONCLUSIVE)     # 2 Lots per condition: a wide interval

    def test_three_groups_pairs_with_correction_and_delta(self):
        from test_data_analysis import dataset, run
        from data_stats import GROUP
        from data_verdict import verdict
        t = dataset(["ID", "조건", "Y"], [(f"{g}{i}", g, v) for g, vs in
                                          (("A", [10, 11, 9, 10.5, 10.2]), ("B", [12, 13, 11, 12.5, 12.2]),
                                           ("C", [10.1, 10.4, 9.8, 10.2, 10])) for i, v in enumerate(vs)])
        r = run(t, GROUP, ["Y"], x="조건", id="ID", independent=True, delta="1")
        self.assertEqual(len(r["test"]["pairs"]), 3)
        v = verdict(r)
        for part in ("조건 쌍 3개", "차이 있음 2", "실무적으로 동등 1", "95% CI", "보정"):
            self.assertIn(part, v["headline"])
        self.assertNotIn("평균이 다름", v["headline"])

    def test_report_keeps_the_design(self):
        from test_data_analysis import dataset, run
        from data_stats import GROUP
        from data_charts import choices, render
        from data_report import export
        from suite.core import Project
        rows = [(f"N{i}", "정상", v) for i, v in enumerate([100, 101, 99, 100.5, 100.2])]
        rows += [(f"D{i}", "불량", v) for i, v in enumerate([110, 111, 109, 110.4, 110.1])]
        r = run(dataset(["ID", "구분", "CD (nm)"], rows), GROUP, ["CD (nm)"], x="구분", id="ID", independent=True,
                unit="nm", delta="2")
        with tempfile.TemporaryDirectory() as d:
            folder = export(Project.create(d, "설계"), r, render(r, choices(r)[0]), choices(r)[0])
            html = (folder / "분석보고서.html").read_text("utf-8")
            for part in ("분석 설계·재현 정보", "분석 단위", "독립 표본", "웰치 t", "다중 비교 보정", "±2", "판정 규칙",
                         inf.VERSION):
                self.assertIn(part, html)


if __name__ == "__main__":
    unittest.main(verbosity=2)
