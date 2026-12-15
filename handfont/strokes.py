"""笔画层：骨架追踪、风格几何变换、笔模型重描（机械层；所有数值来自参数层）。

坐标约定：笔画折线使用 em 坐标（x 向右，y 向上，基线 y=0，汉字格为 x∈[0,1], y∈[-0.12,0.88]）。
"""
from __future__ import annotations

import math

import cv2
import numpy as np
from scipy import ndimage
from scipy.ndimage import gaussian_filter1d
from skimage.morphology import skeletonize

_OFFS = [(-1, -1), (-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1)]  # 顺时针一圈


# ------------------------------------------------------------------ 骨架 & 笔宽
def skeleton_and_width(alpha: np.ndarray, thr=0.5):
    """返回 (骨架 bool 图, 笔宽像素中位数, 距离变换)。"""
    ink = alpha >= thr
    if ink.sum() < 3:
        return np.zeros_like(ink), 0.0, np.zeros(alpha.shape, np.float32)
    dist = ndimage.distance_transform_edt(ink)
    sk = skeletonize(ink)
    vals = dist[sk]
    if not len(vals):
        return sk, 0.0, dist
    w0 = float(2 * np.median(vals))
    # 分叉点附近内切圆偏大，剔除后再取中位数，避免笔宽高估
    _, cnt = _crossing_number(sk)
    junc = sk & (cnt >= 3)
    if junc.any():
        near = ndimage.binary_dilation(junc, iterations=max(1, int(w0)))
        v2 = dist[sk & ~near]
        if len(v2) > 10:
            vals = v2
    return sk, float(2 * np.median(vals)), dist


def _crossing_number(sk):
    p = np.pad(sk.astype(np.uint8), 1)
    h, w = sk.shape
    nbrs = [p[1 + dy:1 + dy + h, 1 + dx:1 + dx + w] for dy, dx in _OFFS]
    cn = np.zeros(sk.shape, np.int32)
    for i in range(8):
        a, b = nbrs[i], nbrs[(i + 1) % 8]
        cn += ((a == 0) & (b == 1))
    cnt = sum(n.astype(np.int32) for n in nbrs)
    return cn * sk, cnt * sk


