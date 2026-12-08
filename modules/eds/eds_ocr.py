"""Read an EDS result table from a captured image (PDF report → capture tool → Ctrl+V).

Runs the bundled RapidOCR models on this PC only: no image or text leaves the
computer, models are never downloaded and ONNX Runtime telemetry is switched off
before the engine starts (the same rules as 측정값 자동 읽기).

The reader understands the usual report layouts:
  Element | Mass Concentration/% | Norm. mass Concentration/% | Norm. atomic Concentration/%
  Element | Line Type | Apparent Concentration | k Ratio | Wt% | Wt% Sigma | Atomic %      (Oxford)
  El | AN | Series | unn. C [wt.%] | norm. C [wt.%] | Atom. C [at.%] | Error [wt.%] (Bruker)
  Element | Weight% | Atomic%
and returns the same tab-separated table the '표 붙여넣기' box accepts, so the user
checks and corrects it before applying.
"""
from __future__ import annotations

import base64
import io
import os
import re
import statistics
import threading
from pathlib import Path

from elements import ALIASES

FIELDS = ("mass", "norm_mass", "norm_atomic")
# Atomic numbers, to skip the AN/Z column of Bruker tables when there is no header.
PERIODIC = ("H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr "
            "Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb "
            "Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U").split()
Z = {s: i + 1 for i, s in enumerate(PERIODIC)}
NUMBER = re.compile(r"^[(<]?([+-]?\d+(?:[.,]\d+)?|[+-]?[.,]\d+)[)%]?%?$")
LINE_NAMES = re.compile(r"^(k|l|m|ka|kb|la|lb|ma|mb|kα|kβ|lα|mα|k-?series|l-?series|m-?series|series|line)$", re.I)
TOTAL_WORDS = ("total", "totals", "sum", "합계", "총계")
MAX_IMAGE = 12_000_000

_engine = None
_lock = threading.Lock()


class OCRError(ValueError):
    pass


# ---------------------------------------------------------------- OCR engine
def _disable_telemetry():
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"
    import onnxruntime
    disable = getattr(onnxruntime, "disable_telemetry_events", None)
    if disable is None:
        return False
    disable()
    return True


def engine():
    """The local RapidOCR engine, created once.  Never downloads models."""
    global _engine
    with _lock:
        if _engine is None:
            try:
                ok = _disable_telemetry()
                import rapidocr
                from rapidocr import RapidOCR
            except Exception as exc:
                raise OCRError("글자 인식 구성요소(RapidOCR)를 찾지 못했습니다. 배포 폴더 전체를 다시 복사하세요.") from exc
            if not ok:
                raise OCRError("ONNX Runtime 원격 진단을 끌 수 없어 글자 인식을 시작하지 않습니다.")
            root = Path(rapidocr.__file__).resolve().parent / "models"
            paths = {"Det.model_path": root / "PP-OCRv6_det_small.onnx",
                     "Cls.model_path": root / "ch_ppocr_mobile_v2.0_cls_mobile.onnx",
                     "Rec.model_path": root / "PP-OCRv6_rec_small.onnx"}
            missing = [p.name for p in paths.values() if not p.is_file()]
            if missing:
                raise OCRError("글자 인식 모델이 없습니다(자동 다운로드는 하지 않습니다): " + ", ".join(missing))
            params = {"Global.log_level": "error", "Global.model_root_dir": str(root)}
            params.update({k: str(v) for k, v in paths.items()})
            _engine = RapidOCR(params=params)
        return _engine


