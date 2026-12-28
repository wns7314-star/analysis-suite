"""보고용 1장 요약 (Tk 없음).  화면이 보여 준 결과를 그대로 굳혀서 A4 가로 그림 한 장과 글로 만든다.

    report = build(view, rows, chip, find)      이때의 기준 시각 · 보기 · 숫자로 고정 (뒤에 파일이 바뀌어도 그대로)
    image, cut = draw(report, Words(...))       같은 report와 문구면 늘 같은 그림
다시 계산하지 않는다: 판정 · 예상 · 문구는 tat_calc와 runtat_view가 낸 값만 쓴다.
"""
import hashlib
import io
import os
import time
from dataclasses import dataclass
from datetime import datetime

from PIL import Image, ImageDraw, ImageFont

import runtat_view as V
import tat_calc as T

SIZE, DPI = (2339, 1654), 200                   # A4 가로
EDGE = 90
MOST = 12                                       # 한 장에 보일 LOT 수.  넘으면 나머지는 건수로 알린다
FEW = 3                                         # 비교한 완성 LOT이 이보다 적으면 크게 틀릴 수 있다고 적는다
TITLE = "Run · TAT 현황 보고"
# 화면 색 묶음(테마)을 바꿔도 그림은 같게, 색을 따로 고정한다
PAPER, INK, MUTED, LINE, ZONE = "#ffffff", "#1b1b21", "#5f5f64", "#d4d3dd", "#f3f3f7"
SOFT = {"over": "#ffe1dc", "soon": "#fdeec4", "check": "#e9e2fa", "unknown": "#e6e6e6", "plain": "#f3f3f7"}
SPENT, AHEAD, LATE, LATE_AHEAD = "#516074", "#c3ccd8", "#c9302c", "#f3b3ac"
REGULAR = ("malgun.ttf", "NanumGothic.ttf", "NotoSansCJK-Regular.ttc", "AppleSDGothicNeo.ttc", "wqy-zenhei.ttc")
BOLD = ("malgunbd.ttf", "NanumGothicBold.ttf", "NotoSansCJK-Bold.ttc", *REGULAR)


@dataclass(frozen=True)
class Item:
    """목록 한 줄.  글은 화면 표와 같은 글."""
    rank: int
    lot: str
    kind: str
    group: str
    verdict: str
    spent: str
    finish: str
    why: str
    note: str
    days: int | None
    goal: float | None
    ahead: int | None                           # 예상 TAT (진행 중일 때만)
    samples: int


@dataclass(frozen=True)
class Report:
    source: str
    ref: datetime
    ref_text: str
    shown: str                                  # 적용한 보기: '챙길 LOT' 또는 'LOT 찾기 "GK01"'
    goal: str                                   # 붙여넣은 표의 목표가 온 파일
    headline: str
    counts: tuple                               # ((이름, 건수, 색), …)  보기와 상관없이 파일 전체
    items: tuple
    hidden: int                                 # 챙길 LOT인데 이 보기에는 없는 건수
    problems: tuple
    code: str                                   # 기준 · 보기 · 모든 LOT의 계산 결과로 만든 번호.  같으면 같은 내용


@dataclass(frozen=True)
class Words:
    """내보내기 전에 사람이 다듬는 글.  숫자 칸과 목록은 여기서 바뀌지 않는다."""
    title: str
    headline: str
    more: str = ""
    notes: bool = False


