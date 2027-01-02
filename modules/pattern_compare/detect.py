"""현미경 정상·불량 비교 2단계: 위치를 맞춘 사진에서 정상과 다른 곳의 후보를 찾는다 (작업방 #404).

정상 사진 여러 장과, 정상 사진 안에서 똑같이 반복되는 칸을 불량 사진 B의 격자에 겹쳐 '그 자리의 정상 모습'(가운데값)과
'정상끼리도 흔들리는 폭'을 만들고, B가 그보다 더 다른 곳을 고른다.

  - 결과는 불량 판정이 아니라 '다른 점 후보'다.  후보가 없다는 것도 정상이라는 뜻이 아니다.
  - 정상으로 덮이지 않은 곳은 compared=False로 따로 남긴다.  '차이 없음'에 넣지 않는다.
  - 위치가 '맞음'이 아닌 사진의 후보는 모두 '확인 필요'다.  '비교 못 함' 사진은 후보를 내지 않는다.
  - 국소적으로 늘리거나 밀어 맞추지 않는다: 한 층만 밀린 것도 찾으려는 차이다.

사진은 읽기만 하고, 네트워크를 쓰지 않는다.  좌표는 모두 B의 원본 px이다.
"""
from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np

from align import (ALIKE, FAIL, OK, REFINE_SIDE, SEARCH_SIDE, _3d, _at_scale, _fit, _flat, _move, _ncc, _peaks, _resize,
                   _valid, _versus, _warp, align, as_array, noise_of)

STRONG, WEAK = '뚜렷한 차이', '확인 필요'
LEVELS = {'넓게 찾기': 1.0, '기본': 1.5, '뚜렷한 차이만': 3.0}      # 점수가 이 값 이상인 후보를 보인다
STRONG_SCORE = 3.0
MOST_SAMPLES = 9         # 한 자리에 겹쳐 보는 정상 수
SLACK = .45              # px: 맞춤에 남는 오차로 보는 양
FOCUS = .5               # 초점이 조금 다를 때 윤곽에 생기는 차이를 봐주는 정도
SCALES = ((1.0, 2.0), (4.0, 1.5))   # (흐림 px, 봐주는 밝기): 작은 결함과, 옅고 넓은 얼룩
JOIN = 6                 # px: 이보다 가까운 조각은 한 후보
LEAST_AREA = 6           # px
HALF = .54               # 반복 칸으로 인정하는 가장 긴 이동 (사진 크기 대비)
SPREAD_LIMIT = 12.0      # 정상끼리 흔들리는 폭을 이보다 크게는 봐주지 않는다 (밝기)


class Stopped(Exception):
    """사용자가 멈춤."""


@dataclass
class Candidate:
    box: tuple              # (x0, y0, x1, y1), 끝 포함하지 않음
    area: int
    score: float            # 봐주는 폭의 몇 배로 다른가
    change: float           # 밝기 차이 (B − 정상)
    kind: str = WEAK
    phase: tuple | None = None   # 반복 칸 안에서의 자리 (정상 px)

    @property
    def centre(self):
        return (self.box[0] + self.box[2] - 1) / 2, (self.box[1] + self.box[3] - 1) / 2

    @property
    def look(self):
        return '밝아짐' if self.change > 1 else '어두워짐' if self.change < -1 else '색·모양'


@dataclass
class Result:
    alignment: object
    candidates: list = field(default_factory=list)
    reference: np.ndarray | None = None      # B 격자에 그린 정상 모습 (uint8)
    compared: np.ndarray | None = None       # 정상과 비교한 곳
    share: float = 0.0                       # 뺀 곳을 제외한 면적 가운데 비교한 비율
    samples: int = 0                         # 겹쳐 본 정상 수


# --------------------------------------------------------------------------- 반복 칸 안의 자리
def phase(steps, point):
    """정상 첫 장의 좌표 → 반복 칸 안에서의 자리.  반복이 없으면 그 좌표 그대로."""
    p = np.asarray(point, float)
    if len(steps) == 2:
        basis = np.column_stack(steps)
        part = np.linalg.solve(basis, p)
        p = basis @ (part - np.floor(part))
    elif len(steps) == 1:
        v = np.asarray(steps[0])
        p = p - math.floor(p @ v / (v @ v)) * v
    return float(p[0]), float(p[1])


