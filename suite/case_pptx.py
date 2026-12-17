"""Combined case report as PowerPoint in the company report layout.

Every slide, conclusion first (두괄식): the title in black on white with a rule under it,
then the conclusion and the purpose in an emphasised box, then the content.
Slides are made only for steps that have saved results, like the Excel report.
"""
from __future__ import annotations

import math

import copy
import re
from datetime import datetime
from pathlib import Path

from .safe_output import check_output

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

from . import case_results as cr

RED = RGBColor(0xA5, 0x00, 0x34)
RED_MID = RGBColor(0xD9, 0x5A, 0x6E)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
INK = RGBColor(0x22, 0x22, 0x22)
BLACK = RGBColor(0x00, 0x00, 0x00)
MUTED = RGBColor(0x6B, 0x6B, 0x6B)
LINE = RGBColor(0xD0, 0xD0, 0xD0)
HEAD = RGBColor(0x59, 0x59, 0x59)
SOFT = RGBColor(0xF5, 0xF5, 0xF5)
GREEN = RGBColor(0x1E, 0x7B, 0x4F)
AMBER = RGBColor(0x9A, 0x64, 0x00)
FONT = "맑은 고딕"

SLIDE_W, SLIDE_H = Inches(13.333), Inches(7.5)
MARGIN = Inches(0.45)
BAND_H = Inches(0.82)
PURPOSE_TOP, PURPOSE_H = Inches(0.97), Inches(0.85)
BODY_TOP = Inches(1.97)
BODY_H = SLIDE_H - BODY_TOP - Inches(0.45)
BODY_W = SLIDE_W - 2 * MARGIN
TABLE_ROWS = 12
LEVEL_COLOR = {"clear": RED, "calm": GREEN, "hold": AMBER}


# ----------------------------------------------------------------- primitives
def _font(run, size, *, bold=False, color=INK):
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color
    run.font.name = FONT
    rpr = run._r.get_or_add_rPr()
    for tag in ("a:ea", "a:cs"):
        node = rpr.find(qn(tag))
        if node is None:
            node = rpr.makeelement(qn(tag), {})
            rpr.append(node)
        node.set("typeface", FONT)


def _text(slide, left, top, width, height, lines, *, size=12, bold=False, color=INK,
          align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP):
    """lines: str or list of str / (str, dict(size,bold,color))."""
    box = slide.shapes.add_textbox(left, top, width, height)
    frame = box.text_frame
    frame.word_wrap = True
    frame.vertical_anchor = anchor
    frame.margin_left = frame.margin_right = Inches(0.08)
    frame.margin_top = frame.margin_bottom = Inches(0.04)
    for i, line in enumerate([lines] if isinstance(lines, str) else lines):
        text, opts = (line, {}) if isinstance(line, str) else line
        para = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
        para.alignment = align
        run = para.add_run()
        run.text = text
        _font(run, opts.get("size", size), bold=opts.get("bold", bold), color=opts.get("color", color))
    return box


def _band(slide, title):
    """Title at the top on white (the company layout no longer has a coloured band)."""
    _text(slide, MARGIN, 0, BODY_W, BAND_H, title, size=24, bold=True, color=BLACK, anchor=MSO_ANCHOR.MIDDLE)
    rule = slide.shapes.add_connector(1, MARGIN, BAND_H, MARGIN + BODY_W, BAND_H)
    rule.line.color.rgb = BLACK
    rule.line.width = Pt(1.5)


def _purpose(slide, purpose, result):
    """Conclusion first (두괄식), then the purpose."""
    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, MARGIN, PURPOSE_TOP, Inches(0.08), PURPOSE_H)
    bar.fill.solid()
    bar.fill.fore_color.rgb = RED
    bar.line.fill.background()
    box = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, MARGIN + Inches(0.08), PURPOSE_TOP,
                                 BODY_W - Inches(0.08), PURPOSE_H)
    box.fill.solid()
    box.fill.fore_color.rgb = SOFT
    box.line.fill.background()
    box.shadow.inherit = False
    _text(slide, MARGIN + Inches(0.2), PURPOSE_TOP, BODY_W - Inches(0.3), PURPOSE_H,
          [("결론 · " + result, dict(size=15, bold=True, color=RED)),
           ("목적 · " + purpose, dict(size=12, color=INK))],
          anchor=MSO_ANCHOR.MIDDLE)


