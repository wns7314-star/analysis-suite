"""How a difference is judged (2026-12-09 review): estimate with its interval first, the test chosen by rule and
written with its reason, the family corrected, Δ and a three-way verdict, the clustered unit counted — in the
normal/defect comparison tool and the measurement analysis tool alike.  Virtual data only."""
from __future__ import annotations
import os
os.environ.setdefault('ANALYSIS_PRELAUNCH', '0')

import sys
import json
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
        for level in ("ci95", "ci90"):                                # real intervals, not a point
            self.assertIsNotNone(r[level], level)
            self.assertTrue(inf.valid_ci(r[level]) and r[level][0] < r[level][1], r[level])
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
            results, c = gc.analyze(es, items, values, {}, {}, {items[0]["id"]: 3.0}, design='image')
            for part in ("차이 있음", "95% CI", "웰치 t", "보정 후", "Δ ±", "nm"):
                self.assertIn(part, c["headline"])
            notes = " ".join(c["notes"])
            for part in ("분석 단위: 사진 1장 = 서로 다른 패널", "짝지음·독립성: 없음 · 정상부와 불량부는 서로 다른 패널", "Holm", "판정 규칙"):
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
        self.assertIsNotNone(r1["p_adj"], "보정 p가 있어야 함")             # the corrected p exists …
        self.assertEqual(r1["family"], 10)                               # … over the whole family
        self.assertNotEqual(r1["verdict"], inf.DIFFERENT)                 # … and decides the final state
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
            folder, results, c = gc.save_report(project, es, items, values, {}, {}, ref, {items[1]["id"]: 15.0}, design='image')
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
            for part in ("분석 설계·재현 정보", "분석 단위", "독립 단위 (사용자 확인)", "웰치 t", "다중 비교 보정", "±2", "판정 규칙",
                         inf.VERSION):
                self.assertIn(part, html)



