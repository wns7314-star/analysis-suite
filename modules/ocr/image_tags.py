"""[정상]/[불량] 태그와 패널 번호 (도구 재편 단계 2, 시안 2026-12-14 2절).

규칙 (화면·저장·다음 단계의 비교표가 모두 이 모듈을 씀):
- 태그는 사용자가 눌러야 정해진다. 파일명의 ‘정상/Nor/불량/NG’는 제안으로만 보인다 (자동 지정 없음).
- 패널 번호는 비워 두면 ‘다른 패널’. 같은 번호에 정상 1장 + 불량 1장이면 한 쌍.
- 같은 번호에 정상(또는 불량)이 2장 이상이면 쌍으로 묶지 않고 경고만 한다 — 임의로 짝짓지 않는다.
- ‘사용’하지 않는 이미지는 세지도, 짝짓지도 않는다(태그는 그대로 남음).
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

NORMAL, DEFECT = "정상", "불량"
TAGS = (NORMAL, DEFECT)
TAG_FILE = "이미지_태그.json"
SCHEMA = 1

# 파일명 낱말 (대소문자 무시). 영문은 낱말 하나로 떨어져 있을 때만: ‘SNG01’·‘minor’는 아님.
_HINTS = {
    NORMAL: (re.compile(r"정상"), re.compile(r"(?<![a-z])(nor|normal)(?![a-z])", re.I)),
    DEFECT: (re.compile(r"불량"), re.compile(r"(?<![a-z])(ng|defect)(?![a-z])", re.I)),
}


def suggest_from_name(name: str) -> str:
    """파일명에서 읽은 제안: '정상' | '불량' | '' (양쪽 낱말이 다 있거나 없으면 제안하지 않음)."""
    stem = Path(str(name)).stem
    found = [tag for tag, patterns in _HINTS.items() if any(p.search(stem) for p in patterns)]
    return found[0] if len(found) == 1 else ""


def normalize_panel(text) -> str:
    """패널 번호: 1 이상의 정수만. '' → '' (다른 패널). 숫자가 아니면 ValueError."""
    text = str(text if text is not None else "").strip()
    if not text:
        return ""
    if not text.isdigit() or int(text) < 1:
        raise ValueError("패널 번호는 1 이상의 숫자로 적으세요")
    return str(int(text))


def _used(results):
    return [(i, r) for i, r in enumerate(results) if getattr(r, "selected", True)]


def summary(results) -> str:
    """‘정상 3장 · 불량 2장 · 미지정 1장’ — 사용하는 이미지 기준."""
    used = [r for _i, r in _used(results)]
    n = sum(getattr(r, "tag", "") == NORMAL for r in used)
    d = sum(getattr(r, "tag", "") == DEFECT for r in used)
    return f"정상 {n}장 · 불량 {d}장 · 미지정 {len(used) - n - d}장"


def panel_groups(results) -> dict:
    """{패널 번호: {'정상': [행], '불량': [행]}} — 번호가 있고 태그가 있는, 사용하는 이미지만."""
    groups: dict = {}
    for i, r in _used(results):
        panel, tag = getattr(r, "panel", ""), getattr(r, "tag", "")
        if panel and tag in TAGS:
            groups.setdefault(panel, {NORMAL: [], DEFECT: []})[tag].append(i)
    return groups


def _order(panel):
    return (0, int(panel)) if str(panel).isdigit() else (1, str(panel))


def pairs(results) -> dict:
    """{패널 번호: (정상 행, 불량 행)} — 같은 번호에 정상 1장 + 불량 1장일 때만."""
    return {p: (g[NORMAL][0], g[DEFECT][0]) for p, g in sorted(panel_groups(results).items(), key=lambda x: _order(x[0]))
            if len(g[NORMAL]) == 1 and len(g[DEFECT]) == 1}


def warnings(results) -> list:
    """짝이 애매한 번호마다 한 줄 (정상이 여럿, 불량이 여럿)."""
    out = []
    for panel, g in sorted(panel_groups(results).items(), key=lambda x: _order(x[0])):
        for tag in TAGS:
            if len(g[tag]) > 1:
                out.append(f"패널 {panel}에 {tag}이 {len(g[tag])}장입니다 — 번호를 확인하세요")
    return out


def panel_label(results, index) -> str:
    """이미지 목록의 패널 칸: ‘패널 3 · 쌍’ / ‘패널 3 · 확인’(애매) / ‘패널 3’ / ''."""
    r = results[index]
    panel = getattr(r, "panel", "")
    if not panel:
        return ""
    g = panel_groups(results).get(panel)
    if g and getattr(r, "selected", True) and getattr(r, "tag", "") in TAGS:
        if len(g[NORMAL]) > 1 or len(g[DEFECT]) > 1:
            return f"패널 {panel} · 확인"
        if len(g[NORMAL]) == 1 and len(g[DEFECT]) == 1:
            return f"패널 {panel} · 쌍"
    return f"패널 {panel}"


def next_panel_suggestion(results, index) -> str:
    """정상 행에 번호를 넣으면, 그 다음에 오는 번호 없는 불량 행에 같은 번호를 제안 (눌러야 확정).
    가장 가까운 앞쪽 정상 행의 번호가 아직 불량과 짝이 없을 때만."""
    r = results[index]
    if getattr(r, "tag", "") != DEFECT or getattr(r, "panel", ""):
        return ""
    groups = panel_groups(results)
    for j in range(index - 1, -1, -1):
        prev = results[j]
        if getattr(prev, "tag", "") == NORMAL and getattr(prev, "panel", "") and getattr(prev, "selected", True):
            g = groups.get(prev.panel, {NORMAL: [], DEFECT: []})
            return prev.panel if not g[DEFECT] else ""
    return ""


# ---------------------------------------------------------------- 저장·복원 (분석 건의 도구 결과 폴더)

def _key(path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def save_tags(folder, results) -> Path | None:
    """태그·패널 번호를 folder/이미지_태그.json에 저장. 이번 결과에 없는 이미지의 지난 기록은 그대로 둔다."""
    if not folder:
        return None
    path = Path(folder) / TAG_FILE
    images = load_tags(folder)
    for r in results:
        tag, panel = getattr(r, "tag", ""), getattr(r, "panel", "")
        key = _key(r.path)
        if tag or panel:
            images[key] = {"구분": tag, "패널": panel, "sha256": getattr(r, "source_sha256", ""),
                           "파일명": Path(r.path).name}
        else:
            images.pop(key, None)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps({"schema": SCHEMA, "images": images}, ensure_ascii=False, indent=2), "utf-8")
    os.replace(temp, path)
    return path


def load_tags(folder) -> dict:
    try:
        data = json.loads((Path(folder) / TAG_FILE).read_text("utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    return dict(data.get("images", {})) if isinstance(data, dict) and data.get("schema") == SCHEMA else {}


def restore_tags(folder, results) -> int:
    """저장된 태그·번호를 같은 원본(경로 + 판독 시점 SHA-256)에 다시 붙임. 원본이 바뀐 이미지에는 붙이지 않음.
    돌려준 값: 복원한 이미지 수."""
    if not folder:
        return 0
    images = load_tags(folder)
    restored = 0
    for r in results:
        saved = images.get(_key(r.path))
        if not saved:
            continue
        sha = getattr(r, "source_sha256", "")
        if saved.get("sha256") and sha and saved["sha256"] != sha:
            continue
        tag = saved.get("구분", "")
        try:
            panel = normalize_panel(saved.get("패널", ""))
        except ValueError:
            panel = ""
        r.tag = tag if tag in TAGS else ""
        r.panel = panel
        restored += bool(r.tag or r.panel)
    return restored
