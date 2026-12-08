"""Do the data-accuracy checks catch the errors they are meant to catch?

Each mutation puts one known error back into a copy of the program (protection removed, values linked by file
name, confirmations keyed by order number T1/T2, EDS headers ignored, panels counted as independent, the last
PPT row dropped, 16-bit pictures clipped, moved dimension lines matched by place) and runs the checks written
for it: every one of them must fail.  The working tree itself is never changed.

    python checks/mutations.py            → one line per mutation, exit code 1 if a mutation went unnoticed
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]

MUTATIONS = [
    ("원본 보호 제거", "suite/safe_output.py",
     "    for original in originals:\n        if same_file(target, original):",
     "    for original in []:\n        if same_file(target, original):",
     ["test_metrology.SourceProtection"]),
    ("파일명만으로 연결", "suite/case_results.py",
     "        target = None\n        if record.get(\"path\") and record.get(\"sha256\"):",
     "        target = next((k for k, p in keys.items() if p.name.casefold() == str(record.get('name', '')).casefold()), None)\n"
     "        if False:",
     ["test_data_accuracy.SameNameImages"]),
    ("확인 키를 T1/T2 순번으로", "modules/comparison/group_compare.py",
     "    cell = values[i].get(item['key']) if i < len(values) else None\n    if cell and cell.get('id'):\n        return cell['id']",
     "    return entry['path'] + '|' + item['key']\n    cell = None\n    if cell and cell.get('id'):\n        return cell['id']",
     ["test_data_accuracy.GroupReadings.test_reference_change_keeps_depth_correction_on_depth"]),
    ("확인 항목 검사 생략", "modules/comparison/group_compare.py",
     "    if edit.get('item') == item['id'] or edit.get('item') in item.get('members', ()):",
     "    if True:",
     ["test_data_accuracy.GroupReadings.test_confirmation_does_not_follow_a_reading_into_another_item"]),
    ("함께 이동한 치수선을 위치로만 매칭", "modules/comparison/group_compare.py",
     "    _follow_moved_layout(entries, items, values, reference)\n",
     "",
     ["test_data_accuracy.GroupReadings.test_dimension_lines_moved_together_keep_order_or_ask"]),
    ("EDS 머리글 순서 무시", "modules/eds/eds_engine.py",
     "    if role in row: row[role]=value",
     "    pass\n   for role,value in zip(('element',*FIELDS),values): row[role]=value",
     ["test_data_accuracy.EDSColumnsAndReports.test_named_columns_follow_their_headers"]),
    ("EDS 최대 변화를 첫 불량부만", "suite/case_results.py",
     "    for comp in data.get(\"comparisons\") or []:\n        for item in comp.get(\"rows\") or []:",
     "    for comp in (data.get(\"comparisons\") or [])[:1]:\n        for item in comp.get(\"rows\") or []:",
     ["test_data_accuracy.EDSColumnsAndReports.test_overview_takes_every_defect_and_slides_hold_every_row"]),
    ("PPT 마지막 행 생략", "suite/case_pptx.py",
     "                for page, chunk in _chunks(rows, TABLE_ROWS):   # every element, over as many slides as it takes",
     "                for page, chunk in _chunks(rows[:-1], TABLE_ROWS):   # every element, over as many slides as it takes",
     ["test_data_accuracy.EDSColumnsAndReports.test_overview_takes_every_defect_and_slides_hold_every_row"]),
    ("패널을 독립으로 계산", "modules/statistics_tool/data_stats.py",
     "    if lot and mode == GROUP:\n        lot_conditions, lot_units = defaultdict(set), defaultdict(set)",
     "    if False:\n        lot_conditions, lot_units = defaultdict(set), defaultdict(set)",
     ["test_data_accuracy.StatisticsInput.test_condition_assigned_per_lot_is_compared_per_lot",
      "test_judgement.AnalysisTool.test_lot_assigned_condition_counts_lots"]),
    ("순위 검정을 평균 차이로 보고", "modules/statistics_tool/data_verdict.py",
     "    rank_test = test.get(\"compares\") == \"순위·분포\" or \"Kruskal\" in str(r.get(\"method\", \"\"))",
     "    rank_test = False",
     ["test_data_accuracy.StatisticsInput.test_rank_test_on_equal_means_is_worded_as_ranks"]),
    ("소수점 쉼표 추정", "modules/statistics_tool/data_input.py",
     "    if unclear:\n        raise AmbiguousNumbers(",
     "    if False:\n        raise AmbiguousNumbers(",
     ["test_data_accuracy.StatisticsInput.test_decimal_comma_and_duplicate_headings"]),
    ("중복 머리글 합치기", "modules/statistics_tool/data_input.py",
     "        names0 = [n if counts[n] == 1 else tagged(n, f\"[{column_letter(j)}열]\") for j, n in enumerate(names0)]",
     "        names0 = list(names0)",
     ["test_data_accuracy.StatisticsInput.test_decimal_comma_and_duplicate_headings"]),
    ("예제 경로를 이스케이프로", "SOURCE_FILES.txt",
     "modules/statistics_tool/examples/예제1_정상불량_CD비교.csv\n",
     "\"modules/statistics_tool/examples/\\354\\230\\210\\354\\240\\2341_CD.csv\"\n",
     ["test_packaging.PackageList.test_list_ships_every_required_file_under_its_real_name"]),
    ("필수 파일 하나 빼기", "SOURCE_FILES.txt",
     "시작하기.html\n", "",
     ["test_packaging.PackageList.test_list_ships_every_required_file_under_its_real_name"]),
    ("기존 원본값 폴더 삭제", "modules/image/excel_image_organizer_final_ux.py",
     "    lossless_dir_name = f\"{output.stem}_원본값_{time.strftime('%Y%m%d_%H%M%S')}_{run_id}\"",
     "    lossless_dir_name = f\"{output.stem}_원본값\"",
     ["test_data_accuracy.OutputsKeepEarlierFiles.test_image_excel_never_removes_an_earlier_copy_folder"]),
    ("단독 OCR 해시 검사 제거", "modules/ocr/measurement_ocr_v2.py",
     "    changed = changed_originals(selected)\n", "    changed = set()\n",
     ["test_data_accuracy.StandaloneOCRExcel.test_changed_original_gets_neither_new_picture_nor_old_values"]),
    ("단독 OCR 위치만 매칭", "modules/ocr/measurement_ocr_v2.py",
     "    follow_moved_layout(selected, columns)\n", "",
     ["test_data_accuracy.StandaloneOCRExcel.test_moved_lines_keep_their_order_or_ask"]),
    ("그룹 판독 누락", "modules/comparison/group_compare.py",
     "            if rk not in new:\n                new[rk] = cell\n            else:",
     "            if rk not in new:\n                new[rk] = cell\n            elif False:",
     ["test_data_accuracy.GroupReadingsAccounted"]),
    ("EDS 공통 상태 불일치", "suite/case_results.py",
     "item.get(\"presence\") in (\"both\", None)", "item.get(\"presence\") == \"common\"",
     ["test_data_accuracy.EDSColumnsAndReports.test_overview_takes_every_defect_and_slides_hold_every_row"]),
    ("소수점 선택과 다른 표기를 변환", "modules/statistics_tool/data_input.py",
     "            if wrong:\n                unclear.append(f\"{k}: 소수점을 ,로 골랐지만",
     "            if False:\n                unclear.append(f\"{k}: 소수점을 ,로 골랐지만",
     ["test_data_accuracy.StatisticsDecimals.test_mixed_marks_are_asked_not_averaged"]),
    ("중복 열 이름 뒤에 표시(단위 잃음)", "modules/statistics_tool/data_input.py",
     "    return f\"{name[:m.start()]} {tag}{name[m.start():]}\" if m else f\"{name} {tag}\"",
     "    return f\"{name} {tag}\"",
     ["test_data_accuracy.StatisticsDecimals.test_duplicate_heading_keeps_its_unit_and_workbook_numbers_stay"]),
    ("보정 제거", "modules/comparison/group_compare.py",
     "    correct(results)\n    return results, conclude(results, notes)",
     "    return results, conclude(results, notes)",
     ["test_judgement.ComparisonTool.test_headline_carries_everything_and_passes_lint",
      "test_comparison.GroupComparison.test_order_by_position_statistics_and_conclusion"]),
    ("Δ 무시", "suite/inference.py",
     "    if delta is None or not (delta > 0):\n        return NO_DELTA",
     "    if True:\n        return DIFFERENT if ci95 and not (ci95[0] <= 0 <= ci95[1]) else EQUIVALENT",
     ["test_judgement.Rules.test_estimate_interval_and_three_way_verdict",
      "test_judgement.AnalysisTool.test_two_groups_estimate_ci_delta_and_record"]),
    ("CI를 점추정으로 대체", "suite/inference.py",
     "    if out[\"ci95\"] is None:\n        return out\n    return finalize(out,",
     "    if out[\"ci95\"] is None:\n        return out\n    out[\"ci95\"] = out[\"ci90\"] = [out[\"effect\"], out[\"effect\"]]\n"
     "    return finalize(out,",
     ["test_judgement.Rules.test_estimate_interval_and_three_way_verdict",
      "test_judgement.Rules.test_small_samples_give_wide_intervals"]),
    ("비교 문구를 평균으로", "modules/comparison/group_compare.py",
     "    what = '중앙값' if r.get('estimate') == '중앙값 차이' else '평균'",
     "    what = '평균'",
     ["test_comparison.GroupComparison.test_verdict_is_kept_apart_from_the_observed_difference"]),
    ("유의하지 않음을 차이 없음으로", "modules/comparison/group_compare.py",
     "        headline, level = '판단 불가(표본 부족 또는 산포 큼) — ' + item(by['unclear'][0])",
     "        headline, level = '차이 없음 — ' + item(by['unclear'][0])",
     ["test_comparison.GroupComparison.test_verdict_is_kept_apart_from_the_observed_difference"]),
    ("16비트를 잘라서 변환", "modules/image/excel_image_organizer_final_ux.py",
     "    if image.mode not in HIGH_BIT_MODES:\n        return image,",
     "    if True:\n        return image,",
     ["test_data_accuracy.SixteenBitImages"]),
    ("산포 0 신뢰구간으로 판정", "suite/inference.py",
     "    if not (valid_ci(r.get(\"ci95\")) and valid_ci(r.get(\"ci90\"))):\n        if r.get(",
     "    if False:\n        if r.get(",
     ["test_judgement.Round2.test_paired_all_plus_one_is_not_equivalence_from_a_single_point",
      "test_judgement.Round2.test_html_rule_text_matches_the_rule_that_is_run"]),
    ("기준 이미지 변경 시 Δ 잃음", "modules/comparison/group_compare.py",
     "for k in [item.get('id'), *item.get('members', ())]",
     "for k in [item.get('id')]",
     ["test_judgement.Round2.test_user_delta_follows_the_measurement_when_the_reference_changes"]),
    ("보정 전 결과로 결론", "modules/comparison/group_compare.py",
     "        judge(r, family=len(tested), p_adj=p)",
     "        judge(r, family=1, p_adj=None)",
     ["test_judgement.ComparisonTool.test_correction_can_turn_a_raw_difference_into_inconclusive",
      "test_judgement.Round2.test_holm_numbers_and_every_saved_output_agree"]),
    ("독립성 미확정인데 CI 그림", "modules/statistics_tool/data_charts.py",
     "                    if c.get(\"independent\", True) and math.isfinite(h) and h > 0:",
     "                    if math.isfinite(h) and h > 0:",
     ["test_judgement.Round2.test_design_unconfirmed_gives_descriptive_statistics_only"]),
]


NOT_A_CATCH = ("ImportError", "ModuleNotFoundError", "SyntaxError", "IndentationError")


def run(tests, root):
    """The checks of the copy, with the copy's own root first on the import path (no PYTHONPATH from outside)."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env.update(PYTHONDONTWRITEBYTECODE="1", ANALYSIS_PRELAUNCH="0")
    proc = subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", "unittest", *tests], cwd=root / "checks",
                          env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    return proc.returncode, (proc.stdout + proc.stderr)


