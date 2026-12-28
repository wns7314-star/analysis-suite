"""읽기 결과를 한 파일짜리 HTML로 씀 (오프라인, 외부 연결 없음).  문제를 누르면 표의 그 칸으로 이동한다."""
from collections import Counter
from html import escape

from openpyxl.utils import get_column_letter

from mes_reader import CHECK, DONE_NO, ERROR, FIELDS, INFO, is_no, show

ROW_LIMIT, ISSUE_LIMIT = 300, 1000
CLASS = {ERROR: "err", CHECK: "chk", INFO: "inf"}
STYLE = """
body{font:14px/1.5 'Malgun Gothic',sans-serif;margin:0;background:#f5f7f6;color:#1d2a26}
main{max-width:1280px;margin:auto;padding:16px}h1{font-size:20px;margin:0}h2{font-size:16px;margin:24px 0 8px}
.sub{color:#55635e}.big{font-size:17px;font-weight:700;margin:10px 0}
.box{overflow:auto;max-height:46vh;background:#fff;border:1px solid #cfd8d4}
table{border-collapse:separate;border-spacing:0;white-space:nowrap}td,th{border:solid #dfe5e2;border-width:0 1px 1px 0;padding:4px 8px;text-align:left}
thead th{background:#e4eee5;position:sticky;top:0;z-index:2}.grid tbody th{background:#eef2f0;position:sticky;left:0;z-index:1}
#issues td.msg{white-space:normal;min-width:320px}
thead th:first-child{left:0;z-index:4}
.grid th:first-child{min-width:34px}
.grid .lot{position:sticky;left:51px;z-index:1}.grid .fin{position:sticky;right:0;z-index:1;border-left:2px solid #9fb0a8}
.grid thead .lot,.grid thead .fin{z-index:3}.grid td.lot:not([class*=" "]),.grid td.fin:not([class*=" "]){background:#fff}
#tat td:nth-child(1),#tat th:nth-child(1){position:sticky;left:0;min-width:28px;z-index:1}#tat td:nth-child(4),#tat th:nth-child(4){position:sticky;left:45px;z-index:1}
#tat thead th:nth-child(1),#tat thead th:nth-child(4){z-index:3}#tat td:nth-child(1),#tat td:nth-child(4){background:#fff}
.unk{background:#e6e6e6}
.err{background:#fbd9d5}.chk{background:#fdeebd}.inf{background:#dfeaf7}.tag{padding:1px 8px;border-radius:9px}
a{color:#1761cc}td:target{outline:3px solid #1761cc;outline-offset:-3px}
.grid td{scroll-margin:36px 190px 8px 190px}
"""