def build(view, rows, chip, find, note=lambda row: ""):
    """rows: 화면 순서의 전체 Row.  chip · find: 화면에서 고른 묶음과 LOT 찾기 글."""
    result, find = view.result, " ".join(find.split())
    picked = V.pick(rows, chip, find)
    shown = f'LOT 찾기 "{find}"' if find else V.CHIPS[chip][0]
    items = tuple(Item(rank, r.lot.lot or "(번호 없음)", V.kind(r), r.group, V.verdict(r), V.spent(r), V.finish(r, result.ref), V.reason(result, r),
                       " ".join(note(r).split()), None if r.group == V.CHECK else r.days, None if r.group == V.CHECK else r.lot.target,
                       r.forecast_days if r.state == T.GOING else None, r.samples) for rank, r in picked)
    goal, no_goal = V.goal_source(view)
    problems = tuple(filter(None, (no_goal, *V.file_problems(result))))
    whole = [(i, *(str(get(r)) for get in T.COLUMNS.values()), V.reason(result, r)) for i, r in enumerate(rows, 1)]
    code = hashlib.sha256(repr((result.ref_text, shown, problems, whole)).encode("utf-8")).hexdigest()[:8].upper()
    seen = {id(r) for _, r in picked}
    return Report(view.source.name, result.ref, result.ref_text, shown, goal, V.headline(rows),
                  tuple((name, V.count(rows, groups), color) for name, groups, color in V.CHIPS), items,
                  sum(r.group in V.URGENT and id(r) not in seen for r in rows), problems, code)


def first_words(report):
    return Words(TITLE, report.headline)


def conditions(report):
    """그림과 화면에 늘 함께 보이는 고정 조건."""
    return " · ".join(filter(None, (report.ref_text, f"보기: {report.shown}", f"원본: {report.source}", report.goal, f"내용 번호 {report.code}")))


def left_over(items):
    """한 장에 못 넣은 LOT: '외 5건 (넘을 것 같음 2 · 확인 필요 3)'."""
    names = {g: name for name, groups, _ in V.CHIPS[1:-1] for g in groups}
    found = {}
    for i in items:
        found[names[i.group]] = found.get(names[i.group], 0) + 1
    return f"외 {len(items)}건은 넣지 못했어요 ({' · '.join(f'{k} {v}' for k, v in found.items())})" if items else ""


def finish_words(item):
    if item.ahead is None:
        return "" if item.finish in ("-", "계산 안 함") else item.finish
    return f"예상 완성 {item.finish}" + (f" · 비교한 LOT {item.samples}건뿐" if item.samples < FEW else "")


def text(report, words):
    """메일 · 메신저에 붙일 글.  그림과 같은 LOT, 같은 숫자."""
    out = [words.title.strip(), report.ref_text, "", words.headline.strip(), *filter(None, [words.more.strip()]), ""]
    out.append("전체 {}건: ".format(report.counts[-1][1]) + " · ".join(f"{name} {n}" for name, n, _ in report.counts[1:-1]))
    out += [f"※ {p}" for p in report.problems]
    out += ["", f"[{report.shown}] {len(report.items)}건"]
    for i in report.items[:MOST]:
        parts = [i.verdict, "" if i.group == V.CHECK else i.spent, finish_words(i), i.why, f"메모: {i.note}" if words.notes and i.note else ""]
        out.append(f"{i.rank}. {i.lot} ({i.kind}) — " + " · ".join(filter(None, parts)))
    out += filter(None, [left_over(report.items[MOST:]), hidden_words(report)])
    out += ["", "예상은 같은 모델의 완성 LOT으로 낸 추정이에요.", conditions(report)]
    return "\n".join(out)


def hidden_words(report):
    return f"챙길 LOT {report.hidden}건은 이 보기에 없어요" if report.hidden else ""


# ── 그림 ─────────────────────────────────────────────────────────────────────────────────────────
def _font(size, bold=False, kept={}):
    if (size, bold) not in kept:
        for name in BOLD if bold else REGULAR:
            try:
                kept[size, bold] = ImageFont.truetype(name, size)
                break
            except OSError:
                pass
        else:
            raise OSError("한글 글꼴(맑은 고딕)을 찾지 못했어요")
    return kept[size, bold]


def _short(words, font, width):
    """폭에 안 들어가면 끝을 …로."""
    if font.getlength(words) <= width:
        return words
    while words and font.getlength(words + "…") > width:
        words = words[:-1]
    return words.rstrip() + "…"