def trace_skeleton(sk: np.ndarray, spur_px: float = 0.0) -> list[np.ndarray]:
    """骨架像素 → 折线列表（像素坐标 (x, y)）。交叉数判定端点/分叉点，可剪除短毛刺并合并度为 2 的节点。"""
    sk = sk.astype(bool).copy()
    if sk.sum() == 0:
        return []
    cn, cnt = _crossing_number(sk)
    # 邻点数 >=3 一律当节点（含楼梯形伪节点），伪节点稍后会因度为 2 被合并掉
    node = sk & ((cnt == 1) | (cnt >= 3) | (cnt == 0))
    lab, nlab = ndimage.label(node, structure=np.ones((3, 3)))
    H, W = sk.shape
    visited = np.zeros_like(sk)
    edges = []  # (node_a, node_b, [pixels])

    def nbrs(y, x):
        for dy, dx in _OFFS:
            yy, xx = y + dy, x + dx
            if 0 <= yy < H and 0 <= xx < W and sk[yy, xx]:
                yield yy, xx

    ys, xs = np.nonzero(node)
    for y0, x0 in zip(ys, xs):
        la = lab[y0, x0]
        for y1, x1 in nbrs(y0, x0):
            if node[y1, x1] or visited[y1, x1]:
                continue
            path = [(y0, x0), (y1, x1)]
            visited[y1, x1] = True
            py, px = y0, x0
            cy, cx = y1, x1
            end_label = 0
            while True:
                cand = [(yy, xx) for yy, xx in nbrs(cy, cx) if (yy, xx) != (py, px) and not visited[yy, xx]
                        and not (node[yy, xx] and lab[yy, xx] == la and len(path) < 3)]
                nodes_c = [c for c in cand if node[c]]
                if nodes_c:
                    ny, nx = nodes_c[0]
                    path.append((ny, nx))
                    end_label = lab[ny, nx]
                    break
                cand = [c for c in cand if not visited[c]]
                if not cand:
                    break
                # 优先 4 邻域，避免抄近路
                cand.sort(key=lambda c: abs(c[0] - cy) + abs(c[1] - cx))
                ny, nx = cand[0]
                visited[ny, nx] = True
                path.append((ny, nx))
                py, px, cy, cx = cy, cx, ny, nx
            edges.append([la, end_label, path])
    # 相邻节点直接相连的情况（两个节点像素紧挨）：由节点簇吸收，忽略
    # 剩余未访问的环（无节点的闭合曲线，如“0”“o”）
    rest = sk & ~visited & ~node
    while rest.any():
        y0, x0 = map(int, np.argwhere(rest)[0])
        path = [(y0, x0)]
        rest[y0, x0] = False
        visited[y0, x0] = True
        cy, cx = y0, x0
        while True:
            cand = [(yy, xx) for yy, xx in nbrs(cy, cx) if rest[yy, xx]]
            if not cand:
                break
            cand.sort(key=lambda c: abs(c[0] - cy) + abs(c[1] - cx))
            cy, cx = cand[0]
            rest[cy, cx] = False
            path.append((cy, cx))
        if len(path) > 2:
            path.append(path[0])
            edges.append([-1, -1, path])
    # 孤立节点（点）
    for i in range(1, nlab + 1):
        if not any(e[0] == i or e[1] == i for e in edges):
            pts = np.argwhere(lab == i)
            c = pts.mean(0)
            edges.append([i, i, [(c[0], c[1]), (c[0] + 0.01, c[1] + 0.01)]])

    # 剪毛刺：一端为端点(cn==1)且长度短
    def is_end(label):
        if label <= 0:
            return False
        pts = np.argwhere(lab == label)
        return len(pts) == 1 and cnt[pts[0][0], pts[0][1]] == 1

    edges = [e for e in edges if not (e[0] == e[1] and e[0] > 0 and len(e[2]) <= 4)]

    if spur_px > 0:
        deg = {}
        for a, b, _ in edges:
            deg[a] = deg.get(a, 0) + 1
            deg[b] = deg.get(b, 0) + 1
        keep = []
        for a, b, p in edges:
            L = len(p)
            if L < spur_px and a != b and ((is_end(a) and deg.get(b, 0) >= 3) or (is_end(b) and deg.get(a, 0) >= 3)):
                continue
            keep.append([a, b, p])
        edges = keep
    # 合并：度为 2 的节点把两条边连起来
    changed = True
    while changed:
        changed = False
        deg = {}
        for i, (a, b, _) in enumerate(edges):
            deg.setdefault(a, []).append(i)
            deg.setdefault(b, []).append(i)
        for nd, ids in deg.items():
            if nd <= 0 or len(ids) != 2 or ids[0] == ids[1]:
                continue
            i, j = ids
            a1, b1, p1 = edges[i]
            a2, b2, p2 = edges[j]
            if b1 != nd:
                p1 = p1[::-1]
                a1, b1 = b1, a1
            if a2 != nd:
                p2 = p2[::-1]
                a2, b2 = b2, a2
            merged = [a1, b2, p1 + p2[1:]]
            edges = [e for k, e in enumerate(edges) if k not in (i, j)] + [merged]
            changed = True
            break
    out = []
    for _, _, p in edges:
        a = np.array(p, float)[:, ::-1]  # (x, y)
        if len(a) >= 2:
            out.append(a)
    return out


def smooth_polyline(p: np.ndarray, sigma: float, step: float) -> np.ndarray:
    """沿弧长重采样并高斯平滑（端点保持）。"""
    p = np.asarray(p, float)
    if len(p) < 2:
        return p
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    if d[-1] < 1e-9:
        return p[:1].repeat(2, 0)
    n = max(2, int(math.ceil(d[-1] / step)) + 1)
    t = np.linspace(0, d[-1], n)
    q = np.stack([np.interp(t, d, p[:, 0]), np.interp(t, d, p[:, 1])], 1)
    closed = np.linalg.norm(p[0] - p[-1]) < 1e-6 and len(p) > 4
    if sigma > 0 and n > 4:
        s = sigma / max(step, 1e-9)
        if closed:
            q = np.stack([gaussian_filter1d(q[:-1, 0], s, mode="wrap"), gaussian_filter1d(q[:-1, 1], s, mode="wrap")], 1)
            q = np.vstack([q, q[:1]])
        else:
            a, b = q[0].copy(), q[-1].copy()
            q = np.stack([gaussian_filter1d(q[:, 0], s, mode="nearest"), gaussian_filter1d(q[:, 1], s, mode="nearest")], 1)
            # 端点拉回，避免平滑把笔画缩短
            w = np.exp(-np.arange(n) / max(1.0, s))
            q += np.outer(w, a - q[0]) + np.outer(w[::-1], b - q[-1])
    return q