def page(title, body):
    return (f'<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{escape(title)}</title><style>{STYLE}</style><main>{body}</main></html>")


def headline(result):
    n = Counter(i.level for i in result.issues)
    groups = result.groups()                          # 같은 LOT 충돌은 행이 여럿이어도 1건
    usable = sum(not members[0].unusable for members in groups)
    waiting = sum(not members[0].unusable and not members[0].dates for members in groups)
    return (f"LOT {len(groups)}건 중 {usable}건은 시간 계산에 쓸 수 있고{f"(그중 {waiting}건은 아직 투입 전)" if waiting else ""}, {len(groups) - usable}건은 값을 고쳐야 해요. "
            f"오류 {n[ERROR]} · 확인 {n[CHECK]} · 참고 {n[INFO]}")


def result_html(book, result):
    lay, s = result.layout, book.sheet(result.layout.sheet)
    letter = get_column_letter
    rank = {ERROR: 0, CHECK: 1, INFO: 2}
    marks = {}
    for i in result.issues:
        if i.sheet == s.name:
            marks.setdefault((i.row, i.col), []).append(i)
    cols = sorted({*lay.fields.values(), *range(lay.process_start, lay.process_end + 1)})
    data = sorted({r for r, c in s.cells if r >= lay.data_row and c in cols} | {r for r, _ in marks if r >= lay.data_row})
    flagged = [r for r in data if any((r, c) in marks for c in cols)]
    if len(data) > ROW_LIMIT:                         # 심한 문제가 있는 행을 먼저 남김
        flagged.sort(key=lambda r: min(rank[i.level] for c in cols for i in marks.get((r, c), [])))
        keep = set(flagged[:ROW_LIMIT])
        keep.update([r for r in data if r not in keep][:ROW_LIMIT - len(keep)])
        shown = sorted(keep)
    else:
        shown = data
    visible = {(r, c) for r in [*range(lay.header_row, lay.header_row + 3), *shown] for c in cols}

    done = [p.col for p in result.processes if is_no(p, DONE_NO)]
    fixed = {lay.fields["조회대상 LOT"]: "lot", **({done[-1]: "fin"} if done else {})}    # 가로로 밀어도 보이는 열

    def cell(r, c, v):
        found = marks.get((r, c), [])
        cls = " ".join(filter(None, (CLASS[min(found, key=lambda i: rank[i.level]).level] if found else "", fixed.get(c))))
        tip = escape(" / ".join(f"{i.kind}: {i.message}" for i in found), quote=True)
        return f'<td id="{letter(c)}{r}" class="{cls}" title="{tip}">{escape(show(v))}</td>'

    ranked = sorted(result.issues, key=lambda i: rank[i.level])
    rows = []
    for i in ranked[:ISSUE_LIMIT]:
        link = f'<a href="#{i.cell}">{i.cell}</a>' if i.sheet == s.name and (i.row, i.col) in visible else i.cell
        rows.append(f'<tr><td><span class="tag {CLASS[i.level]}">{i.level}</span></td><td>{escape(i.sheet)}</td><td>{link}</td><td>{escape(i.column)}</td>'
                    f"<td>{escape(i.kind)}</td><td>{escape(i.value)}</td><td class=msg>{escape(i.message)}</td></tr>")
    more = f'<p class="sub">문제 {len(ranked)}건 중 심한 순서로 {ISSUE_LIMIT}건만 보여요.</p>' if len(ranked) > ISSUE_LIMIT else ""
    cut = f'<p class="sub">데이터 {len(data)}행 중 심한 문제가 있는 행을 먼저 골라 {len(shown)}행만 보여요.</p>' if len(shown) < len(data) else ""
    mapping = " · ".join(f"{letter(lay.fields[f])} {escape(f)}" for f in FIELDS)
    grid = "".join(f"<tr><th>{r}</th>" + "".join(cell(r, c, s.head(r, c) if r < lay.data_row else s.get(r, c)) for c in cols) + "</tr>"
                   for r in [*range(lay.header_row, lay.header_row + 3), *shown])
    c = result.counts
    return page("MES 읽기 미리보기", f"""
<h1>MES 읽기 미리보기</h1><div class="sub">{escape(book.path.name)} · {result.ref_text}</div>
<p class="big">{headline(result)}</p>
<div>열 맞추기({escape(lay.how)}): '{escape(lay.sheet)}' 시트 제목 {lay.header_row}~{lay.header_row + 2}행, 데이터 {lay.data_row}행부터<br>
{mapping} · 공정 {letter(lay.process_start)}~{letter(lay.process_end)} ({len(result.processes)}개)</div>
<div class="sub">입력 {result.input_rows}행 (똑같은 행 {result.duplicates} 제외) · 진행일 {c['전체']}칸 = 읽음 {c['읽음']} + 기준 시각 뒤 {c['기준 시각 뒤']} + 오류 {c['오류']} + 빈칸 표시 {c['빈칸 표시']} · TAT 기준 {len(result.targets)}개</div>
<h2>문제 목록</h2>{more}<div class="box"><table id="issues"><thead><tr><th>정도<th>시트<th>칸<th>열<th>종류<th>원래 값<th>설명</tr></thead><tbody>{''.join(rows) or '<tr><td colspan=7>문제 없음</td></tr>'}</tbody></table></div>
<h2>원본 표</h2>{cut}<div class="box"><table class="grid"><thead><tr><th></th>{''.join(f'<th class="{fixed.get(x, "")}">{letter(x)}</th>' for x in cols)}</tr></thead><tbody>{grid}</tbody></table></div>""")


def layout_html(book, error, command):
    """열을 못 맞췄을 때: 무엇이 없는지 + 시트 앞부분을 행·열 번호와 함께 보여 줌."""
    parts = [f"<h1>열 맞추기가 필요해요</h1><p class=big>{escape(str(error))}</p>"]
    if error.found:
        parts.append("<p>찾은 항목: " + " · ".join(f"{get_column_letter(c)} {escape(f)}" for f, c in error.found.items()) + "</p>")
    parts.append(f"<p>아래 표에서 행 번호와 열 글자를 보고 지정해 주세요. 예:</p><p><code>{escape(command)}</code></p>")
    sheets = [s for n, s in book.sheets.items() if error.sheet in (None, n)]
    for s in sheets[:5]:
        cols = range(1, min(s.max_col, 20) + 1)
        parts.append(f"<h2>{escape(s.name)}</h2><div class=box><table class=grid><thead><tr><th></th>"
                     + "".join(f"<th>{get_column_letter(c)}</th>" for c in cols) + "</tr></thead><tbody>"
                     + "".join(f"<tr><th>{r}</th>" + "".join(f"<td>{escape(show(s.get(r, c)))}</td>" for c in cols) + "</tr>"
                               for r in range(1, min(s.max_row, 12) + 1)) + "</tbody></table></div>")
    return page("열 맞추기 필요", "".join(parts))
