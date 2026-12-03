"""Reports for one automatic analysis: HTML (to read on screen), Excel, PPT (company layout)."""
from __future__ import annotations

import base64
import html
import io
import re
from datetime import date, datetime
from pathlib import Path

from insight_analyze import TREND as TREND_KIND, fmt
from insight_charts import render
from insight_data import DATE, IDENT, KINDS, NUMBER, RATE, SKIP, TEXT

TONE = {"up": ("#1e7b4f", "증가"), "down": ("#b3261e", "감소"), "warn": ("#A50034", "주의"), "info": ("#2F6DB5", "참고")}
KIND_ICON = {"추이": "추이", "항목 비교": "비교", "이상값": "이상값", "관계": "관계", "교차": "교차", "구성": "구성"}


def charts_for(result):
    """Render every finding's chart once (PNG bytes, keyed by finding key)."""
    return {f.key: render(f.chart) for f in result.findings if f.chart}


def _stem(result):
    """One file-name stem per analysis so the HTML, Excel and PPT of one run match."""
    if not getattr(result, "stem", None):
        name = re.sub(r'[\\/:*?"<>|]', "_", Path(result.dataset.path).stem)[:40]
        result.stem = f"{name}_데이터리포트_{datetime.now():%Y%m%d_%H%M%S}"
    return result.stem


def _josa_obj(word):
    """'추이를' / '불량률을' — object particle chosen by the last syllable."""
    last = word.strip()[-1:]
    if "가" <= last <= "힣":
        return word + ("을" if (ord(last) - 0xAC00) % 28 else "를")
    return word + "을(를)"


def conditions(result):
    """The 분석 조건 the user set, as plain lines ([] when everything was automatic)."""
    guide = getattr(result, "guide", None)
    return guide.describe() if guide is not None else []


def title_of(result):
    guide = getattr(result, "guide", None)
    if guide is not None and guide.title:
        return guide.title
    ds = result.dataset
    name = re.sub(r"[_]+", " ", Path(ds.path).stem).strip()
    return f"{name} 데이터 분석 결과"


def purpose_of(result):
    guide = getattr(result, "guide", None)
    if guide is not None and guide.purpose:
        return guide.purpose
    names = ", ".join(c.name for c in result.measures[:3]) or "데이터"
    return f"{names}의 추이·항목별 차이·이상값을 자동으로 정리해 현황과 개선 포인트 공유"


def structure_rows(ds):
    rows = []
    for c in ds.columns:
        sample = next((r for r in c.raw if r), "")
        agg = c.agg if c.kind in (NUMBER, RATE) else ""
        rows.append([c.name, c.kind, agg, c.unit, f"{c.missing}", sample[:30], c.note])
    return rows


# ---------------------------------------------------------------------- HTML
def write_html(result, folder, charts=None):
    charts = charts or charts_for(result)
    ds = result.dataset
    e = html.escape

    def img(key):
        data = charts.get(key)
        return f'<img src="data:image/png;base64,{base64.b64encode(data).decode()}" alt="">' if data else ""

    kpis = "".join(f'<div class="kpi"><span>{e(k)}</span><b>{e(v)}</b></div>' for k, v in result.kpis)
    top = "".join(
        f'<li><a href="#{e(f.key)}"><span class="tag" style="background:{TONE[f.tone][0]}">{e(f.kind)}</span>'
        f'{e(f.headline)}</a></li>' for f in result.top)
    sections = []
    for f in result.findings:
        table = ""
        if f.table:
            head, rows = f.table
            body = "".join("<tr>" + "".join(f"<td>{e(str(v))}</td>" for v in row) + "</tr>" for row in rows[:40])
            more = f'<p class="muted">외 {len(rows) - 40}행</p>' if len(rows) > 40 else ""
            table = (f'<details><summary>표 보기</summary><table><tr>{"".join(f"<th>{e(h)}</th>" for h in head)}</tr>'
                     f"{body}</table>{more}</details>")
        sections.append(
            f'<section id="{e(f.key)}"><h3><span class="tag" style="background:{TONE[f.tone][0]}">{e(f.kind)}</span>'
            f'{e(f.title)}</h3><p class="headline">{e(f.headline)}</p>'
            + "".join(f'<p class="detail">· {e(d)}</p>' for d in f.details)
            + img(f.key) + table + "</section>")
    structure = "".join("<tr>" + "".join(f"<td>{e(str(v))}</td>" for v in row) + "</tr>" for row in structure_rows(ds))
    notes = "".join(f"<li>{e(n)}</li>" for n in ds.notes) or "<li>특별히 바꾼 내용이 없습니다.</li>"
    quality = "".join(f"<li>{e(q)}</li>" for q in result.quality)
    page = f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title_of(result))}</title><style>
