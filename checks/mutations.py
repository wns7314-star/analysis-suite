"""Do the data-accuracy checks catch the errors they are meant to catch?

Each mutation puts one known error back into a copy of the program (protection removed, values linked by file
name, confirmations keyed by order number T1/T2, EDS headers ignored, panels counted as independent, the last
PPT row dropped, 16-bit pictures clipped, moved dimension lines matched by place) and runs the checks written
for it: every one of them must fail.  The working tree itself is never changed.

    python checks/mutations.py            → one line per mutation, exit code 1 if a mutation went unnoticed
"""
from __future__ import annotations

import os
import json
import time
import re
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
    ("예제 경로를 이스케이프로", "SOURCE_FILES.txt",
     "modules/ocr/examples/정상불량_비교표_예제.json\n",
     "\"modules/ocr/examples/\\354\\240\\225\\354\\203\\201.json\"\n",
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
     ["test_data_accuracy.StandaloneOCRExcel.test_changed_original_gets_neither_new_picture_nor_old_values",
      "test_data_accuracy.ReadingStates.test_changed_original_has_one_state_in_every_sheet_and_does_not_block_units"]),
    ("단독 OCR 위치만 매칭", "modules/ocr/measurement_ocr_v2.py",
     "        plans, weak = place_by_group(unnamed, pool)\n",
     "        plans, weak = {d.group_key: Placement() for d in unnamed}, {}\n",
     ["test_data_accuracy.StandaloneOCRExcel.test_moved_lines_keep_their_order_or_ask"]),
    ("그룹 판독 누락 (칸을 못 찾은 판독 버림)", "modules/ocr/measurement_ocr_v2.py",
     "            if column is None:\n                column = ExportColumn(key=f\"E{len(extra_columns) + 1}\", display_order=0, x_norm=here[0],",
     "            if column is None:\n                continue\n                column = ExportColumn(key=f\"E{len(extra_columns) + 1}\", display_order=0, x_norm=here[0],",
     ["test_pc_bugfixes.ExcelColumns.test_a_new_point_still_opens_its_own_column"]),
    ("EDS 공통 상태 불일치", "suite/case_results.py",
     "item.get(\"presence\") in (\"both\", None)", "item.get(\"presence\") == \"common\"",
     ["test_data_accuracy.EDSColumnsAndReports.test_overview_takes_every_defect_and_slides_hold_every_row"]),
    ("16비트를 잘라서 변환", "modules/image/excel_image_organizer_final_ux.py",
     "    if image.mode not in HIGH_BIT_MODES:\n        return image,",
     "    if True:\n        return image,",
     ["test_data_accuracy.SixteenBitImages"]),
    ("근접 치수 순서 역전 (이동 보정 없이 가까운 칸)", "modules/ocr/measurement_ocr_v2.py",
     "                shifts.add((round(cx - ax, 6), round(cy - ay, 6)))",
     "                pass",
     ["test_data_accuracy.ReadingStates.test_near_dimensions_keep_their_order"]),
    ("정확한 이름 매칭 덮어쓰기", "modules/ocr/measurement_ocr_v2.py",
     "        unnamed = [d for d in detections if not point_name_key(d.point_name)]",
     "        unnamed = list(detections)",
     ["test_data_accuracy.ReadingStates.test_exact_names_win_over_a_position_shift",
      "test_data_accuracy.ReadingStates.test_names_reserved_first_and_unnamed_points_never_share_a_column"]),
    ("확인 상태 누락 (승인 전 판독을 값으로)", "suite/case_results.py",
     "            elif hit[0][\"state\"] != \"승인\":   # 3)",
     "            elif False:   # 3)",
     ["test_data_accuracy.ReadingStates.test_integrated_excel_and_slides_use_only_approved_readings",
      "test_pc_bugfixes.ExcelColumns.test_moved_readings_wait_for_a_check_in_the_case_report"]),
    ("ZIP 누락 (런타임·런처 확인 생략)", "tools/build_windows.py",
     "        for name in RUNTIME_REQUIRED:\n            data = read(name)",
     "        for name in ():\n            data = read(name)",
     ["test_packaging.FinalZip.test_whole_zip_passes_and_any_missing_piece_fails_by_name"]),
    ("템플릿 보정 생략 (템플릿 열은 위치 그대로)", "modules/ocr/measurement_ocr_v2.py",
     "        pool = [c for c in columns + extra_columns if not c.point_name and c.key not in used_keys]",
     "        pool = [c for c in extra_columns if not c.point_name and c.key not in used_keys]",
     ["test_data_accuracy.ReadingStates.test_near_dimensions_keep_their_order_with_an_unnamed_template"]),
    ("보고 시 원본 재검증 생략", "suite/case_results.py",
     "            verify_current(rows, image_inputs(project) if images is None else images)\n",
     "",
     ["test_data_accuracy.ReadingStates.test_original_replaced_after_saving_leaves_every_report"]),
    ("행 번호만으로 승인 복구", "suite/case_results.py",
     "            cands = [c for c in ident if c.get(\"row_id\") == row[\"row_id\"]]",
     "            cands = [c for c in ident if c[\"line\"] == row[\"line\"]]",
     ["test_data_accuracy.ReadingStates.test_reordered_rows_keep_their_own_originals"]),

    ("중복 이름 중 첫 점 승인", "modules/ocr/measurement_ocr_v2.py",
     "        if len(members) == 1:\n            unique.extend(members)\n            continue\n",
     "        unique.append(members[0])\n        members = members[1:]\n        if not members:\n            continue\n",
     ["test_data_accuracy.ReadingStates.test_a_name_used_twice_in_one_image_is_never_approved"]),
    ("편집값으로 다른 원본 후보 선택", "suite/case_results.py",
     '            cands = [c for c in ident if c.get("row_id") == row["row_id"]]\n        else:\n            if by_name[row["file"].casefold()] > 1:\n                demote("이전 형식 · 같은 파일명의 원본이 여럿이라 어느 것인지 모름 · 재확인")\n                continue\n            cands = [c for c in ident if c["name"].casefold() == row["file"].casefold()]\n        if len(cands) != 1:\n            demote("행을 원본 기록에 연결할 수 없음 (" + ("기록 없음" if not cands else "기록이 여럿") + ") · 재확인")\n            continue\n        c = cands[0]\n        if c["name"].casefold() != row["file"].casefold():\n            demote("행 ID의 원본과 파일명이 다름 · 재확인")\n            continue\n        row["source"] = dict(path=c["path"], sha256=c["sha256"], frame=c["frame"])\n        readings = [st for st in by_source.get(f"{c[\'path\']}|{c[\'sha256\']}", [])\n                    if not row.get("has_row_ids") or st.get("row_id") == row["row_id"]]',
     '            cands = [c for c in ident if c["name"].casefold() == row["file"].casefold() and all(any(st["header"] == h and st["value"] == v for st in by_source.get(c["path"] + "|" + c["sha256"], [])) for h, (v, _) in row["values"].items())]\n        else:\n            if by_name[row["file"].casefold()] > 1:\n                demote("이전 형식 · 같은 파일명의 원본이 여럿이라 어느 것인지 모름 · 재확인")\n                continue\n            cands = [c for c in ident if c["name"].casefold() == row["file"].casefold()]\n        if len(cands) != 1:\n            demote("행을 원본 기록에 연결할 수 없음 (" + ("기록 없음" if not cands else "기록이 여럿") + ") · 재확인")\n            continue\n        c = cands[0]\n        if c["name"].casefold() != row["file"].casefold():\n            demote("행 ID의 원본과 파일명이 다름 · 재확인")\n            continue\n        row["source"] = dict(path=c["path"], sha256=c["sha256"], frame=c["frame"])\n        readings = [st for st in by_source.get(f"{c[\'path\']}|{c[\'sha256\']}", [])\n                    if True]',
     ["test_data_accuracy.ReadingStates.test_a_row_is_identified_by_its_id_before_its_numbers"]),
    ("쉬운 설명이 판정 규칙과 어긋남", "suite/plain.py",
     "        why = (f\"차이의 예상 범위(95% CI)가 0을 포함하지 않고, 동등 판정용 범위(90% CI)가 {crit} 밖에 있기 때문입니다\"",
     "        why = (f\"차이의 예상 범위(95% CI)가 0을 벗어나고 {crit}보다 크며, 우연일 가능성(보정 p)이 낮기 때문입니다\"",
     ["test_pc_bugfixes.GuideWording.test_reading_guide_says_what_the_plain_reasons_say"]),
    ("겹쳐 비교 기본 선택이 처음 두 장", "modules/comparison/pair_panel.py",
     "        defect = next((i for i, s in enumerate(sides) if s == 'defect'), None)",
     "        defect = 1",
     ["test_ux_p0.PairDefaults.test_p0_1_roles_set_after_the_tool_opened",
      "test_ux_p0.PairDefaults.test_p0_1_roles_known_after_the_tool_opened_pick_n1_d1"]),
    ("장비 정보를 측정값으로 둠", "modules/ocr/measurement_ocr_v2.py",
     "        exclude_instrument_labels(result)\n",
     "",
     ["test_ux_p0.InstrumentLabels.test_p0_2_aperture_size_is_not_a_measurement"]),
    ("바깥에 저장한 결과를 안 읽음", "suite/case_results.py",
     "    for path, owner, _ in project.results():",
     "    for path, owner, _ in ():",
     ["test_ux_p0.ExternalResults.test_p0_3_result_saved_outside_counts"]),
    ("제자리 배정이 이동 배정과 겨루면 미배정 (보완 ①-1 (0,0) rival)", "modules/ocr/measurement_ocr_v2.py",
     "        rivals = [t for t in rivals if math.hypot(*t[2]) <= PLACE_TOLERANCE]",
     "        rivals = rivals",
     ["test_pc_bugfixes.ExcelColumns.test_unmoved_points_win_over_a_shifted_rival"]),
    ("주 시트에 열 미배정 값 열 없음 (보완 ①-1)", "modules/ocr/measurement_ocr_v2.py",
     "        extra = [UNASSIGNED] if any(unplaced_of) else []",
     "        extra = []",
     ["test_pc_bugfixes.ExcelColumns.test_main_sheet_shows_unassigned_values_in_the_same_row"]),
    ("열 배정 검토 시트 없음 (보완 ①-1)", "modules/ocr/measurement_ocr_v2.py",
     "        if extra:\n            # one line per reading left out of the columns",
     "        if False:\n            # one line per reading left out of the columns",
     ["test_pc_bugfixes.ExcelColumns.test_main_sheet_shows_unassigned_values_in_the_same_row"]),
    ("사용자가 고른 열을 다시 자동 배정 (보완 ①-1)", "modules/ocr/measurement_ocr_v2.py",
     "            if detection.user_column and detection.user_column != NEW_COLUMN:",
     "            if False:",
     ["test_pc_bugfixes.ExcelColumns.test_user_confirmed_column_is_kept"]),
    ("수정 창이 사용자 열을 기록하지 않음 (보완 ①-1)", "modules/ocr/display_measurement_automator_v2.py",
     "        detection.user_column = next((key for key, label in choices if label == chosen), \"\")",
     "        detection.user_column = \"\"",
     ["test_pc_bugfixes.ExcelColumns.test_user_confirmed_column_is_kept"]),
    ("이력에서 연 결과에 DB 기준 없음 (보완 ②)", "modules/eds/app_server.py",
     "   return dict(r,from_history=True,db_basis=basis,db_now=now,db_changed=changed)",
     "   return r",
     ["test_pc_bugfixes.HistoryOpens.test_history_says_which_db_and_reruns_on_the_current_one"]),
    ("지금 DB와 달라도 같다고 표시 (보완 ②)", "modules/eds/app_server.py",
     "   changed=not basis or (basis.get('db_version'),basis.get('refs_digest'))!=(now['db_version'],now['refs_digest'])",
     "   changed=False",
     ["test_pc_bugfixes.HistoryOpens.test_history_says_which_db_and_reruns_on_the_current_one"]),
    ("현재 DB로 다시 분석이 옛 사용자 기준으로 계산 (보완 ②)", "modules/eds/app_server.py",
     "   r=compare(old['project'],self.store.refs());r['rerun_of']=old['result_id'];r['db_basis']=self.db_basis()",
     "   r=compare(old['project'],[]);r['rerun_of']=old['result_id'];r['db_basis']=old.get('db_basis')",
     ["test_pc_bugfixes.HistoryOpens.test_history_says_which_db_and_reruns_on_the_current_one"]),
    ("검토 화면 Excel 열 폭이 좁음 (피클 UX)", "modules/ocr/display_measurement_automator_v2.py",
     '    return max(DETECTION_WIDTHS["excel"], font.measure(UNASSIGNED) + 30)', '    return 110',
     ["test_pc_bugfixes.ReviewUX.test_excel_column_is_wide_enough_for_its_longest_text"]),
    ("요약에 열 미배정 수 없음 (피클 UX)", "modules/ocr/display_measurement_automator_v2.py",
     '            f"확인 필요 {unresolved}개" + (f" (열 미배정 {unplaced}개)" if unplaced else "")',
     '            f"확인 필요 {unresolved}개" + ""',
     ["test_pc_bugfixes.ReviewUX.test_summary_and_image_list_count_unassigned_values"]),
    ("이미지 목록이 미배정을 정상으로 표시 (피클 UX)", "modules/ocr/display_measurement_automator_v2.py",
     '        return f"{UNASSIGNED[:-2]} {n}개" if n else result.status',
     '        return result.status',
     ["test_pc_bugfixes.ReviewUX.test_summary_and_image_list_count_unassigned_values"]),
    ("미배정만 있으면 저장 경고 없음 (피클 UX)", "modules/ocr/display_measurement_automator_v2.py",
     "        if unresolved or unplaced:\n            proceed = messagebox.askyesno(",
     "        if unresolved:\n            proceed = messagebox.askyesno(",
     ["test_pc_bugfixes.ReviewUX.test_saving_with_only_unassigned_values_asks_first"]),
    ("새 열로 보내기 선택지 없음 (피클 UX)", "modules/ocr/measurement_ocr_v2.py",
     "    same.append((NEW_COLUMN, NEW_COLUMN))", "    pass",
     ["test_pc_bugfixes.ReviewUX.test_a_value_can_be_sent_to_a_new_column"]),
    ("새 열로 보내기를 저장이 무시 (피클 UX)", "modules/ocr/measurement_ocr_v2.py",
     "            if detection.user_column == NEW_COLUMN:", "            if False:",
     ["test_pc_bugfixes.ReviewUX.test_a_value_can_be_sent_to_a_new_column"]),
    ("사용자 확정 열을 매번 다시 매기는 번호로 보관 (다츠 블로커 H1→H2)", "modules/ocr/measurement_ocr_v2.py",
     "    same = [(user_column_token(c), c.label) for c in columns",
     "    same = [(c.key, c.label) for c in columns",
     ["test_pc_bugfixes.ExcelColumns.test_a_confirmed_column_stays_with_its_meaning_when_another_image_is_left_out", "test_pc_bugfixes.ExcelColumns.test_user_confirmed_column_is_kept"]),
    ("이전 저장의 열 규칙 표시가 남음 (다츠 블로커 H1→H2)", "modules/ocr/measurement_ocr_v2.py",
     "            undo_export_marks(detection)   # every save decides afresh",
     "            pass   # every save decides afresh",
     ["test_pc_bugfixes.ExcelColumns.test_a_confirmed_column_stays_with_its_meaning_when_another_image_is_left_out"]),
    ("허브 첫 카드가 두 장 겹쳐 비교가 아님 (재편 1)", "suite/case_results.py",
     '    ("비교", "comparison"),\n    ("측정", "ocr"),',
     '    ("측정", "ocr"),\n    ("비교", "comparison"),',
     ["test_tool_restructure.MenuRestructure.test_hub_cards_and_menu"]),
    ("메뉴에서 뺀 도구가 다시 보임 (재편 1)", "suite/ui.py",
     "        for tool in sorted((t for t in self.tools if not t.hidden),key=lambda t:(order.get(t.id,99),t.order,t.title)):",
     "        for tool in sorted((t for t in self.tools),key=lambda t:(order.get(t.id,99),t.order,t.title)):",
     ["test_tool_restructure.MenuRestructure.test_hub_cards_and_menu"]),
    ("두 장 비교 역할 버튼을 다시 눌러도 안 풀림 (재편 1)", "modules/comparison/pair_panel.py",
     "        roles[key] = '' if self.roles[side] == role else role",
     "        roles[key] = role",
     ["test_tool_restructure.MenuRestructure.test_roles_are_set_on_the_two_image_screen"]),
    ("두 장 비교 화면에서 정한 역할을 안 씀 (재편 1)", "modules/comparison/pair_panel.py",
     "            out.append((mine[key] or None) if key in mine else known.get(key))",
     "            out.append(known.get(key))",
     ["test_tool_restructure.MenuRestructure.test_roles_are_set_on_the_two_image_screen"]),
    ("태그를 다시 눌러도 안 풀림 (재편 2)", "modules/ocr/display_measurement_automator_v2.py",
     '        result.tag = "" if result.tag == tag else tag',
     '        result.tag = tag',
     ["test_tool_restructure.ReviewScreenTags.test_one_click_tags_toggle_and_replace"]),
    ("여러 장 태그를 다시 눌러도 안 풀림 (재편 2)", "modules/ocr/display_measurement_automator_v2.py",
     "        clear = all(self.results[i].tag == tag for i in rows)",
     "        clear = False",
     ["test_tool_restructure.ReviewScreenTags.test_several_images_at_once"]),
    ("파일명 제안이 낱말 안의 글자도 잡음 (재편 2)", "modules/ocr/image_tags.py",
     'DEFECT: (re.compile(r"불량"), re.compile(r"(?<![a-z])(ng|defect)(?![a-z])", re.I)),',
     'DEFECT: (re.compile(r"불량"), re.compile(r"(ng|defect)", re.I)),',
     ["test_tool_restructure.TagRules.test_filename_suggestion_is_only_a_suggestion"]),
    ("같은 패널에 정상이 여럿이어도 짝지음 (재편 2)", "modules/ocr/image_tags.py",
     "            if len(g[NORMAL]) == 1 and len(g[DEFECT]) == 1}",
     "            if g[NORMAL] and g[DEFECT]}",
     ["test_tool_restructure.TagRules.test_counts_pairs_and_ambiguous_panels"]),
    ("짝이 애매한 패널 경고 없음 (재편 2)", "modules/ocr/image_tags.py",
     "            if len(g[tag]) > 1:",
     "            if len(g[tag]) > 2:",
     ["test_tool_restructure.TagRules.test_counts_pairs_and_ambiguous_panels", "test_tool_restructure.ReviewScreenTags.test_panel_numbers_pair_and_warn"]),
    ("숫자 아닌 패널 번호를 받음 (재편 2)", "modules/ocr/image_tags.py",
     "    if not text.isdigit() or int(text) < 1:",
     "    if False:",
     ["test_tool_restructure.TagRules.test_panel_numbers"]),
    ("태그 없는 Excel에도 구분·패널 열 (재편 2)", "modules/ocr/measurement_ocr_v2.py",
     'tag_cols = ["구분", "패널"] if any(getattr(r, "tag", "") or getattr(r, "panel", "") for r in selected) else []',
     'tag_cols = ["구분", "패널"]',
     ["test_tool_restructure.TagsSavedAndRestored.test_excel_has_tag_columns_and_untagged_excel_is_as_before"]),
    ("검토 완료에서 태그를 저장하지 않음 (재편 2)", "modules/ocr/display_measurement_automator_v2.py",
     "            image_tags.save_tags(self.output_dir, self.results)   # 다시 열면 복원",
     "            pass   # 다시 열면 복원",
     ["test_tool_restructure.TagsSavedAndRestored.test_reopened_tool_restores_tags_and_panels"]),
    ("바뀐 원본에 옛 태그를 붙임 (재편 2)", "modules/ocr/image_tags.py",
     '        if saved.get("sha256") and sha and saved["sha256"] != sha:',
     '        if False:',
     ["test_tool_restructure.TagsSavedAndRestored.test_reopened_tool_restores_tags_and_panels"]),
    ("두 장 비교 [비교 저장]이 윗줄 맨 뒤에 놓임 (재편 2 · N1)", "modules/comparison/pair_panel.py",
     "        self.save_button.pack(side='right')\n        for side, title in",
     "        top.after_idle(lambda: self.save_button.pack(side='right'))\n        for side, title in",
     ["test_tool_restructure.PairScreenTidy.test_n1_save_button_stays_whole_when_roles_are_not_known"]),
    ("두 장 비교 역할 버튼이 글자처럼 보임 (재편 2 · N2)", "modules/comparison/pair_panel.py",
     "                ttk.Checkbutton(top, text=word, variable=var,\n",
     "                ttk.Checkbutton(top, text=word, variable=var, style='Toolbutton',\n",
     ["test_tool_restructure.PairScreenTidy.test_n2_role_buttons_look_like_buttons"]),
    ("비교표가 확인 필요 값도 평균에 넣음 (재편 3)", "modules/ocr/tag_compare.py",
     "                if d.review_required or d.numeric_value is None:",
     "                if d.numeric_value is None:",
     ["test_tool_restructure.ComparisonTable.test_values_to_check_are_left_out_and_counted"]),
    ("단위가 섞여도 상세 표에 평균 (재편 3 · 다츠)", "modules/ocr/tag_compare.py",
     "        return self.normal.mean if self.units_ok else None",
     "        return self.normal.mean",
     ["test_tool_restructure.ComparisonTable.test_mixed_units_are_not_averaged",
      "test_tool_restructure.ComparisonScreen.test_mixed_units_show_no_number_in_the_table"]),
    ("상세 표가 펼친 채 시작 (재편 3 · 뮤즈 60번)", "modules/ocr/compare_view.py",
     "        self._open = False          #",
     "        self._open = True          #",
     ["test_tool_restructure.ComparisonScreen.test_details_start_folded"]),
    ("비교표 차이가 정상 − 불량 (재편 3)", "modules/ocr/tag_compare.py",
     "        return self.defect.mean - self.normal.mean",
     "        return self.normal.mean - self.defect.mean",
     ["test_tool_restructure.ComparisonTable.test_two_normals_one_defect_match_the_hand_calculation"]),
    ("비교표 변화율이 불량 평균 기준 (재편 3)", "modules/ocr/tag_compare.py",
     "        return d / self.normal.mean * 100",
     "        return d / self.defect.mean * 100",
     ["test_tool_restructure.ComparisonTable.test_two_normals_one_defect_match_the_hand_calculation"]),
    ("표본 적음 배지 없음 (재편 3)", "modules/ocr/tag_compare.py",
     "SMALL = 3            #",
     "SMALL = 1            #",
     ["test_tool_restructure.ComparisonTable.test_two_normals_one_defect_match_the_hand_calculation"]),
    ("태그 없는 이미지가 비교표에 들어감 (재편 3)", "modules/ocr/tag_compare.py",
     "item.defect if r.tag == image_tags.DEFECT else None",
     "item.defect",
     ["test_tool_restructure.ComparisonTable.test_two_normals_one_defect_match_the_hand_calculation"]),
    ("같은 패널 쌍 차이가 정상 − 불량 (재편 3)", "modules/ocr/tag_compare.py",
     'item.pair_values.append(values["defect"][di] - values["normal"][ni])',
     'item.pair_values.append(values["normal"][ni] - values["defect"][di])',
     ["test_tool_restructure.ComparisonTable.test_same_panel_pairs_get_their_own_line"]),
    ("상자가 맞닿아도 뚜렷하다고 함 (재편 3)", "modules/ocr/tag_compare.py",
     "        if d1 > n3 or n1 > d3:",
     "        if d1 >= n3 or n1 >= d3:",
     ["test_tool_restructure.ComparisonTable.test_spread_in_plain_words"]),
    ("결과 화면 순서가 표 먼저 (재편 3)", "modules/ocr/compare_view.py",
     "            self._build_pictures()\n            self._build_table()",
     "            self._build_table()\n            self._build_pictures()",
     ["test_tool_restructure.ComparisonScreen.test_order_numbers_plot_images_and_badges"]),
    ("검토 목록 가로 스크롤 없음 (재편 3 · V1)", "modules/ocr/display_measurement_automator_v2.py",
     '        self.image_xscroll.grid(row=1, column=0, sticky="ew")',
     '        pass',
     ["test_tool_restructure.ReviewListFits.test_v1_file_name_is_seen"]),
    ("검토 안내문이 목록보다 넓게 줄바꿈 (재편 3 · V3)", "modules/ocr/display_measurement_automator_v2.py",
     "            width = max(120, event.width - 8)",
     "            width = max(120, event.width + 200)",
     ["test_tool_restructure.ReviewListFits.test_v3_help_text_wraps_inside_the_list"]),
    ("다시 열 때 기준을 반올림 (재편 4 · 다츠)", "modules/ocr/compare_view.py",
     "                self.value.set(tag_compare.exact(saved.tol))",
     "                self.value.set(tag_compare.num(saved.tol))",
     ["test_tool_restructure.CriteriaScreen.test_reopened_criterion_keeps_its_exact_value"]),
    ("값이 0장이어도 규격 판정 (재편 4 · 다츠)", "modules/ocr/tag_compare.py",
     "    if not item.normal.values and not item.defect.values:\n",
     "    if False:\n",
     ["test_tool_restructure.CriteriaJudgement.test_no_usable_value_no_judgement",
      "test_tool_restructure.CriteriaScreen.test_no_usable_value_on_screen"]),
    ("Excel 비교표 변화율을 화면과 다른 자리수로 (재편 5)", "modules/ocr/tag_compare.py",
     "item.defect.n, fixed(signed(item.diff)), None if item.pct is None else round(item.pct, 1),",
     "item.defect.n, fixed(signed(item.diff)), None if item.pct is None else item.pct,",
     ["test_tool_restructure.ComparisonExcel.test_numbers_are_fixed_values_not_formulas"]),
    ("Excel 비교표 쌍 줄 차이를 비움 (재편 5)", "modules/ocr/tag_compare.py",
     "            return [PAIR_LABEL, item.unit, None, None, None, None, fixed(signed(item.pair_diff)), None,",
     "            return [PAIR_LABEL, item.unit, None, None, None, None, None, None,",
     ["test_tool_restructure.ComparisonExcel.test_numbers_are_fixed_values_not_formulas",
      "test_tool_restructure.ComparisonExcel.test_sheet_equals_the_screen"]),
    ("Excel 비교표가 막대그래프 아닌 선그래프 (재편 5)", "modules/ocr/tag_compare.py",
     '    chart = workbook.add_chart({"type": "column"})',
     '    chart = workbook.add_chart({"type": "line"})',
     ["test_tool_restructure.ComparisonExcel.test_sheet_after_measurements_with_a_bar_chart"]),
    ("Excel 비교표 시트에 주의 배지 없음 (재편 5)", "modules/ocr/tag_compare.py",
     "            sheet.write_string(r, 0, text, warn)",
     "            pass",
     ["test_tool_restructure.ComparisonExcel.test_sheet_equals_the_screen"]),
    ("한쪽 태그만 있어도 비교표 시트 (재편 5)", "modules/ocr/measurement_ocr_v2.py",
     "        if not comparison.ready:              # 한쪽 태그만: 비교표 없음 (태그 없는 Excel과 같음)\n            comparison = None",
     "        if not comparison.ready:              # 한쪽 태그만: 비교표 없음 (태그 없는 Excel과 같음)\n            pass",
     ["test_tool_restructure.ComparisonExcel.test_untagged_or_one_sided_excel_is_as_before"]),
    ("비교표기록의 제외 개수가 한쪽만 (재편 5)", "modules/ocr/tag_compare.py",
     '            "excluded": item.normal.excluded + item.defect.excluded,',
     '            "excluded": item.normal.excluded,',
     ["test_tool_restructure.ComparisonRecord.test_record_next_to_the_excel"]),
    ("Excel 저장이 이 PC 기준을 쓰지 않음 (재편 5)", "modules/ocr/display_measurement_automator_v2.py",
     "                criteria=CriteriaStore(default_criteria_file()),",
     "                criteria=None,",
     ["test_tool_restructure.ComparisonRecord.test_the_tool_saves_with_this_pcs_criteria_and_reports_both_files"]),
    ("비교표기록을 허브 결과에 등록하지 않음 (재편 5)", "modules/ocr/display_measurement_automator_v2.py",
     "                self.on_export(summary.comparison_record)",
     "                pass",
     ["test_tool_restructure.ComparisonRecord.test_the_tool_saves_with_this_pcs_criteria_and_reports_both_files"]),
    ("허브가 비교표 기록을 늘 대표로 (재편 5)", "suite/case_results.py",
     '    if newest and newest[1] == "table":',
     "    if tables:",
     ["test_tool_restructure.HubComparisonTable.test_newer_group_leads_and_the_table_is_secondary"]),
    ("허브가 구 여러장 비교를 보조로 적지 않음 (재편 5)", "suite/case_results.py",
     '        summary = tables[-1]["headline"] + (f" · 보조(이전 여러장 비교): {group_line()}" if groups else "")',
     '        summary = tables[-1]["headline"]',
     ["test_tool_restructure.HubComparisonTable.test_newer_table_leads_and_the_old_group_is_secondary"]),
    ("비교표 없이 덮어써도 옛 기록이 현재 결론 (재편 5 · 다츠)", "modules/ocr/measurement_ocr_v2.py",
     "        tc.retire_record(destination)      # 이 Excel의 옛 비교표기록은 남기되 지금 결론이 아님으로",
     "        pass",
     ["test_tool_restructure.RecordFollowsTheExcel.test_overwrite_without_a_table_retires_the_old_record"]),
    ("허브가 ‘지난 기록’ 표시를 무시 (재편 5 · 다츠)", "suite/case_results.py",
     'and data["headline"] and data.get("current", True) is not False and _table_excel_unchanged(data):',
     'and data["headline"] and _table_excel_unchanged(data):',
     ["test_tool_restructure.RecordFollowsTheExcel.test_retired_record_stays_retired_when_the_excel_is_gone"]),
    ("허브가 바뀐 Excel의 기록도 믿음 (재편 5 · 다츠)", "suite/case_results.py",
     "        return file_sha256(excel) == sha",
     "        return True",
     ["test_tool_restructure.RecordFollowsTheExcel.test_excel_changed_elsewhere_is_not_believed"]),
    ("기록에 Excel SHA-256을 남기지 않음 (재편 5 · 다츠)", "modules/ocr/measurement_ocr_v2.py",
     '        data["excel_sha256"] = sha256\n',
     "",
     ["test_tool_restructure.RecordFollowsTheExcel.test_excel_changed_elsewhere_is_not_believed"]),
    ('1페이지 요약 결론에 기준 초과 강조 없음 (재편 6)', 'modules/ocr/one_page.py',
     '            lines.append(f\'<li class="over"><b>기준 초과</b> {e(item.get("conclusion", ""))}</li>\')',
     '            lines.append(f\'<li class="plain">{e(item.get("conclusion", ""))}</li>\')',
     ['test_tool_restructure.OnePageSummary.test_over_items_stand_out']),
    ('1페이지 요약 표에 기준 초과 줄 강조 없음 (재편 6)', 'modules/ocr/one_page.py',
     '    body = "".join(f\'<tr class="{level}">\'',
     '    body = "".join(f\'<tr class="plain">\'',
     ['test_tool_restructure.OnePageSummary.test_over_items_stand_out']),
    ('1페이지 요약이 겹쳐 비교 캡처를 쓰지 않음 (재편 6)', 'modules/ocr/one_page.py',
     '    if capture:\n',
     '    if False:\n',
     ['test_tool_restructure.OnePageSummary.test_overlay_capture_replaces_the_pair_and_eds_line']),
    ('1페이지 요약에 EDS 한 줄 없음 (재편 6)', 'modules/ocr/one_page.py',
     '    if eds:\n',
     '    if False:\n',
     ['test_tool_restructure.OnePageSummary.test_overlay_capture_replaces_the_pair_and_eds_line']),
    ('1페이지 요약 이미지를 줄이지 않음 (재편 6)', 'modules/ocr/one_page.py',
     '        image.thumbnail((PICTURE_MAX, PICTURE_MAX))\n',
     '',
     ['test_tool_restructure.OnePageSummary.test_big_pictures_are_made_small']),
    ('1페이지 요약 제목을 그대로 HTML에 (재편 6)', 'modules/ocr/one_page.py',
     '<header><h1>{e(title)}</h1>',
     '<header><h1>{title}</h1>',
     ['test_tool_restructure.OnePageSummary.test_text_is_escaped']),
    ('1페이지 요약이 화면 기준을 쓰지 않음 (재편 6)', 'modules/ocr/compare_view.py',
     'lambda item: rows[item.label].current if item.label in rows else None)',
     'lambda item: None)',
     ['test_tool_restructure.OnePageSummary.test_numbers_equal_the_screen']),
    ('태그 없어도 1페이지 요약 버튼 켜짐 (재편 6)', 'modules/ocr/compare_view.py',
     'state="normal" if self.result.ready and on_summary else "disabled")',
     'state="normal")',
     ['test_tool_restructure.OnePageButton.test_button_on_the_comparison_screen']),
    ('도구 요약에 분석 건의 캡처·EDS를 넣지 않음 (재편 6)', 'modules/ocr/display_measurement_automator_v2.py',
     '                capture, eds = case_results.one_page_extras(Project(self.project_dir))',
     '                pass',
     ['test_tool_restructure.OnePageButton.test_the_tool_saves_opens_and_registers_it']),
    ('도구 요약을 허브 결과에 등록하지 않음 (재편 6)', 'modules/ocr/display_measurement_automator_v2.py',
     '        if self.on_export:\n            self.on_export(path)\n        self.status_var.set(f"1페이지 요약 저장',
     '        if False:\n            self.on_export(path)\n        self.status_var.set(f"1페이지 요약 저장',
     ['test_tool_restructure.OnePageButton.test_the_tool_saves_opens_and_registers_it']),
    ('통합보고서 Excel에 비교표 시트 없음 (재편 6)', 'suite/case_results.py',
     '            tables = table_records(project)\n            if tables:',
     '            tables = table_records(project)\n            if False:',
     ['test_tool_restructure.ReportTableSection.test_excel_report_has_the_table']),
    ('통합보고서 PPT에 비교표 슬라이드 없음 (재편 6)', 'suite/case_pptx.py',
     '    tables = cr.table_records(project)\n    if tables:',
     '    tables = cr.table_records(project)\n    if False:',
     ['test_tool_restructure.ReportTableSection.test_pptx_has_the_table']),
    ('민감도 방향이 거꾸로 (재편 7)', 'modules/comparison/pair_compare.py',
     '    return (100 - float(sensitivity)) * 2.55',
     '    return float(sensitivity) * 2.55',
     ['test_tool_restructure.RegionRules.test_sensitivity_moves_the_area']),
    ('윤곽 대신 영역 전체를 칠함 (재편 7)', 'modules/comparison/pair_compare.py',
     '    cv2.drawContours(out, contours, -1, 255, width)',
     '    cv2.drawContours(out, contours, -1, 255, -1)',
     ['test_tool_restructure.RegionRules.test_outline_is_the_edge_not_the_inside']),
    ('면적률이 정렬을 무시 (재편 7)', 'modules/comparison/pair_compare.py',
     '    aligned, mask = warp_b(a, b, ratio, offset)\n    threshold = sensitivity_threshold(sensitivity)',
     '    aligned, mask = warp_b(a, b, ratio, (0.0, 0.0))\n    threshold = sensitivity_threshold(sensitivity)',
     ['test_tool_restructure.RegionRules.test_alignment_changes_the_area']),
    ('주의 문구가 다름 (재편 7)', 'modules/comparison/pair_compare.py',
     "ALIGN_CAUTION = '정렬 상태에 따라 면적률이 달라질 수 있습니다'",
     "ALIGN_CAUTION = '면적률 참고'",
     ['test_tool_restructure.RegionRules.test_words']),
    ('화면에 윤곽을 그리지 않음 (재편 7)', 'modules/comparison/pair_panel.py',
     '            view.show(self.draw_region(picture, size, g))',
     '            view.show(picture)',
     ['test_tool_restructure.RegionScreen.test_off_by_default_then_toggle_shows_outline_and_area']),
    ('위치를 옮겨도 면적률을 다시 계산하지 않음 (재편 7)', 'modules/comparison/pair_panel.py',
     '        self.changed = None\n        self.region_data = None\n        self.refresh()',
     '        self.changed = None\n        self.refresh()',
     ['test_tool_restructure.RegionScreen.test_sensitivity_and_moving_follow']),
    ('민감도를 바꿔도 다시 계산하지 않음 (재편 7)', 'modules/comparison/pair_panel.py',
     '    def sensitivity_changed(self):\n        self.region_data = None',
     '    def sensitivity_changed(self):\n        pass',
     ['test_tool_restructure.RegionScreen.test_sensitivity_and_moving_follow']),
    ('영역 표시를 꺼도 캡처 버튼 켜짐 (재편 7)', 'modules/comparison/pair_panel.py',
     "        self.capture_button.configure(state='normal' if r else 'disabled')",
     "        self.capture_button.configure(state='normal')",
     ['test_tool_restructure.RegionScreen.test_off_by_default_then_toggle_shows_outline_and_area']),
    ('1페이지 요약이 캡처를 쓰지 않음 (재편 7)', 'suite/case_results.py',
     '    overlays = overlay_records(project) if capture is None else []',
     '    capture = None\n    overlays = overlay_records(project)',
     ['test_tool_restructure.RegionScreen.test_capture_wins_over_an_older_side_by_side']),
    ('1페이지 쌍 줄에 무엇인지 안 적음 (재편 7 · 피클)', 'modules/ocr/one_page.py',
     'rows.append(("pair", [f"{PAIR_LABEL} · 차이 평균 · {item[\'pairs\']}쌍", "", "",',
     'rows.append(("pair", [PAIR_LABEL, "", "",',
     ['test_tool_restructure.OnePageMemos.test_1_pair_row_says_what_it_is']),
    ('1페이지 배지와 결론이 붙음 (재편 7 · 피클)', 'modules/ocr/one_page.py',
     '<b>기준 초과</b> {e(',
     '<b>기준 초과</b>{e(',
     ['test_tool_restructure.OnePageMemos.test_2_badge_and_text_are_apart']),
    ('1페이지 항목 수 상한 없음 (재편 7 · 피클)', 'modules/ocr/one_page.py',
     '    return [i for i in items if id(i) in keep]',
     '    return items',
     ['test_tool_restructure.OnePageMemos.test_3_many_items_stay_on_one_page']),
    ('1페이지에서 기준 초과 항목이 잘림 (재편 7 · 피클)', 'modules/ocr/one_page.py',
     '    keep = set(map(id, (over + [i for i in items if i not in over])[:limit]))',
     '    keep = set(map(id, items[:limit]))',
     ['test_tool_restructure.OnePageMemos.test_3_over_items_come_first_when_cut']),
    ('역순 역할이면 캡션에 정상·불량 빠짐 (재편 7 · 피클)', 'suite/case_results.py',
     '            capture = (f"{roles[\'title\']} · {roles[\'a_label\']} {(rec.get(\'a\') or {}).get(\'file\', \'\')} / "\n                       f"{roles[\'b_label\']} {(rec.get(\'b\') or {}).get(\'file\', \'\')}", picture)',
     '            capture = (f"{roles[\'title\']} · {(rec.get(\'a\') or {}).get(\'file\', \'\')} / "\n                       f"{(rec.get(\'b\') or {}).get(\'file\', \'\')}", picture)',
     ['test_tool_restructure.OnePageMemos.test_4_reversed_roles_keep_the_words']),
    ('겹치지 않은 검은 바탕이 차이로 번짐 (재편 7 · Dot)', 'modules/comparison/pair_compare.py',
     '    raw = np.abs(ga - gb).astype(np.float32) * weight',
     '    raw = np.abs(ga - gb).astype(np.float32)',
     ['test_tool_restructure.RegionEdge.test_same_picture_moved_is_zero']),
    ("허용 차이 판정이 거꾸로 (재편 4)", "modules/ocr/tag_compare.py",
     "        if size <= criterion.tol * (1 + 1e-9):",
     "        if size >= criterion.tol * (1 + 1e-9):",
     ["test_tool_restructure.CriteriaJudgement.test_tolerance"]),
    ("기준 초과량에 방향이 없음 (재편 4)", "modules/ocr/tag_compare.py",
     "        excess = (size - criterion.tol) * (1 if item.diff > 0 else -1)",
     "        excess = size - criterion.tol",
     ["test_tool_restructure.CriteriaJudgement.test_tolerance"]),
    ("규격 밖 이미지 대신 안쪽 이미지를 NG로 (재편 4)", "modules/ocr/tag_compare.py",
     "        ng_rows += ng",
     "        ng_rows += ok",
     ["test_tool_restructure.CriteriaJudgement.test_spec_range"]),
    ("단위가 섞여도 판정 (재편 4)", "modules/ocr/tag_compare.py",
     '    if not item.units_ok:\n        return Judgement("none", "단위가 섞여 판정하지 않았습니다", NONE_COLOR)',
     '    pass',
     ["test_tool_restructure.CriteriaJudgement.test_mixed_units_are_not_judged"]),
    ("0 이하 허용 차이를 받음 (재편 4)", "modules/ocr/tag_compare.py",
     "        if value <= 0:",
     "        if value < -1e9:",
     ["test_tool_restructure.CriteriaJudgement.test_what_the_user_types"]),
    ("하한이 상한보다 커도 받음 (재편 4)", "modules/ocr/tag_compare.py",
     "    if low is not None and high is not None and low > high:",
     "    if False:",
     ["test_tool_restructure.CriteriaJudgement.test_what_the_user_types"]),
    ("지난 기준을 단위 없이 기억 (재편 4)", "modules/ocr/tag_compare.py",
     '        return f"{label}|{unit}"',
     '        return f"{label}"',
     ["test_tool_restructure.CriteriaMemory.test_saved_by_item_name_and_unit"]),
    ("지운 기준이 다음에 다시 나옴 (재편 4)", "modules/ocr/tag_compare.py",
     "            self.data.pop(key, None)",
     "            pass",
     ["test_tool_restructure.CriteriaMemory.test_saved_by_item_name_and_unit"]),
    ("고친 기준에도 ‘지난번 기준’ 표시 (재편 4)", "modules/ocr/compare_view.py",
     "            self._recalled = None                      # changed by the user",
     "            pass                      # changed by the user",
     ["test_tool_restructure.CriteriaScreen.test_last_criterion_comes_back_marked"]),
    ("기준을 바꿔도 다시 계산하지 않음 (재편 4)", "modules/ocr/compare_view.py",
     '            var.trace_add("write", lambda *_a: self.apply())',
     '            pass',
     ["test_tool_restructure.CriteriaScreen.test_typing_a_criterion_judges_at_once"]),
    ("넣은 기준을 기억하지 않음 (재편 4)", "modules/ocr/compare_view.py",
     "                self.view.store.set(self.item.label, self.item.unit, crit)",
     "                pass",
     ["test_tool_restructure.CriteriaScreen.test_last_criterion_comes_back_marked"]),
    ("겹쳐 비교가 처음 고른 두 장을 고정", "modules/comparison/pair_panel.py",
     "        if len(self.files) >= 2:\n            self.auto_choose(sides)",
     "        if len(self.files) >= 2 and self.a is None and self.b is None:\n            self.auto_choose(sides)",
     ["test_ux_p0.PairDefaults.test_p0_1_roles_set_after_the_tool_opened",
      "test_ux_p0.PairDefaults.test_p0_1_roles_known_after_the_tool_opened_pick_n1_d1"]),
    ("장비 정보를 OCR 상자 전체로 판정", "modules/ocr/measurement_ocr_v2.py",
     "        vote = instrument_vote(item)",
     "        vote = 'yes' if INSTRUMENT_LABEL.search(' '.join([item.raw_text] + [a.text for a in item.alternatives])) else 'no'",
     ["test_ux_p0.InstrumentLabels.test_p0_2_each_number_by_its_own_label"]),
    ("측정 후 역할 지정 시 묻지 않고 교체", "modules/comparison/pair_panel.py",
     "        if self.work_started() and None not in (index['a'], index['b']):",
     "        if False:",
     ["test_ux_p0.PairDefaults.test_p0_1_measured_first_then_roles_asks_before_replacing"]),
    ("사용자 선택도 자동 선택으로 취급", "modules/comparison/pair_panel.py",
     "        auto = {side: self.owner[side] == 'auto' for side in 'ab'}",
     "        auto = {side: True for side in 'ab'}",
     ["test_ux_p0.PairDefaults.test_p0_1_two_normals_are_never_a_defect_comparison"]),
    ("역할과 무관하게 ‘불량 B − 정상 A’", "modules/comparison/pair_compare.py",
     "    confirmed = a == 'normal' and b == 'defect'",
     "    confirmed = True",
     ["test_ux_p0.PairDefaults.test_p0_1_two_normals_are_never_a_defect_comparison",
      "test_ux_p0.PairDefaults.test_p0_1_partial_or_no_roles_are_not_shown_as_confirmed"]),
    ("숫자를 원문에서 find()로 다시 찾아 라벨 판정", "modules/ocr/measurement_ocr_v2.py",
     '    if item.label:\n        return "yes" if instrument_name(item.label) else "no"\n',
     '    head = item.raw_text[:max(item.raw_text.find(item.value_text), 0)]\n    return "yes" if INSTRUMENT_LABEL.search(head) else "no"\n',
     ["test_ux_p0.InstrumentLabels.test_p0_2_each_number_by_its_own_label"]),
    ("같은 상자의 값·단위만 같으면 한 판독으로 합침", "modules/ocr/measurement_ocr_v2.py",
     "                        == (attempt.value_text, attempt.unit) and same_item(detection, attempt, box) is True)",
     "                        == (attempt.value_text, attempt.unit))",
     ["test_ux_p0.InstrumentLabels.test_p0_2b_same_value_is_not_the_same_item",
      "test_ux_p0.InstrumentLabels.test_p0_2b_unknown_identity_is_kept_for_review"]),
    ("같은 항목인지 모르면 검토 없이 새 값으로 포함", "modules/ocr/measurement_ocr_v2.py",
     "        if unsure:\n            item.included = False\n",
     "        if False:\n            item.included = False\n",
     ["test_ux_p0.InstrumentLabels.test_p0_2b_unknown_identity_is_kept_for_review"]),
    ("뒷자리만 같으면 이웃 재판독을 같은 항목으로", "modules/ocr/measurement_ocr_v2.py",
     "    if box is not None:\n        # where the number itself sits",
     "    if box is not None and leading_digits_differ(detection.value_text, detection.unit, attempt.value_text, attempt.unit):\n        return True\n    if box is not None:\n        # where the number itself sits",
     ["test_ux_p0.InstrumentLabels.test_p0_2c_neighbour_value_never_moves_over",
      "test_ux_p0.InstrumentLabels.test_p0_2b_unknown_identity_is_kept_for_review"]),
    ("숫자 위치를 보지 않고 라벨만으로 판단", "modules/ocr/measurement_ocr_v2.py",
     "        if mine_span and their_span:\n",
     "        if False:\n",
     ["test_ux_p0.InstrumentLabels.test_p0_2b_unknown_identity_is_kept_for_review"]),
    ("근거 없는 재판독을 측정점에 붙임", "modules/ocr/measurement_ocr_v2.py",
     "                        and same_item(detection, attempt, box) is True\n",
     "                        and same_item(detection, attempt, box) is not False\n",
     ["test_ux_p0.InstrumentLabels.test_p0_2b_unknown_identity_is_kept_for_review"]),
    ("OCR 값 열을 파일명 뒤에서만 읽음", "suite/case_results.py",
     "        value_cols = [i for i, name in enumerate(names) if name not in OCR_META and VALUE_HEADER.match(name)]",
     "        value_cols = [i for i, name in enumerate(names) if i > file_col and name not in OCR_TAIL and VALUE_HEADER.match(name)]",
     ["test_ux_p0.OcrTableLayouts.test_b1_value_columns_before_and_after_the_file_name"]),
    ("가장 최신 여러 장 비교 기록이 대표", "suite/case_results.py",
     "    return (confirmed or groups)[-1] if groups else None",
     "    return groups[-1] if groups else None",
     ["test_tool_restructure.CleanupStage8.test_old_many_image_records_keep_the_confirmed_one_as_the_headline"]),
    ("근거 약한 열 배정을 값 칸에 씀", "modules/ocr/measurement_ocr_v2.py",
     "            if detection.detection_id in weak:\n",
     "            if False:\n",
     ["test_pc_bugfixes.ExcelColumns.test_t1_heights_never_slide_to_new_columns"]),
    ("검토 화면 Excel 열에 미배정 표시 없음", "modules/ocr/measurement_ocr_v2.py",
     "            else:\n                out[(i, j)] = UNASSIGNED\n",
     "            else:\n                out[(i, j)] = \"\"\n",
     ["test_pc_bugfixes.ExcelColumns.test_review_screen_shows_the_excel_column"]),
    ("소수점 흔적 판독을 버림", "modules/ocr/measurement_ocr_v2.py",
     "        if split and re.fullmatch(r\"\\d+\", match.group(\"value\")):",
     "        if False and split:",
     ["test_pc_bugfixes.DecimalPoint.test_split_digits_are_kept_as_read_with_their_trace"]),
    ("구분자만 다른 판독을 묻지 않음", "modules/ocr/measurement_ocr_v2.py",
     "        if others:\n            d.review_required = True\n",
     "        if False:\n            d.review_required = True\n",
     ["test_pc_bugfixes.DecimalPoint.test_per_image_checks_ask_and_never_correct"]),
    ("자릿수 일관성 검사 없음", "modules/ocr/measurement_ocr_v2.py",
     "            if (id(d) not in point_seen and not decimal_places(d.value_text) and len(whole) >= 3\n",
     "            if (False\n",
     ["test_pc_bugfixes.DecimalPoint.test_per_image_checks_ask_and_never_correct"]),
    ("EDS 보고서를 고른 폴더가 아닌 곳에 저장", "modules/eds/app_server.py",
     "  folder=self.export_folder();folder.mkdir(parents=True,exist_ok=True)",
     "  folder=default_export_folder();folder.mkdir(parents=True,exist_ok=True)",
     ["test_pc_bugfixes.SaveWhere.test_report_is_saved_where_the_user_chose_and_the_full_path_is_shown"]),
    ("EDS 아무 폴더나 열기", "modules/eds/app_server.py",
     "   if not str(p.get('path') or '') or str(folder.resolve()) not in known: raise",
     "   if False: raise",
     ["test_pc_bugfixes.SaveWhere.test_open_folder_only_for_a_folder_this_tool_saved_to"]),
    ("EDS 비교 결과 자동 이력 없음", "modules/eds/app_server.py",
     "   r['history_state']='미검증';self.store.save_comparison(r)   # every comparison is kept",
     "   r['history_state']='미검증'   # every comparison is kept",
     ["test_pc_bugfixes.HistoryOpens.test_each_comparison_is_kept_unverified_until_saved_as_confirmed"]),
    ("결론 읽는 법이 95% CI 조건을 빠뜨림", "suite/plain.py",
     "    f\"{DIFFERENT}: 차이의 95% CI가 0을 포함하지 않고 90% CI가 ±Δ 밖 (여러 비교면 보정 p도 0.05 미만) · \"",
     "    f\"{DIFFERENT}: 차이의 90% CI가 ±Δ 밖 · \"",
     ["test_pc_bugfixes.GuideWording.test_reading_guide_says_what_the_plain_reasons_say"]),
    # 단계 8: 측정 데이터 분석·여러 장 비교 엔진 정리 — 옛 기록은 읽기 전용으로 계속 보임
    ("측정 데이터 분석이 결론 순서에 다시 들어감 (재편 8)", "suite/case_results.py",
     'CONCLUSION_ORDER = ["comparison", "eds", "metrology", "ocr", "image"]',
     'CONCLUSION_ORDER = ["comparison", "eds", "statistics_tool", "metrology", "ocr", "image"]',
     ["test_tool_restructure.CleanupStage8.test_no_statistics_tool_in_the_menu_or_the_conclusions"]),
    ("옛 측정 데이터 분석 기록이 요약에서 사라짐 (재편 8)", "suite/case_results.py",
     'f"이전 측정 데이터 분석 기록 있음 ({len(didov)}건)" if didov else ""',
     '""',
     ["test_tool_restructure.CleanupStage8.test_old_statistics_record_is_read_only",
      "test_tool_restructure.MenuRestructure.test_an_old_case_with_old_records_opens_without_errors"]),
    ("두 장 비교가 옛 정상·불량 목록을 못 읽음 (재편 8)", "modules/comparison/pair_panel.py",
     "        if data.get('schema') == 1:\n            return [e for e in data.get('entries', [])",
     "        if data.get('schema') == 2:\n            return [e for e in data.get('entries', [])",
     ["test_tool_restructure.CleanupStage8.test_overlay_screen_still_reads_the_old_normal_defect_lists"]),
    ("예제의 정상·불량 표시를 붙이지 않음 (재편 8)", "modules/ocr/display_measurement_automator_v2.py",
     '            result.tag, result.panel = entry.get("tag", ""), entry.get("panel", "")',
     '            result.tag, result.panel = "", entry.get("panel", "")',
     ["test_tool_restructure.CleanupStage8.test_package_example_is_the_comparison_table"]),
    ("허브에 옛 측정 데이터 분석 기록 표시 없음 (재편 8, 피클 #139 A)", "suite/ui.py",
     "                        +(f' · {old_note}' if old_note else ''))",
     "                        +'')",
     ["test_tool_restructure.MenuRestructure.test_an_old_case_with_old_records_opens_without_errors"]),
    ("열 미배정 값에 열 일괄 적용이 다른 이미지로 안 감 (149-1)", "modules/ocr/measurement_ocr_v2.py",
     "        for i2, j2 in matching_unassigned(results, template, i, j, where, unsure):",
     "        for i2, j2 in []:",
     ["test_pc_bugfixes.ColumnBatch149.test_one_value_column_goes_to_the_same_place_in_the_other_images",
      "test_pc_bugfixes.ColumnBatch149.test_whole_image_columns_set_every_other_image_at_once"]),
    ("열 일괄 적용이 이미 열이 있는 값까지 대상으로 삼음 (149-1)", "modules/ocr/measurement_ocr_v2.py",
     "        if where.get((i2, j2)) == UNASSIGNED:\n            out.append((i2, j2))",
     "        if True:\n            out.append((i2, j2))",
     ["test_pc_bugfixes.ColumnBatch149.test_one_value_column_goes_to_the_same_place_in_the_other_images"]),
    ("열 일괄 적용이 사용 안 함 값의 자리를 빼고 세어 다음 값을 그 열로 올림 (Dot #155)", "modules/ocr/measurement_ocr_v2.py",
     "    return sorted((d for d in result.detections if d.group_key == group),",
     "    return sorted((d for d in result.detections if d.group_key == group and d.included),",
     ["test_pc_bugfixes.ColumnBatch149.test_dot155_left_out_point_keeps_its_column_empty_in_the_saved_excel",
      "test_pc_bugfixes.ColumnBatch149.test_dot155_button_entry_point_same_columns"]),
    ("열 일괄 적용이 값 개수가 다른(빠진 값 있는) 이미지에도 순서대로 적용 (Dot #155)", "modules/ocr/measurement_ocr_v2.py",
     "        if len(same) != count:",
     "        if False:",
     ["test_pc_bugfixes.ColumnBatch149.test_dot155_missing_value_cannot_be_matched_and_stays_unassigned"]),
    ("같은 측정점을 확인 못 해 그대로 둔 값 개수를 알리지 않음 (Dot #155)", "modules/ocr/display_measurement_automator_v2.py",
     '                    + (f"\\n{UNSURE_PLACE.format(n=unsure)}" if unsure else ""))',
     '                    + "")',
     ["test_pc_bugfixes.ColumnBatch149.test_dot155_missing_value_cannot_be_matched_and_stays_unassigned"]),
    ("직접 측정 표가 그림보다 먼저 자리를 잡아 작은 칸에서 그림이 눌림 (피클 #157)", "modules/comparison/pair_panel.py",
     "        self.table.pack(side='top', fill='both', expand=True, pady=(2, 0))",
     "        self.table.pack(side='top', fill='both', expand=True, pady=(2, 0), before=pane)",
     ["test_comparison.PairMeasureFits157.test_at_any_height_buttons_and_pictures_first_the_table_gives_up_rows"]),
    ("직접 측정 그림에 A·B 이름이 없음 (피클 #157)", "modules/comparison/pair_panel.py",
     "            self.views['m' + side].title = m[side + '_label']",
     "            pass",
     ["test_comparison.PairMeasureFits157.test_picture_names_sit_on_the_pictures"]),
    ("열 일괄 적용 뒤 Excel 규칙으로 다시 확인하지 않음 (149-1)", "modules/ocr/measurement_ocr_v2.py",
     "        missed = [p for p in planned if after.get(p[:2]) != p[2]]",
     "        missed = []",
     ["test_pc_bugfixes.ColumnBatch149.test_a_value_that_does_not_land_is_put_back"]),
    ("[값 수정] 창의 ‘나머지 이미지에도 적용’ 체크를 무시 (149-1)", "modules/ocr/display_measurement_automator_v2.py",
     '        if getattr(dialog, "apply_all", False) and chosen != UNASSIGNED:',
     '        if False:',
     ["test_pc_bugfixes.ColumnBatch149.test_edit_window_offers_and_applies_the_batch"]),
    ("두 장 비교 오른쪽 직접 측정 칸이 보기를 바꾸면 사라짐 (149-2)", "modules/comparison/pair_panel.py",
     "            if v.group == 'stage':          # the right 직접 측정 pane stays in every view",
     "            if True:",
     ["test_comparison.PairMeasurePane149.test_right_pane_shows_both_images_in_every_view"]),
    ("두 장 비교 오른쪽 칸 클릭이 측정되지 않음 (149-2)", "modules/comparison/pair_panel.py",
     "SIDE_OF = {'a': 'a', 'b': 'b', 'ma': 'a', 'mb': 'b'}",
     "SIDE_OF = {'a': 'a', 'b': 'b'}",
     ["test_comparison.PairMeasurePane149.test_measure_on_the_right_while_the_left_shows_the_overlay"]),
    ("보관 폴더를 프로그램 폴더 안으로 골라도 묻지 않음 (149-3)", "suite/ui.py",
     "            if inside_program(target) and not messagebox.askyesno(",
     "            if False and not messagebox.askyesno(",
     ["test_pc_bugfixes.WorkFolder149.test_a_folder_inside_the_program_asks_first_and_no_keeps_the_old_one"]),
    # Run · TAT 현황 (작업방 #226)
    ("붙여넣은 날짜에 연도가 없어도 그냥 읽음 (런탯)", "modules/runtat/runtat_load.py",
     "    if isinstance(source.data, str):\n        check_years(result)",
     "    if False:\n        check_years(result)",
     ["test_runtat.RunTatPaste.test_dates_without_a_year_are_refused_not_guessed"]),
    ("목표 없는 파일을 열어도 이전 파일의 목표가 남음 (런탯, Dot #230)", "modules/runtat/runtat_load.py",
     "        store.remember_targets(book, used) ",
     "        if result.targets: store.remember_targets(book, used) ",
     ["test_runtat.RunTatPaste.test_a_new_file_without_targets_never_brings_back_the_old_ones"]),
    ("붙여넣은 표에 쓸 목표가 없어도 알리지 않음 (런탯, Dot #230)", "modules/runtat/panel.py",
     "        if no_goal := V.goal_source(view)[1]:",
     "        if no_goal := '':",
     ["test_runtat.RunTatScreen.test_targets_removed_from_the_open_file_are_gone_for_the_next_paste"]),
    ("메모가 번호만 같은 다른 모델 LOT에도 붙음 (런탯)", "modules/runtat/runtat_store.py",
     '        return f"{M.key(lot)}|{M.key(model)}"',
     '        return f"{M.key(lot)}|"',
     ["test_runtat.RunTatStorage.test_notes_follow_the_lot_to_the_next_file_but_not_another_model"]),
    ("다른 창에서 저장한 메모를 지움 (런탯)", "modules/runtat/runtat_store.py",
     "        self._load()\n        k = self.key(lot, model)",
     "        k = self.key(lot, model)",
     ["test_runtat.RunTatStorage.test_two_windows_keep_each_others_notes"]),
    ("판정 못 한 LOT을 목표 안으로 셈 (런탯)", "modules/runtat/runtat_view.py",
     '("목표 안", (FINE,), "plain")',
     '("목표 안", (FINE, NO_FORECAST), "plain")',
     ["test_runtat.RunTatWords.test_every_lot_is_in_exactly_one_box"]),
    ("파일이 다시 저장돼도 읽지 않음 (런탯)", "modules/runtat/panel.py",
     "                    if now == self.settling:",
     "                    if False:",
     ["test_runtat.RunTatScreen.test_saved_file_is_read_again_and_typing_is_kept"]),
    ("바뀐 파일을 못 읽어도 알리지 않음 (런탯)", "modules/runtat/panel.py",
     '            self.warn(("바뀐 파일을 읽지 못했어요: " if auto else "") + str(answer) + kept)',
     '            pass',
     ["test_runtat.RunTatScreen.test_a_file_that_breaks_keeps_the_old_screen_and_says_so"]),
]