def decode_image(data):
    """data: 'data:image/png;base64,...' or raw base64 → PIL image (RGB)."""
    from PIL import Image
    if not isinstance(data, str) or not data:
        raise OCRError("붙여넣은 이미지가 없습니다.")
    if data.startswith("data:"):
        head, _, data = data.partition(",")
        if "base64" not in head or not head.startswith("data:image/"):
            raise OCRError("이미지 형식을 확인하세요.")
    try:
        raw = base64.b64decode(data, validate=True)
    except ValueError as exc:
        raise OCRError("이미지 데이터를 읽지 못했습니다.") from exc
    if len(raw) > MAX_IMAGE:
        raise OCRError("이미지가 너무 큽니다. 원소 표 부분만 캡처해 주세요.")
    try:
        image = Image.open(io.BytesIO(raw))
        image.load()
    except Exception as exc:
        raise OCRError("이미지를 열 수 없습니다. 캡처 도구로 다시 캡처해 주세요.") from exc
    if image.width * image.height > 40_000_000:
        raise OCRError("이미지가 너무 큽니다. 원소 표 부분만 캡처해 주세요.")
    if image.mode in ("RGBA", "LA", "P"):
        background = Image.new("RGB", image.size, "white")
        rgba = image.convert("RGBA")
        background.paste(rgba, mask=rgba.split()[-1])
        image = background
    return image.convert("RGB")


def recognize(image):
    """[(x0, y0, x1, y1, text, score)] in image pixels."""
    import numpy as np
    scale = 1.0
    if image.height < 500 or image.width < 500:  # small captures read better when enlarged
        scale = min(3.0, 900 / max(1, min(image.width, image.height)))
        image = image.resize((int(image.width * scale), int(image.height * scale)))
    bgr = np.asarray(image)[:, :, ::-1].copy()
    out = engine()(bgr, use_det=True, use_cls=True, use_rec=True)
    boxes = getattr(out, "boxes", None)
    if boxes is None or not len(boxes):
        return []
    items = []
    for box, text, score in zip(boxes, out.txts, out.scores):
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        items.append((min(xs) / scale, min(ys) / scale, max(xs) / scale, max(ys) / scale, str(text).strip(), float(score)))
    return items


# ---------------------------------------------------------------- table reading
def element_of(text):
    """'Si', 'Si K', 'Silicon', '규소', 'O K series', OCR '0' for O → symbol or None."""
    t = text.strip().strip(":|").replace("  ", " ")
    if not t:
        return None
    candidates = [t, t.split()[0], re.sub(r"[\s_-]*(k|l|m)(a|b|α|β)?(\d)?$", "", t, flags=re.I)]
    if t.split()[0] in ("0", "O0", "o"):
        candidates.append("O")
    for c in candidates:
        hit = ALIASES.get(c.strip().casefold())
        if hit:
            return hit
    return None


CONFUSIONS = (("I", "l"), ("1", "l"), ("|", "l"), ("0", "O"), ("5", "S"), ("8", "B"), ("!", "i"), ("rn", "m"))


def element_guess(text):
    """element_of with the usual OCR confusions undone (AI → Al, 0 → O, S1 → Si)."""
    hit = element_of(text)
    if hit:
        return hit
    word = text.strip().split()[0] if text.strip() else ""
    if not 1 <= len(word) <= 3:
        return None
    tries = {word}
    for a, b in CONFUSIONS:
        tries |= {t.replace(a, b) for t in tries}
    for t in tries:
        if len(t) <= 2 and t[:1].isalpha():
            cand = t[0].upper() + t[1:].lower()
            if cand in Z and ALIASES.get(cand.casefold()) == cand:
                return cand
    return None


def reread(image, box):
    """Read one element cell again on its own: (symbol, score) or (None, 0).

    Short symbols in a full table are easy to misread ('Si' → '!S', 'Al' → 'AI');
    the same cell cropped with a margin and enlarged reads reliably.
    """
    from PIL import Image
    import numpy as np
    x0, y0, x1, y1 = box
    h = max(4.0, y1 - y0)
    best = (None, 0.0)
    for pad, scale in ((0.8, 2), (0.3, 1), (0.8, 3)):
        crop = image.crop((max(0, int(x0 - h * pad)), max(0, int(y0 - h * 0.25)),
                           min(image.width, int(x1 + h * pad)), min(image.height, int(y1 + h * 0.25))))
        if crop.width < 2 or crop.height < 2:
            continue
        crop = crop.resize((crop.width * scale, crop.height * scale), Image.LANCZOS)
        try:
            out = engine()(np.asarray(crop)[:, :, ::-1].copy(), use_det=False, use_cls=False, use_rec=True)
        except Exception:
            continue
        for text, score in zip(out.txts or [], out.scores or []):
            hit = element_of(str(text)) or element_guess(str(text))
            if hit and float(score) > best[1]:
                best = (hit, float(score))
        if best[1] >= 0.9:
            break
    return best