def same_place(steps, p, q, limit=10.0):
    """반복 칸 안에서 같은 자리인가 (칸 경계를 넘어 이어진 것도)."""
    d = np.subtract(p, q)
    one, two = ([np.asarray(v, float) for v in steps] + [np.zeros(2)] * 2)[:2]
    return min(math.hypot(*(d + i * one + j * two)) for i in (-1, 0, 1) for j in (-1, 0, 1)) <= limit


# --------------------------------------------------------------------------- 정상 기준
def repeats(image, exclude=()):
    """사진 안에서 똑같이 되풀이되는 이동 벡터 0~2개 (원본 px).  눈에 보이는 주기가 아니라, 겹쳐 보아 같다고 확인된 것만."""
    a = as_array(image)
    longest = max(a.shape[:2])
    k = min(1.0, SEARCH_SIDE / longest)
    s = _resize(a, k)
    m = _valid(s.shape, exclude, k)
    f = _flat(s, m, .08 * max(s.shape[:2]))
    sigma = float(max(np.sqrt((noise_of(s) ** 2).mean() * 2), .3))
    score, overlap = _ncc(f, m, f, m, .25)
    found, tried = [], 0
    near = sorted((p for p in _peaks(score, overlap) if p[0] > ALIKE and math.hypot(p[1], p[2]) >= 10
                   and (p[2] > 0 or p[2] == 0 and p[1] > 0)
                   # 반 넘게 옮기면 겹쳐 보지 못한 가운데에 하나뿐인 무늬가 있어도 모른다
                   and abs(p[1]) < HALF * s.shape[1] and abs(p[2]) < HALF * s.shape[0]), key=lambda p: math.hypot(p[1], p[2]))
    eye = np.eye(3)
    for p in near:
        v = np.array(p[1:3], float)
        if found and abs(found[0][0] * v[1] - found[0][1] * v[0]) < .3 * np.linalg.norm(found[0]) * np.linalg.norm(v):
            continue
        tried += 1
        if tried > 40:
            break
        if _versus(f, m, f, m, eye, _move(*v), sigma) == 'same':
            found.append(v)
            if len(found) == 2:
                break
    if not found:
        return []
    # 멀리 옮겨 쓸 때 오차가 쌓이지 않게, 여러 칸 떨어진 자리에서 다시 잰다
    k2 = min(1.0, REFINE_SIDE / longest)
    s = _resize(a, k2)
    m = _valid(s.shape, exclude, k2)
    f = _flat(s, m, .08 * max(s.shape[:2]))
    h, w = s.shape[:2]
    exact = []
    for v in found:
        v, n = v * (k2 / k), 1
        while True:
            t, cond = _fit(f, m, f, m, _move(*(n * v)), sigma, 6, free=2)
            if not math.isfinite(cond) or np.abs(t[:2, 2] - n * v).max() > 2:
                break
            v = t[:2, 2] / n
            if abs(v[0]) * 2 * n > .7 * w or abs(v[1]) * 2 * n > .7 * h:
                break
            n *= 2
        exact.append(v / k2)
    return exact