NOT_A_CATCH = ("ImportError", "ModuleNotFoundError", "SyntaxError", "IndentationError")


def child(root, tests=(), imports=()):
    """One run of the copy's checks through checks/mutation_child.py — the probe and every mutation use exactly this.
    The child puts the copy's checks and root first on sys.path itself (the portable runtime's ._pth ignores
    PYTHONPATH and is not touched) and reports, from that same run, where each check and product module came from."""
    report = root.parent / f"child_{time.monotonic_ns()}.json"
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env.update(PYTHONDONTWRITEBYTECODE="1", ANALYSIS_PRELAUNCH="0")
    cmd = [sys.executable, "-I", "-B", "-X", "utf8", str(root / "checks" / "mutation_child.py"), "--root", str(root),
           "--checks", str(root / "checks"), "--report", str(report), "--original", str(BASE)]
    for name in imports:
        cmd += ["--import", name]
    proc = subprocess.run(cmd + list(tests), cwd=root / "checks", env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=900)
    try:
        info = json.loads(report.read_text("utf-8"))
        report.unlink()
    except (OSError, ValueError):
        info = dict(loaded={}, outside=["(보고 파일 없음 — 자식 실행이 시작 전에 끝남)"])
    return proc.returncode, proc.stdout + proc.stderr, info