def number_of(text):
    t = text.strip().replace(" ", "")
    m = NUMBER.match(t)
    if not m:
        return None
    v = m.group(1)
    if "," in v and "." not in v:
        v = v.replace(",", ".")  # 46,74 → 46.74 (comma decimal)
    try:
        return float(v)
    except ValueError:
        return None


def role_of(header):
    """Column role from its header text: element / mass / norm_mass / norm_atomic / skip / None (not known)."""
    h = header.casefold().replace(" ", "")
    if not h:
        return None
    if re.search(r"sigma|error|err\.|σ|±|ratio|apparent|series|line|cps|count|intensity|netto|^net|k-?ratio", h):
        return "skip"
    # atomic number column: At. No., AN, Z, Ordnungszahl
    if re.search(r"^at\.?no\.?|atomicno|^an\.?$|^z$|^no\.?$|ordnungs", h):
        return "skip"
    if re.search(r"^el(e|i|é)m|^eiem|^elm|element|^el\.?$|원소|^elt\.?$", h):
        return "element"
    if re.search(r"atom|at\.?%|at\.\]|\[at|^at$|원자", h):
        return "norm_atomic"
    if "norm" in h or "정규" in h:
        return "norm_mass"
    if re.search(r"unn|mass|wt|weight|conc|질량|함량", h):
        return "mass"
    return None


def is_atomic_number_header(header):
    h = header.casefold().replace(" ", "")
    return re.search(r"^at\.?no\.?|atomicno|^an\.?$|^z$|^no\.?$|ordnungs", h) is not None


def _tokens(items):
    """Split OCR boxes into word tokens with an estimated x position each."""
    out = []
    for x0, y0, x1, y1, text, score in items:
        words = text.split()
        if not words:
            continue
        total = sum(len(w) for w in words) + len(words) - 1
        pos = 0
        for w in words:
            a = x0 + (x1 - x0) * pos / max(total, 1)
            b = x0 + (x1 - x0) * (pos + len(w)) / max(total, 1)
            out.append(dict(x0=a, x1=b, cx=(a + b) / 2, cy=(y0 + y1) / 2, h=y1 - y0, text=w, score=score, box=(x0, x1)))
            pos += len(w) + 1
    return out


def _token_box(item, token):
    """Pixel box of one word inside an OCR box."""
    return (token["x0"], item[1], token["x1"], item[3]) if len(item[4].split()) > 1 else tuple(item[:4])


def _lines(items):
    if not items:
        return []
    heights = [y1 - y0 for x0, y0, x1, y1, *_ in items]
    tol = max(4.0, statistics.median(heights) * 0.6)
    rows = []
    for it in sorted(items, key=lambda i: (i[1] + i[3]) / 2):
        cy = (it[1] + it[3]) / 2
        if rows and abs(rows[-1]["cy"] - cy) <= tol:
            rows[-1]["items"].append(it)
            n = len(rows[-1]["items"])
            rows[-1]["cy"] = (rows[-1]["cy"] * (n - 1) + cy) / n
        else:
            rows.append(dict(cy=cy, items=[it]))
    for r in rows:
        r["items"].sort(key=lambda i: i[0])
    return rows


ROLE_LABEL = {"mass": "Mass", "norm_mass": "Norm. mass", "norm_atomic": "Norm. atomic"}


def _clusters(spans):
    """Group (x0, x1, payload) spans that overlap horizontally into columns, left to right."""
    out = []
    for x0, x1, payload in sorted(spans, key=lambda t: t[0]):
        if out and x0 <= out[-1]["x1"] + 1:
            c = out[-1]
            c["x1"] = max(c["x1"], x1)
            c["items"].append(payload)
        else:
            out.append(dict(x0=x0, x1=x1, items=[payload]))
    for c in out:
        c["cx"] = (c["x0"] + c["x1"]) / 2
    return out