def _numbers(obj):
    """Every number in a saved JSON record."""
    if isinstance(obj, dict):
        for v in obj.values():
            yield from _numbers(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _numbers(v)
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        yield float(obj)


class Round2(unittest.TestCase):
    """2026-12-09 재검토: 한 결과 파이프라인 · 상태(설계 → 추정 → 보정 → Δ 확인 → 판정) · 가상 데이터만."""

    def setUp(self):
        import faulthandler
        faulthandler.dump_traceback_later(180, exit=True)     # a hang fails the run instead of holding it

    def tearDown(self):
        import faulthandler
        faulthandler.cancel_dump_traceback_later()

    def test_three_conditions_n2_zero_variance_forced_welch_do_not_hang(self):
        import time
        from test_data_analysis import dataset, run
        from data_stats import GROUP
        from data_charts import choices, render
        from data_report import export
        from suite.core import Project
        cases = {"일부 산포 0": {"A": [5, 5], "B": [4, 6], "C": [7, 7]},
                 "모두 산포 0": {"A": [5, 5], "B": [5, 5], "C": [6, 6]}}
        for name, groups in cases.items():
            with self.subTest(name):
                start = time.monotonic()
                m = inf.compare_many(groups, delta=1, unit="nm", min_n=2, method="welch anova")
                for pair in m["pairs"]:
                    if pair["verdict"] in inf.FINAL:
                        self.assertTrue(inf.valid_ci(pair["ci95"]) and inf.valid_ci(pair["ci90"]), pair)
                rows = [(f"{g}{i}", g, v) for g, vs in groups.items() for i, v in enumerate(vs)]
                r = run(dataset(["ID", "조건", "Y"], rows), GROUP, ["Y"], x="조건", id="ID", independent=True,
                        delta="1", grouptest="Welch ANOVA")
                for pair in r["test"].get("pairs") or []:
                    self.assertFalse(pair["verdict"] in inf.FINAL and not inf.valid_ci(pair["ci95"]), pair)
                with tempfile.TemporaryDirectory() as d:
                    kind = choices(r)[0]
                    folder = export(Project.create(d, "산포0"), r, render(r, kind), kind)
                    self.assertTrue((folder / "분석보고서.html").is_file())
                self.assertLess(time.monotonic() - start, 120)

    def test_paired_all_plus_one_is_not_equivalence_from_a_single_point(self):
        r = inf.compare_two([10, 20, 30], [11, 21, 31], paired=True, delta=2, unit="nm", min_n=2)
        self.assertNotEqual(r["verdict"], inf.EQUIVALENT)
        self.assertEqual(r["verdict"], inf.NOT_TESTED)
        self.assertIsNone(r["ci90"])
        self.assertEqual(r["effect"], 1)                          # the observed difference is still given
        self.assertIn("판단 보류", inf.sentence("CD", r))

    def test_incomplete_pairs_are_listed_and_left_out_of_inference(self):
        from test_data_analysis import dataset, run
        from data_stats import PAIR
        from data_verdict import verdict
        rows = [("P1", "정상", 100), ("P1", "불량", 103), ("P2", "정상", 101), ("P2", "불량", 104.5),
                ("P3", "정상", 99), ("P3", "불량", 101.8), ("P4", "정상", 100), ("P5", "불량", 140)]
        r = run(dataset(["ID", "구분", "CD (nm)"], rows), PAIR, ["CD (nm)"], x="구분", id="ID", unit="nm", delta="5")
        self.assertEqual(r["test"]["design"]["complete_pairs"], 3)
        self.assertEqual(sorted(r["test"]["design"]["incomplete"]), ["P4", "P5"])
        diffs = [3, 3.5, 2.8]
        self.assertAlmostEqual(r["effect"], sum(diffs) / 3)    # P4 and P5 take no part
        self.assertNotIn("140", verdict(r)["headline"])

    def test_user_delta_follows_the_measurement_when_the_reference_changes(self):
        import group_compare as gc
        from test_comparison import entry
        with tempfile.TemporaryDirectory() as t:
            es = [entry("normal", f"정상_{i}.png", [(v, "nm", 400, 120)], t) for i, v in enumerate((100, 100.4, 99.6, 100.2))]
            es += [entry("defect", f"불량_{i}.png", [(v, "nm", 400, 120)], t) for i, v in enumerate((103, 103.4, 102.6, 103.2))]
            items, values, ref = gc.align(es)
            deltas = {items[0]["id"]: 1.0}
            first = gc.analyze(es, items, values, None, {}, deltas, design='image')[0][0]
            self.assertEqual((first["level"], first["delta"], first["delta_confirmed"]), ("diff", 1.0, True))
            other = next(i for i, e in enumerate(es) if e["side"] == "normal" and i != ref)
            items2, values2, ref2 = gc.align(es, other)
            self.assertEqual(ref2, other)
            self.assertNotEqual(items2[0]["id"], items[0]["id"])    # the item is named after the new reference
            again = gc.analyze(es, items2, values2, None, {}, deltas, design='image')[0][0]
            self.assertEqual((again["level"], again["delta"], again["delta_confirmed"]), ("diff", 1.0, True))
            # blank, infinite, zero Δ: never used for a verdict
            for bad in ({}, {items[0]["id"]: float("inf")}, {items[0]["id"]: 0.0}, {items[0]["id"]: float("nan")}):
                r = gc.analyze(es, items, values, None, {}, bad, design='image')[0][0]
                self.assertIn(r["level"], ("pending", "nodelta"), bad)
            # two different Δ reaching one item: asked again, not guessed
            members = items[0]["members"]
            two = gc.analyze(es, items, values, None, {}, {members[0]: 1.0, members[1]: 2.0}, design='image')[0][0]
            self.assertEqual(two["level"], "pending")
            self.assertIn("다시 지정", two["delta_note"])
        for bad in (float("inf"), float("nan"), 0, -1):
            with self.assertRaises(ValueError):
                inf.check_delta(bad)

    def test_delta_unit_in_the_analysis_tool(self):
        from test_data_analysis import dataset, run
        from data_stats import GROUP
        rows = [(f"N{i}", "정상", v) for i, v in enumerate([100, 101, 99, 100.5, 100.2])]
        rows += [(f"D{i}", "불량", v) for i, v in enumerate([103, 104, 102, 103.4, 103.1])]
        t = dataset(["ID", "구분", "CD (nm)"], rows)
        nm = run(t, GROUP, ["CD (nm)"], x="구분", id="ID", independent=True, unit="nm", delta="1")
        um = run(t, GROUP, ["CD (nm)"], x="구분", id="ID", independent=True, unit="µm", delta="0.001")
        self.assertAlmostEqual(nm["test"]["delta"], 1.0)
        self.assertAlmostEqual(um["test"]["delta"], 1.0)         # 0.001 µm is 1 nm: Δ is compared in the values' unit
        self.assertAlmostEqual(um["effect"], nm["effect"])
        self.assertEqual(nm["test"]["verdict"], um["test"]["verdict"])
        for bad in ("inf", "nan", "0", "-2", "abc"):
            with self.assertRaises(ValueError):
                run(t, GROUP, ["CD (nm)"], x="구분", id="ID", independent=True, unit="nm", delta=bad)
        blank = run(t, GROUP, ["CD (nm)"], x="구분", id="ID", independent=True, unit="nm")
        self.assertNotIn(blank["test"]["verdict"], inf.FINAL)    # a suggested Δ waits for the user

    def test_holm_numbers_and_every_saved_output_agree(self):
        self.assertAlmostEqual(inf.adjust([0.034175, 0.4], "holm")[0], 0.06835, places=6)
        self.assertAlmostEqual(inf.adjust([0.1, 0.5, 0.6], "holm")[0], 0.3)          # a Kruskal pair's 0.3
        import json
        import group_compare as gc
        from openpyxl import load_workbook
        from pptx import Presentation
        from suite.core import Project
        with tempfile.TemporaryDirectory() as t:
            es = ComparisonTool().entries(t, [(150.2, 301.4), (149.1, 298.7), (151.6, 303.0), (150.4, 300.2)],
                                          [(151.0, 341.2), (150.1, 338.5), (151.9, 345.9), (150.8, 339.9)])
            items, values, ref = gc.align(es)
            deltas = {it["id"]: 5.0 for it in items}
            project = Project.create(t, "보정")
            folder, results, c = gc.save_report(project, es, items, values, {}, {}, ref, deltas, design='image')
            tested = [r for r in results if r["p"] is not None]
            self.assertGreater(len(tested), 1)
            for r, p in zip(tested, inf.adjust([r["p"] for r in tested], "holm")):
                self.assertAlmostEqual(r["p_adj"], p)
            record = json.loads((folder / gc.RECORD).read_text("utf-8"))
            for r in tested:
                saved = next(x for x in record["results"] if x["name"] == r["name"])
                self.assertAlmostEqual(saved["p_adj"], r["p_adj"])
                self.assertEqual(saved["verdict"], r["verdict"])
            sheet = load_workbook(folder / "정상불량_측정값_비교.xlsx")["항목별 비교"]
            heads = [x.value for x in sheet[1]]
            col = next(i for i, h in enumerate(heads) if h and "보정" in str(h) and "p" in str(h))
            excel = [row[col].value for row in sheet.iter_rows(min_row=2) if row[col].value is not None]
            self.assertEqual(sorted(round(v, 6) for v in excel), sorted(round(r["p_adj"], 6) for r in tested))
            from suite.case_pptx import build_pptx
            text = " ".join(sh.text_frame.text for s in Presentation(build_pptx(project)).slides
                            for sh in s.shapes if sh.has_text_frame)
            self.assertIn(c["headline"][:40], text)
            self.assertIn("보정 후", c["headline"])
        # the analysis tool: Kruskal pairs carry raw and Holm-corrected p in the record and the HTML
        from test_data_analysis import dataset, run
        from data_stats import GROUP
        from data_charts import choices, render
        from data_report import export
        groups = {"A": [10, 11, 9, 10.5, 10.2, 30], "B": [12, 13, 11, 12.5, 12.2, 12.4], "C": [10.1, 10.4, 9.8, 10.2, 10, 9.9]}
        rows = [(f"{g}{i}", g, v) for g, vs in groups.items() for i, v in enumerate(vs)]
        r = run(dataset(["ID", "조건", "Y"], rows), GROUP, ["Y"], x="조건", id="ID", independent=True, delta="1",
                grouptest="Kruskal–Wallis")
        pairs = r["test"]["pairs"]
        raw = [x["p_raw"] for x in pairs]
        for x, p in zip(pairs, inf.adjust(raw, "holm")):
            self.assertAlmostEqual(x["p_adj"], p)
            self.assertAlmostEqual(x["p"], x["p_raw"])             # p is the uncorrected one; p_adj decides
        metrics = dict(r["metrics"])
        for x in pairs:
            self.assertAlmostEqual(metrics[f"쌍별 보정 p (Holm) · {x['b']} − {x['a']}"], x["p_adj"])
            self.assertAlmostEqual(metrics[f"쌍별 보정 전 p · {x['b']} − {x['a']}"], x["p_raw"])
        with tempfile.TemporaryDirectory() as d:
            kind = choices(r)[0]
            folder = export(Project.create(d, "K"), r, render(r, kind), kind)
            html = (folder / "분석보고서.html").read_text("utf-8")
            self.assertIn("순위", html)
            from data_stats import fmt as sfmt
            for x in pairs:                                   # the same corrected p as the result, in the HTML
                self.assertIn(sfmt(x["p_adj"]), html)
            saved = json.loads((folder / "재현기록.json").read_text("utf-8"))
            for x in pairs:                                   # and in the saved record
                self.assertIn(round(x["p_adj"], 6), [round(v, 6) for v in _numbers(saved)])
            self.assertNotIn("평균이 다름", html)

    def test_html_rule_text_matches_the_rule_that_is_run(self):
        """Each sentence of the rule text is checked against finalize on a made-up interval."""
        def judged(ci90, ci95, delta=2, confirmed=True, p_adj=None, family=1):
            return inf.finalize(dict(ci90=ci90, ci95=ci95, effect=0), delta=delta, confirmed=confirmed,
                                p_adj=p_adj, family=family)["verdict"]
        self.assertIn("90% 신뢰구간이 ±Δ 안이면 실무적으로 동등", inf.RULE_TEXT)
        self.assertEqual(judged([-1, 1], [-1.5, 1.5]), inf.EQUIVALENT)
        self.assertIn("±Δ 밖이고 95% 신뢰구간이 0을 포함하지 않으며", inf.RULE_TEXT)
        self.assertEqual(judged([3, 5], [2.5, 5.5]), inf.DIFFERENT)
        self.assertIn("보정 p < 0.05", inf.RULE_TEXT)
        self.assertEqual(judged([3, 5], [2.5, 5.5], p_adj=0.2, family=3), inf.INCONCLUSIVE)
        self.assertEqual(judged([3, 5], [2.5, 5.5], p_adj=0.01, family=3), inf.DIFFERENT)
        self.assertIn("그 밖은 판단 불가", inf.RULE_TEXT)
        self.assertEqual(judged([1, 3], [0.5, 3.5]), inf.INCONCLUSIVE)
        self.assertIn("한 점이면 판단 보류", inf.RULE_TEXT)
        self.assertEqual(judged([1, 1], [1, 1]), inf.NOT_TESTED)
        self.assertEqual(judged([float("nan"), 1], [0, 1]), inf.NOT_TESTED)
        self.assertIn("Δ가 제안값이면 확인 전에는 판정하지 않음", inf.RULE_TEXT)
        self.assertEqual(judged([-1, 1], [-1.5, 1.5], confirmed=False), inf.DELTA_PENDING)

    def test_design_unconfirmed_gives_descriptive_statistics_only(self):
        from test_data_analysis import dataset, run
        from data_stats import GROUP
        from data_charts import choices, render
        from data_report import export
        from data_verdict import verdict
        from suite.core import Project
        rows = [(f"N{i}", "정상", v) for i, v in enumerate([100, 101, 99, 100.5, 100.2])]
        rows += [(f"D{i}", "불량", v) for i, v in enumerate([110, 111, 109, 110.4, 110.1])]
        r = run(dataset(["ID", "구분", "CD (nm)"], rows), GROUP, ["CD (nm)"], x="구분", independent=False,
                unit="nm", delta="2")                           # no unit chosen, independence not confirmed
        self.assertNotIn(r["test"].get("verdict"), inf.FINAL)
        self.assertIsNone(r["test"].get("ci95"))
        self.assertIn("설계 미확정", r["test"]["state"])
        self.assertNotIn(verdict(r)["label"], ("차이 있음", "실무적으로 동등"))
        self.assertFalse(r["chart"]["independent"])
        from unittest import mock
        from matplotlib.axes import Axes
        for independent, drawn in ((False, False), (True, True)):    # the 95% CI bars only over independent units
            rr = run(dataset(["ID", "구분", "CD (nm)"], rows), GROUP, ["CD (nm)"], x="구분", independent=independent,
                     unit="nm", delta="2")
            with mock.patch.object(Axes, "errorbar", autospec=True) as bars:
                for kind in choices(rr):
                    render(rr, kind)
            self.assertEqual(bars.called, drawn, independent)
        with tempfile.TemporaryDirectory() as d:
            kind = choices(r)[0]
            html = (export(Project.create(d, "미확정"), r, render(r, kind), kind) / "분석보고서.html").read_text("utf-8")
            self.assertNotIn("독립 표본", html)
            self.assertIn("독립성 미확정", html)

    def test_mixed_units_are_refused(self):
        from test_data_analysis import dataset, run
        from data_stats import GROUP
        rows = [("N1", "정상", "100 nm"), ("N2", "정상", "101 nm"), ("D1", "불량", "88 °"), ("D2", "불량", "89 °")]
        with self.assertRaises(ValueError):
            run(dataset(["ID", "구분", "값"], rows), GROUP, ["값"], x="구분", id="ID", independent=True, delta="1")

    def test_rates_at_zero_and_one_hundred_percent(self):
        r = inf.compare_rates(0, 20, 20, 20, delta=10)
        self.assertEqual(r["effect"], 100)
        self.assertTrue(inf.valid_ci(r["ci95"]) and r["ci95"][0] <= 100 <= r["ci95"][1] + 1e-9)
        self.assertEqual(r["verdict"], inf.DIFFERENT)
        same = inf.compare_rates(0, 20, 0, 20, delta=10)
        self.assertEqual(same["effect"], 0)
        self.assertIn(same["verdict"], (inf.EQUIVALENT, inf.INCONCLUSIVE))
        self.assertEqual(inf.compare_rates(1, 20, 2, 20, delta=10, delta_confirmed=False)["verdict"], inf.DELTA_PENDING)
        for bad in ((5, 3, 1, 3), (-1, 3, 1, 3), (1, 0, 1, 3), (1.5, 3, 1, 3)):
            with self.assertRaises(ValueError):
                inf.compare_rates(*bad)


class Round3(unittest.TestCase):
    """2026-12-09 재검토 3차: 전체 요약은 공통 결과에서 한 번 · 사진 수 ≠ 독립 패널 수 · 보정 이름 일치 · lint 차단."""

    def stats(self, groups, test, delta="10"):
        from test_data_analysis import dataset, run
        from data_stats import GROUP
        rows = [(f"{g}{i}", g, v) for g, vs in groups.items() for i, v in enumerate(vs)]
        return run(dataset(["ID", "조건", "Y (nm)"], rows), GROUP, ["Y (nm)"], x="조건", id="ID", independent=True,
                   delta=delta, grouptest=test)

    def saved(self, r):
        from data_charts import choices, render
        from data_report import export
        from suite.core import Project
        d = tempfile.mkdtemp()
        kind = choices(r)[0]
        folder = export(Project.create(d, "요약"), r, render(r, kind), kind)
        return (folder / "분석보고서.html").read_text("utf-8"), json.loads((folder / "재현기록.json").read_text("utf-8"))

    def test_overall_equivalence_needs_every_pair(self):
        from data_verdict import verdict
        r = self.stats({"A": [10] * 6, "B": [10] * 6, "C": [9, 10, 11, 9, 10, 11]}, "Kruskal–Wallis")
        states = {(x["a"], x["b"]): x["verdict"] for x in r["test"]["pairs"]}
        self.assertEqual(states[("A", "B")], inf.NOT_TESTED)                      # no spread: held
        self.assertEqual([states[("A", "C")], states[("B", "C")]], [inf.EQUIVALENT, inf.EQUIVALENT])
        whole = r["test"]["summary"]
        self.assertEqual(whole["label"], "부분 판정")
        self.assertEqual(whole["open"], ["B − A"])
        v = verdict(r)                                                            # the screen's card
        self.assertNotIn(v["label"], ("실무적으로 동등", "전체 동등"))
        self.assertNotIn("같다고 봅니다", v["plain"])
        html, record = self.saved(r)
        self.assertNotIn("전체 동등", html)
        self.assertIn("부분 판정", html)
        self.assertEqual(record["test"]["summary"]["label"], "부분 판정")
        self.assertNotIn("전체 동등", json.dumps(record, ensure_ascii=False))
        # every pair equivalent: then, and only then, the whole is
        allsame = self.stats({"A": [9, 10, 11, 9, 10, 11], "B": [10, 9, 11, 10, 9, 11], "C": [11, 10, 9, 11, 10, 9]},
                             "Kruskal–Wallis")
        self.assertEqual(allsame["test"]["summary"]["label"], "전체 동등")
        self.assertEqual(verdict(allsame)["label"], "전체 동등")

    def test_correction_names_and_p_values_match_everywhere(self):
        r = self.stats({"A": [1, 2, 3, 4, 5, 6], "B": [6, 7, 8, 9, 10, 11], "C": [10, 11, 12, 13, 14, 15]}, "일원 ANOVA")
        self.assertTrue(r["test"]["correction"].startswith("Tukey HSD"))
        for x in r["test"]["pairs"]:
            self.assertEqual(x["correction_name"], "Tukey HSD")
            self.assertIsNone(x["p"])                         # Tukey gives no uncorrected p: none is invented
            self.assertIsNotNone(x["p_adj"])
        html, record = self.saved(r)
        self.assertEqual({x["correction_name"] for x in record["test"]["pairs"]}, {"Tukey HSD"})
        self.assertIn("쌍별 결과 (Tukey HSD)", html)
        self.assertNotIn("Holm", html.split("쌍별 결과")[1].split("</tr>")[0])
        k = self.stats({"A": [10, 11, 9, 10.5, 10.2, 30], "B": [12, 13, 11, 12.5, 12.2, 12.4],
                        "C": [10.1, 10.4, 9.8, 10.2, 10, 9.9]}, "Kruskal–Wallis")
        for x in k["test"]["pairs"]:
            self.assertEqual(x["correction_name"], "Holm")
            self.assertIsNotNone(x["p_raw"])
            self.assertIsNotNone(x["p_adj"])
            self.assertGreaterEqual(x["p_adj"], x["p_raw"])
        html, record = self.saved(k)
        self.assertIn("보정 전 p", html)
        self.assertEqual({x["correction_name"] for x in record["test"]["pairs"]}, {"Holm"})

    def comparison(self, t, folders_per_side):
        import group_compare as gc
        from test_comparison import entry
        es = []
        for side, values in (("normal", [100, 101, 99, 100.5]), ("defect", [110, 111, 109, 110.5])):
            for i, v in enumerate(values):
                folder = Path(t) / (f"{side}_패널{i % folders_per_side}")
                folder.mkdir(exist_ok=True)
                es.append(entry(side, f"{folder.name}/{side}_{i}.png", [(v, "nm", 400, 300)], t))
        items, values, ref = gc.align(es)
        return es, items, values, ref, {items[0]["id"]: 2.0}

    def test_photos_are_not_independent_panels(self):
        import group_compare as gc
        from openpyxl import load_workbook
        from suite.case_pptx import build_pptx
        from suite.core import Project
        with tempfile.TemporaryDirectory() as t:
            es, items, values, ref, deltas = self.comparison(t, 1)          # one panel each, photographed 4 times
            for design in ("unconfirmed", "folder"):
                with self.subTest(design=design):
                    results, c = gc.analyze(es, items, values, {}, {}, deltas, design=design)
                    r = results[0]
                    self.assertEqual(r["images"], {"normal": 4, "defect": 4})
                    self.assertIsNone(r["p"])
                    self.assertIsNone(r["ci95"])
                    self.assertNotIn(r["verdict"], inf.FINAL)                    # a confirmed Δ is not independence
                    self.assertTrue(c["plain"].startswith("지금 데이터만으로는 판단을 보류합니다"), c["plain"])
                    if design == "folder":
                        self.assertEqual(r["panels"], {"normal": 1, "defect": 1})
                        self.assertIn("서로 다른 패널은 정상 1·불량 1개뿐", c["why"])
                    else:
                        self.assertIsNone(r["panels"]["normal"])
                        self.assertTrue(c["headline"].startswith("설계 미확정"))
                        self.assertIn("패널", c["why"])
            project = Project.create(t, "패널")
            folder, results, c = gc.save_report(project, es, items, values, {}, {}, ref, deltas)   # not confirmed
            book = load_workbook(folder / "정상불량_측정값_비교.xlsx")
            self.assertTrue(book["결론"]["A2"].value.startswith("지금 데이터만으로는 판단을 보류합니다"))
            sheet = book["항목별 비교"]
            heads = [x.value for x in sheet[1]]
            self.assertIsNone(sheet.cell(2, heads.index("p값") + 1).value)
            record = json.loads((folder / gc.RECORD).read_text("utf-8"))
            self.assertFalse(record["design"]["independent"])
            self.assertEqual(record["design"]["images"], {"normal": 4, "defect": 4})
            self.assertIsNone(record["design"]["panels"])
            self.assertIsNone(record["results"][0]["p"])
            text = " ".join(sh.text_frame.text for s in __import__("pptx").Presentation(build_pptx(project)).slides
                            for sh in s.shapes if sh.has_text_frame)
            self.assertIn("지금 데이터만으로는 판단을 보류합니다", text)
            self.assertNotIn("독립 표본", text.replace("독립 표본이 아닙니다", ""))
            self.assertNotIn("차이 있음 —", text)
        with tempfile.TemporaryDirectory() as t:                            # four separate panels each side
            es, items, values, ref, deltas = self.comparison(t, 4)
            results, c = gc.analyze(es, items, values, {}, {}, deltas, design="folder")
            self.assertEqual(results[0]["panels"], {"normal": 4, "defect": 4})
            self.assertIsNotNone(results[0]["p"])
            self.assertEqual(results[0]["verdict"], inf.DIFFERENT)
            self.assertTrue(c["plain"].endswith("차이가 있습니다"), c["plain"])

    def test_lint_withdraws_final_wording_before_it_is_shown_or_saved(self):
        import group_compare as gc
        r = dict(gc.compare_item("A", "nm", [10, 10.4, 9.6, 10.2], [11.0, 11.6, 10.6, 11.2], (), 0.3, "사용자 지정"),
                 order=1, key="T1", id="a", images={"normal": 4, "defect": 4}, panels={"normal": 4, "defect": 4})
        self.assertEqual(r["verdict"], inf.DIFFERENT)
        r["ci90"] = None                                     # a final verdict without a real interval
        c = gc.conclude([r], design=dict(design="image"))
        self.assertTrue(c["lint"])
        self.assertTrue(c["headline"].startswith("판단 보류 — 결론 문구 검사"), c["headline"])
        self.assertNotEqual(r["verdict"], inf.DIFFERENT)
        self.assertNotIn("차이 있음", " ".join(c["lines"]))
        self.assertIn("문장 검사", c["why"])

    def test_rates_are_a_utility_only(self):
        """Newcombe/Wilson rates: checked as a utility (0% and 100%); no product screen offers them yet."""
        r = inf.compare_rates(0, 20, 20, 20, delta=10)
        self.assertEqual(r["effect"], 100)
        import data_stats
        self.assertNotIn("compare_rates", Path(data_stats.__file__).read_text("utf-8"))


class Round4(unittest.TestCase):
    """2026-12-09 재검토 4차: 패널 ID는 정상·불량 나누기 전에 · 문구 검사 뒤의 최종 상태만 출력 · 쉬운 말도 같은 규칙."""

    def panels(self, t, shared):
        import group_compare as gc
        from test_comparison import entry
        es = []
        for side, values in (("normal", [100, 101, 99, 100.5]), ("defect", [110, 111, 109, 110.5])):
            for i, v in enumerate(values):
                folder = Path(t) / (f"패널{i}" if shared else f"{side}_패널{i}")
                folder.mkdir(exist_ok=True)
                es.append(entry(side, f"{folder.name}/{side}_{i}.png", [(v, "nm", 400, 300)], t))
        items, values, ref = gc.align(es)
        return es, items, values, ref, {items[0]["id"]: 2.0}

    def test_the_same_panel_on_both_sides_blocks_independent_inference(self):
        import group_compare as gc
        from openpyxl import load_workbook
        from suite.case_pptx import build_pptx
        from suite.core import Project
        with tempfile.TemporaryDirectory() as t:
            es, items, values, ref, deltas = self.panels(t, shared=True)       # 4 panels, each in both conditions
            results, c = gc.analyze(es, items, values, {}, {}, deltas, design="folder")
            r = results[0]
            self.assertIsNone(r["p"])
            self.assertIsNone(r["ci95"])
            self.assertIsNone(r["ci90"])
            self.assertNotIn(r["verdict"], inf.FINAL)
            self.assertEqual(r["shared"], 4)
            self.assertTrue(c["headline"].startswith("독립 비교 불가 — 같은 패널 4개가"), c["headline"])
            self.assertIn("같은 패널 4개가 정상·불량 두 조건에 모두", c["why"])
            project = Project.create(t, "겹침")
            folder, results, c = gc.save_report(project, es, items, values, {}, {}, ref, deltas, design="folder")
            record = json.loads((folder / gc.RECORD).read_text("utf-8"))
            self.assertEqual(record["design"]["images"], {"normal": 4, "defect": 4})
            self.assertEqual(record["design"]["panels"], {"normal": 4, "defect": 4})
            self.assertEqual(record["design"]["shared"], 4)
            self.assertIsNone(record["results"][0]["p"])
            book = load_workbook(folder / "정상불량_측정값_비교.xlsx")
            self.assertIn("같은 패널 4개", book["결론"]["A2"].value)
            text = " ".join(sh.text_frame.text for s in __import__("pptx").Presentation(build_pptx(project)).slides
                            for sh in s.shapes if sh.has_text_frame)
            self.assertIn("같은 패널 4개", text)
        with tempfile.TemporaryDirectory() as t:                                # separate panels: inference kept
            es, items, values, ref, deltas = self.panels(t, shared=False)
            results, c = gc.analyze(es, items, values, {}, {}, deltas, design="folder")
            self.assertEqual(results[0]["shared"], 0)
            self.assertEqual(results[0]["verdict"], inf.DIFFERENT)
            self.assertIn("n은 서로 다른 패널 수", " ".join(c["notes"]))

    def test_a_withdrawn_verdict_reaches_every_saved_output(self):
        import group_compare as gc
        from unittest import mock
        from openpyxl import load_workbook
        from suite.core import Project
        from test_judgement import ComparisonTool
        with tempfile.TemporaryDirectory() as t:
            es = ComparisonTool().entries(t, [(150.2, 301.4), (149.1, 298.7), (151.6, 303.0), (150.4, 300.2)],
                                          [(151.0, 341.2), (150.1, 338.5), (151.9, 345.9), (150.8, 339.9)])
            items, values, ref = gc.align(es)
            deltas = {it["id"]: 5.0 for it in items}
            with mock.patch.object(inf, "lint", return_value=["주입한 문구 오류"]):      # wording fault in the save path
                folder, results, c = gc.save_report(Project.create(t, "문구"), es, items, values, {}, {}, ref, deltas,
                                                    design="image")
            record = json.loads((folder / gc.RECORD).read_text("utf-8"))
            self.assertTrue(record["conclusion"]["headline"].startswith("판단 보류 — 결론 문구 검사"))
            self.assertFalse(any(r["verdict"] in inf.FINAL for r in record["results"]))
            self.assertNotIn(record["conclusion"]["summary"]["label"], ("일부 차이", "전체 동등", "부분 판정"))
            self.assertEqual(record["conclusion"]["summary"]["counts"]["판정"], 0)
            self.assertIn("문장 검사", record["conclusion"]["why"])
            sheet = load_workbook(folder / "정상불량_측정값_비교.xlsx")["항목별 비교"]
            heads = [x.value for x in sheet[1]]
            self.assertNotIn("차이 있음", [sheet.cell(r, heads.index("판정") + 1).value for r in range(2, sheet.max_row + 1)])

    def test_a_user_item_name_is_not_taken_for_a_claim(self):
        import group_compare as gc
        r = dict(gc.compare_item("차이 없음", "nm", [10, 10.4, 9.6, 10.2], [11.0, 11.6, 10.6, 11.2], (), 0.3, "사용자 지정"),
                 order=1, key="T1", id="a", images={"normal": 4, "defect": 4}, panels={"normal": 4, "defect": 4})
        c = gc.conclude([r], design=dict(design="image"))
        self.assertEqual(c["lint"], [])
        self.assertEqual(r["verdict"], inf.DIFFERENT)                 # the item named ‘차이 없음’ keeps its verdict
        self.assertTrue(c["headline"].startswith("차이 있음 — 차이 없음"), c["headline"])

    def test_plain_words_say_the_same_rule(self):
        r = inf.finalize(dict(ci95=[0.366, 6.684], ci90=[1.016, 6.034], effect=3.525), delta=0.5, confirmed=True)
        self.assertEqual(r["verdict"], inf.DIFFERENT)                  # 90% outside ±Δ, 95% without 0
        easy, why = inf.explain(r["verdict"], delta=0.5, unit="nm")
        self.assertIn("0을 포함하지 않고", why)                         # 95% range vs 0
        self.assertIn("90% CI", why)
        self.assertIn("Δ ±0.5 nm", why)                                 # 90% range vs Δ
        self.assertNotIn("우연", why + " ".join(inf.GLOSSARY))
        self.assertNotIn("보정 p", why)                                 # not corrected: not called corrected
        self.assertIn("보정 p", inf.explain(r["verdict"], delta=0.5, unit="nm", corrected=True)[1])
        self.assertIn("90% 신뢰구간이 ±Δ 밖이고 95% 신뢰구간이 0을 포함하지 않으며", inf.RULE_TEXT)
        same = inf.finalize(dict(ci95=[-0.4, 0.45], ci90=[-0.3, 0.35], effect=0.02), delta=0.5, confirmed=True)
        self.assertEqual(same["verdict"], inf.EQUIVALENT)
        self.assertIn("90% CI) 전체가 실무 기준(Δ ±0.5 nm) 안", inf.explain(same["verdict"], delta=0.5, unit="nm")[1])


class Round5(unittest.TestCase):
    """2026-12-09 병합 블로커: 분석 상태와 집계 단위는 analyze()에서 한 번 — 저장 그래프·분석 설계·PPT·통합 Excel·JSON이
    같은 결과를 읽고, 관찰값 전용 상태에서는 추론용 구간을 어디에도 그리지 않음."""

    def case(self, t, layout):
        import group_compare as gc
        from test_comparison import entry
        es = []
        normal, defect = [100, 101, 99, 100.5], [110, 111, 109, 110.5]
        for side, values in (("normal", normal), ("defect", defect)):
            for i, v in enumerate(values):
                folder = {"shared": f"패널{i}", "separate": f"{side}_패널{i}", "one": f"{side}_패널",
                          "unequal": f"{side}_패널{min(i, 2)}"}[layout]
                (Path(t) / folder).mkdir(exist_ok=True)
                es.append(entry(side, f"{folder}/{side}_{i}.png", [(v, "nm", 400, 300)], t))
        items, values, ref = gc.align(es)
        return es, items, values, ref, {items[0]["id"]: 2.0}

    def save(self, t, layout, design):
        """Save through the product path, watching every interval bar the chart draws."""
        import group_compare as gc
        from unittest import mock
        from matplotlib.axes import Axes
        from suite.core import Project
        es, items, values, ref, deltas = self.case(t, layout)
        project = Project.create(t, layout)
        with mock.patch.object(Axes, "errorbar", autospec=True, side_effect=Axes.errorbar) as bars:
            folder, results, c = gc.save_report(project, es, items, values, {}, {}, ref, deltas, design=design)
        return project, folder, results, c, bars.call_count

    def outputs(self, project, folder):
        """The saved files as a reader opens them: record, Excel (design sheet, embedded chart), deck, case report."""
        import zipfile
        import group_compare as gc
        from openpyxl import load_workbook
        from suite.case_pptx import build_pptx
        from suite import case_results as cr
        chart = (folder / "항목별_비교.png").read_bytes()
        xlsx = folder / "정상불량_측정값_비교.xlsx"
        with zipfile.ZipFile(xlsx) as z:
            in_excel = any(z.read(n) == chart for n in z.namelist() if n.startswith("xl/media/"))
        design_sheet = " ".join(str(c.value) for row in load_workbook(xlsx)["분석 설계"].iter_rows() for c in row if c.value)
        deck = __import__("pptx").Presentation(build_pptx(project))
        in_deck = any(sh.shape_type == 13 and sh.image.blob == chart for sl in deck.slides for sh in sl.shapes)
        text = " ".join(sh.text_frame.text for sl in deck.slides for sh in sl.shapes if sh.has_text_frame)
        report = load_workbook(cr.build_report(project))
        case_text = " ".join(str(c.value) for ws in report.worksheets for row in ws.iter_rows() for c in row if c.value)
        record = json.loads((folder / gc.RECORD).read_text("utf-8"))
        return dict(in_excel=in_excel, in_deck=in_deck, design=design_sheet, deck=text, case=case_text, record=record)

    def test_observed_only_states_draw_and_write_no_inference(self):
        cases = [("shared", "folder", "독립 비교 불가 (패널 겹침)", "같은 패널이 양쪽에 포함됨"),
                 ("separate", "unconfirmed", "설계 미확정", "독립 단위 미확정"),
                 ("one", "folder", "서로 다른 패널 확인 · 표본 부족으로 판단 보류", "패널 1개")]
        for layout, design, state, words in cases:
            with self.subTest(layout=layout), tempfile.TemporaryDirectory() as t:
                project, folder, results, c, bars = self.save(t, layout, design)
                r = results[0]
                self.assertEqual(bars, 0)                                   # no interval bar in the saved chart
                self.assertIsNone(r["p"])
                self.assertIsNone(r["ci95"])
                self.assertNotIn(r["verdict"], inf.FINAL)
                self.assertEqual(r["analysis"]["state"], state)
                out = self.outputs(project, folder)
                self.assertTrue(out["in_excel"] and out["in_deck"])          # that very chart is in Excel and the deck
                self.assertEqual(out["record"]["design"]["state"], state)
                self.assertIn(state, out["design"])
                self.assertNotIn("독립 표본", json.dumps(out["record"], ensure_ascii=False))
                self.assertNotIn("독립 표본", out["design"])
                if layout == "one":                     # distinct panels, but one a side: panel means, n=1, no inference
                    self.assertEqual((r["normal"]["n"], r["defect"]["n"]), (1, 1))
                    self.assertIn("n=1 패널 평균", out["case"])
                    self.assertIn(state, out["deck"])
                else:
                    self.assertFalse(out["record"]["design"]["independent"])
                    self.assertIn("사진 평균", out["design"])               # photo means, said so
                    self.assertIn("사진", out["record"]["results"][0]["analysis"]["unit_shown"])
                    self.assertIn("n=4 사진", out["case"])
                    self.assertIn(state, out["deck"])

    def test_counts_means_and_n_use_one_unit(self):
        with tempfile.TemporaryDirectory() as t:                           # panels with 1, 1 and 2 photos a side
            project, folder, results, c, bars = self.save(t, "unequal", "folder")
            r = results[0]
            self.assertEqual(r["analysis"]["unit_shown"], "패널 평균")
            self.assertEqual(r["images"], {"normal": 4, "defect": 4})
            self.assertEqual((r["normal"]["n"], r["defect"]["n"]), (3, 3))
            self.assertEqual(r["normal_values"], [100, 101, (99 + 100.5) / 2])  # each panel once
            self.assertAlmostEqual(r["normal"]["mean"], (100 + 101 + 99.75) / 3)
            self.assertAlmostEqual(r["difference"], r["defect"]["mean"] - r["normal"]["mean"])
            out = self.outputs(project, folder)
            self.assertIn("n=3 패널 평균", out["case"])

    def test_separate_panels_keep_their_inference_and_bars(self):
        with tempfile.TemporaryDirectory() as t:
            project, folder, results, c, bars = self.save(t, "separate", "folder")
            r = results[0]
            self.assertAlmostEqual(r["p"], 3.090426110062124e-06, places=9)
            self.assertEqual(r["verdict"], inf.DIFFERENT)
            self.assertGreater(bars, 0)                                     # verified intervals are drawn
            out = self.outputs(project, folder)
            self.assertTrue(out["record"]["design"]["independent"])
            self.assertEqual(out["record"]["design"]["state"], "독립 비교 가능")


class Round6(unittest.TestCase):
    """2026-12-09 후속: n 정의·각주·짝지음 안내가 분석 상태와 한 출처 · 등록 사진 수와 항목별 사용 수 구분 ·
    양쪽 패널 1개씩은 판단 보류로 표시 · 문구 검사는 사용자 항목명과 시스템 문구를 처음부터 분리."""

    def test_n_wording_follows_the_analysis_state_everywhere(self):
        from openpyxl import load_workbook
        r5 = Round5()
        for layout, design in (("separate", "folder"), ("separate", "image"), ("shared", "folder"),
                               ("separate", "unconfirmed"), ("one", "folder")):
            with self.subTest(layout=layout, design=design), tempfile.TemporaryDirectory() as t:
                project, folder, results, c, bars = r5.save(t, layout, design)
                a = c["design"]["analysis"]
                record = json.loads((folder / __import__("group_compare").RECORD).read_text("utf-8"))
                self.assertEqual(record["n_definition"], a["n_note"])          # JSON n = the state's n
                book = load_workbook(folder / "정상불량_측정값_비교.xlsx")
                cells = [str(x.value) for ws in book.worksheets for row in ws.iter_rows() for x in row if x.value]
                self.assertIn(a["n_note"], cells)                              # the Excel footnote is the same text
                notes = " ".join(c["notes"])
                self.assertIn(a["n_note"], notes)
                self.assertIn(a["pairing"], notes)                             # the pairing note follows the state
                every = notes + " ".join(cells) + json.dumps(record, ensure_ascii=False)
                self.assertNotIn("짝지음 없음(정상·불량은 서로 다른 이미지)", every)
                if a["unit_shown"] != "사진":                                   # panels counted: never ‘이미지 단위’
                    self.assertNotIn("이미지 단위", every)
                    self.assertIn(f"({a['unit_shown']} 단위)", record["results"][0]["basis"])

    def test_registered_photos_are_told_apart_from_the_photos_an_item_used(self):
        import group_compare as gc
        from unittest import mock
        from matplotlib.axes import Axes
        from openpyxl import load_workbook
        from suite.core import Project
        from suite import case_results as cr
        with tempfile.TemporaryDirectory() as t:
            es, items, values, ref, deltas = Round5().case(t, "separate")
            values[3].pop(items[0]["key"], None)                               # one normal photo lacks this item
            project = Project.create(t, "used")
            folder, results, c = gc.save_report(project, es, items, values, {}, {}, ref, deltas, design="folder")
            r = results[0]
            self.assertEqual(r["photos_registered"], {"normal": 4, "defect": 4})
            self.assertEqual(r["photos_used"], {"normal": 3, "defect": 4})
            self.assertEqual((r["normal"]["n"], r["defect"]["n"]), (3, 4))
            self.assertIn("등록 사진 정상 4·불량 4장", c["design"]["unit"])
            book = load_workbook(folder / "정상불량_측정값_비교.xlsx")
            cells = " ".join(str(x.value) for ws in book.worksheets for row in ws.iter_rows() for x in row if x.value)
            self.assertIn("사용 사진 정상 3/등록 4 · 불량 4/등록 4", cells)
            report = " ".join(str(x.value) for ws in load_workbook(cr.build_report(project)).worksheets
                              for row in ws.iter_rows() for x in row if x.value)
            self.assertIn("등록 사진 정상부 4장 · 불량부 4장", report)
            self.assertIn("(n=3 패널 평균 · 사용 사진 3장)", report)

    def test_one_panel_a_side_is_held_and_says_so(self):
        with tempfile.TemporaryDirectory() as t:
            project, folder, results, c, bars = Round5().save(t, "one", "folder")
            r = results[0]
            self.assertEqual(r["analysis"]["state"], "서로 다른 패널 확인 · 표본 부족으로 판단 보류")
            self.assertEqual(r["level"], "hold")
            self.assertIsNone(r["side_ci"])
            self.assertTrue(c["headline"].startswith("판단 보류"), c["headline"])
            self.assertIn("서로 다른 패널은 정상 1·불량 1개뿐", c["why"])

    def test_the_check_reads_system_wording_with_names_kept_apart(self):
        import group_compare as gc
        from unittest import mock
        def item(name):
            return dict(gc.compare_item(name, "nm", [10, 10.4, 9.6, 10.2], [10.1, 10.5, 9.5, 10.3], (), 0.3, "사용자 지정"),
                        order=1, key="T1", id="a", images={"normal": 4, "defect": 4}, panels={"normal": 4, "defect": 4})
        # a system phrase that is banned is still caught when an item's name is part of it
        with mock.patch.dict(gc.LEVEL_LABEL, {"unclear": "차이 없음"}):
            r = item("차이")
            c = gc.conclude([r], design=dict(design="image"))
            self.assertIn("‘차이 없음’ 단정", c["lint"])
        # an item whose name is a banned phrase keeps its verdict, and is shown by its own name
        r = item("같습니다")
        c = gc.conclude([r], design=dict(design="image"))
        self.assertEqual(c["lint"], [])
        self.assertIn("같습니다", c["headline"])
        self.assertNotIn("⟦", c["headline"] + " ".join(c["lines"]) + c["why"] + c["glossed"] + r["basis"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
