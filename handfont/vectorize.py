"""栅格 → 矢量轮廓（机械层）。

流程：亚像素等值线（marching squares，天然带抗锯齿精度）→ 轻度高斯平滑 → 角点检测 →
Schneider 三次贝塞尔拟合（Graphics Gems I, 1990；potrace/autotrace 同类思路）。
输出轮廓为字体单位（em=1000，y 向上），外轮廓逆时针（PostScript/CFF 约定），内孔顺时针。
"""
from __future__ import annotations

import numpy as np
from scipy.ndimage import gaussian_filter1d
from skimage import measure

Bezier = np.ndarray  # (4, 2)


# ------------------------------------------------------------------ Schneider curve fitting
def _bez(b, t):
    t = t[:, None]
    mt = 1 - t
    return mt ** 3 * b[0] + 3 * mt ** 2 * t * b[1] + 3 * mt * t ** 2 * b[2] + t ** 3 * b[3]


def _bez_d1(b, t):
    t = t[:, None]
    mt = 1 - t
    return 3 * mt ** 2 * (b[1] - b[0]) + 6 * mt * t * (b[2] - b[1]) + 3 * t ** 2 * (b[3] - b[2])


def _bez_d2(b, t):
    t = t[:, None]
    return 6 * (1 - t) * (b[2] - 2 * b[1] + b[0]) + 6 * t * (b[3] - 2 * b[2] + b[1])


def _norm(v):
    n = np.linalg.norm(v)
    return v / n if n > 1e-12 else v


def _chord_param(pts):
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))]
    return d / d[-1] if d[-1] > 0 else np.linspace(0, 1, len(pts))


def _generate(pts, u, t1, t2):
    p0, p3 = pts[0], pts[-1]
    mt = 1 - u
    b0, b1, b2, b3 = mt ** 3, 3 * mt ** 2 * u, 3 * mt * u ** 2, u ** 3
    A1 = t1[None, :] * b1[:, None]
    A2 = t2[None, :] * b2[:, None]
    c00 = np.sum(A1 * A1)
    c01 = np.sum(A1 * A2)
    c11 = np.sum(A2 * A2)
    tmp = pts - (np.outer(b0 + b1, p0) + np.outer(b2 + b3, p3))
    x0 = np.sum(A1 * tmp)
    x1 = np.sum(A2 * tmp)
    det = c00 * c11 - c01 * c01
    seg = np.linalg.norm(p3 - p0)
    if abs(det) > 1e-12:
        al = (x0 * c11 - x1 * c01) / det
        ar = (c00 * x1 - c01 * x0) / det
    else:
        al = ar = seg / 3
    eps = 1e-6 * seg
    if al < eps or ar < eps or al > 4 * seg + 1 or ar > 4 * seg + 1:
        al = ar = seg / 3
    return np.array([p0, p0 + t1 * al, p3 + t2 * ar, p3])


def _reparam(b, pts, u):
    q = _bez(b, u) - pts
    d1 = _bez_d1(b, u)
    d2 = _bez_d2(b, u)
    num = np.sum(q * d1, axis=1)
    den = np.sum(d1 * d1, axis=1) + np.sum(q * d2, axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        nu = u - np.where(np.abs(den) > 1e-12, num / den, 0)
    nu = np.clip(nu, 0, 1)
    nu[0], nu[-1] = 0, 1
    return np.maximum.accumulate(nu)


def _max_err(b, pts, u):
    d = np.linalg.norm(_bez(b, u) - pts, axis=1)
    if len(d) <= 2:
        return 0.0, len(pts) // 2
    i = int(np.argmax(d[1:-1])) + 1
    return float(d[i]), i


def fit_cubic(pts, t1, t2, err, depth=0) -> list[Bezier]:
    n = len(pts)
    if n > 4 and np.linalg.norm(pts[-1] - pts[0]) < 1e-6:     # 闭环：从中间劈开
        h = n // 2
        tc = _norm(pts[h - 1] - pts[h + 1])
        return fit_cubic(pts[:h + 1], t1, tc, err, depth + 1) + fit_cubic(pts[h:], -tc, t2, err, depth + 1)
    if n == 2 or np.linalg.norm(pts[-1] - pts[0]) < 1e-9:
        dist = np.linalg.norm(pts[-1] - pts[0]) / 3
        return [np.array([pts[0], pts[0] + t1 * dist, pts[-1] + t2 * dist, pts[-1]])]
    u = _chord_param(pts)
    b = _generate(pts, u, t1, t2)
    e, split = _max_err(b, pts, u)
    if e < err:
        return [b]
    if e < err * 4:
        for _ in range(6):
            u = _reparam(b, pts, u)
            b = _generate(pts, u, t1, t2)
            e, split = _max_err(b, pts, u)
            if e < err:
                return [b]
    if depth > 40 or n < 4:
        return [b]
    split = min(max(split, 1), n - 2)
    tc = _norm(pts[split - 1] - pts[split + 1])
    return fit_cubic(pts[:split + 1], t1, tc, err, depth + 1) + fit_cubic(pts[split:], -tc, t2, err, depth + 1)


def _end_tangents(pts, k=3):
    k1 = min(k, len(pts) - 1)
    return _norm(pts[k1] - pts[0]), _norm(pts[-1 - k1] - pts[-1])


def _corners(pts, k, deg):
    n = len(pts)
    if n < 2 * k + 3:
        return []
    a = np.roll(pts, k, axis=0) - pts
    b = np.roll(pts, -k, axis=0) - pts
    cos = np.sum(a * b, axis=1) / (np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1) + 1e-12)
    ang = np.degrees(np.arccos(np.clip(cos, -1, 1)))      # 180 = 直
    turn = 180 - ang
    cand = np.where(turn > deg)[0]
    out = []
    for i in cand:
        w = turn[[(i + j) % n for j in range(-k, k + 1)]]
        if turn[i] >= w.max() and (not out or i - out[-1] > k):
            out.append(int(i))
    return out