body{{margin:0;font-family:"Malgun Gothic","맑은 고딕","Noto Sans KR",sans-serif;color:#222;background:#f6f7f9;line-height:1.55}}
.band{{background:#fff;padding:16px 40px 10px;border-bottom:2px solid #000}}
.band h1{{margin:0;font-size:24px;color:#000}}
.purpose{{margin:14px 40px 0;background:#fff;border-left:6px solid #A50034;padding:10px 16px;box-shadow:0 1px 2px #0001}}
.purpose span{{display:block}}.purpose .r{{color:#A50034;font-weight:700;font-size:17px}}
main{{max-width:1080px;margin:0 auto;padding:10px 40px 40px}}
.kpis{{display:flex;flex-wrap:wrap;gap:10px;margin:18px 0}}.kpi{{background:#fff;border:1px solid #e2e5e9;border-radius:8px;padding:10px 16px;min-width:150px}}
.kpi span{{display:block;color:#6b6b6b;font-size:13px}}.kpi b{{font-size:20px}}
h2{{font-size:18px;margin:28px 0 10px;border-bottom:2px solid #222;padding-bottom:4px}}
ol.top{{background:#fff;border:1px solid #e2e5e9;border-radius:8px;padding:12px 16px 12px 40px}}ol.top li{{margin:7px 0}}
ol.top a{{color:#222;text-decoration:none}}ol.top a:hover{{text-decoration:underline}}
.tag{{display:inline-block;color:#fff;font-size:12px;border-radius:4px;padding:1px 7px;margin-right:8px;vertical-align:1px}}
section{{background:#fff;border:1px solid #e2e5e9;border-radius:8px;padding:14px 20px;margin:12px 0}}
section h3{{margin:0 0 6px;font-size:16px}}.headline{{font-weight:700;margin:4px 0}}.detail{{margin:2px 0;color:#444}}
section img{{max-width:100%;margin-top:8px}}table{{border-collapse:collapse;margin-top:8px;font-size:13px}}
td,th{{border:1px solid #d9dde2;padding:4px 8px;text-align:left}}th{{background:#595959;color:#fff}}
.muted{{color:#6b6b6b;font-size:13px}}summary{{cursor:pointer;color:#2F6DB5;margin-top:6px}}
@media print{{body{{background:#fff}}section{{break-inside:avoid}}details{{display:none}}}}
</style></head><body>
<div class="band"><h1>{e(title_of(result))}</h1></div>
<div class="purpose"><span class="r">결론 · {e(result.top[0].headline if result.top else "특이 사항이 없습니다")}</span><span>목적 · {e(purpose_of(result))}</span></div>
<main>
<p class="muted">파일 {e(Path(ds.path).name)} · 시트 ‘{e(ds.sheet)}’ · 머리글 {ds.header_row}행 · 작성 {datetime.now():%Y-%m-%d %H:%M} · 데이터 리포트</p>
<h2>핵심 발견</h2><ol class="top">{top or "<li>눈에 띄는 차이·변화가 없습니다.</li>"}</ol>
<div class="kpis">{kpis}</div>
<h2>전체 분석</h2>{"".join(sections) or "<p>분석할 숫자·날짜·구분 열을 찾지 못했습니다.</p>"}
{"<h2>분석 조건 (사용자 지정)</h2><ul>" + "".join(f"<li>{e(c)}</li>" for c in conditions(result)) + "</ul>" if conditions(result) else ""}
<h2>데이터 품질</h2><ul>{quality}</ul>
<h2>엑셀을 읽은 방식</h2><ul>{notes}</ul>
<details><summary>열 구조 보기</summary><table><tr><th>열</th><th>판단</th><th>집계</th><th>단위</th><th>빈 칸</th><th>예시</th><th>이유</th></tr>{structure}</table></details>
<p class="muted">문장은 데이터에서 계산한 값으로 자동 작성되었습니다. ‘우연으로 보기 어려운 차이’는 통계 검정(유의수준 1%) 기준이며, 원인을 뜻하지는 않습니다.</p>
</main></body></html>"""
    path = Path(folder) / f"{_stem(result)}.html"
    path.write_text(page, "utf-8")
    return path


# --------------------------------------------------------------------- Excel
def write_xlsx(result, folder, charts=None):
    import xlsxwriter

    charts = charts or charts_for(result)
    ds = result.dataset
    path = Path(folder) / f"{_stem(result)}.xlsx"
    temp = path.with_name("." + path.stem + ".tmp.xlsx")
    try:
        with xlsxwriter.Workbook(str(temp), {"strings_to_formulas": False, "strings_to_urls": False}) as book:
            big = book.add_format({"bold": True, "font_size": 16})
            h2 = book.add_format({"bold": True, "font_size": 12, "font_color": "#A50034"})
            bold = book.add_format({"bold": True, "text_wrap": True, "valign": "top"})
            wrap = book.add_format({"text_wrap": True, "valign": "top"})
            muted = book.add_format({"font_color": "#6b6b6b"})
            head = book.add_format({"bold": True, "bg_color": "#595959", "font_color": "white", "border": 1})
            cell = book.add_format({"border": 1})
            kpi_k = book.add_format({"font_color": "#6b6b6b", "border": 1, "bg_color": "#F5F5F5"})
            kpi_v = book.add_format({"bold": True, "font_size": 13, "border": 1})

            s = book.add_worksheet("요약")
            s.set_column(0, 0, 4)
            s.set_column(1, 1, 22)
            s.set_column(2, 2, 95)
            s.write(0, 1, title_of(result), big)
            s.write(1, 1, f"파일 {Path(ds.path).name} · 시트 ‘{ds.sheet}’ · 작성 {datetime.now():%Y-%m-%d %H:%M}", muted)
            s.write(2, 1, "결론 · " + (result.top[0].headline if result.top else "특이 사항이 없습니다"),
                    book.add_format({"bold": True, "font_color": "#A50034", "font_size": 12}))
            s.write(3, 1, "목적 · " + purpose_of(result))
            r = 5
            s.write(r, 1, "핵심 발견", h2)
            r += 1
            for i, f in enumerate(result.top, 1):
                s.write(r, 1, f"{i}. {f.kind}", bold)
                s.write(r, 2, f.headline, bold)
                r += 1
                for d in f.details[:2]:
                    s.write(r, 2, "· " + d, wrap)
                    r += 1
            r += 1
            s.write(r, 1, "데이터 개요", h2)
            r += 1
            for k, v in result.kpis:
                s.write(r, 1, k, kpi_k)
                s.write(r, 2, v, kpi_v)
                r += 1
            r += 1
            if conditions(result):
                s.write(r, 1, "분석 조건 (사용자 지정)", h2)
                r += 1
                for c in conditions(result):
                    s.write(r, 2, "· " + c, wrap)
                    r += 1
                r += 1
            s.write(r, 1, "데이터 품질", h2)
            r += 1
            for q in result.quality:
                s.write(r, 2, "· " + q, wrap)
                r += 1
            s.set_landscape()
            s.fit_to_pages(1, 0)

            a = book.add_worksheet("분석 결과")
            a.set_column(0, 0, 3)
            a.set_column(1, 6, 16)
            r = 0
            for f in result.findings:
                a.write(r, 1, f"[{f.kind}] {f.title}", h2)
                a.merge_range(r + 1, 1, r + 1, 9, f.headline, bold)
                a.set_row(r + 1, 32)
                r += 2
                for d in f.details:
                    a.write(r, 1, "· " + d)
                    r += 1
                if charts.get(f.key):
                    a.insert_image(r, 1, f"{f.key}.png", {"image_data": io.BytesIO(charts[f.key]), "x_scale": 0.75, "y_scale": 0.75})
                    r += 21
                if f.table:
                    header, rows = f.table
                    for c, h in enumerate(header):
                        a.write(r, 1 + c, h, head)
                    for row in rows[:30]:
                        r += 1
                        for c, v in enumerate(row):
                            a.write(r, 1 + c, v, cell)
                    r += 1
                r += 2

            q = book.add_worksheet("열 구조")
            for c, h in enumerate(["열", "판단", "집계", "단위", "빈 칸", "예시", "이유"]):
                q.write(0, c, h, head)
            for i, row in enumerate(structure_rows(ds), 1):
                for c, v in enumerate(row):
                    q.write(i, c, v, cell)
            q.set_column(0, 0, 22)
            q.set_column(1, 4, 9)
            q.set_column(5, 6, 30)
            r = len(ds.columns) + 2
            q.write(r, 0, "엑셀을 읽은 방식", h2)
            for n in ds.notes:
                r += 1
                q.write(r, 0, "· " + n)

            dsheet = book.add_worksheet("정리된 데이터")
            cols = [c for c in ds.columns if c.kind != SKIP]
            date_f = book.add_format({"num_format": "yyyy-mm-dd"})
            for c, col in enumerate(cols):
                dsheet.write(0, c, col.name, head)
                dsheet.set_column(c, c, max(10, min(28, len(col.name) * 2)))
            for i in range(min(ds.rows, 100000)):
                for c, col in enumerate(cols):
                    v = col.values[i]
                    if v is None:
                        continue
                    if isinstance(v, datetime):
                        dsheet.write_datetime(i + 1, c, v, date_f)
                    elif isinstance(v, date):
                        dsheet.write_datetime(i + 1, c, datetime(v.year, v.month, v.day), date_f)
                    elif isinstance(v, (int, float)):
                        dsheet.write_number(i + 1, c, v)
                    else:
                        dsheet.write_string(i + 1, c, str(v))
            dsheet.freeze_panes(1, 0)
            dsheet.autofilter(0, 0, ds.rows, max(len(cols) - 1, 0))
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return path


# ----------------------------------------------------------------------- PPT
def write_pptx(result, folder, charts=None):
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Inches

    from suite.case_pptx import (BODY_H, BODY_TOP, BODY_W, MARGIN, RED, Deck, _picture, _table, _text, INK, MUTED)

    charts = charts or charts_for(result)
    ds = result.dataset
    deck = Deck(re.sub(r"_+", " ", Path(ds.path).stem))
    s = deck.slide(title_of(result), purpose_of(result),
                   result.top[0].headline if result.top else "눈에 띄는 차이·변화가 없습니다")
    # 두괄식: the findings first, the data overview (KPI boxes) at the bottom
    lines = [("핵심 발견", dict(size=15, bold=True))]
    for i, f in enumerate(result.top, 1):
        lines.append((f"{i}. [{f.kind}] {f.headline}", dict(size=13, color=RED if i == 1 else INK, bold=i == 1)))
    if not result.top:
        lines.append(("눈에 띄는 차이·변화가 없습니다.", dict(size=13)))
    lead_h = Inches(0.45) + Inches(0.42) * max(len(result.top), 1)
    _text(s, MARGIN, BODY_TOP, BODY_W, lead_h, lines)
    kpi_top = BODY_TOP + lead_h + Inches(0.3)
    _text(s, MARGIN, kpi_top - Inches(0.05), BODY_W, Inches(0.35), "데이터 개요", size=13, bold=True)
    kpi_top += Inches(0.35)
    n = len(result.kpis)
    gap = Inches(0.15)
    box_w = int((BODY_W - gap * (n - 1)) / max(n, 1))
    for i, (k, v) in enumerate(result.kpis):
        _text(s, MARGIN + (box_w + gap) * i, kpi_top, box_w, Inches(0.75),
              [(k, dict(size=11, color=MUTED)), (v, dict(size=17, bold=True))])
    for f in result.top:
        s = deck.slide(f.title, f"{f.kind} · {_josa_obj(f.title)} 확인", f.headline)
        left_w = int(BODY_W * 0.6)
        if charts.get(f.key):
            _picture(s, io.BytesIO(charts[f.key]), MARGIN, BODY_TOP, left_w, int(BODY_H))
        side = MARGIN + left_w + Inches(0.25)
        width = BODY_W - left_w - Inches(0.25)
        text = [("근거", dict(size=13, bold=True))] + [("•  " + d, dict(size=11)) for d in f.details]
        text_h = min(Inches(2.6), Inches(0.45) + Inches(0.4) * len(f.details))
        _text(s, side, BODY_TOP, width, text_h, text)
        if f.table:
            header, rows = f.table
            top = BODY_TOP + text_h + Inches(0.15)
            room = BODY_TOP + BODY_H - Inches(0.35) - top
            fit = max(3, int(room / Inches(0.34)) - 1)
            cols = min(len(header), 5)
            cut = len(rows) > fit or len(header) > cols
            # Periods: the latest ones matter most.  Other tables are already sorted by size.
            rows = rows[-fit:] if f.kind == TREND_KIND else rows[:fit]
            _table(s, side, top, width, header[:cols], [r[:cols] for r in rows],
                   size=9 if cols <= 3 else 8, left_cols=(0,))
            if cut:
                note = ("최근 기간만 표시 · " if f.kind == TREND_KIND and len(f.table[1]) > fit else "")
                _text(s, side, BODY_TOP + BODY_H - Inches(0.3), width, Inches(0.3),
                      [(note + "표 전체는 Excel 보고서의 ‘분석 결과’ 시트에 있습니다.", dict(size=9, color=MUTED))])
    cond = conditions(result)
    s = deck.slide(("분석 조건 · " if cond else "") + "데이터 품질 · 엑셀을 읽은 방식",
                   "분석 결과를 믿고 쓸 수 있는지 분석 대상과 데이터 상태를 확인", result.quality[0])
    lines = []
    if cond:
        lines += [("분석 조건 (사용자 지정)", dict(size=14, bold=True))] + [("•  " + c, dict(size=12)) for c in cond]
        lines += [("", {})]
    lines += [("데이터 품질", dict(size=14, bold=True))] + [("•  " + q, dict(size=12)) for q in result.quality]
    lines += [("", {}), ("엑셀을 읽은 방식", dict(size=14, bold=True))]
    lines += [("•  " + n, dict(size=12)) for n in ds.notes] or [("•  특별히 바꾼 내용이 없습니다.", dict(size=12))]
    _text(s, MARGIN, BODY_TOP, BODY_W, BODY_H, lines, align=PP_ALIGN.LEFT)
    path = Path(folder) / f"{_stem(result)}.pptx"
    temp = path.with_name("." + path.stem + ".tmp.pptx")
    try:
        deck.prs.save(str(temp))
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return path


_unused = (DATE, IDENT, KINDS, TEXT, fmt)
