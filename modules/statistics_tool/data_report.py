"""Evidence-led summaries and offline reports (no external AI or network connection)."""

import base64
import csv
import html
import io
import json
import math
import shutil
import uuid
from datetime import datetime
from pathlib import Path
try:
    from suite.safe_output import check_output
except ImportError:  # the tool started on its own
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from suite.safe_output import check_output
from suite import inference as inf  # noqa: E402
from data_stats import fmt, GROUP, PAIR, CROSS, MATRIX, STAGES
from data_charts import WHY
from data_verdict import verdict


def recommended(r):
    mode = r["chart"]["mode"]
    if any("Lot이 완전히" in n for n in r["notes"]):
        return "각 설비에 같은 Lot을 나누어 배정한 확인 측정을 추가하세요."
    if mode == PAIR:
        return "독립 패널에서 같은 위치·조건의 정상/불량 쌍을 추가해 쌍별 차이의 재현성을 확인하세요."
    return "같은 측정 정의를 사용해 독립 시료 또는 다음 Lot에서 재측정하세요."


def stage_text(r):
    c = r["config"]
    g = r["chart"]
    met = dict(r["metrics"])
    u = g["unit"]
    eff = r["effect"]
    msg = (
        f"효과 {fmt(eff)}" + (" " + u if g["mode"] in (GROUP, PAIR) else "")
        if eff is not None
        else "개별 값과 기술통계를 확인하세요."
    )
    return [
        [
            c.get("question") or c["mode"],
            f"측정값 {g['y']} · 조건 {g['x'] or '전체'}",
            f"분석 단위 {c.get('id') or '행'} · 목표 {c.get('goal','기술 요약')}",
        ],
        [
            f"선택 범위 {met['선택 범위 행 수']}행 · 유효 측정 {g['n']}개",
            f"동일 행 후보 {met['동일 행 중복 후보(보존)']}개 · 기본 보존",
            f"제외·변환 기록 {len(r['log'])}건",
        ],
        [r["method"], WHY[c["mode"]], "분석 단위와 그룹·대응 키를 확인하세요."],
        [
            msg,
            (
                ("관측 평균 기준 후보 · " + str(met["관측 평균 기준 후보 조건"]))
                if "관측 평균 기준 후보 조건" in met
                else "관측 범위 결과"
            ),
            (
                ("규격 이탈 · " + str(met["규격 이탈 / 유효 원시값"]))
                if "규격 이탈 / 유효 원시값" in met
                else "유효 표본과 산포를 함께 검토하세요."
            ),
        ],
        [
            "확인된 사실 · " + (msg if eff is not None else f"유효 측정 {g['n']}개"),
            "가능한 해석 · " + (r["notes"][0] if r["notes"] else "관측 자료의 연관성을 보여줍니다."),
            "추가 측정 · " + recommended(r),
        ],
    ]


def stage_bars(r, stage):
    m = dict(r["metrics"])
    if stage == "Define":
        return [
            ("원본 범위 행", m["원본 범위 행 수"]),
            ("필터 통과 행", m["선택 범위 행 수"]),
            ("유효 측정값", r["chart"]["n"]),
        ]
    if stage == "Identify":
        return [
            ("중복 후보", m["동일 행 중복 후보(보존)"]),
            ("IQR 표시점", m.get("IQR 표시 수(집계점)", 0)),
            *list(r["excluded"].items())[:6],
        ]
    if stage == "Verify":
        if r["chart"]["pairs"]:
            return [("완전한 쌍", m["완전한 쌍"]), ("짝 누락", m["짝이 빠진 단위"])]
        if "평균" in m:
            return [("전체 평균", m["평균"]), ("표시점 제외 평균", m["표시점 제외 후 평균"])]
        return [("유효 측정값", r["chart"]["n"]), ("집계 후 분석점", m["집계 후 분석점 수"])]
    return []


def bar_html(data):
    span = max([abs(float(v)) for _, v in data if v is not None] + [1e-12])
    return (
        '<div class="bars">'
        + "".join(
            "<div>"
            + html.escape(k)
            + " <b>"
            + html.escape(fmt(v))
            + '</b><i style="width:'
            + str(round(abs(v) / span * 80, 2))
            + '%"></i></div>'
            for k, v in data
            if v is not None
        )
        + "</div>"
    )