class Reference:
    """정상 사진들을 첫 장에 맞춰 둔 기준."""

    def __init__(self, images, exclude=(), stop=None, progress=None):
        if not images:
            raise ValueError('정상 사진을 한 장 이상 넣어 주세요.')
        self.images = [as_array(x) for x in images]
        self.exclude = tuple(tuple(b) for b in exclude)
        self.alignments = [None]
        self.members = {0: np.eye(3)}            # 정상 번호 → 첫 정상으로의 변환
        base = self.images[0]
        for i, a in enumerate(self.images[1:], 1):
            _check(stop)
            if progress:
                progress(i, len(self.images))
            if a.shape[2] != base.shape[2]:
                a = self.images[i] = np.repeat(a.mean(2, keepdims=True), base.shape[2], 2)
            r = align(base, a, self.boxes(base), self.boxes(a))
            self.alignments.append(r)
            if r.status == OK:                   # 위치가 확실한 정상만 기준에 넣는다
                self.members[i] = r.matrix
        self.steps = []
        for i, m in self.members.items():
            _check(stop)
            self.steps = [m[:2, :2] @ v for v in repeats(self.images[i], self.boxes(self.images[i]))]
            if self.steps:
                break
        self.noise = {i: noise_of(self.images[i]) for i in self.members}
        self.small = {}
        self.valid = {i: _valid(self.images[i].shape, self.boxes(self.images[i])) for i in self.members}

    def boxes(self, a):
        """뺄 곳은 첫 정상 사진에서 정했다: 크기가 같은 사진에만 같은 자리로 쓴다."""
        return self.exclude if a.shape[:2] == self.images[0].shape[:2] else ()

    def places(self, matrix, size, skip=None, most=MOST_SAMPLES):
        """B(w, h)를 덮을 (정상 번호, B→그 정상 변환)들.  skip: 자기 자신과 견주지 않을 정상 번호."""
        w, h = size
        gx, gy = np.meshgrid(np.linspace(0, w - 1, 48), np.linspace(0, h - 1, 36))
        grid = np.stack([gx.ravel(), gy.ravel(), np.ones(gx.size)])
        alone = skip is not None and set(self.members) == {skip}
        found = []
        for i, to_base in self.members.items():
            if i == skip and not alone:
                continue
            back = np.linalg.inv(to_base)
            reach = math.hypot(w, h) + math.hypot(*self.images[i].shape[:2])
            count = [min(12, math.ceil(reach / max(np.linalg.norm(v), 1))) for v in self.steps] + [0, 0]
            for p in range(-count[0], count[0] + 1):
                for q in range(-count[1], count[1] + 1):
                    if alone and p == q == 0:
                        continue
                    shift = sum((n * v for n, v in zip((p, q), self.steps)), np.zeros(2))
                    m = back @ _move(*shift) @ matrix
                    x, y = (m @ grid)[:2]
                    a = self.valid[i]
                    inside = (x >= 1) & (y >= 1) & (x <= a.shape[1] - 2) & (y <= a.shape[0] - 2)
                    inside[inside] = a[y[inside].astype(int), x[inside].astype(int)] > 0
                    if inside.mean() >= .03:
                        found.append((i, m, inside, p == q == 0))
        chosen, have, used = [], np.zeros(grid.shape[1]), {}
        while found and len(chosen) < most:
            # 덜 덮인 곳부터, 아직 덜 쓴 정상 사진부터
            value = [float((inside / (1 + have) ** 2).sum()) * (1.1 if direct else 1) / (1 + .2 * used.get(i, 0))
                     for i, _m, inside, direct in found]
            i, m, inside, _direct = found.pop(int(np.argmax(value)))
            chosen.append((i, m))
            have += inside
            used[i] = used.get(i, 0) + 1
        return chosen

    def coarse(self, i, k):
        if (i, k) not in self.small:
            self.small[i, k] = _resize(self.images[i], k), (_resize(self.valid[i][..., None], k)[..., 0] > .99).astype(np.float32)
        return self.small[i, k]


def _check(stop):
    if stop is not None and stop.is_set():
        raise Stopped


# --------------------------------------------------------------------------- B의 자리마다 정상 모습
def _light(s, b, m):
    """정상 밝기를 B의 조명에 맞추는 완만한 배율(2차 곡면, 채널별).  어긋난 곳은 무게를 낮춘다: 결함을 조명으로 지우지 않는다."""
    h, w = m.shape
    y, x = np.mgrid[0:h, 0:w]
    u, v = x[m] / max(w - 1, 1) * 2 - 1, y[m] / max(h - 1, 1) * 2 - 1
    terms = np.stack([np.ones_like(u), u, v, u * u, u * v, v * v], 1)
    out = []
    for c in range(s.shape[2]):
        p, q = s[..., c][m], b[..., c][m]
        A = terms * p[:, None]
        weight = np.ones(len(p))
        coef = np.zeros(6)
        for _ in range(12):
            N = A.T @ (A * weight[:, None])
            N += np.diag([0, 1, 1, 1, 1, 1]) * 1e-3 * N[0, 0]
            new = np.linalg.solve(N, A.T @ (weight * q))
            r = q - A @ new
            cut = 4.685 * max(float(np.median(np.abs(r))) / .6745, .5)
            weight = np.maximum(0, 1 - (r / cut) ** 2) ** 2
            done = np.abs(new - coef).max() < 1e-5
            coef = new
            if done:
                break
        out.append(coef)
    return np.array(out, np.float32)