def probe(root):
    """Where the copy's checks import the product from: every module must be inside the copy."""
    code = ("import sys,json,pathlib;root=pathlib.Path.cwd().parent;"
            "sys.path[:0]=[str(root),str(root/'modules'/'comparison'),str(root/'modules'/'statistics_tool'),"
            "str(root/'modules'/'image'),str(root/'modules'/'ocr'),str(root/'tools'),str(root/'modules'/'metrology')];"
            "import suite.safe_output as a,suite.case_results as b,group_compare as c,data_input as d,"
            "excel_image_organizer_final_ux as e,measurement_ocr_v2 as f,build_windows as g;"
            "print(json.dumps([m.__file__ for m in (a,b,c,d,e,f,g)]))")
    proc = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", code], cwd=root / "checks",
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    import json
    files = json.loads(proc.stdout.strip().splitlines()[-1])
    outside = [f for f in files if not Path(f).resolve().is_relative_to(root.resolve())]
    return files, outside


def verdict(code, out):
    """'검출' only when a check itself failed (an assertion or an error inside the product); an import or syntax
    error of the copy means the check could not run, which is not a catch."""
    if code == 0:
        return "놓침"
    blocks = out.split("======================================================================")
    failed = [b for b in blocks if b.lstrip().startswith(("FAIL:", "ERROR:"))]
    if not failed or all(any(w in b for w in NOT_A_CATCH) for b in failed):
        return "실행 불가"
    return "검출"