def run(tests, root):
    code, out, info = child(root, tests)
    tested = sorted({f for n, f in info["loaded"].items() if n.startswith("test_")})
    if info.get("outside"):
        return 3, out + "\nOUTSIDE " + "; ".join(info["outside"]), info
    if code == 0 or tested:
        out += "\nLOADED_CHECKS " + " · ".join(tested)
    return code, out, info


def probe(root):
    """Where the copy's checks import the product from, in the same child set-up the mutations use."""
    names = ["suite.safe_output", "suite.case_results", "pair_compare", "data_verdict",   # 단계 8: 삭제된 엔진 대신 같은 폴더의 남은 모듈
             "excel_image_organizer_final_ux", "measurement_ocr_v2", "build_windows"]
    code, out, info = child(root, imports=["test_data_accuracy", "test_packaging", "test_metrology", *names])
    files = [f for n, f in sorted(info["loaded"].items()) if n.split(".")[-1] in {x.split(".")[-1] for x in names}]
    outside = list(info.get("outside") or [])
    missing = [x for x in names if not any(n.split(".")[-1] == x.split(".")[-1] for n in info["loaded"])]
    if missing:
        outside.append("복사본에서 읽히지 않은 모듈: " + ", ".join(missing)
                       + (f" ({info.get('import_errors')})" if info.get("import_errors") else ""))
    return files, outside, info