def _wrap(words, font, width, most):
    """(줄들, 잘렸는지).  띄어쓰기에서 나누고, 한 낱말이 폭보다 길면 글자에서 나눈다."""
    lines = []
    for part in words.strip().splitlines():
        line = ""
        for word in part.split():
            if line and font.getlength(f"{line} {word}") > width:
                lines.append(line)
                line = ""
            line = f"{line} {word}" if line else word
            while font.getlength(line) > width:
                k = next(k for k in range(len(line), 0, -1) if k == 1 or font.getlength(line[:k]) <= width)
                lines.append(line[:k])
                line = line[k:]
        if line:
            lines.append(line)
    if len(lines) <= most:
        return lines, False
    last = lines[most - 1]
    while last and font.getlength(last + "…") > width:
        last = last[:-1]
    return [*lines[:most - 1], last + "…"], True


def draw(report, words):
    """(그림, 사람이 쓴 글이 길어서 잘렸는지)."""
    image = Image.new("RGB", SIZE, PAPER)
    d = ImageDraw.Draw(image)
    right, wide = SIZE[0] - EDGE, SIZE[0] - 2 * EDGE

    def put(x, y, words, size, bold=False, color=INK, width=None, anchor="la"):
        font = _font(size, bold)
        d.text((x, y), _short(words, font, width) if width else words, fill=color, font=font, anchor=anchor)

    # 제목 · 한 줄 요약 · 덧붙일 말
    when = _font(32, True)
    put(right, 62, report.ref_text, 32, True, anchor="ra")
    title, cut = _wrap(" ".join(words.title.split()), _font(36, True), wide - when.getlength(report.ref_text) - 60, 1)
    put(EDGE, 60, title[0] if title else "", 36, True, MUTED)
    y = 122
    for body, size, bold, most, step in ((words.headline, 52, True, 2, 68), (words.more, 32, False, 3, 44)):
        lines, over = _wrap(body, _font(size, bold), wide, most)
        cut |= over
        for line in lines:
            put(EDGE, y, line, size, bold)
            y += step
        y += 8 if lines else 0
    y += 10

    # 핵심 숫자: 챙길 것 셋은 크게, 나머지는 작게
    gap, big, small = 16, 397, 171
    x = EDGE
    for name, count, color in report.counts[1:]:
        main = color in ("over", "soon", "check")
        w = big if main else small
        d.rounded_rectangle((x, y, x + w, y + 142), 12, fill=SOFT[color])
        put(x + w / 2, y + 14, name, 32 if main else 26, main, anchor="ma")
        put(x + w / 2, y + 128, str(count), 76 if main else 46, True, anchor="ms")
        x += w + gap
    y += 162
    for problem in _wrap("원본에서 먼저 볼 것: " + " · ".join(report.problems), _font(28, True), wide, 2)[0] if report.problems else ():
        put(EDGE, y, problem, 28, True, LATE)
        y += 38

    # 목록 머리: 적용한 보기와 그림 읽는 법
    items = report.items[:MOST]
    rest = " · ".join(filter(None, (left_over(report.items[MOST:]), hidden_words(report))))
    put(EDGE, y, f"{report.shown} {len(report.items)}건", 32, True, width=560)
    x = right
    for name, color in (("목표를 넘는 날", LATE), ("앞으로 예상", AHEAD), ("지금까지", SPENT), ("목표", INK)):
        x -= _font(26).getlength(name)
        put(x, y + 4, name, 26, color=MUTED)
        if name == "목표":
            d.rectangle((x - 14, y + 4, x - 10, y + 34), fill=color)
        else:
            d.rounded_rectangle((x - 40, y + 10, x - 10, y + 30), 4, fill=color)
        x -= 40 if name == "목표" else 70
    y += 50
    bottom = SIZE[1] - 126 - (42 if rest else 0)
    step = min(88, (bottom - y) // max(1, len(items)))
    name_x, kind_x, tag_x, bar_x, why_x = EDGE, EDGE + 240, EDGE + 540, EDGE + 850, EDGE + 1540
    longest = max([v for i in items for v in (i.days, i.goal, i.ahead) if v is not None], default=0) or 1
    room = why_x - bar_x - 40 - max((_font(26, True).getlength(_tip(i)) for i in items if i.days is not None), default=0)      # 막대 끝에 적을 글 자리를 남김
    for i in items:
        d.line((EDGE, y, right, y), fill=LINE, width=2)
        mid, color = y + step // 2, V.COLOR.get(i.group, "plain")
        put(name_x, mid, f"{i.rank}. {i.lot}", 30, True, width=kind_x - name_x - 16, anchor="lm")
        put(kind_x, mid, i.kind, 26, color=MUTED, width=tag_x - kind_x - 16, anchor="lm")
        d.rounded_rectangle((tag_x, mid - 23, bar_x - 30, mid + 23), 10, fill=SOFT[color])
        put((tag_x + bar_x - 30) / 2, mid, i.verdict, 28, True, width=bar_x - tag_x - 46, anchor="mm")
        if i.days is None:
            put(bar_x, mid, "계산 안 함 (원본 값 확인)" if i.group == V.CHECK else i.spent, 26, color=MUTED, width=why_x - bar_x - 20, anchor="lm")
        else:
            _bar(d, put, i, bar_x, mid + 9, room / longest)
        first = finish_words(i)
        second = " · ".join(filter(None, (i.why, f"메모: {i.note}" if words.notes and i.note else "")))
        if first and second:
            put(why_x, mid - 16, first, 26, True, width=right - why_x, anchor="lm")
            put(why_x, mid + 17, second, 24, color=MUTED, width=right - why_x, anchor="lm")
        else:
            put(why_x, mid, first or second, 26, bool(first), width=right - why_x, anchor="lm")
        y += step
    if not items:
        put(SIZE[0] / 2, y + 90, "해당하는 LOT이 없어요", 34, color=MUTED, anchor="ma")
    if rest:
        put(EDGE, bottom + 4, rest, 28, True, width=wide)

    # 고정 조건
    d.line((EDGE, SIZE[1] - 118, right, SIZE[1] - 118), fill=INK, width=2)
    put(EDGE, SIZE[1] - 104, "투입일은 0일로 셈. 예상은 같은 모델의 완성 LOT으로 낸 추정.  ※ = 계산은 했지만 원본에서 볼 점이 있음", 24, color=MUTED, width=wide)
    # 파일 이름이 길어도 내용 번호는 잘리지 않게 오른쪽에 따로 둔다
    code = f"내용 번호 {report.code}"
    put(right, SIZE[1] - 68, code, 24, True, anchor="ra")
    put(EDGE, SIZE[1] - 68, conditions(report).removesuffix(" · " + code), 24, color=MUTED, width=wide - _font(24, True).getlength(code) - 40)
    return image, cut


def _tip(item):
    return f"{item.days}일" + (f" → 예상 {item.ahead}일" if item.ahead is not None else "")


def _bar(d, put, item, x, mid, unit):
    """지금까지(진함) → 예상(옅음).  목표를 넘는 부분만 빨강, 목표는 세로줄."""
    end = max(item.days, item.ahead or 0)
    goal = end if item.goal is None else item.goal
    d.rectangle((x, mid - 13, x + 2, mid + 13), fill=MUTED)
    for a, b, color in ((0, min(item.days, goal), SPENT), (item.days, min(end, goal), AHEAD),
                        (goal, item.days, LATE), (max(item.days, goal), end, LATE_AHEAD)):
        if b > a:
            left, stop = round(x + a * unit), round(x + b * unit)
            d.rectangle((left + (2 if a else 0), mid - 11, max(left + 2, stop - 1), mid + 11), fill=color)
    tip = x + end * unit
    if item.goal is not None:
        at = round(x + goal * unit)
        d.rectangle((at - 2, mid - 19, at + 2, mid + 17), fill=INK)
        put(max(at, x + 40), mid - 25, f"목표 {V.n(item.goal)}일", 20, color=MUTED, anchor="ms")
        if tip - 6 <= at <= tip + 20 + _font(26, True).getlength(_tip(item)):       # 글이 목표 줄에 걸리면 그 뒤로
            tip = at
    put(tip + 14, mid, _tip(item), 26, True, anchor="lm")


# ── 내보내기 ───────────────────────────────────────────────────────────────────────────────────────
def png(image):
    out = io.BytesIO()
    image.save(out, "PNG", dpi=(DPI, DPI))
    return out.getvalue()


def save(image, folder, report):
    """결과 폴더(문서/RunTAT)에 저장.  같은 이름에 다른 그림이 있으면 덮지 않고 번호를 붙인다."""
    data = png(image)
    stem = f"TAT 보고_{report.ref:%Y%m%d_%H%M}_{report.code}"
    k = 1
    while True:
        path = folder / (stem + (f" ({k})" if k > 1 else "") + ".png")
        if not path.exists():
            break
        if path.read_bytes() == data:
            return path
        k += 1
    temp = path.with_name("." + path.name + ".tmp")
    try:
        temp.write_bytes(data)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return path


def copy_image(widget, image):
    """그림을 Windows 클립보드에 넣는다 (PowerPoint · 메일에 바로 붙여넣기)."""
    if os.name != "nt":
        raise OSError("그림 복사는 Windows에서만 돼요. [그림 저장]을 써 주세요")
    import ctypes
    from ctypes import wintypes
    user = ctypes.WinDLL("user32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    user.OpenClipboard.argtypes = [wintypes.HWND]
    user.SetClipboardData.argtypes, user.SetClipboardData.restype = [wintypes.UINT, wintypes.HANDLE], wintypes.HANDLE
    kernel.GlobalAlloc.argtypes, kernel.GlobalAlloc.restype = [wintypes.UINT, ctypes.c_size_t], wintypes.HGLOBAL
    kernel.GlobalLock.argtypes, kernel.GlobalLock.restype = [wintypes.HGLOBAL], ctypes.c_void_p
    kernel.GlobalUnlock.argtypes = kernel.GlobalFree.argtypes = [wintypes.HGLOBAL]
    out = io.BytesIO()
    image.save(out, "BMP", dpi=(DPI, DPI))
    data = out.getvalue()[14:]                          # CF_DIB = BMP에서 파일 머리 14바이트를 뺀 것
    handle = kernel.GlobalAlloc(2, len(data))           # GMEM_MOVEABLE
    pointer = kernel.GlobalLock(handle) if handle else None
    if not pointer:
        raise OSError("그림을 복사할 메모리가 모자라요")
    ctypes.memmove(pointer, data, len(data))
    kernel.GlobalUnlock(handle)
    try:
        for _ in range(20):                             # 다른 프로그램이 잠깐 쓰고 있을 수 있음
            if user.OpenClipboard(widget.winfo_id()):   # 창을 넘겨야 EmptyClipboard 뒤에 넣을 수 있다
                break
            time.sleep(0.05)
        else:
            raise OSError("다른 프로그램이 복사를 막고 있어요. [그림 저장]을 써 주세요")
        try:
            if not user.EmptyClipboard() or not user.SetClipboardData(8, handle):
                raise OSError("그림을 복사하지 못했어요. [그림 저장]을 써 주세요")
            handle = None                               # 이제 Windows가 가진다
        finally:
            user.CloseClipboard()
    finally:
        if handle:
            kernel.GlobalFree(handle)