def _normal_look(ref, b, places, stop=None):
    """(정상 모습, 정상끼리 흔들리는 폭, 겹친 수), 쓴 자리들."""
    h, w = b.shape[:2]
    k = min(1.0, 256 / max(h, w))
    sb = _resize(b, k)
    mb = _valid(sb.shape, ref.boxes(b), k) > 0
    used = []
    for i, m in places:
        sa, ma = ref.coarse(i, k)
        at = _at_scale(m, k)
        seen = (_warp(ma, at, (sb.shape[1], sb.shape[0])) > .99) & mb
        if seen.sum() < 60:
            continue
        light = _light(_3d(_warp(sa, at, (sb.shape[1], sb.shape[0]))), sb, seen)
        used.append((i, m, light))
    look = np.zeros_like(b)
    spread = np.zeros((h, w, b.shape[2]), np.float32)
    count = np.zeros((h, w), np.uint8)
    if not used:
        return look, spread, count, used
    u = np.linspace(-1, 1, w, dtype=np.float32)
    v = np.linspace(-1, 1, h, dtype=np.float32)

    def strip(y0):
        _check(stop)
        y1 = min(h, y0 + 128)
        down = np.array([[1, 0, 0], [0, 1, y0], [0, 0, 1.0]])
        stack = np.empty((len(used), y1 - y0, w, b.shape[2]), np.float32)
        vv = v[y0:y1, None]
        terms = np.stack(np.broadcast_arrays(np.float32(1), u[None], vv, u[None] ** 2, u[None] * vv, vv ** 2), 2)
        for n, (i, m, light) in enumerate(used):
            at = m @ down
            x = _3d(_warp(ref.images[i], at, (w, y1 - y0))) * (terms @ light.T)
            x[_warp(ref.valid[i], at, (w, y1 - y0)) < .99] = np.inf
            stack[n] = x
        number = np.isfinite(stack[..., 0]).sum(0)
        stack.sort(0)
        stack[:, number == 0] = 0

        def pick(at):
            return np.take_along_axis(stack, np.clip(at, 0, len(used) - 1).astype(int)[None, ..., None], 0)[0]
        middle = (pick((number - 1) // 2) + pick(number // 2)) / 2
        wide = pick(np.ceil(.75 * (number - 1))) - pick(np.floor(.25 * (number - 1)))
        has = number > 0
        look[y0:y1][has] = middle[has]
        enough = number >= 4
        spread[y0:y1][enough] = wide[enough] / 1.35
        count[y0:y1] = number
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(strip, range(0, h, 128)))
    return look, spread, count, used


def _score(b, look, spread, count, noise):
    """자리마다 '봐주는 폭의 몇 배로 다른가'."""
    import cv2
    seen = count > 0
    d = np.where(seen[..., None], b - look, 0).astype(np.float32)
    base = np.where(seen[..., None], look, b).astype(np.float32)
    wobble = np.minimum(spread, SPREAD_LIMIT)
    ratio = np.zeros(seen.shape, np.float32)
    for sigma, floor in SCALES:
        diff = np.abs(_3d(cv2.GaussianBlur(d, (0, 0), sigma)))
        # JPEG처럼 이웃 화소가 함께 흔들리는 잡음은 화소 잡음만으로 작게 재인다: 실제로 남은 차이의 가운데 크기도 본다
        left = np.array([np.median(diff[..., c][seen]) for c in range(d.shape[2])], np.float32) / .6745
        soft = _3d(cv2.GaussianBlur(base, (0, 0), sigma))
        gx, gy = (_3d(cv2.Sobel(soft, cv2.CV_32F, i, 1 - i, scale=1 / 8)) for i in (1, 0))
        edge = np.sqrt(gx * gx + gy * gy)
        focus = np.abs(soft - _3d(cv2.GaussianBlur(soft, (0, 0), 1.2)))
        allow = floor + SLACK * edge + FOCUS * focus + 2 * _3d(cv2.GaussianBlur(wobble, (0, 0), sigma)) \
            + 4 * np.maximum(.2821 / sigma * noise, left)
        ratio = np.maximum(ratio, (diff / allow).max(2))
    ratio[~seen] = 0
    return ratio, d


def _gather(ratio, d, trusted):
    """이어진 조각을 묶어 후보로."""
    import cv2
    mask = ratio > 1
    if not mask.any():
        return []
    joined = cv2.dilate(mask.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (JOIN + 1, JOIN + 1)))
    _n, label = cv2.connectedComponents(joined, connectivity=8)
    ys, xs = np.nonzero(mask)
    which = label[ys, xs]
    order = np.argsort(which, kind='stable')
    ys, xs, which = ys[order], xs[order], which[order]
    out = []
    for part in np.split(np.arange(len(which)), np.flatnonzero(np.diff(which)) + 1):
        if len(part) < LEAST_AREA:
            continue
        y, x = ys[part], xs[part]
        value = ratio[y, x]
        top = np.argsort(-value)[:9]
        score = float(value[top].mean())
        out.append(Candidate((int(x.min()), int(y.min()), int(x.max()) + 1, int(y.max()) + 1), len(part), score,
                             float(d[y, x].mean()), STRONG if trusted and score >= STRONG_SCORE else WEAK))
    return sorted(out, key=lambda c: -c.score)


