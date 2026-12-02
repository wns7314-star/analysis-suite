"""Evidence-led summaries, offline reports and an optional constrained model adapter."""

import base64
import csv
import html
import io
import json
import math
import os
import shutil
import uuid
from datetime import datetime
from urllib.parse import urlparse
import requests
from data_stats import fmt, GROUP, PAIR, CROSS, MATRIX, STAGES
from data_charts import WHY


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


def select_evidence(r, post=requests.post):
    # The model chooses references only. No model-generated quantity or executable content enters a report.
    url = os.getenv("ANALYSISSUITE_AI_URL", "")
    key = os.getenv("ANALYSISSUITE_AI_KEY", "")
    model = os.getenv("ANALYSISSUITE_AI_MODEL", "")
    u = urlparse(url)
    r["model_audit"] = {"상태": "로컬", "전송 항목": []}
    if not model or u.scheme != "https" or not u.hostname or u.username or u.password:
        return "승인된 HTTPS 모델 설정 없음 · 로컬 해석 적용"
    packet = {"N": r["chart"]["n"], "effect": r["effect"], "p": r["p"], "CI": r["ci"]}
    facts = {
        "N": f"유효 측정 {packet['N']}개",
        "effect": "관측 효과 " + fmt(r["effect"]),
        "p": "p값 " + fmt(r["p"]),
        "CI": "95% 구간 " + str(r["ci"]),
    }
    try:
        r["model_audit"] = {"상태": "요청 시도", "전송 항목": list(packet)}
        response = post(
            url,
            headers={"Authorization": "Bearer " + key} if key else {},
            timeout=(4, 15),
            allow_redirects=False,
            json={
                "model": model,
                "messages": [
                    {
                        "role": "system",
                        "content": "Choose up to three available non-null evidence keys for a brief. Reply with a JSON list of keys only.",
                    },
                    {"role": "user", "content": json.dumps(packet, allow_nan=False)},
                ],
            },
        )
        response.raise_for_status()
        keys = json.loads(response.json()["choices"][0]["message"]["content"])
        if (
            not isinstance(keys, list)
            or not 1 <= len(keys) <= 3
            or any(k not in facts or packet[k] is None for k in keys)
        ):
            raise ValueError()
        r["model_audit"]["상태"] = "근거 확인 완료"
        return "선택 모델 근거 요약 · " + " / ".join(facts[k] for k in dict.fromkeys(keys))
    except (requests.RequestException, KeyError, IndexError, TypeError, ValueError):
        return "모델 연결·근거 검증 실패 · 로컬 해석 적용"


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
    target = root / (datetime.now().strftime("%Y%m%d_%H%M%S_") + ident[:8])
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
        (temp / "재현기록.json").write_text(
            json.dumps(
                {"version": "1.6.0", "chart_type": kind, **r},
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
        sections = []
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
        css = 'body{max-width:920px;margin:36px auto;padding:0 20px;font:15px/1.55 "Malgun Gothic",sans-serif;color:#203f40}section{padding:16px 0;border-top:1px solid #cad8d4}h2{color:#156354}td{border-bottom:1px solid #d7e1de;padding:5px 12px}img{max-width:100%}.bars{max-width:560px}.bars i{height:6px;display:block;background:#51a596;border-radius:2px}.bars div{padding:3px 0}p{overflow-wrap:anywhere}'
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