def kinds(out):
    """Each failed check of a run, by what failed it:
      단언      — an assertion of the check (the intended catch);
      제품 예외 — an exception raised inside the product (suite/, modules/, tools/), counted apart;
      검사 오류 — an exception inside the check's own code: the check is broken, not a catch;
      실행 불가 — import / syntax error of the copy."""
    blocks = out.split("=" * 70)
    found = []
    for b in blocks:
        b = b.lstrip()
        if not b.startswith(("FAIL:", "ERROR:")):
            continue
        if any(w in b for w in NOT_A_CATCH):
            found.append("실행 불가")
        elif b.startswith("FAIL:") or "AssertionError" in b.split("Traceback")[-1].strip().splitlines()[-1:][0]:
            found.append("단언")
        else:
            files = re.findall(r'File "([^"]+)"', b)
            last = Path(files[-1]).as_posix() if files else ""
            found.append("검사 오류" if "/checks/" in last else "제품 예외")
    return found


def verdict(code, out):
    """'검출' only when a check itself failed — by its assertion (or, counted apart, by an exception raised inside
    the product).  An import or syntax error of the copy, or an error inside the check's own code, is not a catch."""
    if code == 0:
        return "놓침"
    if code == 3 or "OUTSIDE " in out:
        return "실행 불가"
    found = kinds(out)
    if "단언" in found:
        return "검출"
    if "제품 예외" in found:
        return "검출(제품 예외)"
    if "검사 오류" in found:
        return "검사 오류"
    return "실행 불가"