def fit_closed(pts, err, corner_deg=55.0, k=3) -> list[Bezier]:
    pts = np.asarray(pts, float)
    n = len(pts)
    if n < 4:
        return []
    cs = _corners(pts, k, corner_deg)
    if cs:
        pts = np.roll(pts, -cs[0], axis=0)
        cs = [(c - cs[0]) % n for c in cs]
    # 断点：角点（单侧切线）+ 必要时补的平滑断点（中心差分切线），保证每段都不是闭环
    brk = [(c, True) for c in cs]
    if len(brk) == 0:
        brk = [(0, False), (n // 2, False)]
    elif len(brk) == 1:
        brk.append((n // 2, False))
    closed = np.vstack([pts, pts[:1]])

    def smooth_t(i):
        return _norm(pts[(i + 1) % n] - pts[(i - 1) % n])

    segs = []
    bl = brk + [(n, brk[0][1])]
    for (a, ca), (b, cb) in zip(bl[:-1], bl[1:]):
        part = closed[a:b + 1]
        if len(part) < 2:
            continue
        t1o, t2o = _end_tangents(part)
        t1 = t1o if ca else smooth_t(a % n)
        t2 = t2o if cb else -smooth_t(b % n)
        segs += fit_cubic(part, t1, t2, err)
    return segs


def _signed_area(pts):
    x, y = pts[:, 0], pts[:, 1]
    return 0.5 * np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y)


def alpha_to_contours(alpha: np.ndarray, level=0.5, smooth=0.9, step=1.5, min_area=4.0) -> list[np.ndarray]:
    """亚像素轮廓（像素坐标，x 向右、y 向下）。"""
    a = np.pad(alpha.astype(np.float32), 2)
    out = []
    for c in measure.find_contours(a, level):
        if len(c) < 8:
            continue
        p = c[:, ::-1] - 2.0  # (x, y)
        if np.linalg.norm(p[0] - p[-1]) < 1e-6:
            p = p[:-1]
        if abs(_signed_area(p)) < min_area:
            continue
        if smooth > 0:
            p = np.stack([gaussian_filter1d(p[:, 0], smooth, mode="wrap"),
                          gaussian_filter1d(p[:, 1], smooth, mode="wrap")], 1)
        # 近似等距重采样
        d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(np.vstack([p, p[:1]]), axis=0), axis=1))]
        m = max(8, int(d[-1] / step))
        t = np.linspace(0, d[-1], m, endpoint=False)
        closed = np.vstack([p, p[:1]])
        p = np.stack([np.interp(t, d, closed[:, 0]), np.interp(t, d, closed[:, 1])], 1)
        out.append(p)
    return out


def alpha_to_outline(alpha, em_px: float, origin_xy: tuple[float, float], fit_error_units=1.6,
                     corner_deg=55.0) -> list[list[Bezier]]:
    """alpha: 墨迹覆盖率图（0..1）。origin_xy: 字体原点（x=0, 基线 y=0）在图中的像素坐标。
    返回字体单位下的轮廓列表（每个轮廓 = 三次贝塞尔段列表）。"""
    s = 1000.0 / em_px
    ox, oy = origin_xy
    contours = []
    for p in alpha_to_contours(alpha):
        q = np.stack([(p[:, 0] - ox) * s, (oy - p[:, 1]) * s], 1)
        contours.append(q)
    if not contours:
        return []
    # find_contours 的方向对“高值区”一致；翻转 y 后检查最大轮廓（必为外轮廓）的方向
    areas = [_signed_area(c) for c in contours]
    big = int(np.argmax(np.abs(areas)))
    flip = areas[big] < 0          # 需要外轮廓逆时针（面积为正）
    out = []
    for c in contours:
        if flip:
            c = c[::-1]
        segs = fit_closed(c, fit_error_units, corner_deg, k=max(2, int(3 * em_px / 384)))
        if segs:
            out.append(segs)
    return out


def outline_bounds(outline) -> tuple[float, float, float, float] | None:
    pts = [b for c in outline for seg in c for b in seg]
    if not pts:
        return None
    a = np.array(pts)
    return float(a[:, 0].min()), float(a[:, 1].min()), float(a[:, 0].max()), float(a[:, 1].max())


def flatten_outline(outline, steps=8) -> list[np.ndarray]:
    """贝塞尔 → 折线（用于栅格化/预览）。"""
    t = np.linspace(0, 1, steps, endpoint=False)
    polys = []
    for c in outline:
        pts = [_bez(np.asarray(seg), t) for seg in c]
        if pts:
            polys.append(np.vstack(pts))
    return polys


def transform_outline(outline, m: np.ndarray):
    """对轮廓施加 2x3 仿射矩阵。"""
    out = []
    for c in outline:
        out.append([np.asarray(seg) @ m[:, :2].T + m[:, 2] for seg in c])
    return out
