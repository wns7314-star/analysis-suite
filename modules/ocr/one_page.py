"""정상·불량 비교 1페이지 요약 (도구 재편 단계 6, 시안 5절 · 9절 5: HTML, EDS 보고서와 같은 방식).

A4 한 장, 위에서부터: 제목(분석 건) · 날짜 → 결론(항목별 한 줄, 기준 초과 강조) → 비교표 축소판 → 대표 이미지
(정상 1 · 불량 1, 두 장 겹쳐 비교 캡처가 있으면 그것) → 주의 배지 → EDS 비교 결과가 있으면 성분 차이 한 줄.

입력은 비교표기록.json과 같은 구조(tag_compare.record) — 화면·Excel·기록·요약이 같은 수치. 나중에 보고서 조립기가
같은 데이터로 다시 쓸 수 있게 데이터(record)와 그리기(build)를 나눴다. 이미지는 파일 안에 넣어(한 파일로 전달) 크게
줄인다. 이 모듈은 가볍게(측정 엔진을 불러오지 않음) — 허브의 통합보고서·PPT도 같은 표 함수를 쓴다.
"""
from __future__ import annotations

import base64
import html
import io
from pathlib import Path

HEADS = ("항목", "정상 평균 (장)", "불량 평균 (장)", "차이 (불량−정상)", "변화율", "기준", "판정")
PAIR_LABEL = "└ 같은 패널 쌍"
PICTURE_MAX = 900          # px, the longer side of a picture put in the page
MAX_ITEMS = 8              # 한 장에 들어가는 항목 수 (피클 #115 ③: 9항목+쌍 줄부터 A4 2쪽) — 나머지는 Excel 시트


def num(value) -> str:                       # 화면(tag_compare.num)과 같은 자리수
    return f"{value:.4g}" if value is not None else "—"


def signed(value) -> str:                    # 화면(tag_compare.signed)과 같음
    if value is None:
        return "—"
    text = f"{value:+.4g}"
    return "0" if text in ("+0", "-0") else text


def pct_text(value) -> str:
    return f"{value:+.1f}%" if value is not None else "—"


def shown_items(data, limit=None):
    """한 장에 실을 항목: 기준 초과 항목을 먼저 남기고 원래 순서대로, 많으면 limit개까지."""
    items = list(data.get("items") or [])
    if limit is None or len(items) <= limit:
        return items
    over = [i for i in items if (i.get("judgement") or {}).get("level") == "over"]
    keep = set(map(id, (over + [i for i in items if i not in over])[:limit]))
    return [i for i in items if id(i) in keep]


def table(data, limit=None):
    """[(level, cells)] — 비교표 축소판 (화면 상세 표에서 단위·비고 칸만 뺀 것). level 'over'면 강조.
    쌍 줄은 화면의 비고(‘차이 평균 · N쌍’)를 이름에 함께 적는다 (피클 #115 ①)."""
    rows = []
    for item in shown_items(data, limit):
        crit = (item.get("criterion") or {}).get("text") or ""
        judgement = item.get("judgement") or {}
        rows.append((judgement.get("level", "none"), [
            item.get("label", ""), f"{num(item.get('normal_mean'))} ({item.get('normal_n', 0)})",
            f"{num(item.get('defect_mean'))} ({item.get('defect_n', 0)})", signed(item.get("diff")),
            pct_text(item.get("pct")), crit, judgement.get("text", "")]))
        if item.get("pairs") and item.get("pair_diff") is not None:
            rows.append(("pair", [f"{PAIR_LABEL} · 차이 평균 · {item['pairs']}쌍", "", "",
                                  signed(item.get("pair_diff")), "", "", ""]))
    return rows


def _picture(path):
    """data URI of a picture made small, or None when it cannot be opened."""
    try:
        from PIL import Image, ImageOps
        with Image.open(path) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
        image.thumbnail((PICTURE_MAX, PICTURE_MAX))
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=85)
        return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
    except Exception:
        return None


def _figure(label, path):
    uri = _picture(path) if path else None
    e = html.escape
    if uri is None:
        return f'<figure class="missing"><div>이미지를 열 수 없음 · {e(Path(str(path or "")).name)}</div></figure>'
    return f'<figure><img src="{uri}" alt="{e(label)}"><figcaption>{e(label)}</figcaption></figure>'


