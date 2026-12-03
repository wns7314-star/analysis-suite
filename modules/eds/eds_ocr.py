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
    h = header.casefold().replace(" ", "")
    if re.search(r"sigma|error|err\.?|σ|±|ratio|apparent|series|line|^an$|^z$|^k$|cps|count|intensity|net", h):
        return "skip"
    if re.search(r"element|^el\.?$|원소", h):
        return "element"
    if "norm" in h and re.search(r"mass|wt|weight|질량", h):
        return "norm_mass"
    if re.search(r"atom|at\.?%|at\.\]|\[at|^at$|원자", h):
        return "norm_atomic"
    if re.search(r"unn|mass|wt|weight|conc|질량|함량", h):
        return "mass"
    return None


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


def _header(lines):
    """Find the header line(s): returns [(x0, x1, role, text)] cells, or None."""
    for i, line in enumerate(lines[:8]):
        cells = [(it[0], it[2], role_of(it[4]), it[4]) for it in line["items"]]
        roles = [c[2] for c in cells if c[2] not in (None,)]
        if sum(r in FIELDS for r in roles) >= 1 and (len(roles) >= 2 or any(r == "element" for r in roles)):
            # A header can wrap onto the next line ("Norm. mass" / "Concentration/%").
            if i + 1 < len(lines) and not any(element_of(it[4]) for it in lines[i + 1]["items"][:1]) \
                    and not any(number_of(it[4]) is not None for it in lines[i + 1]["items"]):
                for it in lines[i + 1]["items"]:
                    for k, (a, b, role, text) in enumerate(cells):
                        if min(b, it[2]) - max(a, it[0]) > 0:
                            merged = text + " " + it[4]
                            cells[k] = (min(a, it[0]), max(b, it[2]), role_of(merged) or role, merged)
                            break
                return cells, i + 2
            return cells, i + 1
    return None, 0


def read_table(items, image=None):
    """OCR items → dict(rows, mode, text, warnings, header).  image lets unclear element cells be read again."""
    lines = _lines(items)
    header, start = _header(lines)
    warnings = []
    rows = []
    low = []
    for line in lines[start:]:
        toks = _tokens(line["items"])
        if not toks:
            continue
        if any(t["text"].casefold().strip(":") in TOTAL_WORDS for t in toks[:2]):
            continue
        # element: first token (or first two: 'Si K' is fine, 'Oxygen' etc.)
        zero_as_o = toks[0]["text"] in ("0", "o", "O0", "0K")  # 'O' is often read as zero
        if (number_of(toks[0]["text"]) is not None and not zero_as_o) \
                or not any(number_of(t["text"]) is not None for t in toks[1:]):
            continue
        el = element_of(toks[0]["text"])
        used = 1
        first = line["items"][0]
        if image is not None and len(toks[0]["text"]) <= 3:
            # Element symbols are short: check every one on its own crop.
            again, score = reread(image, _token_box(first, toks[0]))
            if again and again != el:
                if el is not None or score < 0.9:
                    low.append(again)
                el = again
        if el is None:
            el = element_guess(toks[0]["text"])
            if el is None:
                continue
            low.append(el)
        while used < len(toks) and LINE_NAMES.match(toks[used]["text"].strip(".")):
            used += 1  # line names after the element: Si K, O K series, Fe Ka
        nums = [(t, number_of(t["text"])) for t in toks[used:]]
        nums = [(t, v) for t, v in nums if v is not None]
        if not nums:
            continue
        row = dict(element=el, mass=None, norm_mass=None, norm_atomic=None)
        if header:
            fields = [c for c in header if c[2] in FIELDS]
            for t, v in nums:
                inside = [c for c in header if c[0] - 4 <= t["cx"] <= c[1] + 4]
                cell = inside[0] if inside else min(header, key=lambda c: abs((c[0] + c[1]) / 2 - t["cx"]))
                if cell[2] in FIELDS and row[cell[2]] is None:
                    row[cell[2]] = v
                    if t["score"] < 0.85:
                        low.append(el)
            if not fields:
                header = None
        if not header:
            values = [v for t, v in nums]
            if values and float(values[0]).is_integer() and Z.get(el) == int(values[0]) and len(values) > 1:
                values = values[1:]  # Bruker 'AN' column
            for f, v in zip(("mass", "norm_mass", "norm_atomic") if len(values) >= 3 else
                            ("mass", "norm_atomic") if len(values) == 2 else ("mass",), values):
                row[f] = v
            if any(t["score"] < 0.85 for t, _ in nums):
                low.append(el)
        if row["mass"] is None and row["norm_mass"] is not None:
            row["mass"] = row["norm_mass"]
        if row["mass"] is None and row["norm_atomic"] is None:
            continue
        rows.append(row)
    if not rows:
        raise OCRError("이미지에서 원소와 함유량을 찾지 못했습니다. 원소 표 부분만 선명하게 다시 캡처해 주세요.")
    if not header:
        warnings.append("표 머리글(Element, Wt%, Atomic% 등)을 찾지 못해 숫자 순서로 열을 추정했습니다. 값을 꼭 확인하세요.")
    seen, dup = set(), []
    for r in rows:
        if r["element"] in seen:
            dup.append(r["element"])
        seen.add(r["element"])
    if dup:
        warnings.append("같은 원소가 두 번 읽혔습니다: " + ", ".join(dict.fromkeys(dup)) + " — 한 행을 지워 주세요.")
    for f, name in (("mass", "Mass"), ("norm_atomic", "Atomic")):
        vals = [r[f] for r in rows if r[f] is not None]
        if vals and any(v < 0 or v > 100 for v in vals):
            warnings.append(f"{name} 값 중 0~100%를 벗어난 값이 있습니다. 소수점이 빠졌는지 확인하세요.")
        if len(vals) == len(rows) and f == "norm_atomic" and abs(sum(vals) - 100) > 1.5:
            warnings.append(f"Atomic 합계가 {sum(vals):.2f}%입니다. 빠진 원소나 잘못 읽은 값이 없는지 확인하세요.")
    if low:
        warnings.append("글자가 흐려 확인이 필요한 행: " + ", ".join(dict.fromkeys(low)))
    has_norm = any(r["norm_mass"] is not None or r["norm_atomic"] is not None for r in rows)
    mode = "advanced" if has_norm else "simple"

    def cell(v):
        return "" if v is None else f"{v:g}"
    if has_norm:
        text = "Element\tMass\tNorm. mass\tNorm. atomic\n" + "\n".join(
            f"{r['element']}\t{cell(r['mass'])}\t{cell(r['norm_mass'])}\t{cell(r['norm_atomic'])}" for r in rows)
    else:
        text = "Element\tMass\n" + "\n".join(f"{r['element']}\t{cell(r['mass'])}" for r in rows)
    return dict(rows=rows, mode=mode, text=text, warnings=warnings,
                header=[c[3] for c in header] if header else [],
                lines=[" | ".join(it[4] for it in line["items"]) for line in lines][:60])


def read_image(data):
    """data URL of a captured image → dict(rows, mode, text, warnings, header, lines)."""
    image = decode_image(data)
    items = recognize(image)
    if not items:
        raise OCRError("이미지에서 글자를 찾지 못했습니다. 원소 표 부분을 다시 캡처해 주세요.")
    return read_table(items, image)