def main():
    missed = 0
    tally = {}
    start = time.monotonic()
    budget = float(os.environ.get("MUTATION_BUDGET_S", "2400"))
    with tempfile.TemporaryDirectory(prefix="mutations_") as t:
        copy = Path(t) / "suite_copy"
        shutil.copytree(BASE, copy, ignore=shutil.ignore_patterns(".git", "dist", "__pycache__", "runtime", "build"))
        print(f"MUTATION copy root · {copy}")
        print(f"MUTATION copy checks · {copy / 'checks'}")
        files, outside, info = probe(copy)
        print(f"MUTATION child · {info.get('executable')} · sys.path {info.get('sys_path')} · "
              f"runtime modules {info.get('runtime_modules')} (e.g. {info.get('runtime_sample', [''])[:1]})")
        print("MUTATION product modules · " + " · ".join(files))
        if outside:
            print("MUTATION 복사본 밖·누락: " + "; ".join(outside))
            return 2
        tests = sorted({x for m in MUTATIONS for x in m[4]})
        code, out, info = run(tests, copy)
        loaded = sorted(f for n, f in info["loaded"].items() if n.startswith("test_"))
        print(f"MUTATION baseline (no change) · {'통과' if code == 0 else '실패'} · 검사 {len(tests)}개 · "
              f"검사 파일 {len(loaded)}개 모두 복사본: {all(Path(f).is_relative_to(copy.resolve()) for f in loaded)} · "
              f"원본 코드 로드 {len(info.get('outside') or [])}건")
        if code != 0:
            print(out[-3000:])
            return 2
        for name, rel, old, new, checks in MUTATIONS:
            if time.monotonic() - start > budget:
                print(f"MUTATION 시간 제한 {budget:.0f}s 초과 — 남은 변이는 검사하지 못함")
                return 1
            file = copy / rel
            text = file.read_text("utf-8")
            if text.count(old) != 1:
                print(f"MUTATION {name} · 넣을 자리를 찾지 못함 ({rel})")
                missed += 1
                continue
            file.write_text(text.replace(old, new), "utf-8")
            t0 = time.monotonic()
            try:
                code, out, info = run(checks, copy)
            finally:
                file.write_text(text, "utf-8")
            if info.get("outside"):
                print(f"MUTATION {name} · 원본 코드가 섞임: " + "; ".join(info["outside"][:3]))
            result = verdict(code, out)
            missed += not result.startswith("검출")
            tally[result] = tally.get(result, 0) + 1
            failed = [line for line in out.splitlines() if line.startswith(("FAIL:", "ERROR:"))]
            print(f"MUTATION {name} · {result} · {time.monotonic() - t0:.1f}s · "
                  + ("; ".join(failed[:3]) or out.strip().splitlines()[-1]))
    print(f"MUTATIONS {len(MUTATIONS) - missed}/{len(MUTATIONS)} 검출 · {time.monotonic() - start:.0f}s (제한 {budget:.0f}s) · "
          + " · ".join(f"{k} {v}" for k, v in sorted(tally.items())))
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