def _is_data_line(toks):
    """An element word and (mostly) numbers after it.  Header words such as '(1 sigma)' or '[%]' do not count."""
    numbers = sum(number_of(t["text"]) is not None and not t["text"].startswith("(") for t in toks)
    if not numbers or numbers < 0.5 * (len(toks) - 1):
        return False
    if any(number_of(t["text"]) is None and element_of(t["text"]) for t in toks) or toks[0]["text"] in ("0", "o", "0K"):
        return True
    # a blurred symbol ('!S', 'AI') among the numbers: the element is read again from the picture
    return numbers >= 2 and any(_blurred(t["text"]) for t in toks)


def _blurred(text):
    return number_of(text) is None and len(text) <= 3 and re.search(r"[A-Za-z]", text) is not None \
        and not re.search(r"[\[\]%().:]", text)


def _header_columns(header_lines):
    """Header boxes of the lines above the data, stacked boxes (wrapped headers) joined into one column each."""
    spans = []
    for k, line in enumerate(header_lines):
        for it in line["items"]:
            spans.append((it[0], it[2], (k, it[0], it[4])))
    cols = _clusters(spans)
    for c in cols:
        c["text"] = " ".join(t for _, _, t in sorted(c["items"]))
        c["role"] = role_of(c["text"])
    return cols


def _split_header_words(header_lines):
    """Same, but with every OCR box cut into words: for boxes that ran several headers together."""
    spans = []
    for k, line in enumerate(header_lines):
        for n, it in enumerate(line["items"]):
            for t in _tokens([it]):
                spans.append((t["x0"], t["x1"], (k, t["x0"], t["text"]), (k, n)))
    return spans


def _map_headers(data_cols, header_lines):
    """Header text for each data column, using the header names AND their positions.
    Returns a list (one per data column) of header text or None when it cannot be told."""
    if not header_lines:
        return [None] * len(data_cols)
    hcols = _header_columns(header_lines)
    n = len(data_cols)
    centers = [c["cx"] for c in data_cols]

    def window(i):
        lo = centers[i - 1] if i > 0 else -1e9
        hi = centers[i + 1] if i + 1 < n else 1e9
        return lo, hi
    # 1) as many header columns as data columns, each lying between its neighbours: pair them in order
    if len(hcols) == n and all(window(i)[0] < h["cx"] < window(i)[1] for i, h in enumerate(hcols)):
        return [h["text"] for h in hcols]
    # 2) otherwise (header boxes run together, or a header missing): split the header into words and cut the
    #    word sequence, left to right, into one group per data column so that the groups read as known
    #    column names AND lie over their columns.  A group that does not read as one name stays unknown.
    units = sorted(_split_header_words(header_lines), key=lambda u: ((u[0] + u[1]) / 2, u[2][0]))
    m = len(units)
    spacing = statistics.median([centers[i + 1] - centers[i] for i in range(n - 1)]) if n > 1 else 100.0
    kinds = [c.get("kind", "number") for c in data_cols]

    def group_text(a, b):
        return " ".join(t for _, _, t in sorted(u[2] for u in units[a:b]))

    names_in_box = {}
    for u in units:
        names_in_box[u[3]] = names_in_box.get(u[3], 0) + (role_of(u[2][2]) in ("element", "mass", "norm_atomic", "skip"))

    def cut_inside(at):
        """A cut between two words of one OCR box that holds a single column name."""
        return 0 < at < m and units[at - 1][3] == units[at][3] and names_in_box[units[at][3]] < 2

    def score(a, b, i):
        if a == b:
            return 0.0
        text = group_text(a, b)
        role = role_of(text)
        cx = sum((u[0] + u[1]) / 2 for u in units[a:b]) / (b - a)
        value = -2.0 * abs(cx - centers[i]) / spacing
        anchors = sum(role_of(u[2][2]) in ("element", "mass", "norm_atomic") for u in units[a:b])
        if anchors >= 2:
            value -= 4.0 * (anchors - 1)
        value -= 6.0 * (cut_inside(a) + cut_inside(b))
        if role is None:
            value -= 1.0
        elif kinds[i] == "element":
            value += 4.0 if role == "element" else -6.0
        else:
            value += -6.0 if role == "element" else 4.0
        return value
    NEG = float("-inf")
    best = [[NEG] * (n + 1) for _ in range(m + 1)]
    back = [[0] * (n + 1) for _ in range(m + 1)]
    best[0][0] = 0.0
    for i in range(1, n + 1):
        for b in range(m + 1):
            for a in range(b + 1):
                if best[a][i - 1] == NEG:
                    continue
                v = best[a][i - 1] + score(a, b, i - 1)
                if v > best[b][i]:
                    best[b][i], back[b][i] = v, a
    out, b = [None] * n, m
    for i in range(n, 0, -1):
        a = back[b][i]
        text = group_text(a, b)
        out[i - 1] = text or None
        b = a
    return out