# ------------------------------------------------------------------ 风格几何变换
def glyph_center(strokes, script):
    pts = np.vstack(strokes)
    x0, y0 = pts.min(0)
    x1, y1 = pts.max(0)
    cy = (y0 + y1) / 2 if script == "cjk" else 0.0
    return np.array([(x0 + x1) / 2, cy]), max(x1 - x0, y1 - y0) / 2 + 1e-9


def geometric_transform(pts, st: dict, center, radius, script="cjk"):
    """确定性几何风格：中宫收放 → 缩放/宽高比 → 斜体（竖画倾斜）→ 横画上扬 → 偏移。"""
    p = np.asarray(pts, float) - center
    g = st.get("tightness", 1.0)
    if abs(g - 1) > 1e-6 and script == "cjk":
        r = np.linalg.norm(p, axis=1) / radius
        f = np.power(np.clip(r, 1e-6, None), g - 1)
        p = p * f[:, None]
    sc = st.get("scale", 1.0)
    asp = st.get("aspect", 1.0)
    p[:, 0] *= sc * math.sqrt(asp)
    p[:, 1] *= sc / math.sqrt(asp)
    p[:, 0] += math.tan(math.radians(st.get("slant_deg", 0.0))) * p[:, 1]
    p[:, 1] += math.tan(math.radians(st.get("rise_deg", 0.0))) * p[:, 0]
    p += center
    p[:, 0] += st.get("offset_x", 0.0)
    p[:, 1] += st.get("offset_y", 0.0)
    return p


class WobbleField:
    """低频平滑位移场（随机傅里叶分量之和），保证笔画交接处连续。"""

    def __init__(self, amp, freq, rng, k=4):
        self.amp = amp
        self.k = k
        ang = rng.uniform(0, 2 * np.pi, k)
        self.dirs = np.stack([np.cos(ang), np.sin(ang)], 1)
        self.freq = freq * rng.uniform(0.6, 1.4, k)
        self.phase = rng.uniform(0, 2 * np.pi, (k, 2))
        self.w = rng.normal(0, 1, (k, 2)) / math.sqrt(k)

    def __call__(self, p):
        if self.amp <= 0:
            return p
        proj = p @ self.dirs.T  # (n,k)
        d = np.zeros_like(p)
        for j in range(self.k):
            d[:, 0] += self.w[j, 0] * np.sin(2 * np.pi * self.freq[j] * proj[:, j] + self.phase[j, 0])
            d[:, 1] += self.w[j, 1] * np.sin(2 * np.pi * self.freq[j] * proj[:, j] + self.phase[j, 1])
        return p + self.amp * d


def stroke_jitter(stroke, st, rng):
    """单笔随机：平移、旋转、两端伸缩（模拟笔画间不严格对齐/不搭接）。"""
    s = np.asarray(stroke, float).copy()
    c = s.mean(0)
    a = math.radians(rng.normal(0, st.get("stroke_rot_jitter", 0.0)))
    R = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
    s = (s - c) @ R.T + c + rng.normal(0, st.get("stroke_jitter", 0.0), 2)
    e = st.get("end_extend", 0.0) + rng.normal(0, 0.04)
    if abs(e) > 1e-3 and len(s) >= 2:
        L = np.sum(np.linalg.norm(np.diff(s, axis=0), axis=1))
        ext = e * L / 2
        if ext > 0:
            t0 = s[0] - s[min(2, len(s) - 1)]
            t1 = s[-1] - s[max(-3, -len(s))]
            t0 /= np.linalg.norm(t0) + 1e-12
            t1 /= np.linalg.norm(t1) + 1e-12
            s = np.vstack([s[0] + t0 * ext, s, s[-1] + t1 * ext])
        else:
            s = trim_polyline(s, -ext)
    return s


def trim_polyline(s, amount):
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(s, axis=0), axis=1))]
    L = d[-1]
    if L <= 2 * amount + 1e-6:
        return s
    t = np.linspace(amount, L - amount, max(2, len(s)))
    return np.stack([np.interp(t, d, s[:, 0]), np.interp(t, d, s[:, 1])], 1)