def _footer(slide, case_name, number):
    _text(slide, MARGIN, SLIDE_H - Inches(0.38), BODY_W, Inches(0.3),
          f"{case_name}  ·  {number}", size=9, color=MUTED, align=PP_ALIGN.RIGHT)


def _table(slide, left, top, width, header, rows, *, widths=None, size=11, height=None, left_cols=(0,)):
    n_rows = len(rows) + 1
    row_h = Inches(0.34)
    shape = slide.shapes.add_table(n_rows, len(header), left, top, width, height or row_h * n_rows)
    table = shape.table
    table.first_row = True
    if widths:
        total = sum(widths)
        for i, w in enumerate(widths):
            table.columns[i].width = Emu(int(width * w / total))
    for r in range(n_rows):
        table.rows[r].height = row_h
        values = header if r == 0 else rows[r - 1]
        for c, value in enumerate(values):
            cell = table.cell(r, c)
            cell.margin_left = cell.margin_right = Inches(0.06)
            cell.margin_top = cell.margin_bottom = Inches(0.02)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.fill.solid()
            is_avg = r > 0 and str(values[0]) == "평균"
            cell.fill.fore_color.rgb = HEAD if r == 0 else (RGBColor(0xFB, 0xEE, 0xF1) if is_avg else
                                                            (WHITE if r % 2 else SOFT))
            frame = cell.text_frame
            frame.word_wrap = True
            para = frame.paragraphs[0]
            para.alignment = PP_ALIGN.LEFT if (r > 0 and c in left_cols) else PP_ALIGN.CENTER
            run = para.add_run()
            run.text = "" if value is None else str(value)
            _font(run, size, bold=(r == 0 or is_avg), color=WHITE if r == 0 else INK)
    return shape


def _picture(slide, path_or_stream, left, top, max_w, max_h):
    """Insert keeping aspect ratio, centred in the box."""
    pic = slide.shapes.add_picture(path_or_stream, left, top)
    ratio = min(max_w / pic.width, max_h / pic.height)
    pic.width, pic.height = int(pic.width * ratio), int(pic.height * ratio)
    pic.left = int(left + (max_w - pic.width) / 2)
    pic.top = int(top + (max_h - pic.height) / 2)
    pic.line.color.rgb = LINE
    return pic


def _value_text(value, fmt):
    decimals = len(fmt.split(".")[1].rstrip("%")) if fmt and "." in fmt else None
    if decimals is not None and set(fmt.split(".")[1].rstrip("%")) <= {"0"}:
        return f"{value:.{decimals}f}"
    return cr._fmt(value)


def _short_value(header, value):
    """'H1 (nm)' -> 'H1 428.0 nm'; '직접 1. 거리 가로 (nm)' -> '거리(가로) 812.5 nm'."""
    name, unit = _header_unit(header)
    if name.startswith("직접 "):
        parts = name.split(". ", 1)[-1].split()
        name = parts[0] + (f"({' '.join(parts[1:])})" if len(parts) > 1 else "")
        number = cr._fmt(value[0])
    else:
        number = _value_text(*value)
    return f"{name} {number} {unit}".strip()


def _header_unit(header):
    m = cr.VALUE_HEADER.match(header)
    return (m.group("name"), m.group("unit")) if m else (header, "")


# --------------------------------------------------------------------- slides
class Deck:
    def __init__(self, case_name):
        self.prs = Presentation()
        self.prs.slide_width, self.prs.slide_height = SLIDE_W, SLIDE_H
        self.blank = self.prs.slide_layouts[6]
        self.case_name = case_name

    def slide(self, title, purpose, result):
        s = self.prs.slides.add_slide(self.blank)
        _band(s, title)
        _purpose(s, purpose, result)
        _footer(s, self.case_name, len(self.prs.slides))
        return s


def _chunks(rows, size):
    for start in range(0, max(len(rows), 1), size):
        yield start // size, rows[start:start + size]


