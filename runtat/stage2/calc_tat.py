"""MES Excel → LOT별 TAT 판정 · 예상 완성일 표(HTML).  원본은 바꾸지 않는다.

  python runtat/stage2/calc_tat.py 파일.xlsx --ref 2026-12-18T08:00 --out TAT_미리보기.html
  열을 자동으로 못 맞추면 단계 1의 read_mes.py --save-preset 으로 저장한 양식을 --preset 으로 넘긴다.
종료 코드: 0 계산함, 2 열 맞추기 필요, 3 파일을 못 엶
"""
import argparse
import sys
from datetime import date
from html import escape
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent / "stage1"),
                str(Path(__file__).resolve().parents[2] / "modules/runtat")]
import mes_reader as M
import preview
import read_mes
import runtat_view as V
import tat_calc as T

COLOR = {T.GROUPS[0]: "err", T.WILL_OVER: "chk", T.GROUPS[2]: "err", T.CHECK: "inf", T.NO_FORECAST: "unk", T.NO_TARGET: "unk"}


def cell_text(name, v):
    if v is None:
        return ""
    if isinstance(v, date):
        return f"{v:%Y-%m-%d}"
    if name == "목표 차이(일)":
        return f"{v:+g}" if v else "0"
    return f"{v:g}" if isinstance(v, float) else str(v)


def headline(rows):
    n = T.summary(rows)
    going = sum(r.state == T.GOING for r in rows)
    return f"진행 중 {going}건 가운데 이미 초과 {n[T.GROUPS[0]]}건, 초과 예상 {n[T.WILL_OVER]}건"


def conflict_html(book, result, rows):
    """같은 LOT 충돌: 원본 행을 하나도 빼지 않고, 행끼리 값이 다른 칸만 골라 원본 값 그대로 보인다."""
    s, F = book.sheet(result.layout.sheet), result.layout.fields
    titles = {**{c: f for f, c in F.items()}, **{p.col: f"{p.no} {p.name}".strip() for p in result.processes}}
    body = ""
    for r in rows:
        if len(r.members) < 2:
            continue
        differ = [c for c in titles if len({M.text(s.get(x.row, c)) for x in r.members}) > 1]
        for x in r.members:
            cells = " · ".join(f"{M.get_column_letter(c)}{x.row} [{titles[c]}] {M.show(s.get(x.row, c)) or '빈 칸'}" for c in differ)
            body += "<tr>" + "".join(f"<td>{escape(str(v))}</td>" for v in (x.lot, x.model, x.pjt, x.row, cells)) + "</tr>"
    if not body:
        return ""
    return ('<h2>같은 LOT 충돌 (원본 행)</h2><div>LOT · 모델코드 · PJT가 같은데 내용이 다른 행이에요. 맞는 행 하나만 남기면 다시 계산돼요.</div>'
            '<div class="box"><table id="conflict"><thead><tr><th>조회대상 LOT</th><th>모델코드</th><th>PJT</th><th>행</th><th>행끼리 다른 칸</th></tr></thead>'
            f"<tbody>{body}</tbody></table></div>")


def reasons_html(result, rows):
    """'확인 필요'인 LOT마다 계산하지 못한 이유와 칸 주소."""
    body = "".join("<tr>" + "".join(f"<td>{escape(str(v))}</td>" for v in (r.lot.lot or "(빈 칸)", r.lot.model, T.COLUMNS["행"](r))) + f"<td class=msg>{escape(line)}</td></tr>"
                   for r in rows if r.group == T.CHECK for line in V.blockers(result, r))
    if not body:
        return ""
    return ('<h2>확인이 필요한 이유</h2><div class="box"><table id="reasons"><thead><tr><th>조회대상 LOT</th><th>모델코드</th><th>행</th><th>이유</th></tr></thead>'
            f"<tbody>{body}</tbody></table></div>")


def result_html(book, result, rows):
    n = T.summary(rows)
    head = "".join(f"<th>{escape(c)}</th>" for c in T.COLUMNS)
    body = "".join("<tr>" + "".join(
        f'<td class="{COLOR.get(r.group, "") if c in ("정렬 묶음", "판정") else ""}">{escape(cell_text(c, get(r)))}</td>' for c, get in T.COLUMNS.items())
        + "</tr>" for r in rows)
    counts = " · ".join(f"{g} {n[g]}" for g in T.GROUPS)
    return preview.page("TAT 판정 미리보기", f"""
<h1>TAT 판정 미리보기</h1><div class="sub">{escape(book.path.name)} · {result.ref_text}</div>
<p class="big">{headline(rows)}</p>
<div>LOT {n['LOT']}건 = {counts}</div>
<h2>LOT별 (급한 순서)</h2><div class="box" style="max-height:70vh"><table id="tat"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>
{reasons_html(result, rows)}{conflict_html(book, result, rows)}
<h2>읽는 법</h2><ul>
<li>TAT = 완성일 − 투입일, 경과 = 기준일 − 투입일. 투입일(1000번 진행일)은 0일이고, 목표보다 클 때만 초과예요.</li>
<li>목표 차이: +면 넘은 날, −면 남는 날. 진행 중이고 아직 안 넘은 LOT은 예상 TAT로 계산해요.</li>
<li>예상 완성일은 완성된 LOT들이 같은 공정을 끝낸 뒤 완성까지 걸린 날의 중앙값으로 계산한 추정이에요. 근거 LOT 수가 적으면 크게 틀릴 수 있어요.</li>
<li>예상 불가: 같은 모델의 완성 LOT이 없어 추정하지 않았어요. 기준 이내라는 뜻이 아니에요.</li>
<li>확인 필요: 원본 값에 오류가 있거나 같은 LOT이 서로 다른 내용으로 여러 행에 있어서 계산하지 않았어요. 충돌한 LOT은 행이 여럿이어도 1건으로 세고, 행끼리 다른 값은 ?로 보여요.</li></ul>""")


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file")
    ap.add_argument("--out", default="TAT_미리보기.html")
    ap.add_argument("--ref", type=read_mes.when, help="기준 시각 (기본: 지금). 날짜만 쓰면 그날 끝까지")
    ap.add_argument("--preset", help="단계 1에서 저장한 열 맞추기 (.json 또는 폴더)")
    a = ap.parse_args(argv)
    out = Path(a.out)
    if out.suffix.lower() not in (".html", ".htm"):
        ap.error("--out 은 .html 파일이어야 해요")                      # 원본 Excel을 덮어쓰지 않게
    try:
        book = M.Book(a.file)
        result = M.read(book, read_mes.choose_preset(book, a.preset) if a.preset else M.find_layout(book), a.ref)
    except M.ReadError as error:
        print(error)
        return 3
    except M.LayoutError as error:
        print(f"열 맞추기 필요 · {error}\nread_mes.py 로 열을 지정해 --save-preset 으로 저장한 뒤 --preset 으로 넘겨 주세요.")
        return 2
    rows = T.calculate(result)
    out.write_text(result_html(book, result, rows), encoding="utf-8")
    print(headline(rows))
    for r in rows:
        if r.group in T.GROUPS[:4]:
            print(f"  {r.rank}. {r.group} {r.lot.lot} ({r.lot.model} {T.COLUMNS['상세목적'](r)}, {T.COLUMNS['행'](r)}행)"
                  + (f" 목표 차이 {cell_text('목표 차이(일)', r.gap)}일" if r.gap is not None else ""))
    print(f"미리보기: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