def compare(ref, image, points=None, skip=None, stop=None):
    """불량 사진 한 장.  points=(정상 첫 장의 점들, B의 점들).  skip: 기준에 든 정상 사진 자신을 볼 때 그 번호."""
    b = as_array(image)
    base = ref.images[0]
    if b.shape[2] != base.shape[2]:
        b = np.repeat(b.mean(2, keepdims=True), base.shape[2], 2)
    _check(stop)
    if skip in ref.members:
        from align import Alignment
        r = Alignment(OK, matrix=ref.members[skip], angle=0.0, scale=1.0, coverage=1.0) if skip == 0 else ref.alignments[skip]
    else:
        r = align(base, b, ref.boxes(base), ref.boxes(b), points)
    if ref.exclude and not ref.boxes(b):
        r.hold('사진 크기가 정상과 달라 뺄 곳을 적용하지 못했습니다')
    out = Result(r)
    if r.status == FAIL or r.matrix is None:
        return out
    _check(stop)
    h, w = b.shape[:2]
    look, spread, count, used = _normal_look(ref, b, ref.places(r.matrix, (w, h), skip), stop)
    _check(stop)
    wanted = _valid(b.shape, ref.boxes(b)) > 0
    count[~wanted] = 0
    out.samples = len(used)
    out.compared = count > 0
    out.share = float(out.compared.sum() / max(1, wanted.sum()))
    if used:
        nb = noise_of(b)
        na = np.mean([ref.noise[i] ** 2 for i, *_ in used], 0) * 1.5 / max(1, float(np.median(count[out.compared])) if out.compared.any() else 1)
        ratio, d = _score(b, look, spread, count, np.sqrt(nb ** 2 + na))
        out.candidates = _gather(ratio, d, r.status == OK)
    for c in out.candidates:
        at = r.matrix @ [*c.centre, 1]
        c.phase = phase(ref.steps, at[:2])
    out.reference = np.clip(np.round(look), 0, 255).astype(np.uint8)
    return out


def repeated(steps, groups):
    """groups: {사진: [칸 안의 자리]} → {(사진, 순번): 칸 안 같은 자리에 후보가 있는 사진 수}."""
    items = [(key, n, p) for key, ps in groups.items() for n, p in enumerate(ps)]
    return {(key, n): len({k for k, _n, q in items if k == key or same_place(steps, p, q)}) for key, n, p in items}