def read_table(items, image=None):
    """OCR items → dict(rows, columns, unresolved, mode, text, warnings, header, lines).

    Columns are found from the header NAMES and the POSITIONS of the header and of the numbers.  A number
    column whose header cannot be read or matched is NOT guessed from its order: its values stay out of
    the rows and the column is listed in `columns` with role None for the user to assign (or capture again)."""
    lines = _lines(items)
    data = []
    for k, line in enumerate(lines):
        toks = _tokens(line["items"])
        if not toks or any(t["text"].casefold().strip(":") in TOTAL_WORDS for t in toks[:2]):
            continue
        if _is_data_line(toks):
            data.append((k, line, toks))
    if not data:
        raise OCRError("이미지에서 원소와 함유량을 찾지 못했습니다. 원소 표 부분만 선명하게 다시 캡처해 주세요.")
    # 'O' read as zero where the element column is: that line is data too.
    el_spans = [(t["x0"], t["x1"]) for _, _, toks in data for t in toks
                if number_of(t["text"]) is None and (element_of(t["text"]) or _blurred(t["text"]))]
    if el_spans:
        lo, hi = min(a for a, _ in el_spans) - 4, max(b for _, b in el_spans) + 4
        known = {k for k, _, _ in data}
        for k, line in enumerate(lines):
            toks = _tokens(line["items"])
            if k in known or not toks or k < data[0][0] - 1:
                continue
            zero = [t for t in toks if t["text"] in ("0", "0K", "o") and lo <= t["cx"] <= hi]
            blur = [t for t in toks if _blurred(t["text"]) and lo <= t["cx"] <= hi]
            rest = sum(number_of(t["text"]) is not None for t in toks if t not in zero)
            if (zero and rest >= 2) or (blur and rest >= 1 and toks[0] in blur):
                for t in zero:
                    t["text"] = "O"
                data.append((k, line, toks))
        data.sort(key=lambda d: d[0])
    # Header: the lines just above the first data line (a title further up is left out).
    first = data[0][0]
    header_lines = []
    h = statistics.median([it[3] - it[1] for it in items] or [10])
    prev_cy = lines[first]["cy"]
    for k in range(first - 1, max(-1, first - 5), -1):
        if prev_cy - lines[k]["cy"] > h * (3.0 if not header_lines else 1.6):
            break
        header_lines.insert(0, lines[k])
        prev_cy = lines[k]["cy"]
    # Data columns from every word of the data lines.
    spans = []
    for r, (_, line, toks) in enumerate(data):
        for it in line["items"]:
            words = [t for t in toks if t["box"] == (it[0], it[2]) and t["cy"] == (it[1] + it[3]) / 2]
            if len(words) > 1 and all(number_of(t["text"]) is None and not element_of(t["text"]) or LINE_NAMES.match(t["text"].strip("."))
                                      for t in words[1:]) and number_of(words[0]["text"]) is None \
                    and (LINE_NAMES.match(words[0]["text"].strip(".")) or not element_of(words[0]["text"])):
                # one text cell ('K series', 'Line Type'): kept whole
                whole = dict(words[0], x0=it[0], x1=it[2], cx=(it[0] + it[2]) / 2, text=" ".join(t["text"] for t in words))
                spans.append((it[0], it[2], (r, whole)))
            else:
                for t in words:
                    spans.append((t["x0"], t["x1"], (r, t)))
    cols = _clusters(spans)
    for c in cols:
        words = [t for _, t in c["items"]]
        c["numbers"] = sum(number_of(t["text"]) is not None for t in words)
        c["elements"] = sum(number_of(t["text"]) is None and not LINE_NAMES.match(t["text"].strip(".").replace(" ", ""))
                            and bool(element_of(t["text"]) or element_guess(t["text"]) or t["text"] in ("0", "0K")
                                     or _blurred(t["text"]))
                            for t in words)
    for c in cols:
        c["kind"] = "element" if c["elements"] > c["numbers"] else "number"
    headers = _map_headers(cols, header_lines)
    for c, h in zip(cols, headers):
        c["header"] = h
        c["role"] = role_of(h) if h else None
    # Element column: named so, else the one holding the most element words.
    named = [c for c in cols if c["role"] == "element"]
    el_col = named[0] if named else max(cols, key=lambda c: (c["elements"] - c["numbers"], -c["x0"]))
    num_cols = [c for c in cols if c is not el_col and c["numbers"] >= max(1, (c["numbers"] + c["elements"]) * 0.6)]
    warnings, low, rows, values = [], [], [], []
    for r, (_, line, toks) in enumerate(data):
        words = [t for rr, t in el_col["items"] if rr == r]
        if not words:
            continue
        word = words[0]
        el = element_of(word["text"]) if word["text"] not in ("0", "0K") else "O"
        if image is not None and len(word["text"]) <= 3:
            src = next((it for it in line["items"] if it[0] - 1 <= word["x0"] and word["x1"] <= it[2] + 1), line["items"][0])
            again, score = reread(image, _token_box(src, word))
            if again and again != el:
                if el is not None or score < 0.9:
                    low.append(again)
                el = again
        if el is None:
            el = element_guess(word["text"])
            if el is None:
                continue
            low.append(el)
        vals = []
        for c in num_cols:
            here = [t for rr, t in c["items"] if rr == r and number_of(t["text"]) is not None]
            if len(here) == 1:
                vals.append(number_of(here[0]["text"]))
                if here[0]["score"] < 0.85:
                    low.append(el)
            else:
                vals.append(None)
        if all(v is None for v in vals):
            continue
        rows.append(el)
        values.append(vals)
    if not rows:
        raise OCRError("이미지에서 원소와 함유량을 찾지 못했습니다. 원소 표 부분만 선명하게 다시 캡처해 주세요.")
    columns = []
    for k, c in enumerate(num_cols):
        col = [v[k] for v in values]
        present = [v for v in col if v is not None]
        z_like = bool(present) and all(float(v).is_integer() and Z.get(e) == int(v) for e, v in zip(rows, col) if v is not None)
        # Values equal to the atomic numbers are only a hint: a clear header (Mass, Atom …) is never
        # overruled by them, and without a header the column is left for the user to name.
        columns.append(dict(header=c["header"] or "", role=c["role"], values=col, check=False, z_like=z_like,
                            note="원자번호로 보임" if c["role"] is None and z_like else "",
                            an=bool(c["header"]) and is_atomic_number_header(c["header"])))
    an_found = any(c["an"] for c in columns)
    for c in columns:
        if c["role"] in FIELDS and c["z_like"] and not an_found:
            # header and numbers disagree, and no atomic-number column was found: kept as named, user checks
            c["check"], c["note"] = True, "값이 원자번호와 같음 · 머리글대로 넣었으니 확인"
    for c in columns:
        del c["z_like"], c["an"]
    # The same concentration named twice: neither is taken on trust.
    for f in FIELDS:
        same = [c for c in columns if c["role"] == f]
        if len(same) > 1:
            for c in same:
                c["role"] = None
                c["note"] = "같은 이름의 열이 여러 개"
    unresolved = [c for c in columns if c["role"] is None or c["check"]]
    if any(c["check"] for c in columns):
        warnings.append("머리글은 농도인데 값이 모두 원자번호와 같은 열이 있습니다. 머리글대로 넣었으니 캡처 원본과 맞는지 확인한 뒤 적용하세요.")
    if not any(c["role"] in FIELDS for c in columns):
        warnings.append("농도 열의 머리글(Mass·Norm. mass·Atom 등)을 읽지 못했습니다. 숫자 순서로 채우지 않았으니 "
                        "아래에서 각 열이 무엇인지 지정하거나, 머리글까지 포함해 다시 캡처하세요.")
    elif any(c["role"] is None for c in columns):
        n = sum(c["role"] is None for c in columns)
        warnings.append(f"머리글을 확인하지 못한 숫자 열 {n}개는 비워 두었습니다. 필요하면 아래에서 열을 지정하세요.")
    seen, dup = set(), []
    for e in rows:
        if e in seen:
            dup.append(e)
        seen.add(e)
    if dup:
        warnings.append("같은 원소가 두 번 읽혔습니다: " + ", ".join(dict.fromkeys(dup)) + " — 한 행을 지워 주세요.")
    result = assemble(rows, columns)
    for f, name in (("mass", "Mass"), ("norm_atomic", "Atomic")):
        vals = [r[f] for r in result["rows"] if r[f] is not None]
        if vals and any(v < 0 or v > 100 for v in vals):
            warnings.append(f"{name} 값 중 0~100%를 벗어난 값이 있습니다. 소수점이 빠졌는지 확인하세요.")
        if len(vals) == len(rows) and f == "norm_atomic" and abs(sum(vals) - 100) > 1.5:
            warnings.append(f"Atomic 합계가 {sum(vals):.2f}%입니다. 빠진 원소나 잘못 읽은 값이 없는지 확인하세요.")
    if low:
        warnings.append("글자가 흐려 확인이 필요한 행: " + ", ".join(dict.fromkeys(low)))
    result.update(elements=rows, columns=columns, unresolved=bool(unresolved) or not any(c["role"] in FIELDS for c in columns),
                  warnings=warnings, header=[c["header"] for c in cols if c.get("header")],
                  lines=[" | ".join(it[4] for it in line["items"]) for line in lines][:60])
    return result