# ------------------------------------------------------------------ 笔模型渲染
def _smoothstep(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def render_strokes(strokes_em, st: dict, em_px: float, rng=None, bbox=None, margin=0.12, width_em=None,
                   widths=None):
    """把 em 坐标折线用笔模型画成墨迹覆盖率图。

    返回 (alpha float32 0..1, origin_px)：origin_px 为 em 坐标原点(0,0)在图中的像素位置。
    widths: 可选，每笔的基准宽度（em）；否则统一用 st['stroke_width'] 或 width_em。"""
    rng = rng or np.random.default_rng(0)
    w0 = width_em if width_em is not None else st.get("stroke_width", 0.055)
    if not strokes_em:
        return np.zeros((8, 8), np.float32), (4.0, 4.0)
    pts = np.vstack(strokes_em)
    if bbox is None:
        x0, y0 = pts.min(0)
        x1, y1 = pts.max(0)
    else:
        x0, y0, x1, y1 = bbox
    m = margin + w0
    W = int(math.ceil((x1 - x0 + 2 * m) * em_px)) + 2
    H = int(math.ceil((y1 - y0 + 2 * m) * em_px)) + 2
    ox = (m - x0) * em_px
    oy = (y1 + m) * em_px
    img = np.zeros((H, W), np.uint8)
    shift = 4
    S = 1 << shift
    rnd = st.get("nib_roundness", 1.0)
    nib_ang = st.get("nib_angle", 35.0)
    pv = st.get("pressure_var", 0.0)
    et = st.get("end_taper", 0.0)
    for k, s in enumerate(strokes_em):
        s = np.asarray(s, float)
        base_w = (widths[k] if widths is not None else w0) * em_px
        r0 = max(0.6, base_w / 2)
        px = np.stack([s[:, 0] * em_px + ox, oy - s[:, 1] * em_px], 1)
        step = max(0.35, 0.22 * r0)
        q = smooth_polyline(px, 0.0, step) if len(px) > 1 else px
        n = len(q)
        d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))] if n > 1 else np.zeros(1)
        L = d[-1] if n > 1 else 0.0
        # 笔压：低频噪声；起收笔收细
        if pv > 0 and n > 1:
            ph = rng.uniform(0, 2 * np.pi, 2)
            fq = rng.uniform(0.6, 1.6) / max(L, 1.0)
            prof = 1 + pv * (0.6 * np.sin(2 * np.pi * fq * d * 1.0 + ph[0]) + 0.4 * np.sin(2 * np.pi * fq * 2.3 * d + ph[1]))
        else:
            prof = np.ones(n)
        if et > 0 and n > 1:
            lt = 1.4 * r0 * 2
            prof *= (1 - et) + et * _smoothstep(d / lt)
            prof *= (1 - et * 0.6) + et * 0.6 * _smoothstep((L - d) / lt)
        for (x, y), f in zip(q, prof):
            r = max(0.5, r0 * f)
            c = (int(round(x * S)), int(round(y * S)))
            if rnd >= 0.999:
                cv2.circle(img, c, int(round(r * S)), 255, -1, cv2.LINE_AA, shift)
            else:
                cv2.ellipse(img, c, (int(round(r * S)), int(round(r * rnd * S))), nib_ang, 0, 360, 255, -1,
                            cv2.LINE_AA, shift)
    return img.astype(np.float32) / 255.0, (ox, oy)


# ------------------------------------------------------------------ 从栅格样本提取笔画（em 坐标）
def alpha_to_strokes_em(alpha, em_px, origin_px, smooth_sigma_em=0.012, spur_factor=0.6):
    """栅格字形 → (笔画折线(em), 笔宽em)。用于保笔宽缩放（根号/括号尺寸变体）和缺字基准。"""
    sk, wpx, _ = skeleton_and_width(alpha)
    polys = trace_skeleton(sk, spur_px=spur_factor * max(wpx, 2.0))
    ox, oy = origin_px
    out = []
    for p in polys:
        q = smooth_polyline(p, smooth_sigma_em * em_px, 1.0)
        out.append(np.stack([(q[:, 0] - ox) / em_px, (oy - q[:, 1]) / em_px], 1))
    return out, wpx / em_px