def main():
    missed = 0
    with tempfile.TemporaryDirectory(prefix="mutations_") as t:
        copy = Path(t) / "suite_copy"
        shutil.copytree(BASE, copy, ignore=shutil.ignore_patterns(".git", "dist", "__pycache__", "runtime", "build"))
        print(f"MUTATION copy root · {copy}")
        print(f"MUTATION copy checks · {copy / 'checks'}")
        files, outside = probe(copy)
        print("MUTATION product modules · " + " · ".join(files))
        if outside:
            print("MUTATION 복사본 밖의 모듈을 읽음: " + ", ".join(outside))
            return 2
        tests = sorted({x for m in MUTATIONS for x in m[4]})
        code, out = run(tests, copy)
        print(f"MUTATION baseline (no change) · {'통과' if code == 0 else '실패'} · 검사 {len(tests)}개")
        if code != 0:
            print(out[-3000:])
            return 2
        for name, rel, old, new, checks in MUTATIONS:
            file = copy / rel
            text = file.read_text("utf-8")
            if text.count(old) != 1:
                print(f"MUTATION {name} · 넣을 자리를 찾지 못함 ({rel})")
                missed += 1
                continue
            file.write_text(text.replace(old, new), "utf-8")
            try:
                code, out = run(checks, copy)
            finally:
                file.write_text(text, "utf-8")
            result = verdict(code, out)
            missed += result != "검출"
            failed = [line for line in out.splitlines() if line.startswith(("FAIL:", "ERROR:"))]
            print(f"MUTATION {name} · {result} · " + ("; ".join(failed[:3]) or out.strip().splitlines()[-1]))
    print(f"MUTATIONS {len(MUTATIONS) - missed}/{len(MUTATIONS)} 검출")
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