def assemble(elements, columns):
    """Rows and box text from the columns the way they are assigned (only real values: nothing copied
    from one field to another)."""
    rows = []
    for i, e in enumerate(elements):
        row = dict(element=e, mass=None, norm_mass=None, norm_atomic=None)
        for c in columns:
            if c["role"] in FIELDS and c["values"][i] is not None:
                row[c["role"]] = c["values"][i]
        rows.append(row)
    used = [f for f in FIELDS if any(c["role"] == f for c in columns)]
    mode = "advanced" if any(f != "mass" for f in used) else "simple"

    def cell(v):
        return "" if v is None else f"{v:g}"
    if mode == "advanced":
        text = "Element\tMass\tNorm. mass\tNorm. atomic\n" + "\n".join(
            f"{r['element']}\t{cell(r['mass'])}\t{cell(r['norm_mass'])}\t{cell(r['norm_atomic'])}" for r in rows)
    elif used:
        text = "Element\tMass\n" + "\n".join(f"{r['element']}\t{cell(r['mass'])}" for r in rows)
    else:
        text = ""      # nothing assigned yet: no numbers go into the box by guess
    return dict(rows=rows, mode=mode, text=text)


def read_image(data):
    """data URL of a captured image → dict(rows, mode, text, warnings, header, lines)."""
    image = decode_image(data)
    items = recognize(image)
    if not items:
        raise OCRError("이미지에서 글자를 찾지 못했습니다. 원소 표 부분을 다시 캡처해 주세요.")
    return read_table(items, image)
