"""Geometry of a horizontal green scale marker on the footer's original pixel grid."""
import cv2
import numpy as np


def _cap_center(mask, x, top, bottom, radius):
    lo = max(0, x-radius)
    hi = min(mask.shape[1], x+radius+1)
    above = mask[max(0, top-radius):top, lo:hi]
    below = mask[bottom:min(mask.shape[0], bottom+radius), lo:hi]
    weights = np.count_nonzero(above, axis=0) + np.count_nonzero(below, axis=0)
    strong = weights >= max(2, weights.max(initial=0)*.60)
    if not strong.any():
        return float(x)
    indices = np.flatnonzero(strong)
    if np.any(np.diff(indices) != 1) or len(indices) > radius:
        return float(x)
    return float(np.average(indices+lo, weights=weights[strong]))


def green_bars(footer, y0):
    rgb = np.asarray(footer.convert('RGB'))
    w = footer.width
    green = rgb[:, :, 1]
    excess = cv2.subtract(green, np.maximum(rgb[:, :, 0], rgb[:, :, 2]))
    mask = ((green >= 65) & (excess >= 24)).astype(np.uint8)
    span = max(15, round(.028*w)) | 1
    stripe = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((1,span), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(stripe)
    lines = []
    for i in range(1, count):
        x, y, width, thickness, area = map(int, stats[i])
        if width < span or thickness > max(4, width*.044) or area < .80*width*thickness:
            continue
        profile = stripe[y:y+thickness, x:x+width].sum(axis=1)
        middle = y + float(np.average(np.arange(thickness), weights=profile))
        radius = max(3, min(round(width*.07), 14))
        left = _cap_center(mask, x, y, y+thickness, radius)
        right = _cap_center(mask, x+width-1, y, y+thickness, radius)
        lines.append({'points': [(left, y0+middle), (right, y0+middle)],
                      'clipped': x == 0 or x+width == w or y == 0 or y+thickness == footer.height})
    return lines