def report_rows(r):
    yield ["지표", "결과"]
    yield from r["metrics"]
    c = r["chart"]
    if r["tables"]:
        yield []
        yield (
            ["조건", "분석점 수", "평균", "중앙값", "표준편차", "규격 이탈/원시값"]
            if c["mode"] != CROSS
            else ["조건", "범주", "건수", "분모", "비율(%)"]
        )
        yield from r["tables"]
    if c["mode"] == MATRIX:
        yield ["변수 A", "변수 B", "Pearson r", "유효 표본"]
        for a, row in zip(c["columns"], c["matrix"]):
            for b, (v, n) in zip(c["columns"], row):
                yield [a, b, v, n]
    if c["pairs"]:
        yield [*c["names"], "대응 차이"]
        for a, b in c["pairs"]:
            yield [a, b, b - a]


def export(project, r, png, kind):
    root = project.output_dir("statistics_tool")
    ident = uuid.uuid4().hex
    temp = root / ("." + ident)
    target = check_output(root / (datetime.now().strftime("%Y%m%d_%H%M%S_") + ident[:8]), (), project)
    temp.mkdir()

    def esc(v):
        return html.escape(fmt(v))

    def safe(v):
        return "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v

    def writecsv(name, rows):
        with (temp / name).open("w", encoding="utf-8-sig", newline="") as f:
            out = csv.writer(f)
            for row in rows:
                out.writerow([safe(v) for v in row])

    try:
        rows = list(report_rows(r))
        writecsv("분석표.csv", rows)
        writecsv("전처리.csv", [["출처 행", "열", "사유 또는 변환"], *r["log"]])
        writecsv(
            "사용값.csv", [["출처 행", "측정 열", "표준화 값", "단위", "분석 단위"], *r.get("trace", [])]
        )
        (temp / "차트.png").write_bytes(png)
        (temp / "재현기록.json").write_text(
            json.dumps(
                {"version": "1.7.0", "chart_type": kind, **r},
                ensure_ascii=False,
                allow_nan=False,
                indent=1,
            ),
            "utf-8",
        )
        table = "".join(
            "<tr>" + "".join("<td>" + esc(v) + "</td>" for v in row) + "</tr>" for row in rows
        )
        graph = base64.b64encode(png).decode("ascii")
        plot = (
            '<img alt="'
            + esc(kind)
            + '" src="data:image/png;base64,'
            + graph
            + '"><p>'
            + esc(WHY[r["chart"]["mode"]])
            + " · 필터 "
            + esc(r["config"].get("filters", {}))
            + "</p>"
        )
        details = [
            json.dumps(r["source"], ensure_ascii=False, indent=2),
            "전체 전처리 이력은 전처리.csv에서 확인할 수 있습니다.",
            r["method"],
            "",
            "현재 파일 내부 검증 · " + r.get("model", "로컬 규칙 해석") + " · " + " ".join(r["notes"]),
        ]
        v = verdict(r)
        sections = [
            '<section class="verdict"><h2>판단 요약 · '
            + html.escape(v["label"])
            + "</h2><p class=\"headline\">"
            + html.escape(v.get("plain") or v["headline"])
            + "</p><p>" + html.escape(v.get("why", "")) + "</p>"
            + "<p>자세히 · " + html.escape(v.get("glossed") or v["headline"]) + "</p><ul>"
            + "".join("<li>" + html.escape(e) + "</li>" for e in v["evidence"])
            + "</ul>"
            + ("<p>주의 · " + html.escape(v["caution"]) + "</p>" if v["caution"] else "")
            + ("<p>다음 확인 · " + html.escape(v["next"]) + "</p>" if v["next"] else "")
            + "<p>용어 풀이 · " + html.escape(" · ".join(v.get("glossary") or [])) + "</p>"
            + "</section>"
        ]
        t2 = r.get("test") or {}
        design = [("분석 단위", f"{t2.get('unit') or '행'}" + (f" ({t2['n_units']}개)" if t2.get("n_units") else "")),
                  ("짝지음·독립성", "대응(같은 시료의 두 조건)" if t2.get("paired") else
                   "독립 단위 (사용자 확인)" if (t2.get("design") or {}).get("independent") else
                   "독립성 미확정 · 행 단위 기술통계만 (추론 없음)"),
                  ("분석 상태", t2.get("state") or "-"),
                  ("짝이 빠진 단위", (", ".join((t2.get("design") or {}).get("incomplete") or []) or "없음")
                   + " (추론은 완전한 쌍만 사용)" if t2.get("paired") else "해당 없음"),
                  ("검정과 선택 이유", f"{t2.get('method') or r['method']} · {t2.get('reason') or '-'}"),
                  ("추정", f"{t2.get('estimate') or '-'}"
                   + (f" {fmt(r.get('effect'))} (95% CI {fmt(t2['ci95'][0])} ~ {fmt(t2['ci95'][1])})" if t2.get("ci95") else "")),
                  ("다중 비교 보정", (t2.get("correction") or "-")
                   + (f" · 보정 p {fmt(t2['p_adj'])}" if t2.get("p_adj") is not None else "")),
                  *([("쌍별 결과 (" + (t2.get("correction_name") or "-") + ")",
                      " · ".join(f"{x['b']} − {x['a']}: {x.get('verdict')} · 보정 p {fmt(x.get('p_adj'))}"
                                 + (f" (보정 전 p {fmt(x['p_raw'])})" if x.get("p_raw") is not None else "")
                                 + f" · {x.get('correction_name') or '-'}" for x in t2["pairs"]))]
                    if t2.get("pairs") else []),
                  *([("전체 판정", f"{t2['summary']['label']} · {t2['summary']['text']}")] if t2.get("summary") else []),
                  ("실무 임계값 Δ", (f"±{fmt(t2['delta'])} · {t2.get('delta_note') or ''}"
                                    + ("" if t2.get("delta_confirmed") else " · 미확인(판정에 쓰지 않음)")
                                    if t2.get("delta") else "미설정")
                   + (f" → {t2['verdict']}" if t2.get("verdict") else "")),
                  ("판정 규칙", inf.RULE_TEXT),
                  ("부트스트랩", (f"{t2['bootstrap']['B']}회 · 시드 {t2['bootstrap']['seed']} · {t2['bootstrap']['interval']}"
                                if t2.get("bootstrap") else "사용 안 함")),
                  ("도구 버전", t2.get("version") or "-"),
                  ("입력 파일 SHA-256", str(r.get("source", {}).get("sha256", "-")))]
        sections.append('<section><h2>분석 설계·재현 정보</h2><table>'
                        + "".join(f"<tr><td>{html.escape(k)}</td><td>{html.escape(str(v))}</td></tr>" for k, v in design)
                        + "</table></section>")
        for title, lines, detail in zip(STAGES, stage_text(r), details):
            graphic = (
                plot
                if title == "Design"
                else (
                    "<table>" + table + "</table>"
                    if title == "Optimize"
                    else bar_html(stage_bars(r, title))
                )
            )
            sections.append(
                "<section><h2>"
                + title
                + "</h2><ul>"
                + "".join("<li>" + esc(z) + "</li>" for z in lines)
                + "</ul>"
                + graphic
                + "<p>"
                + esc(detail)
                + "</p></section>"
            )
        css = 'body{max-width:920px;margin:36px auto;padding:0 20px;font:15px/1.55 "Malgun Gothic",sans-serif;color:#203f40}section{padding:16px 0;border-top:1px solid #cad8d4}h2{color:#156354}td{border-bottom:1px solid #d7e1de;padding:5px 12px}img{max-width:100%}.bars{max-width:560px}.bars i{height:6px;display:block;background:#51a596;border-radius:2px}.bars div{padding:3px 0}p{overflow-wrap:anywhere}.verdict{background:#f3f8f6;padding:16px 20px;border-radius:8px;border:0}.headline{font-size:19px;font-weight:700}'
        (temp / "분석보고서.html").write_text(
            '<!doctype html><html lang="ko"><meta charset="utf-8"><title>측정 데이터 분석</title><style>'
            + css
            + "</style><h1>측정 데이터 분석</h1><p>"
            + esc(project.name)
            + "</p>"
            + "".join(sections)
            + "</html>",
            "utf-8",
        )
        temp.rename(target)
        return target
    finally:
        if temp.exists():
            shutil.rmtree(temp)