def build_pptx(project, titles=None, purpose=None):
    """Write 통합보고서 pptx with every result the case has.  Returns the path."""
    from .core import discover

    titles = {**{t.id: t.title for t in discover()[0]}, **(titles or {})}
    status = cr.case_status(project)
    done = [tool for _, tool in cr.STEPS if status.get(tool, {}).get("done")]
    deck = Deck(project.name)
    name = project.name

    # 1. summary: the conclusions first, then the step overview
    key = cr.conclusions(status, titles)
    s = deck.slide(f"{name} 분석 결과 요약",
                   purpose or f"{name}의 분석 결과를 단계별로 정리해 보고",
                   key[0][1] if key else "저장된 결과가 없습니다")
    lines = [("핵심 결론", dict(size=15, bold=True))]
    lines += [(f"{i}. {t} · {text}", dict(size=13, bold=i == 1)) for i, (t, text) in enumerate(key[:4], 1)]
    if not key:
        lines.append(("아직 저장된 분석 결과가 없습니다.", dict(size=13)))
    lead_h = Inches(0.45) + Inches(0.36) * max(len(key[:4]), 1)
    _text(s, MARGIN, BODY_TOP, BODY_W, lead_h, lines)
    table_top = BODY_TOP + lead_h + Inches(0.15)
    _text(s, MARGIN, table_top, BODY_W, Inches(0.35),
          f"진행 단계 · 완료 {len(done)}/{len(cr.STEPS)}", size=12, bold=True)
    table_top += Inches(0.38)
    rows = []
    for group, tool in cr.STEPS:
        st = status.get(tool, {})
        rows.append([group, titles.get(tool, tool), "완료" if st.get("done") else "미진행", st.get("summary", "")])
    _table(s, MARGIN, table_top, BODY_W, ["단계", "도구", "상태", "핵심 내용"], rows, widths=[1.1, 2.2, 0.9, 7.8], size=11,
           left_cols=(1, 3))
    _text(s, MARGIN, table_top + Inches(0.34) * 7 + Inches(0.08), BODY_W, Inches(0.35),
          f"작성 {datetime.now():%Y-%m-%d %H:%M} · 원본 {len(project.inputs())}개 · 사용하지 않은 단계는 비워 두었습니다.",
          size=10, color=MUTED)

    # 2. photos with values
    images = cr.image_inputs(project)
    headers, values = cr.measurement_map(project)
    if images:
        org = cr.organizer()
        ordered = [item for _, items in org.organize_paths(images) for item in items]
        shown_names = cr.display_names([item.path for item in ordered])
        per = 6
        groups = sorted({item.group for item in ordered})
        for page, items in _chunks(ordered, per):
            pages = (len(ordered) - 1) // per + 1
            s = deck.slide("사진·측정값" + (f" ({page + 1}/{pages})" if pages > 1 else ""),
                           "시료별 단면·표면 사진과 측정값을 한 화면에서 비교",
                           f"사진 {len(ordered)}장 · 시료 {len(groups)}개 ({', '.join(groups[:6])}"
                           + (" …" if len(groups) > 6 else "") + ")"
                           + (f" · 측정 항목 {len(headers)}개" if headers else " · 저장된 측정값 없음"))
            cols, gap = 3, Inches(0.2)
            cell_w = (BODY_W - gap * (cols - 1)) / cols
            cell_h = (BODY_H - gap) / 2
            for i, item in enumerate(items):
                left = MARGIN + (cell_w + gap) * (i % cols)
                top = BODY_TOP + (cell_h + gap) * (i // cols)
                vals = values.get(cr.image_key(item.path), {})
                problems = values.issues.get(cr.image_key(item.path), [])
                lines = [(f"{item.group} · {shown_names[cr.image_key(item.path)]}", dict(size=11, bold=True))]
                shown = [_short_value(h, vals[h]) for h in headers if h in vals][:3]
                if shown:
                    lines.append(("  /  ".join(shown), dict(size=11, color=RED, bold=True)))
                if problems:
                    lines.append((problems[0], dict(size=10, color=MUTED)))
                text_h = Inches(0.62)
                try:
                    data, _ = cr._png_bytes(item.path)
                    _picture(s, data, left, top, int(cell_w), int(cell_h - text_h))
                except Exception as exc:
                    _text(s, left, top, cell_w, cell_h - text_h, f"사진을 열 수 없습니다\n{exc}", size=10, color=MUTED)
                _text(s, left, top + cell_h - text_h, cell_w, text_h, lines, align=PP_ALIGN.CENTER)

    # 3. OCR table
    ocr_path, ocr_headers, ocr_rows = cr.latest_ocr(project)
    if ocr_rows:
        avg = []
        for h in ocr_headers:
            nums = [r["values"][h][0] for r in ocr_rows if h in r["values"]]
            fmt = next((r["values"][h][1] for r in ocr_rows if h in r["values"]), "0.000")
            avg.append(_value_text(sum(nums) / len(nums), fmt) if nums else "")
        body = [[r["sample"], r["file"], *[_value_text(*r["values"][h]) if h in r["values"] else
                                          (cr.RECHECK if h in r.get("review", {}) else "")
                                          for h in ocr_headers]]
                for r in ocr_rows]
        # read but not approved: waiting for a check in a column, or kept in no column (열 미배정 값)
        waiting = sum(len(r.get("review", {})) + len(r.get("unassigned") or ()) for r in ocr_rows)
        key = " · ".join(f"평균 {_header_unit(h)[0]} {a} {_header_unit(h)[1]}" for h, a in zip(ocr_headers, avg) if a)
        pages = (len(body) - 1) // TABLE_ROWS + 1
        for page, rows in _chunks(body, TABLE_ROWS):
            if page == pages - 1:
                rows = rows + [["평균", "", *avg]]
            s = deck.slide("측정값 (자동 읽기)" + (f" ({page + 1}/{pages})" if pages > 1 else ""),
                           "사진에 표시된 치수·각도를 자동 판독해 시료별로 정리",
                           f"이미지 {len(ocr_rows)}장 · 측정 항목 {len(ocr_headers)}개" + (f" · {key}" if key else "")
                           + (f" · 승인 전 판독 {waiting}개는 평균에서 뺌" if waiting else ""))
            _table(s, MARGIN, BODY_TOP, BODY_W, ["시료", "파일명", *ocr_headers], rows,
                   widths=[1.2, 2.6, *([1.6] * len(ocr_headers))], left_cols=(0, 1))

    # 4. direct measurement
    met = cr.metrology_records(project)
    if met:
        body = []
        for rec in met:
            for n, m in enumerate(rec["measurements"], 1):
                body.append([Path(rec.get("source_path", "")).name, n, m.get("mode", ""), m.get("axis", ""),
                             cr._fmt(m.get("value")), m.get("unit", ""), (rec.get("calibration") or {}).get("method", "")])
        for page, rows in _chunks(body, TABLE_ROWS):
            s = deck.slide("직접 측정", "스케일바로 축척을 맞춰 사진에서 직접 측정한 값",
                           f"이미지 {len(met)}장 · 측정 {len(body)}개 · 기울어진 단면은 영상면 투영값")
            _table(s, MARGIN, BODY_TOP, BODY_W, ["이미지", "번호", "항목", "방향", "측정값", "단위", "축척 방식"], rows,
                   widths=[3, 0.8, 1.4, 1.2, 1.4, 0.9, 2])

    # 5. normal vs defect images
    cmp_records = cr.comparison_records(project)
    if cmp_records:
        rec = cmp_records[-1]
        comp = rec.get("comparison") or {}
        result = status["comparison"]["summary"] or "영상 관찰 기록"
        s = deck.slide("정상부·불량부 비교", "같은 실제 크기로 정상부와 불량부 사진을 비교해 형상 차이 확인", result)
        rows = [[Path((r.get("normal") or {}).get("image", "")).name, Path((r.get("defect") or {}).get("image", "")).name,
                 (r.get("comparison") or {}).get("mode", "관찰"),
                 cr._fmt((r.get("comparison") or {}).get("normal")) if (r.get("comparison") or {}) else "",
                 cr._fmt((r.get("comparison") or {}).get("defect")) if (r.get("comparison") or {}) else "",
                 cr._fmt((r.get("comparison") or {}).get("difference")) if (r.get("comparison") or {}) else "",
                 (r.get("comparison") or {}).get("unit", "")] for r in cmp_records]
        every, rows = rows, rows[-4:]       # the latest four beside the picture; all of them on the next slides
        picture = rec["_folder"] / "정상부_불량부.png"
        if picture.is_file():
            _picture(s, str(picture), MARGIN, BODY_TOP, int(BODY_W), int(BODY_H - Inches(0.34) * (len(rows) + 1) - Inches(0.2)))
        _table(s, MARGIN, SLIDE_H - Inches(0.45) - Inches(0.34) * (len(rows) + 1), BODY_W,
               ["정상부", "불량부", "항목", "정상", "불량", "차이(불량−정상)", "단위"], rows, widths=[2.6, 2.6, 1.4, 1.1, 1.1, 1.6, 0.8])
        if rec.get("observation"):
            _text(s, MARGIN, BODY_TOP - Inches(0.05), BODY_W, Inches(0.3), "관찰 · " + rec["observation"], size=10, color=MUTED)
        if len(every) > len(rows):
            pages = math.ceil(len(every) / TABLE_ROWS)
            for page, chunk in _chunks(every, TABLE_ROWS):
                s = deck.slide("정상부·불량부 비교 · 전체 기록" + (f" ({page + 1}/{pages})" if pages > 1 else ""),
                               f"저장된 비교 {len(every)}건 모두", result)
                _table(s, MARGIN, BODY_TOP, BODY_W, ["정상부", "불량부", "항목", "정상", "불량", "차이(불량−정상)", "단위"],
                       chunk, widths=[2.6, 2.6, 1.4, 1.1, 1.1, 1.6, 0.8])

    # 5a. 정상·불량 비교표 (단계 6): 1페이지 요약과 같은 결론·표·주의
    tables = cr.table_records(project)
    if tables:
        rec = tables[-1]
        rows = cr.one_page().table(rec)
        lines = [(("[기준 초과] " if (i.get("judgement") or {}).get("level") == "over" else "") + i.get("conclusion", ""),
                  dict(size=11, bold=True, color=RED if (i.get("judgement") or {}).get("level") == "over" else INK))
                 for i in rec.get("items") or []]
        s = deck.slide(cr.TABLE_TITLE,
                       f"정상 {rec.get('normal_images', 0)}장 · 불량 {rec.get('defect_images', 0)}장을 항목별로 비교"
                       " (차이 = 불량 − 정상, 확인 필요 값은 빼고 계산)", rec.get("headline", ""))
        text_h = Inches(0.3) * min(len(lines), 4)
        _text(s, MARGIN, BODY_TOP, BODY_W, text_h, lines[:4])
        shown = rows[:8]
        table_top = BODY_TOP + text_h + Inches(0.15)
        _table(s, MARGIN, table_top, BODY_W, list(cr.one_page().HEADS), [c for _l, c in shown],
               widths=[2.0, 1.6, 1.6, 1.5, 1.0, 1.2, 3.4], size=10)
        badges = list(rec.get("badges") or [])
        if len(rows) > len(shown):
            badges.insert(0, f"항목 {len(rec.get('items') or [])}개 중 일부만 표시 — 전체는 통합보고서 Excel")
        if badges:
            _text(s, MARGIN, SLIDE_H - Inches(0.45) - Inches(0.26) * len(badges[:3]), BODY_W,
                  Inches(0.26) * len(badges[:3]), [(b, dict(size=10, color=AMBER)) for b in badges[:3]])

    # 5c. two images of the same place
    overlays = cr.overlay_records(project)
    if overlays:
        rec = overlays[-1]
        rows = cr.overlay_rows(rec)
        roles = cr.overlay_roles(rec)
        s = deck.slide(roles["title"],
                       f"{roles['a_label']} {rec['a']['file']}와 {roles['b_label']} {rec['b']['file']}를 겹쳐 차이"
                       f"({roles['difference']})를 보고 같은 부분을 측정",
                       cr.overlay_summary(rec) + (f" · {rec['note']}" if rec.get("note") else ""))
        table_h = Inches(0.32) * (min(len(rows), 5) + 1) if rows else 0
        note_h = Inches(0.3) if len(rows) > 5 else 0
        pic_h = int(BODY_H - table_h - note_h - (Inches(0.2) if rows else 0))
        half = int((BODY_W - Inches(0.2)) / 2)
        for i, name in enumerate(("나란히.png", "차이_강조.png")):
            picture = rec["_folder"] / name
            if picture.is_file():
                _picture(s, str(picture), MARGIN + i * (half + int(Inches(0.2))), BODY_TOP, half, pic_h)
        if rows:
            _table(s, MARGIN, SLIDE_H - Inches(0.45) - note_h - table_h, BODY_W, cr.overlay_head(rec),
                   rows[:5], widths=[0.6, 1.3, 1.6, 1.6, 1.0, 0.9, 3.0], size=10)
        if len(rows) > 5:
            _text(s, MARGIN, SLIDE_H - Inches(0.45) - note_h + Inches(0.04), BODY_W, Inches(0.26),
                  f"측정 {len(rows)}개 중 5개만 표시 · 전체 측정값과 비교 불가 사유는 다음 슬라이드", size=10, color=MUTED)
            pages = math.ceil(len(rows) / 12)
            for page, chunk in _chunks(rows, 12):
                s = deck.slide("같은 위치 두 장 비교 · 측정값 전체" + (f" ({page + 1}/{pages})" if pages > 1 else ""),
                               f"{roles['a_label']} {rec['a']['file']} · {roles['b_label']} {rec['b']['file']} · "
                               f"측정 {len(rows)}개 모두",
                               cr.overlay_summary(rec))
                _table(s, MARGIN, BODY_TOP, BODY_W, cr.overlay_head(rec), chunk,
                       widths=[0.6, 1.3, 1.6, 1.6, 1.0, 0.9, 3.0], size=10)

    # 5b. normal vs defect over many images
    groups = cr.group_comparison_records(project)
    if groups:
        rec = cr.representative_group(groups)
        later = cr.observation_note(groups, rec)
        rows = cr.group_rows(rec)
        n = {side: sum(1 for i in rec.get("images") or [] if i.get("side") == side) for side in ("normal", "defect")}
        for page, chunk in _chunks(rows, 6):
            left = cr.group_excluded(rec)
            s = deck.slide("정상부·불량부 측정값 비교",
                           f"등록 사진 정상부 {n['normal']}장 · 불량부 {n['defect']}장을 순번(측정 위치)별로 비교 (항목별 실제 사용 수는 표의 n)"
                           + (f" · 판독 확인 전 값 {left}개 제외" if left else "")
                           + " · " + ((rec.get("design") or {}).get("state") or "분석 상태 기록 없음")
                           + " · 집계 단위 " + ((rec.get("design") or {}).get("unit_of_analysis") or "기록 없음")
                           + " · " + ((rec.get("design") or {}).get("n_meaning") or "")
                           + " · " + (rec["conclusion"].get("glossed") or rec["conclusion"].get("headline", ""))
                           + (f" · {later}" if later else ""),
                           (f"{rec['conclusion']['plain']} — {rec['conclusion'].get('why', '')}"
                            if rec["conclusion"].get("plain") else rec["conclusion"].get("headline", "")))
            table_h = Inches(0.34) * (len(chunk) + 1)
            chart = rec["_folder"] / "항목별_비교.png"
            if page == 0 and chart.is_file():
                _picture(s, str(chart), MARGIN, BODY_TOP, int(BODY_W), int(BODY_H - table_h - Inches(0.25)))
            _table(s, MARGIN, SLIDE_H - Inches(0.45) - table_h, BODY_W,
                   cr.GROUP_HEAD, chunk,
                   widths=[0.5, 1.2, 0.5, 1.75, 1.75, 1.75, 1.0, 1.0, 1.55, 0.45], size=9)
        excluded = cr.group_excluded_rows(rec)
        pages = math.ceil(len(excluded) / 10)
        for page, chunk in _chunks(excluded, 10) if excluded else ():
            s = deck.slide("부록 · 여러 장 비교에서 뺀 값" + (f" ({page + 1}/{pages})" if pages > 1 else ""),
                           "판독 확인 전 등으로 계산에 쓰지 않은 값 전체 (확인·수정하면 다시 계산에 포함)",
                           f"비교에서 뺀 값 {len(excluded)}개 · 결론과 n은 이 값을 빼고 계산")
            _table(s, MARGIN, BODY_TOP, BODY_W, cr.EXCLUDED_HEAD, chunk,
                   widths=[0.6, 1.5, 0.9, 3.6, 1.0, 0.8, 2.6], size=10)

    # 6. EDS
    eds = cr.eds_records(project)
    if eds:
        data = eds[-1]
        if "comparisons" in data:
            comps = data["comparisons"]
            largest = cr.eds_largest_change(data)
            if len(comps) > 1:   # the overview over every defect sample, then each sample in full
                over = []
                for comp in comps:
                    common = [(i.get("element", ""), cr.eds_common_delta(i)) for i in comp.get("rows", [])
                              if cr.eds_common_delta(i) is not None]
                    big = max(common, key=lambda x: abs(x[1]), default=None)
                    only = [i.get("element", "") for i in comp.get("rows", []) if i.get("presence") == "defect_only"]
                    top = cr._top_candidate(comp.get("analysis"))
                    over.append([str(comp.get("sample_id", "")), f"{big[0]} {big[1]:+.2f}" if big else "-",
                                 ", ".join(only) or "-", top[0] if top else "-"])
                pages = math.ceil(len(over) / TABLE_ROWS)
                for page, chunk in _chunks(over, TABLE_ROWS):
                    s = deck.slide("EDS 성분 비교 · 불량부 전체" + (f" ({page + 1}/{pages})" if pages > 1 else ""),
                                   "모든 불량부의 가장 큰 조성 변화와 물질 후보",
                                   cr.eds_summary(data))
                    _table(s, MARGIN, BODY_TOP, BODY_W, ["불량부", "가장 큰 변화 (%p)", "불량부에만 있는 원소", "1순위 후보"],
                           chunk, widths=[1.6, 2.0, 2.4, 2.4])
            for comp in comps:
                rows = []
                top = cr._top_candidate(comp.get("analysis"))
                for item in comp.get("rows", []):
                    mass = item.get("mass") or {}
                    note = {"defect_only": "불량부에만", "normal_only": "정상부에만"}.get(item.get("presence"), "")

                    def val(key, mass=mass):
                        v = mass.get(key)
                        return f"{v:.2f}" if isinstance(v, (int, float)) else "미입력"
                    delta = mass.get("delta")
                    rows.append([item.get("element", ""), val("normal"), val("defect"),
                                 f"{delta:+.2f}" if isinstance(delta, (int, float)) else "-", note])
                delta = comp.get("max_common_delta") or {}
                change = (delta.get("mass") or {}).get("delta")
                result = []
                if delta.get("element") and isinstance(change, (int, float)):
                    result.append(f"가장 큰 변화 {delta['element']} {change:+.2f}%p")
                only = [i.get("element") for i in comp.get("rows", []) if i.get("presence") == "defect_only"]
                if only:
                    result.append("불량부에만 " + ", ".join(only))
                if top:
                    result.append(f"1순위 후보 {top[0]}")
                pages = math.ceil(len(rows) / TABLE_ROWS) if rows else 1
                for page, chunk in _chunks(rows, TABLE_ROWS):   # every element, over as many slides as it takes
                    s = deck.slide(f"EDS 성분 비교 · 불량부 {comp.get('sample_id', '')}" + (f" ({page + 1}/{pages})" if pages > 1 else ""),
                                   "정상부 대비 불량부의 원소 조성 변화로 이물·불량 원인 물질 추정",
                                   " · ".join(result) or "조성 비교")
                    table_w = int(BODY_W * 0.62)
                    _table(s, MARGIN, BODY_TOP, table_w, ["원소", "정상 (Mass %)", "불량 (Mass %)", "차이 (%p)", "비고"],
                           chunk, widths=[1, 1.4, 1.4, 1.2, 1.4])
                side = MARGIN + table_w + Inches(0.3)
                lines = [("불량부 물질 후보", dict(size=14, bold=True))]
                for rank, cand in enumerate(((comp.get("analysis") or {}).get("candidates") or [])[:3], 1):
                    lines.append((f"{rank}. {cand.get('material', {}).get('name', '')}  (유사도 {cand.get('score', 0):.1f})",
                                  dict(size=13, bold=rank == 1, color=RED if rank == 1 else INK)))
                if not top:
                    lines.append(("후보 없음", dict(size=12, color=MUTED)))
                lines.append(("", {}))
                lines.append(("유사도는 확률·정확도가 아닙니다. EDS만으로 물질을 확정할 수 없으므로 형상·공정 이력과 함께 판단하세요.",
                              dict(size=10, color=MUTED)))
                _text(s, side, BODY_TOP, BODY_W - table_w - Inches(0.3), BODY_H, lines)
        else:
            rows = [[rank, c.get("material", {}).get("name", ""), f"{c.get('score', 0):.1f}"]
                    for rank, c in enumerate((data.get("candidates") or [])[:8], 1)]
            s = deck.slide("EDS 물질 후보", "측정 조성과 비슷한 물질 후보를 찾아 원인 물질 추정", cr.eds_summary(data))
            _table(s, MARGIN, BODY_TOP, int(BODY_W * 0.6), ["순위", "물질 후보", "조성 유사도"], rows, widths=[0.8, 4, 1.5])
            _text(s, MARGIN, SLIDE_H - Inches(0.9), BODY_W, Inches(0.4),
                  "유사도는 확률·정확도가 아닙니다. EDS만으로 물질을 확정할 수 없습니다.", size=10, color=MUTED)

    # 7. data analysis
    vm = cr.verdict_module()
    for rec in cr.didov_records(project)[-3:]:
        v = vm.verdict(rec)
        chart = rec.get("chart", {})
        s = deck.slide(f"측정 데이터 분석 · {chart.get('y', '')}",
                       f"{chart.get('mode', '')}으로 {chart.get('y', '측정값')}의 차이·규격 이탈 여부 판단",
                       f"[{v['label']}] {v['headline']}")
        left_w = int(BODY_W * 0.42)
        badge = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, MARGIN, BODY_TOP, Inches(1.6), Inches(0.42))
        badge.fill.solid()
        badge.fill.fore_color.rgb = LEVEL_COLOR.get(v["level"], HEAD)
        badge.line.fill.background()
        badge.shadow.inherit = False
        frame = badge.text_frame
        frame.paragraphs[0].alignment = PP_ALIGN.CENTER
        run = frame.paragraphs[0].add_run()
        run.text = v["label"]
        _font(run, 13, bold=True, color=WHITE)
        lines = [("근거", dict(size=13, bold=True))] + [("•  " + e, dict(size=12)) for e in v["evidence"]]
        if v["caution"]:
            lines += [("", {}), ("주의", dict(size=13, bold=True)), (v["caution"], dict(size=11, color=MUTED))]
        if v["next"]:
            lines += [("", {}), ("다음 확인", dict(size=13, bold=True)), (v["next"], dict(size=11, color=MUTED))]
        _text(s, MARGIN, BODY_TOP + Inches(0.55), left_w, BODY_H - Inches(0.55), lines)
        picture = rec["_folder"] / "차트.png"
        if picture.is_file():
            _picture(s, str(picture), MARGIN + left_w + Inches(0.25), BODY_TOP, int(BODY_W - left_w - Inches(0.25)), int(BODY_H))

    out_dir = project.output_dir(cr.REPORT_TOOL)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe = re.sub(r'[\\/:*?"<>|]', "_", project.name)[:40]
    target = check_output(out_dir / f"통합보고서_{safe}_{stamp}.pptx", (), project)
    temp = out_dir / f".{target.stem}.tmp.pptx"
    try:
        deck.prs.save(str(temp))
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    return target
