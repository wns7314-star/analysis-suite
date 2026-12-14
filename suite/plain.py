"""Plain words for every result: the easy conclusion and its reason first, the technical terms kept beside them.

No numbers are decided here: explain() only words a state the common result (suite.inference) already decided.
Kept free of numpy/scipy so the suite's case report can use it."""
from __future__ import annotations

DIFFERENT, EQUIVALENT, INCONCLUSIVE = "차이 있음", "실무적으로 동등", "판단 불가"
DELTA_PENDING, NO_DELTA = "Δ 확인 필요", "Δ 미설정"


def fmt(v):
    if v is None:
        return "-"
    try:
        return f"{float(v):.4g}"
    except (TypeError, ValueError):
        return str(v)


TERMS = {   # term → what it means, said plainly; the term is kept, the plain words go first
    "95% CI": "차이의 예상 범위 — 0과 비교해 차이가 있는지 봄",
    "90% CI": "동등 판정용 예상 범위 — 실무 기준 Δ와 비교해 같은지 봄",
    "p값": "차이가 전혀 없다고 가정할 때 이만큼 이상의 차이가 관찰될 확률 (작을수록 ‘차이 없음’ 가정과 맞지 않음)",
    "보정 후 p": "여러 쌍·항목을 한꺼번에 비교한 만큼 높여 잡은 p값 (보정했을 때만 표시)",
    "Δ": "실무에서 신경 쓸 크기 기준 — 이보다 작은 차이는 실무상 같은 것으로 봄",
}
GLOSSARY = [f"{k}: {v}" for k, v in TERMS.items()]


def gloss(text):
    """The technical sentence with each term led by plain words: '차이의 예상 범위(95% CI) …'.  Only words are
    added; no number or rule changes.  A corrected p is named so only where the sentence already says so."""
    text = text.replace("95% CI", "차이의 예상 범위(95% CI)").replace("90% CI", "동등 판정용 범위(90% CI)")
    text = text.replace("보정 후 p", "여러 번 비교한 만큼 보정한 p값(보정 후 p)")
    return text.replace("Δ ±", "실무 기준 Δ ±")


# How to read a conclusion — the same rules explain() words for each result (one text, shown in the tool)
READING_GUIDE = (
    "결론 읽는 법 · 차이와 신뢰구간(CI)을 실무 임계값 Δ와 비교합니다 · "
    f"{DIFFERENT}: 차이의 95% CI가 0을 포함하지 않고 90% CI가 ±Δ 밖 (여러 비교면 보정 p도 0.05 미만) · "
    f"{EQUIVALENT}: 90% CI 전체가 ±Δ 안 · "
    f"{INCONCLUSIVE}: 90% CI가 ±Δ 경계에 걸치거나 95% CI가 0을 포함 (독립 시료를 늘리면 결론이 날 수 있음) · "
    f"{DELTA_PENDING}: Δ가 아직 제안값이라 판정하지 않음 · "
    "판단 보류: 독립 시료(시료 ID·Lot)가 정해지지 않았거나 값이 부족해 CI를 낼 수 없음 · "
    "유의하지 않음은 ‘같음’이 아닙니다. Δ는 설정의 ‘실무 임계값 Δ’에서 바꿉니다(비우면 기준 평균의 5% 제안값). "
    "계산 근거는 ‘세부 근거’ 탭."
)


def explain(label, *, delta=None, unit="", cause="", scope="", corrected=False):
    """(easy conclusion, easy reason) for a final state, for anyone to read first.  label: the common result's
    verdict or summary label; cause: why it was held ('design', 'one_panel', 'few', 'lint', ...)."""
    d = f"±{fmt(delta)} {unit}".strip() if delta else ""
    crit = f"실무 기준(Δ {d})" if d else "실무 기준(Δ)"
    if label in (DIFFERENT, "일부 차이"):
        easy = (f"{scope}에서 차이가 있습니다" if scope else "두 그룹에 차이가 있습니다")
        why = (f"차이의 예상 범위(95% CI)가 0을 포함하지 않고, 동등 판정용 범위(90% CI)가 {crit} 밖에 있기 때문입니다"
               + (" · 여러 번 비교한 만큼 보정한 p값(보정 p)도 0.05보다 작습니다" if corrected else "")
               + (" · 나머지 비교까지 모두 다르다는 뜻은 아닙니다" if label == "일부 차이" else ""))
    elif label in (EQUIVALENT, "전체 동등"):
        easy = "실무상 차이가 거의 없어 같다고 봅니다"
        why = f"동등 판정용 범위(90% CI) 전체가 {crit} 안에 들어오기 때문입니다"
    elif label == INCONCLUSIVE:
        easy = "지금 데이터만으로는 같다고도 다르다고도 말할 수 없습니다"
        why = (f"동등 판정용 범위(90% CI)가 {crit}의 경계에 걸쳐 있거나, 차이의 예상 범위(95% CI)가 0을 포함해서입니다 · "
               "독립 시료를 더 모으면 판단할 수 있습니다")
    elif label == "부분 판정":
        easy = "일부 비교만 판정했고, 전체를 같다고 말할 수는 없습니다"
        why = scope or "판단을 보류한 비교가 남아 있어서입니다"
    elif label == DELTA_PENDING:
        easy = "실무 기준을 확인하면 판정합니다"
        why = f"실무에서 신경 쓸 크기 기준(Δ {d or '제안값'})이 아직 제안값이라 판정에 쓰지 않았습니다"
    elif label == NO_DELTA:
        easy = "실무 기준을 정하면 판정합니다"
        why = "얼마나 달라야 실무에서 의미가 있는지(Δ)가 정해지지 않았습니다"
    else:
        easy = "지금 데이터만으로는 판단을 보류합니다"
        why = {
            "design": "사진이 몇 개의 패널·시료·Lot에서 나왔는지 아직 확인하지 않아서입니다 · "
                      "같은 패널을 여러 번 찍은 사진은 독립된 표본이 아닙니다",
            "one_panel": scope or "같은 패널을 여러 번 찍은 사진이라 독립 표본이 너무 적어서입니다",
            "shared": scope or "같은 패널이 두 조건에 모두 들어 있어 두 그룹이 서로 독립이 아니기 때문입니다",
            "lint": "결론 문장 검사에서 문제가 있어 확정 판정을 내지 않았습니다",
            "few": "독립된 값이 부족하거나 값이 모두 같아 차이의 예상 범위를 계산할 수 없어서입니다",
        }.get(cause, scope or "독립된 값이 부족하거나 값이 모두 같아 차이의 예상 범위를 계산할 수 없어서입니다")
    return easy, "왜냐하면 " + why + "."