STYLE = """
@page { size: A4; margin: 12mm; }
* { box-sizing: border-box; }
body { font-family: "맑은 고딕", "Malgun Gothic", sans-serif; color: #222; margin: 0; }
.page { max-width: 186mm; margin: 0 auto; padding: 4mm 0; }
header { border-bottom: 2px solid #222; padding-bottom: 2mm; margin-bottom: 4mm; display: flex;
         justify-content: space-between; align-items: baseline; }
h1 { font-size: 18pt; margin: 0; }
.date { color: #666; font-size: 10pt; }
h2 { font-size: 11pt; color: #555; margin: 4mm 0 1.5mm; }
.conclusions { margin: 0; padding-left: 5mm; font-size: 11.5pt; }
.conclusions li { margin: 1mm 0; }
.conclusions li.over { color: #C0392B; font-weight: bold; }
.conclusions li.over b { background: #C0392B; color: #fff; padding: 0 1.5mm; border-radius: 1mm; margin-right: 1.5mm; }
.sample { color: #666; font-size: 9.5pt; margin-top: 1mm; }
table.table { border-collapse: collapse; width: 100%; font-size: 9.5pt; }
.table th, .table td { border: 1px solid #ccc; padding: 1.2mm 1.5mm; text-align: center; }
.table th { background: #EAF1F6; }
.table td:first-child, .table td:last-child { text-align: left; }
.table tr.over td { color: #C0392B; font-weight: bold; background: #FDF0EE; }
.table tr.ok td:last-child { color: #1E7B34; font-weight: bold; }
.table tr.pair td { color: #555; font-size: 9pt; }
.pictures { display: flex; gap: 4mm; }
figure { flex: 1; margin: 0; text-align: center; }
figure img { max-width: 100%; max-height: 70mm; border: 1px solid #ddd; }
figcaption { font-size: 9pt; color: #444; margin-top: 1mm; }
figure.missing div { border: 1px dashed #bbb; padding: 12mm 2mm; color: #777; font-size: 9pt; }
.cut { color: #555; font-size: 9pt; margin-top: 1mm; }
.badges { margin: 0; padding-left: 5mm; color: #B54708; font-size: 9.5pt; }
.eds { font-size: 10pt; margin-top: 3mm; padding: 2mm; background: #F5F5F5; }
footer { color: #888; font-size: 8pt; margin-top: 4mm; }
@media print { .page { padding: 0; } }
"""


def build(data, *, title, date, capture=None, eds="") -> str:
    """data: tag_compare.record(...) 결과(비교표기록.json 내용). capture: (설명, 그림 경로) — 두 장 겹쳐 비교 캡처가
    있으면 정상·불량 대표 이미지 대신. eds: EDS 비교 성분 차이 한 줄."""
    e = html.escape
    lines = []
    for item in shown_items(data, MAX_ITEMS):
        if (item.get("judgement") or {}).get("level") == "over":
            lines.append(f'<li class="over"><b>기준 초과</b> {e(item.get("conclusion", ""))}</li>')
        else:
            lines.append(f'<li class="plain">{e(item.get("conclusion", ""))}</li>')
    head = "".join(f"<th>{e(h)}</th>" for h in HEADS)
    body = "".join(f'<tr class="{level}">' + "".join(f"<td>{e(c)}</td>" for c in cells) + "</tr>"
                   for level, cells in table(data, MAX_ITEMS))
    total = len(data.get("items") or [])
    cut = (f'<div class="cut">항목 {total}개 중 {MAX_ITEMS}개만 표시 — 전체는 Excel ‘정상·불량 비교표’ 시트</div>'
           if total > MAX_ITEMS else "")
    if capture:
        figures = _figure(capture[0], capture[1])
    else:
        rep = data.get("representative") or {}
        figures = "".join(_figure(f"{word} · {Path(rep[key]).name}", rep[key])
                          for key, word in (("normal", "정상"), ("defect", "불량")) if rep.get(key))
    badges = "".join(f"<li>{e(b)}</li>" for b in data.get("badges") or [])
    parts = [
        "<!DOCTYPE html>", '<html lang="ko"><head><meta charset="utf-8">',
        f"<title>{e(title)} · 정상·불량 비교 1페이지 요약</title><style>{STYLE}</style></head><body>",
        '<div class="page">',
        f'<header><h1>{e(title)}</h1><span class="date">정상·불량 비교 요약 · {e(date)}</span></header>',
        '<h2>결론</h2>', f'<ul class="conclusions">{"".join(lines)}</ul>',
        f'<div class="sample">정상 {data.get("normal_images", 0)}장 · 불량 {data.get("defect_images", 0)}장 기준</div>',
        '<h2>비교표</h2>', f'<table class="table"><tr>{head}</tr>{body}</table>{cut}',
        '<h2>대표 이미지</h2>', f'<section class="pictures">{figures}</section>',
    ]
    if badges:
        parts += ['<h2>주의</h2>', f'<ul class="badges">{badges}</ul>']
    if eds:
        parts.append(f'<div class="eds">{e(eds)}</div>')
    parts.append('<footer>숫자는 저장할 때의 확정값입니다. 확인 필요 값은 평균과 판정에서 빼고 뺀 개수를 적었습니다. '
                 '차이 = 불량 평균 − 정상 평균.</footer>')
    parts.append("</div></body></html>")
    return "\n".join(parts)
