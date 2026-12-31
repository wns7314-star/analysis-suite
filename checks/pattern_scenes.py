"""정답을 아는 합성 TFT 평면 사진: 위치 맞춤 검사용.  회사 사진이 아니며 실제 사진에서의 정확도를 뜻하지 않는다."""
import math

import cv2
import numpy as np

CELL = (96, 128)        # 한 칸 (px)
BIG = 2400              # 전체 무늬 판의 크기


def canvas(kind='plain', layer=(0, 0), seed=0, defects=(), cell=CELL):
    """전체 무늬 판(RGB, 0~255).  layer: Data 층(세로선·S/D)만 밀린 양.
    kind: plain 모든 칸이 같음 / trio 세 칸마다 접촉 구멍이 다름 / lines 세로선만 / other 다른 제품 / marker 판에 표식 하나"""
    q = 2               # 2배로 그려 줄인다: 윤곽이 화소에 딱 맞지 않게
    img = np.full((BIG * q, BIG * q, 3), (92, 104, 88), np.uint8)
    cw, ch = cell[0] * q, cell[1] * q
    dx, dy = round(layer[0] * q), round(layer[1] * q)
    n = BIG * q

    def box(x, y, w, h, color):
        cv2.rectangle(img, (int(x), int(y)), (int(x + w - 1), int(y + h - 1)), color, -1)
    if kind == 'other':
        for y in range(0, n, round(ch * .7)):
            for x in range(0, n, round(cw * 1.3)):
                cv2.circle(img, (x, y), cw // 4, (170, 150, 90), -1)
                box(x + cw // 2, y, 14 * q, ch // 3, (60, 80, 140))
        return cv2.resize(img, (BIG, BIG), interpolation=cv2.INTER_AREA)
    if kind != 'lines':
        for j, y in enumerate(range(0, n, ch)):
            for i, x in enumerate(range(0, n, cw)):
                box(x + 20 * q, y + 34 * q, 64 * q, 84 * q, (120, 128, 112))        # 화소 전극
        for y in range(0, n, ch):
            box(0, y + 8 * q, n, 16 * q, (150, 142, 120))                            # Gate line
        for y in range(0, n, ch):
            for x in range(0, n, cw):
                box(x + 14 * q, y + 4 * q, 30 * q, 24 * q, (110, 86, 120))           # TFT 섬
    for x in range(0, n, cw):
        box(x + 4 * q + dx, 0, 10 * q, n, (188, 182, 160))                           # Data line
    if kind != 'lines':
        for j, y in enumerate(range(0, n, ch)):
            for i, x in enumerate(range(0, n, cw)):
                box(x + 14 * q + dx, y + 10 * q + dy, 10 * q, 10 * q, (188, 182, 160))   # Source
                box(x + 32 * q + dx, y + 10 * q + dy, 10 * q, 34 * q, (180, 176, 156))   # Drain
                hole = (60 + 8 * (i % 3), 44 + 16 * (i % 3)) if kind == 'trio' else (60, 44)
                cv2.circle(img, (int(x + hole[0] * q), int(y + hole[1] * q)), 6 * q, (52, 58, 66), -1)
    if kind == 'marker':
        cv2.drawMarker(img, (n // 2, n // 2), (230, 225, 210), cv2.MARKER_CROSS, 70 * q, 9 * q)
    for what, x, y in defects:                                                        # 판 좌표 (px)
        x, y = int(x * q), int(y * q)
        if what == 'open':
            box(x, y, 14 * q, 9 * q, (92, 104, 88))
        elif what == 'bridge':
            box(x, y, 40 * q, 8 * q, (188, 182, 160))
        elif what == 'particle':
            cv2.circle(img, (x, y), 22 * q, (34, 30, 28), -1)
        elif what == 'stain':
            cv2.ellipse(img, (x, y), (150 * q, 100 * q), 20, 0, 360, (140, 110, 70), -1)
    return cv2.resize(img, (BIG, BIG), interpolation=cv2.INTER_AREA)


def stack(contrast=140, layer=(0, 0), n=1400):
    """Dot이 #401에서 쓴 회색 무늬 판: 전극·Gate(밝기 contrast)는 약하고 Data 층(세로선·S/D)은 뚜렷하다.  layer: Data 층만 밀린 px."""
    img = np.full((n, n), 100, np.uint8)
    dx, dy = layer

    def box(x0, y0, x1, y1, v):
        cv2.rectangle(img, (x0, y0), (x1, y1), v, -1)
    cells = [(x, y) for y in range(0, n, CELL[1]) for x in range(0, n, CELL[0])]
    for x, y in cells:
        box(x + 20, y + 34, x + 82, y + 117, contrast)                               # 화소 전극
    for y in range(0, n, CELL[1]):
        box(0, y + 8, n, y + 18, contrast)                                           # Gate line
    for x, y in cells:
        box(x + 14, y + 8, x + 43, y + 26, 180)                                      # TFT 섬
    for x in range(0, n, CELL[0]):
        box(x + 3 + dx, 0, x + 15 + dx, n, 220)                                      # Data line
    for x, y in cells:
        box(x + 18 + dx, y + 12 + dy, x + 28 + dx, y + 23 + dy, 200)                 # Source
        box(x + 34 + dx, y + 12 + dy, x + 45 + dx, y + 37 + dy, 210)                 # Drain
    return cv2.cvtColor(img, cv2.COLOR_GRAY2RGB)


def shot(board, at, angle=0.0, size=(800, 600), scale=1.0, blur=.9, noise=2.5, light=1.0, tilt=0.0, seed=0, overlay=False):
    """판을 찍은 사진과 정답 변환(사진 px → 판 px).  at: 사진 가운데가 놓인 판 좌표."""
    rng = np.random.default_rng(seed)
    w, h = size
    t = math.radians(angle)
    c, s = math.cos(t) / scale, math.sin(t) / scale
    cx, cy = (w - 1) / 2, (h - 1) / 2
    m = np.array([[c, -s, at[0] - c * cx + s * cy], [s, c, at[1] - s * cx - c * cy], [0, 0, 1.0]])
    img = cv2.warpAffine(cv2.GaussianBlur(board, (0, 0), blur), m[:2], (w, h),
                         flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REFLECT).astype(np.float32)
    x, y = np.meshgrid(np.linspace(-1, 1, w), np.linspace(-1, 1, h))
    img *= (light * (1 + tilt * x - .5 * tilt * y))[..., None]
    img += rng.normal(0, noise, img.shape)
    img = np.clip(np.round(img), 0, 255).astype(np.uint8)
    if overlay:
        cv2.rectangle(img, (w - 190, h - 50), (w - 20, h - 40), (255, 255, 255), -1)
        cv2.putText(img, '20 um', (w - 150, h - 60), cv2.FONT_HERSHEY_SIMPLEX, .8, (255, 255, 255), 2)
    return img, m


def miss(matrix, truth_a, truth_b, size, period=CELL):
    """맞춤 오차(px): B 네 모서리의 실제 자리와 맞춘 자리의 차이.  period만큼 밀린 것은 같은 자리 (None이면 밀림도 오차)."""
    w, h = size
    p = np.array([[0, w - 1, 0, w - 1], [0, 0, h - 1, h - 1], [1, 1, 1, 1]], float)
    d = (truth_a @ np.vstack([np.asarray(matrix)[:2], [0, 0, 1]]) @ p - truth_b @ p)[:2]
    if period is not None:
        step = np.array(period, float)
        d = d - (np.round(d.mean(1) / step) * step)[:, None]
    return float(np.linalg.norm(d, axis=0).max())
