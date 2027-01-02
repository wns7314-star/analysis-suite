"""현미경 정상·불량 비교 1단계: 위치 맞춤만 한다 (작업방 #398).  차이 검출은 여기에 없다.

광학 현미경 평면 사진, 같은 촬영 조건·같은 배율, 같은 무늬가 반복되는 다른 위치 (작업방 #396).
정상 A 위에 불량 B를 놓는 변환 하나(이동 + 작은 회전 + 배율 확인)를 구하고, 그 결과를 믿을 수 있는지 따로 확인한다.

  - 사진 전체에 변환 하나만 쓴다.  일부 무늬만 밀린 곳을 따라가 맞추지 않는다: 그것이 찾으려는 차이다.
  - 한 칸 옆에 맞아도 정상 사진끼리 똑같은 칸이면 같은 자리로 본다.  다른 칸이면 B가 어느 쪽인지
    다른 부분에서 뚜렷이 갈려야 하고, 갈리지 않으면 '확인 필요'다.
  - 밝기 차이가 큰 층이 맞춤을 끌고 갈 수 있으므로, 윤곽을 구조(양쪽 밝기)·방향별로 나누어 저마다 가리키는 위치가
    같은지 따로 본다 (작업방 #401).  다르면 어느 층이 기준인지 알 수 없으므로 '확인 필요'다.
  - '맞음'은 위치가 맞았다는 뜻일 뿐, 차이가 없다는 뜻이 아니다.

변환 matrix(2×3)는 B의 원본 픽셀 → A의 원본 픽셀.  원본 사진은 읽기만 한다.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

OK, CHECK, FAIL = '맞음', '확인 필요', '비교 못 함'

MAX_ANGLE = 5.0          # 도: '작은 회전'으로 찾는 범위
SEARCH_SIDE = 1024       # 위치 후보를 찾을 때의 긴 변
REFINE_SIDE = 2048       # 마지막 맞춤의 긴 변
MIN_OVERLAP = 0.30       # 후보로 볼 최소 겹침 (B 면적 대비)
ALIKE = 0.7              # 정상 사진이 한 칸 옆의 자기와 이만큼 닮으면 헷갈릴 수 있는 칸
MIN_COVERAGE = 0.6       # B를 이보다 적게 비교하면 '맞음'이라 하지 않는다: 나머지에 결함이 있을 수 있다
SCALE_LIMIT = 0.01       # 배율이 이보다 다르면 같은 배율이 아님
ERROR_LIMIT = 0.7        # 원본 px: 서로 다른 부분·서로 다른 구조가 말하는 위치의 차이
CLICK_LIMIT = 5.0        # 원본 px: 사용자가 찍은 자리에서 자동 맞춤이 이보다 멀어지면 찍은 자리를 지킨다
BAD_TILE = 0.12          # 칸 안 무늬 중 A로 설명되지 않는 비율
BAD_SHARE = 0.40         # 어긋난 칸이 이보다 많으면 위치(또는 층 전체)를 의심
LOST_SHARE = 0.75        # 이보다 많으면 같은 무늬가 아님
EVEN_GAP = 0.012         # 칸들의 가운데값: 사진 전체에 고르게 남는 어긋남 (층 전체 밀림)
BLUR_RATIO = 0.75        # 잔무늬 세기의 비율이 이보다 작으면 초점이 다름
TILES = (6, 8)
GRAIN_LIMIT = 3.0        # 밝기: 굵은 잡음으로 인정하는 최대


@dataclass
class Alignment:
    status: str
    reasons: list = field(default_factory=list)
    matrix: np.ndarray | None = None     # B px → A px
    angle: float | None = None           # 도
    scale: float | None = None
    error_px: float | None = None        # 독립된 두 부분이 말하는 위치의 최대 차이
    coverage: float = 0.0                # B 가운데 A와 비교할 수 있는 면적
    bad_share: float | None = None
    typical_gap: float | None = None     # 칸별 설명 안 되는 비율의 가운데값
    tiles: np.ndarray | None = None      # 칸별 설명 안 되는 비율 (nan = 겹치지 않거나 무늬 없음)
    sharpness: float | None = None       # B 잔무늬 / A 잔무늬
    same_places: int = 0                 # 정상 사진에서 똑같은 것으로 확인된 다른 후보 수
    manual: bool = False
    layer_gap: float | None = None       # 원본 px: 구조끼리 말하는 위치의 최대 차이 (다르지만 양을 못 재면 None)
    layers: list = field(default_factory=list)   # 구조별 (윤곽에 수직인 방향(도), matrix 기준으로 B에서 밀린 양(px), 윤곽 점 수, 믿을 값인지)

    def hold(self, reason, status=CHECK):
        self.reasons.append(reason)
        if status == FAIL or self.status == OK:
            self.status = status


# --------------------------------------------------------------------------- 준비
def as_array(image):
    """H×W×C float32.  회색·RGB·PIL 모두 받는다."""
    a = np.asarray(image)
    if a.ndim == 2:
        a = a[..., None]
    return a[..., :3].astype(np.float32)


def _resize(a, k):
    import cv2
    if k >= 1:
        return a.copy()
    size = (max(16, round(a.shape[1] * k)), max(16, round(a.shape[0] * k)))
    return _3d(cv2.resize(a, size, interpolation=cv2.INTER_AREA))


def _3d(a):
    return a[..., None] if a.ndim == 2 else a


def _valid(shape, exclude, k=1.0):
    m = np.ones(shape[:2], np.float32)
    for x0, y0, x1, y1 in exclude or ():
        m[max(0, math.floor(y0 * k)):math.ceil(y1 * k), max(0, math.floor(x0 * k)):math.ceil(x1 * k)] = 0
    return m


def _flat(a, m, sigma):
    """조명처럼 천천히 변하는 밝기를 뺀 무늬 (가려진 곳은 계산에 넣지 않는다)."""
    import cv2
    q = max(1, int(sigma / 6))               # 넓은 흐림은 줄인 그림에서 해도 같고 훨씬 빠르다
    size = (max(8, a.shape[1] // q), max(8, a.shape[0] // q))

    def wide(x):
        small = cv2.GaussianBlur(cv2.resize(x, size, interpolation=cv2.INTER_AREA), (0, 0), sigma / q)
        return cv2.resize(small, (a.shape[1], a.shape[0]), interpolation=cv2.INTER_LINEAR)
    low = _3d(wide(a * m[..., None])) / np.maximum(wide(m), 1e-3)[..., None]
    return (a - low) * m[..., None]


def noise_of(a):
    """화소 잡음의 표준편차 (채널별)."""
    import cv2
    k = np.array([[1, -2, 1], [-2, 4, -2], [1, -2, 1]], np.float32) / 6
    r = _3d(cv2.filter2D(a, -1, k))[1:-1, 1:-1]
    return np.array([np.median(np.abs(r[..., c])) / 0.6745 for c in range(r.shape[2])], np.float32)


def _grain(a):
    """무늬가 아닌 얼룩까지 본 잡음.  JPEG는 가는 잡음을 지우고 굵은 얼룩과 윤곽 둘레의 번짐을 남겨 화소 잡음만으로는 몇 배 작게
    재이고, 그러면 압축 흔적을 다른 칸·다른 층으로 본다.  가는 무늬를 잡음으로 여기지 않게 굵은 쪽에서 잰 값에는 상한을 둔다."""
    import cv2
    fine = noise_of(a)
    wide = 0
    for n, more in ((2, 1.2), (4, 1.7)):
        small = _3d(cv2.resize(a, (a.shape[1] // n, a.shape[0] // n), interpolation=cv2.INTER_AREA))
        wide = np.maximum(wide, more * n * noise_of(small))
    return np.maximum(fine, np.minimum(wide, GRAIN_LIMIT))


def _warp(a, matrix, size, linear=True):
    """A를 B의 격자에 그린다: 결과(x) = A(matrix·x)."""
    import cv2
    return cv2.warpAffine(a, np.asarray(matrix, np.float64)[:2], size,
                          flags=(cv2.INTER_LINEAR if linear else cv2.INTER_NEAREST) | cv2.WARP_INVERSE_MAP,
                          borderMode=cv2.BORDER_CONSTANT, borderValue=0)


def _rigid(angle, scale=1.0, at=(0, 0), to=(0, 0)):
    """at을 to로 보내며 angle(도)만큼 돌리는 3×3."""
    t = math.radians(angle)
    c, s = scale * math.cos(t), scale * math.sin(t)
    return np.array([[c, -s, to[0] - c * at[0] + s * at[1]], [s, c, to[1] - s * at[0] - c * at[1]], [0, 0, 1.0]])


def _move(dx, dy):
    return np.array([[1, 0, dx], [0, 1, dy], [0, 0, 1.0]])


def _rescale(matrix, k):
    """축소 배율 k에서 구한 변환을 원본 px로 (화소 중심 기준)."""
    s = np.array([[k, 0, (k - 1) / 2], [0, k, (k - 1) / 2], [0, 0, 1.0]])
    return np.linalg.inv(s) @ matrix @ s


def _at_scale(matrix, k):
    return _rescale(matrix, 1 / k)


# --------------------------------------------------------------------------- 후보 찾기
def _spectrum(f):
    import cv2
    n = 1024
    h, w = min(n, f.shape[0]), min(n, f.shape[1])
    y, x = (f.shape[0] - h) // 2, (f.shape[1] - w) // 2
    win = np.outer(np.hanning(h), np.hanning(w)).astype(np.float32)[..., None]
    p = np.sqrt((np.abs(np.fft.fft2(f[y:y + h, x:x + w] * win, (n, n), axes=(0, 1))) ** 2).sum(2))
    p = np.fft.fftshift(p).astype(np.float32)
    polar = cv2.warpPolar(np.sqrt(p), (n // 2, 7200), (n / 2, n / 2), n / 2, cv2.INTER_LINEAR)   # 0.05도 간격
    polar = polar[:3600] + polar[3600:]
    polar = polar[:, 6:] - cv2.GaussianBlur(polar[:, 6:], (0, 0), 25)
    return polar / (np.linalg.norm(polar) + 1e-9)


def _angles(fa, fb):
    """B→A 회전 후보: 주파수 무늬는 이동과 상관없으므로 각도만 따로 잰다."""
    pa, pb = _spectrum(fa), _spectrum(fb)
    steps = np.arange(-round(MAX_ANGLE / .05), round(MAX_ANGLE / .05) + 1)
    score = np.array([float((np.roll(pb, s, 0) * pa).sum()) for s in steps])
    best = int(np.argmax(score))
    return steps[best] * .05, best in (0, len(steps) - 1)


def _ncc(fa, ma, fb, mb, least=MIN_OVERLAP):
    """겹친 부분만으로 계산한 상관: [dy, dx] = B를 (dx, dy)만큼 옮겨 A에 놓았을 때."""
    from scipy import fft
    h, w = fa.shape[0] + fb.shape[0], fa.shape[1] + fb.shape[1]
    size = (fft.next_fast_len(h, True), fft.next_fast_len(w, True))

    def F(x):
        return fft.rfft2(x, size, workers=4)

    def corr(p, q):
        return fft.irfft2(p * np.conj(q), size, workers=4)
    Fma, Fmb = F(ma), F(mb)
    cross = sum(corr(F(fa[..., c]), F(fb[..., c])) for c in range(fa.shape[2]))
    ea = corr(F((fa ** 2).sum(2)), Fmb)
    eb = corr(Fma, F((fb ** 2).sum(2)))
    n = corr(Fma, Fmb)
    good = n > least * min(ma.sum(), mb.sum())
    return np.where(good, cross / np.sqrt(np.maximum(ea * eb, 1e-6)), -1).astype(np.float32), n


def _peaks(score, overlap, margin=0.5, limit=600):
    import cv2
    top = float(score.max())
    if top <= 0:
        return []
    local = score >= cv2.dilate(score, np.ones((5, 5), np.uint8))
    ys, xs = np.nonzero(local & (score > max(.1, top - margin)))
    order = np.argsort(-score[ys, xs])[:limit]
    H, W = score.shape
    return [(float(score[ys[i], xs[i]]), int(xs[i] - W if xs[i] > W // 2 else xs[i]),
             int(ys[i] - H if ys[i] > H // 2 else ys[i]), float(overlap[ys[i], xs[i]])) for i in order]


# --------------------------------------------------------------------------- 마지막 맞춤
def _fit(fa, ma, fb, mb, matrix, sigma, steps=8, part=None, free=4, most=120_000):
    """강건 가우스–뉴턴: 어긋난 곳(결함·밀린 층)은 무게를 낮춰 맞춤을 끌고 가지 못하게 한다.
    free=2 이동만, 4 이동·회전·배율.  (matrix, 조건수)"""
    import cv2
    h, w = fb.shape[:2]
    if part is not None:
        mb = mb * part
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    r0 = max(h, w) / 2
    u, v = (x - (w - 1) / 2) / r0, (y - (h - 1) / 2) / r0
    centre = _move((w - 1) / 2, (h - 1) / 2)
    cond = math.inf
    for step in range(steps):
        aw = _3d(_warp(fa, matrix, (w, h)))
        m = cv2.erode(((_warp(ma, matrix, (w, h)) > .99) & (mb > .5)).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        if m.sum() < 400:
            return matrix, math.inf
        gx = np.stack([cv2.Sobel(aw[..., c], cv2.CV_32F, 1, 0, scale=1 / 8) for c in range(aw.shape[2])], 2)
        gy = np.stack([cv2.Sobel(aw[..., c], cv2.CV_32F, 0, 1, scale=1 / 8) for c in range(aw.shape[2])], 2)
        at = np.flatnonzero(m)
        at = at[::max(1, len(at) // most) | 1]                   # 홀수 간격: 세로줄 하나만 골라지지 않게
        A, B, X, Y = (z.reshape(-1, z.shape[2])[at] for z in (aw, fb, gx, gy))
        gain = float((A * B).sum() / max((A * A).sum(), 1e-6))
        res = B - gain * A
        spread = max(float(np.median(np.abs(res))) / .6745, sigma)
        cut = 4 * spread + .25 * gain * np.sqrt(X * X + Y * Y)      # 윤곽에서는 1 px 안쪽 어긋남이 큰 차이로 보인다
        weight = np.maximum(0, 1 - (res / cut) ** 2) ** 2
        X, Y = X * gain, Y * gain
        cols = [X, Y]
        if free == 4:
            U, V = u.ravel()[at][:, None], v.ravel()[at][:, None]
            cols += [(-X * V + Y * U), (X * U + Y * V)]
        n = len(cols)
        N = np.array([[float((weight * cols[i] * cols[j]).sum()) for j in range(n)] for i in range(n)])
        g = np.array([float((weight * c * res).sum()) for c in cols])
        e = np.linalg.eigvalsh(N[:2, :2])
        cond = e[1] / max(e[0], 1e-9)
        d = np.linalg.lstsq(N, g, rcond=1e-5)[0]
        d[:2] = np.clip(d[:2], -3, 3)
        if free == 4:
            d[2:] = np.clip(d[2:], -.02 * r0, .02 * r0)
            delta = centre @ np.array([[1 + d[3] / r0, -d[2] / r0, d[0]], [d[2] / r0, 1 + d[3] / r0, d[1]], [0, 0, 1]]) \
                @ np.linalg.inv(centre)
        else:
            delta = _move(d[0], d[1])
        matrix = matrix @ delta
        if np.abs(d).max() < .01:
            break
    return matrix, cond


def _corners(size):
    w, h = size
    return np.array([[0, 0, 1], [w - 1, 0, 1], [0, h - 1, 1], [w - 1, h - 1, 1]], float).T


def apart(m1, m2, size):
    """두 변환이 B 네 모서리에서 말하는 위치의 최대 차이 (A px)."""
    return float(np.linalg.norm(((m1 - m2) @ _corners(size))[:2], axis=0).max())


def _versus(fa, ma, fb, mb, t0, t1, sigma):
    """A에서 두 후보 자리가 서로 다른 곳만 골라 B가 어느 쪽인지 본다.
    'same' 정상끼리 같은 자리 / 'first' / 'second' / 'unclear' / 'apart' 함께 볼 부분이 없음"""
    import cv2
    h, w = fb.shape[:2]
    m = (_warp(ma, t0, (w, h)) > .99) & (_warp(ma, t1, (w, h)) > .99) & (mb > .5)
    m = cv2.erode(m.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    if m.sum() < .05 * m.size:
        return 'apart'                       # 두 자리를 함께 볼 부분이 거의 없다: 같다는 증거도 아니다
    # A(t1)를 A(t0)에 꼭 맞춘 뒤 비교: 1 px 안쪽 반올림 차이는 다른 칸이라는 증거가 아니다
    a0 = _3d(_warp(fa, t0, (w, h)))
    t1, _ = _fit(fa, ma, a0, m.astype(np.float32), t1, sigma, 6, free=2)
    a1 = _3d(_warp(fa, t1, (w, h)))

    def smooth(d):
        return np.sqrt((_3d(cv2.GaussianBlur(d, (0, 0), 1.0)) ** 2).sum(2))
    gap = smooth(a0 - a1)
    contrast = float(np.sqrt((a0[m] ** 2).sum(1).mean()))
    edge = np.sqrt(sum(cv2.Sobel(a0[..., c], cv2.CV_32F, 1, 0, scale=1 / 8) ** 2
                       + cv2.Sobel(a0[..., c], cv2.CV_32F, 0, 1, scale=1 / 8) ** 2 for c in range(a0.shape[2])))
    differ = m & (gap > np.maximum(3 * sigma, .12 * contrast) + .5 * cv2.GaussianBlur(edge, (0, 0), 1))
    differ = cv2.morphologyEx(differ.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    if differ.sum() < 6:
        return 'same'
    e0, e1 = smooth(fb - a0), smooth(fb - a1)
    count, label = cv2.connectedComponents(cv2.dilate(differ, np.ones((3, 3), np.uint8)))
    label = label[differ > 0]
    s0 = np.bincount(label, e0[differ > 0], count)[1:]
    s1 = np.bincount(label, e1[differ > 0], count)[1:]
    size = np.bincount(label, minlength=count)[1:]
    keep = size >= max(3, .1 * size.max())
    votes = np.where(s0 < .6 * s1, 1, np.where(s1 < .6 * s0, -1, 0))[keep]
    first, second, n = int((votes > 0).sum()), int((votes < 0).sum()), len(votes)
    if first >= .7 * n and first > 3 * second:
        return 'first'
    if second >= .7 * n and second > 3 * first:
        return 'second'
    return 'unclear'


def _same_look(a, b, m):
    """밝기 배율과 초점 차이를 없앤 두 무늬: 윤곽이 번진 만큼을 밀린 것으로 재지 않게 한다."""
    import cv2
    inner = cv2.erode(m.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    if not inner.any():
        return a, b
    best = None
    for s in (0, .6, .9, 1.2, 1.5, 1.8, 2.2):
        for on_a in (True, False)[:2 if s else 1]:
            p, q = (_3d(cv2.GaussianBlur(x, (0, 0), s)) if s and on_a == first else x for x, first in ((a, True), (b, False)))
            u, v = p[inner], q[inner]
            gain = float((u * v).sum() / max((u * u).sum(), 1e-6))
            # 흐리게 하면 잡음도 줄어 유리해 보이므로 잡음을 뺀 굵기에서 견준다
            d = _3d(cv2.GaussianBlur(q - gain * p, (0, 0), 1.0))[inner]
            left = float((d ** 2).sum() / max((v * v).sum(), 1e-6))
            if best is None or left < .9 * best[0]:
                best = left, gain * p, q
    return best[1], best[2]


def _layers(fa, ma, fb, mb, matrix, sigma, most=24_000):
    """구조별 위치: A의 윤곽을 방향과 양쪽 밝기로 나누고, 묶음마다 B에서 윤곽에 수직으로 얼마나 밀렸는지 잰다.
    밝기 차이의 크기로 무게를 주지 않으므로 뚜렷한 층이 약한 층을 가리지 못한다.  묶음은 정상 사진으로만 정하고
    가운데값을 쓰므로 B의 일부에만 있는 결함은 층 밀림이 되지 않는다.
    [(수직 방향 0~180도, 밀린 양 px, 점 수, 모양이 맞아 믿을 수 있는 값인지, 그 가운데값의 불확실한 폭 px)]"""
    import cv2
    h, w = fb.shape[:2]
    aw = _3d(_warp(fa, matrix, (w, h)))
    m = ((_warp(ma, matrix, (w, h)) > .99) & (mb > .5)).astype(np.float32)
    aw, fb = _same_look(aw, fb, m)
    soft = _3d(cv2.GaussianBlur(aw, (0, 0), 1.0))
    gx, gy = (np.stack([cv2.Sobel(soft[..., c], cv2.CV_32F, i, 1 - i, scale=1 / 8) for c in range(soft.shape[2])], 2) for i in (1, 0))
    power = gx ** 2 + gy ** 2
    main = power.argmax(2)[..., None]
    gx, gy = (np.take_along_axis(g, main, 2)[..., 0] for g in (gx, gy))
    size = np.sqrt(gx ** 2 + gy ** 2)
    nx, ny = gx / np.maximum(size, 1e-6), gy / np.maximum(size, 1e-6)
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    ridge = size > max(.6 * sigma, .5)                       # 잡음만 넘으면 약한 윤곽도 쓴다
    for s in (-1, 1):                                        # 윤곽의 꼭대기만
        ridge &= size >= cv2.remap(size, x + s * nx, y + s * ny, cv2.INTER_LINEAR)
    at = np.flatnonzero(ridge & (m > .5))
    if len(at) > most:
        at = np.sort(np.random.default_rng(0).choice(at, most, replace=False))
    if not len(at):
        return []
    # 윤곽을 가로지르는 단면 (윤곽을 따라 7 px 평균)
    half, reach, fine = 3, 6, 2                              # 비교 폭 ±3 px, 찾는 범위 ±6 px, 0.5 px 간격
    across = np.arange(-(half + reach) * fine, (half + reach) * fine + 1, dtype=np.float32) / fine
    along = np.arange(-3, 4, dtype=np.float32)
    px, py, ux, uy = (v.ravel()[at][:, None, None] for v in (x, y, nx, ny))
    sx = (px + across[:, None] * ux - along * uy).reshape(len(at), -1)
    sy = (py + across[:, None] * uy + along * ux).reshape(len(at), -1)

    def cut(image):
        got = _3d(cv2.remap(image, sx, sy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0))
        return got.reshape(len(at), len(across), len(along), -1)
    inside = cut(m).min((1, 2, 3)) > .99
    pa, pb = cut(aw)[inside].mean(2), cut(fb)[inside].mean(2)
    if not len(pa):
        return []
    mid, side = reach * fine, 2 * half * fine + 1
    pa = pa[:, mid:mid + side]
    zero = pa - pa.mean(1, keepdims=True)
    cost = []
    for s in range(2 * mid + 1):
        q = pb[:, s:s + side]
        cost.append(((q - q.mean(1, keepdims=True) - zero) ** 2).sum((1, 2)))
    cost = np.stack(cost, 1)
    best = np.clip(cost.argmin(1), 1, 2 * mid - 1)
    row = np.arange(len(best))
    c0, c1, c2 = (cost[row, best + i] for i in (-1, 0, 1))
    shift = (best - mid + np.clip((c0 - c2) / np.maximum(2 * (c0 - 2 * c1 + c2), 1e-6), -1, 1)) / fine

    lost = c1 > .15 * (zero ** 2).sum((1, 2)) + side * pa.shape[2] * sigma ** 2 / 2      # 어디에 놓아도 모양이 다름

    # 묶음: 방향 8개(밝아지는 쪽 구분)와 양쪽 밝기
    angle = np.degrees(np.arctan2(uy, ux)).ravel()[inside]
    sector = np.round(angle / 45).astype(int) % 8
    grain = max(4 * sigma, 8.0)
    sides = np.round(np.concatenate([pa[:, 0], pa[:, -1]], 1) / grain).astype(int)
    _, group = np.unique(np.column_stack([sector, sides]), axis=0, return_inverse=True)
    group = group.ravel()
    ax, ay = px.ravel()[inside], py.ravel()[inside]
    place = (ay * 3 // h).astype(int) * 4 + (ax * 4 // w).astype(int)
    found = []
    for g in np.flatnonzero(np.bincount(group) >= 40):
        mine = group == g
        if len(np.unique(place[mine])) < 4:                  # 사진 몇 곳에만 있는 것은 층이라 할 수 없다
            continue
        turn = int(sector[mine][0])
        value = float(np.median(shift[mine]))
        sure = bool(lost[mine].mean() < .5 and abs(value) < reach - .5)
        # 점마다 제각각이면(압축 흔적) 가운데값도 흔들린다.  한 윤곽의 이웃 점 8개쯤은 같은 것을 보므로 하나로 센다.
        # 밀린 층은 점들이 같은 양을 말하므로 이 폭이 작다.  모양을 못 알아보는 구조에는 봐주지 않는다
        rough = 1.4826 * float(np.median(np.abs(shift[mine] - value))) if sure else 0.0
        found.append((float(turn % 4 * 45), value if turn < 4 else -value, int(mine.sum()), sure,
                      2.5 * rough / math.sqrt(mine.sum() / 8)))
    return found


def _layer_gap(layers, certain=False):
    """같은 방향을 재는 구조끼리의 차이와, 맞춘 자리에서 벗어난 양 가운데 가장 큰 값.  certain: 불확실한 폭을 뺀 만큼만 센다."""
    gap = 0.0
    for turn in {d for d, *_ in layers}:
        moved = [math.copysign(max(0.0, abs(s) - loose), s) if certain else s
                 for d, s, _n, _sure, loose in layers if d == turn] + [0.0]
        gap = max(gap, max(moved) - min(moved))
    return gap


# --------------------------------------------------------------------------- 전체
def from_points(points_a, points_b):
    """사용자가 찍은 같은 자리 2~3점 → 이동·회전 (배율은 1로 둔다)."""
    a, b = np.asarray(points_a, float), np.asarray(points_b, float)
    if a.shape != b.shape or a.ndim != 2 or a.shape[1] != 2 or len(a) < 2:
        raise ValueError('정상·불량 사진에서 같은 자리를 2곳 이상 차례로 찍어 주세요.')
    ca, cb = a.mean(0), b.mean(0)
    p, q = a - ca, b - cb
    if min(np.linalg.norm(p, axis=1).max(), np.linalg.norm(q, axis=1).max()) < 5:
        raise ValueError('찍은 점이 너무 가깝습니다. 서로 떨어진 곳을 찍어 주세요.')
    angle = math.degrees(math.atan2((q[:, 0] * p[:, 1] - q[:, 1] * p[:, 0]).sum(), (q * p).sum()))
    return _rigid(angle, 1.0, cb, ca)


def align(a, b, exclude_a=(), exclude_b=(), points=None):
    """정상 A 위에 B를 놓는다.  exclude_*: 스케일바·글자처럼 사진에 찍힌 표시의 (x0, y0, x1, y1).
    points=(A점들, B점들): 자동으로 못 맞춘 사진에서 사용자가 찍은 같은 자리.  확인 절차는 자동과 같다."""
    import cv2
    a, b = as_array(a), as_array(b)
    if a.shape[2] != b.shape[2]:
        a, b = a.mean(2, keepdims=True), b.mean(2, keepdims=True)
    out = Alignment(OK, manual=points is not None)
    hb, wb = b.shape[:2]
    if min(a.shape[:2] + b.shape[:2]) < 64:
        out.hold('사진이 너무 작습니다', FAIL)
        return out
    longest = max(a.shape[:2] + b.shape[:2])

    # 1. 작은 그림에서 각도와 위치 후보
    k = min(1.0, SEARCH_SIDE / longest)
    sa, sb = _resize(a, k), _resize(b, k)
    ma, mb = _valid(sa.shape, exclude_a, k), _valid(sb.shape, exclude_b, k)
    wide = .08 * max(sa.shape[:2])
    fa, fb = _flat(sa, ma, wide), _flat(sb, mb, wide)
    na, nb = noise_of(sa), noise_of(sb)
    sigma = float(max(np.sqrt((_grain(sa) ** 2 + _grain(sb) ** 2).mean()), .3))
    for f, m, n, name in ((fa, ma, na, '정상'), (fb, mb, nb, '불량')):
        smooth = _3d(cv2.GaussianBlur(f, (0, 0), 1.5))[m > 0]
        if m.mean() < .3 or float(np.sqrt((smooth ** 2).mean())) < max(1.5, 1.0 * float(n.mean())):
            out.hold(f'{name} 사진에 맞출 무늬가 거의 없습니다', FAIL)
            return out
    if points is not None:
        matrix = _at_scale(from_points(*points), k)
        matrix, _ = _fit(fa, ma, fb, mb, matrix, sigma)
    else:
        angle, border = _angles(fa, fb)
        if border:
            out.hold(f'회전이 {MAX_ANGLE:.0f}도보다 크거나 같은 무늬가 아닙니다', FAIL)
            return out
        h, w = sb.shape[:2]
        diag = math.ceil(math.hypot(h, w)) + 2
        turn = _rigid(angle, 1.0, ((w - 1) / 2, (h - 1) / 2), ((diag - 1) / 2,) * 2)
        back = np.linalg.inv(turn)
        rb, rm = _3d(_warp(fb, back, (diag, diag))), (_warp(mb, back, (diag, diag)) > .99).astype(np.float32)
        score, overlap = _ncc(fa, ma, rb * rm[..., None], rm)
        peaks = _peaks(score, overlap)
        if not peaks or peaks[0][0] < .3:
            out.hold('정상 사진과 같은 무늬를 찾지 못했습니다', FAIL)
            return out
        full = float(min(ma.sum(), mb.sum()))
        # 점수가 비슷하면 많이 겹치는 자리부터: 겹친 만큼만 비교할 수 있다
        peaks.sort(key=lambda p: -(p[0] + .05 * min(1, p[3] / full)))

        def place(p):
            return _move(p[1], p[2]) @ turn
        # 정상 사진을 자기와 겹쳐 본 값: 실제로 한 칸 옆인 후보만 골라, 칸이 아닌 약한 봉우리가 확인 순번을 차지하지 않게 한다
        itself = cv2.dilate(_ncc(fa, ma, fa, ma, .05)[0], np.ones((3, 3), np.uint8))

        def cells(chosen):
            def alike(p):
                x, y = p[1] - chosen[1], p[2] - chosen[2]
                return (x or y) and abs(x) < fa.shape[1] and abs(y) < fa.shape[0] and itself[y, x] > ALIKE
            return [p for p in peaks if alike(p)]
        matrix, _ = _fit(fa, ma, fb, mb, place(peaks[0]), sigma)
        chosen, unclear, seen = peaks[0], False, set()
        for _ in range(6):                    # 더 맞는 자리가 나오면 그 자리에서 다시 확인
            seen.add(chosen[1:3])
            near = sorted(cells(chosen), key=lambda p: math.hypot(p[1] - chosen[1], p[2] - chosen[2]))
            rivals = list(dict.fromkeys(p for p in near[:8] + peaks[:5] if p[1:3] != chosen[1:3]))
            unclear, better, out.same_places = False, None, 0
            for p in rivals:
                rival = _move(p[1] - chosen[1], p[2] - chosen[2]) @ matrix
                say = _versus(fa, ma, fb, mb, matrix, rival, sigma)
                out.same_places += say == 'same'
                unclear |= say == 'unclear'
                if say == 'second' and p[1:3] not in seen:
                    better = p
                    break
            if better is None:
                break
            chosen = better
            matrix, _ = _fit(fa, ma, fb, mb, place(chosen), sigma)
        # 정상끼리 똑같은 자리 가운데 가장 많이 겹치는 곳으로 옮긴다.  점수만 따르면 결함을 피해 덜 겹치는 칸을
        # 고르게 되고, 그 결함은 비교하는 범위 밖으로 빠져 놓치게 된다.
        for p in sorted((p for p in cells(chosen) if p[3] > 1.02 * chosen[3]), key=lambda p: -p[3])[:8]:
            moved = _move(p[1] - chosen[1], p[2] - chosen[2]) @ matrix
            if _versus(fa, ma, fb, mb, matrix, moved, sigma) == 'same':
                matrix, _ = _fit(fa, ma, fb, mb, moved, sigma)
                break
        if unclear or better is not None:
            out.hold('반복 무늬에서 어느 칸과 맞는지 갈리지 않습니다. 같은 자리 2~3곳을 찍어 주세요')
    matrix = _rescale(matrix, k)

    # 2. 큰 그림에서 마지막 맞춤
    k = min(1.0, REFINE_SIDE / longest)
    sa, sb = _resize(a, k), _resize(b, k)
    ma, mb = _valid(sa.shape, exclude_a, k), _valid(sb.shape, exclude_b, k)
    wide = .08 * max(sa.shape[:2])
    fa, fb = _flat(sa, ma, wide), _flat(sb, mb, wide)
    na, nb = noise_of(sa), noise_of(sb)
    sigma = float(max(np.sqrt((_grain(sa) ** 2 + _grain(sb) ** 2).mean()), .3))
    matrix, _ = _fit(fa, ma, fb, mb, _at_scale(matrix, k), sigma, most=400_000)

    # 3. 믿을 수 있는지: 서로 겹치지 않는 두 부분으로 따로 맞춰 본다
    h, w = fb.shape[:2]
    rows, cols = TILES
    ty, tx = np.minimum(np.arange(h) * rows // h, rows - 1), np.minimum(np.arange(w) * cols // w, cols - 1)
    board = ((ty[:, None] + tx[None, :]) % 2).astype(np.float32)
    halves = [_fit(fa, ma, fb, mb, matrix, sigma, 4, part)[0] for part in (board, 1 - board)]
    out.error_px = apart(halves[0], halves[1], (w, h)) / k
    # 두 부분이 같은 층에 함께 끌려갈 수 있으므로, 구조별로도 같은 위치를 말하는지 본다
    layers = _layers(fa, ma, fb, mb, matrix, sigma)
    split = _layer_gap(layers, True) / k > ERROR_LIMIT             # 모양이 달라 양을 못 재는 구조도 어긋난 근거로 센다
    out.layer_gap = _layer_gap([g for g in layers if g[3]], not split) / k
    if split:
        much = f'{out.layer_gap:.1f} px ' if out.layer_gap > ERROR_LIMIT else ''
        out.layer_gap = out.layer_gap if much else None
        out.hold(f'층(구조)마다 맞는 위치가 {much}다릅니다. 한 층이 밀렸을 수 있고 어느 층이 기준인지 알 수 없습니다')
    elif len({g[0] for g in layers if g[3]}) < 2:
        out.hold('구조별로 위치를 견줄 윤곽이 부족해 층이 밀렸는지 알 수 없습니다')
    kept = False                                             # 자동 맞춤은 됐지만 층이 갈려 찍은 자리를 지킨 사진
    if points is not None:
        # 사용자가 찍은 자리가 기준이다: 다른 층을 따라가거나 멀리 옮긴 자동 맞춤으로 바꾸지 않는다
        clicked = _at_scale(from_points(*points), k)
        spots = np.column_stack([np.asarray(points[1], float), np.ones(len(points[1]))]).T
        pulled = float(np.linalg.norm(((_rescale(matrix, k) - from_points(*points)) @ spots)[:2], axis=0).max())
        if pulled > CLICK_LIMIT:
            out.hold(f'자동 맞춤이 찍은 자리에서 {pulled:.1f} px 벗어나 찍은 자리를 그대로 두었습니다')
        if pulled > CLICK_LIMIT or split:
            matrix = clicked
            kept = pulled <= CLICK_LIMIT
            layers = _layers(fa, ma, fb, mb, matrix, sigma)
    out.layers = [(d, s / k, n, sure) for d, s, n, sure, _loose in layers]
    out.matrix = _rescale(matrix, k)
    out.scale = float(math.hypot(out.matrix[0, 0], out.matrix[1, 0]))
    out.angle = math.degrees(math.atan2(out.matrix[1, 0], out.matrix[0, 0]))

    aw = _3d(_warp(fa, matrix, (w, h)))
    m = cv2.erode(((_warp(ma, matrix, (w, h)) > .99) & (mb > .5)).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    out.coverage = float(m.mean())
    if out.coverage < .1:
        out.hold('겹치는 부분이 거의 없습니다', FAIL)
        return out
    tile = ty[:, None] * cols + tx[None, :]
    count = np.bincount(tile[m], minlength=rows * cols)

    def per_tile(x):
        return np.bincount(tile[m], x[m], rows * cols)
    seen = count > 0
    each = per_tile((aw * fb).sum(2)) / np.maximum(per_tile((aw ** 2).sum(2)), 1e-6)
    middle = float(np.clip(np.median(each[seen]), .5, 2.0))  # 가운데값: 큰 얼룩 하나에 끌려가지 않게
    each = np.clip(each, .8 * middle, 1.2 * middle)          # 칸마다 조금씩 다른 조명은 어긋남이 아니다
    gain = each[tile][..., None].astype(np.float32)
    blur = [_3d(cv2.GaussianBlur(f, (0, 0), 1.0)) for f in (fb, gain * aw)]
    left = per_tile(((blur[0] - blur[1]) ** 2).sum(2))
    power = per_tile((blur[1] ** 2).sum(2))
    floor = count * fb.shape[2] * (.08 * sigma ** 2)       # 흐림 뒤에 남는 잡음의 몫
    typical = np.median(power[count > 0] / count[seen])
    enough = (count > .3 * h * w / (rows * cols)) & (power / np.maximum(count, 1) > .1 * typical)
    share = np.where(enough, np.maximum(0, left - floor) / np.maximum(power, 1e-6), np.nan)
    out.tiles = share.reshape(rows, cols)
    if not enough.any():
        out.hold('비교할 무늬가 있는 부분이 거의 없습니다', FAIL)
        return out
    out.bad_share = float((share[enough] > BAD_TILE).mean())

    # 윤곽의 또렷함: 잡음보다 굵고 무늬보다 가는 대역(흐림 1~2 px)의 세기.  .036은 이 대역에 남는 잡음 분산의 비율
    fine = [f - _3d(cv2.GaussianBlur(f, (0, 0), math.sqrt(3))) for f in blur]
    eb = per_tile((fine[0] ** 2).sum(2)) - count * .036 * float((nb ** 2).sum())
    ea = per_tile((fine[1] ** 2).sum(2)) - count * .036 * float((na ** 2).sum()) * each ** 2
    usable = enough & (ea > count * .05 * float((na ** 2).sum()))
    if usable.any():
        out.sharpness = float(np.median(np.sqrt(np.maximum(eb[usable], 0) / ea[usable])))
    out.typical_gap = float(np.median(share[enough]))
    gx, gy = (_3d(cv2.Sobel(blur[1], cv2.CV_32F, i, 1 - i, scale=1 / 8))[m] for i in (1, 0))
    e = np.linalg.eigvalsh([[float((gx * gx).sum()), float((gx * gy).sum())], [float((gx * gy).sum()), float((gy * gy).sum())]])
    one_way = e[0] < .02 * e[1]

    if abs(out.scale - 1) > SCALE_LIMIT:
        out.hold(f'배율이 {abs(out.scale - 1) * 100:.1f}% 다릅니다', FAIL if abs(out.scale - 1) > .05 else CHECK)
    if abs(out.angle) > MAX_ANGLE + .5:
        out.hold(f'회전이 {MAX_ANGLE:.0f}도보다 큽니다', CHECK)
    if out.coverage < MIN_COVERAGE:
        out.hold(f'불량 사진의 {out.coverage * 100:.0f}%만 정상 사진과 겹칩니다. 나머지는 비교하지 못합니다')
    if one_way:
        out.hold('한 방향으로는 위치를 정할 무늬가 없습니다')
    if out.bad_share > LOST_SHARE and not kept:
        out.hold('정상 사진과 겹쳐지지 않습니다 (다른 무늬이거나 초점·촬영 조건이 다름)', FAIL)
    elif out.bad_share > BAD_SHARE or out.typical_gap > EVEN_GAP:
        out.hold('사진의 많은 부분이 정상과 어긋납니다. 위치가 틀렸거나 한 층 전체가 밀렸을 수 있습니다')
    if out.error_px > ERROR_LIMIT:
        out.hold(f'사진 부분마다 맞는 위치가 {out.error_px:.1f} px 다릅니다')
    if out.sharpness is None:
        out.hold('두 사진 모두 윤곽이 흐려 초점이 같은지 알 수 없습니다')
    elif not BLUR_RATIO < out.sharpness < 1 / BLUR_RATIO:
        out.hold('초점이 정상 사진과 다릅니다')
    return out
