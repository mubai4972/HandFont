"""训练后应用：把文字/公式用“我的字体”写到一张纸的照片上（方格纸 / 横线纸 / 白纸；允许倾斜、透视、阴影）。

职责划分：
  机械   页面四边/格线检测、消失点透视矫正、格子结构（含行间空带）识别、已有笔迹检测、
         逐字栅格化、单应矩阵回贴、线性光乘法混合、模糊估计
  参数   字号占格比、一格几个半角字符、抖动/漂移、墨色/浓度/纹理、笔粗缩放、模糊
  决策   从哪开始写、是否换纸型理解、墨色匹配、成品质检（compose.layout_plan / compose.ink / compose.qa）
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
from scipy.signal import find_peaks

from .agent.decisions import decide
from .charsets import CJK_PUNCT, script_of
from .mathlayout import Layout, MathFont, ParseError
from .project import Project
from .scan import imread, imwrite

NO_START = set("，。、；：？！）》」』】…—～,.;:?!)]}％%")
NO_END = set("（《「『【([{")


# =============================================================================== 纸张分析
@dataclass
class PaperModel:
    H: np.ndarray                 # 照片 → 矫正画布
    size: tuple                   # 矫正画布 (W, H)
    type: str                     # grid / ruled / blank
    rows: list = field(default_factory=list)    # 方格纸: [(y_top, y_bot)]；横线纸: [y_line]
    cols: list = field(default_factory=list)    # 方格纸: [(x_left, x_right)]
    pitch: float = 0.0
    x_range: tuple = (0, 0)
    occupied: list = field(default_factory=list)   # 方格纸: [(r,c)]；横线纸: [(line, x_end)]
    paper_rgb: tuple = (235, 235, 235)
    ink_rgb_existing: tuple | None = None
    blur_sigma: float = 1.0
    method: str = ""
    notes: list = field(default_factory=list)

    def summary(self):
        return {"type": self.type, "rectify": self.method, "canvas": self.size, "rows": len(self.rows),
                "cols": len(self.cols), "pitch_px": round(self.pitch, 1), "occupied": len(self.occupied),
                "paper_rgb": self.paper_rgb, "existing_ink_rgb": self.ink_rgb_existing,
                "blur_sigma": round(self.blur_sigma, 2), "notes": self.notes}


def _bg(gray, k):
    small = cv2.resize(gray, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    ks = max(3, int(k / 4) | 1)
    bg = cv2.morphologyEx(small, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ks, ks)))
    bg = cv2.GaussianBlur(bg, (0, 0), ks / 2)
    return cv2.resize(bg, (gray.shape[1], gray.shape[0]), interpolation=cv2.INTER_LINEAR)


def _quad_from_mask(th, min_area=0.25):
    cnts, _ = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best = None
    tot = th.shape[0] * th.shape[1]
    for c in sorted(cnts, key=cv2.contourArea, reverse=True)[:3]:
        area = cv2.contourArea(c) / tot
        if area < min_area or area > 0.985:
            continue
        peri = cv2.arcLength(c, True)
        for eps in (0.01, 0.02, 0.03, 0.05):
            ap = cv2.approxPolyDP(c, eps * peri, True)
            if len(ap) == 4 and cv2.isContourConvex(ap):
                if best is None or area > best[0]:
                    best = (area, ap.reshape(4, 2).astype(np.float32))
                break
    return best


def find_page_quad(img):
    """纸张四边：Otsu 阈值 / 光照归一化阈值 / 边缘闭合 三路候选，取面积最大的凸四边形。"""
    h, w = img.shape[:2]
    sc = 1000 / max(h, w)
    small = cv2.resize(img, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA)
    gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (0, 0), 2)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    masks = []
    _, th = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    masks.append(th)
    # 阴影是低频的：除以超大核背景后再阈值
    big = cv2.GaussianBlur(gray.astype(np.float32), (0, 0), 60)
    norm = np.clip(gray / np.maximum(big, 1) * 128, 0, 255).astype(np.uint8)
    _, th2 = cv2.threshold(norm, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    masks.append(th2)
    # 低饱和 = 纸（桌面往往有颜色）
    sat = hsv[..., 1]
    _, th3 = cv2.threshold(255 - sat, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    masks.append(th3)
    edges = cv2.dilate(cv2.Canny(gray, 30, 90), np.ones((5, 5), np.uint8))
    filled = np.zeros_like(edges)
    cnts, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if cnts:
        cv2.drawContours(filled, [max(cnts, key=cv2.contourArea)], -1, 255, -1)
        masks.append(cv2.erode(filled, np.ones((5, 5), np.uint8)))
    best = None
    for m in masks:
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))
        r = _quad_from_mask(m)
        if r and (best is None or r[0] > best[0]):
            best = r
    if best is None:
        return None
    q = best[1] / sc
    s_ = q.sum(1)
    d = np.diff(q, axis=1).ravel()
    return np.float32([q[np.argmin(s_)], q[np.argmin(d)], q[np.argmax(s_)], q[np.argmax(d)]])


def _line_families(gray):
    lsd = cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD)
    det = lsd.detect(gray)[0]
    if det is None:
        return None
    L = det.reshape(-1, 4)
    diag = math.hypot(*gray.shape)
    length = np.hypot(L[:, 2] - L[:, 0], L[:, 3] - L[:, 1])
    keep = length > 0.02 * diag
    L, length = L[keep], length[keep]
    if len(L) < 6:
        return None
    ang = np.degrees(np.arctan2(L[:, 3] - L[:, 1], L[:, 2] - L[:, 0])) % 180
    hist, edges = np.histogram(ang, bins=180, range=(0, 180), weights=length)
    hist = np.convolve(np.r_[hist[-3:], hist, hist[:3]], np.ones(5) / 5, "same")[3:-3]
    a1 = edges[int(np.argmax(hist))] + 0.5

    def diff(a, b):
        return np.abs((a - b + 90) % 180 - 90)

    f1 = diff(ang, a1) < 12
    a2 = (a1 + 90) % 180
    near2 = diff(ang, a2) < 25
    if near2.sum() >= 3:
        a2 = float(np.average(ang[near2], weights=length[near2]))
    f2 = diff(ang, a2) < 12
    return (L[f1], length[f1], a1), (L[f2], length[f2], a2)


def _vp(lines, weights):
    """一族线段的消失点（齐次坐标，SVD 最小二乘）。"""
    p1 = np.c_[lines[:, :2], np.ones(len(lines))]
    p2 = np.c_[lines[:, 2:], np.ones(len(lines))]
    l = np.cross(p1, p2)
    l /= np.linalg.norm(l[:, :2], axis=1, keepdims=True) + 1e-12
    A = l * np.sqrt(weights)[:, None]
    _, _, vt = np.linalg.svd(A)
    return vt[-1]


def rectify_by_lines(gray):
    """两组近似正交的格线 → 两个消失点 → 射影 + 仿射矫正（纸张充满画面、看不到纸边时使用）。"""
    h, w = gray.shape
    s = max(h, w) / 2
    N = np.array([[1 / s, 0, -w / 2 / s], [0, 1 / s, -h / 2 / s], [0, 0, 1]])
    fam = _line_families(gray)
    if fam is None:
        return None, "无足够线段"
    (L1, w1, a1), (L2, w2, a2) = fam
    if len(L1) < 3:
        return None, "线段太少"

    def norm_lines(L):
        p = np.c_[L[:, :2], np.ones(len(L))] @ N.T
        q = np.c_[L[:, 2:], np.ones(len(L))] @ N.T
        return np.c_[p[:, :2], q[:, :2]]

    # 以更接近水平的一族为“横线”
    if abs(((a1 + 90) % 180) - 90) > abs(((a2 + 90) % 180) - 90):
        (L1, w1, a1), (L2, w2, a2) = (L2, w2, a2), (L1, w1, a1)
    v1 = _vp(norm_lines(L1), w1)

    def spread(L, a):
        # 线段中点在法向上的分布范围；共线的几段（如横线纸的红色页边线）不能定出消失点
        th = math.radians(a + 90)
        mid = (L[:, :2] + L[:, 2:]) / 2
        proj = mid @ np.array([math.cos(th), math.sin(th)])
        return np.ptp(proj) / max(gray.shape)

    if len(L2) >= 4 and spread(L2, a2) > 0.15:
        v2 = _vp(norm_lines(L2), w2)
    else:
        th = math.radians(a1 + 90)
        v2 = np.array([math.cos(th), math.sin(th), 0.0])
    linf = np.cross(v1, v2)
    if abs(linf[2]) > 1e-9 and np.linalg.norm(linf[:2]) / abs(linf[2]) > 1e-6:
        linf = linf / linf[2]
        Hp = np.array([[1, 0, 0], [0, 1, 0], [linf[0], linf[1], 1.0]])
    else:
        Hp = np.eye(3)
    d1 = Hp @ v1
    d2 = Hp @ v2
    d1 = d1[:2] / (np.linalg.norm(d1[:2]) + 1e-12)
    d2 = d2[:2] / (np.linalg.norm(d2[:2]) + 1e-12)
    if d1[0] < 0:
        d1 = -d1
    if d2[1] < 0:
        d2 = -d2
    M = np.array([[d1[0], d2[0]], [d1[1], d2[1]]])
    if abs(np.linalg.det(M)) < 0.3:
        return None, "两族线不够正交"
    A = np.eye(3)
    A[:2, :2] = np.linalg.inv(M)
    Hn = A @ Hp @ N
    return Hn, "lines"


def _fit_canvas(Hn, w, h, target_w):
    corners = np.float32([[0, 0], [w, 0], [w, h], [0, h]]).reshape(-1, 1, 2)
    t = cv2.perspectiveTransform(corners, Hn).reshape(-1, 2)
    x0, y0 = t.min(0)
    x1, y1 = t.max(0)
    sc = target_w / max(x1 - x0, 1e-9)
    S = np.array([[sc, 0, -x0 * sc], [0, sc, -y0 * sc], [0, 0, 1]])
    H = S @ Hn
    W, Hh = int(round((x1 - x0) * sc)), int(round((y1 - y0) * sc))
    if Hh > 3 * W or Hh * W > 60e6:
        return None, None
    return H, (W, Hh)


def _peaks(profile, min_dist):
    if profile.max() <= 0:
        return np.array([], int)
    thr = max(0.25 * np.percentile(profile, 99.5), 3 * np.median(profile) + 1e-6)
    pk, _ = find_peaks(profile, height=thr, distance=max(3, int(min_dist)))
    return pk


def estimate_blur(gray):
    """沿强边缘的梯度方向取剖面，10–90% 上升距离 / 2.56 ≈ 高斯 σ。"""
    g = gray.astype(np.float32)
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
    mag = np.hypot(gx, gy)
    thr = np.percentile(mag, 99.7)
    ys, xs = np.nonzero(mag >= thr)
    if len(xs) < 50:
        return 1.0
    idx = np.random.default_rng(0).choice(len(xs), min(600, len(xs)), replace=False)
    ws = []
    t = np.arange(-6, 6.5, 0.5)
    for i in idx:
        y, x = ys[i], xs[i]
        n = np.array([gx[y, x], gy[y, x]]) / (mag[y, x] + 1e-6)
        px = np.clip(x + t * n[0], 0, g.shape[1] - 1)
        py = np.clip(y + t * n[1], 0, g.shape[0] - 1)
        prof = cv2.remap(g, px.astype(np.float32)[None], py.astype(np.float32)[None], cv2.INTER_LINEAR)[0]
        lo, hi = prof.min(), prof.max()
        if hi - lo < 20:
            continue
        p = (prof - lo) / (hi - lo)
        if p[0] > p[-1]:
            p = p[::-1]
        # 只要“台阶”型边缘（细线两侧都是亮的，不是台阶）
        if p[:4].mean() > 0.25 or p[-4:].mean() < 0.75 or np.any(np.diff(p) < -0.08):
            continue
        a = np.argmax(p >= 0.1)
        b = np.argmax(p >= 0.9)
        if b > a:
            ws.append((b - a) * 0.5)
    if len(ws) < 15:
        return 1.0
    return float(np.clip(np.median(ws) / 2.56, 0.3, 1.6))


def analyze_paper(img, P) -> PaperModel:
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    notes = []
    target_w = int(min(2400, max(1200, w)))
    H, size, method = None, None, "none"
    mode = P["paper.rectify"]
    if mode in ("auto", "page") and P["paper.detect_page"]:
        q = find_page_quad(img)
        if q is not None:
            wt = max(np.linalg.norm(q[1] - q[0]), np.linalg.norm(q[2] - q[3]))
            ht = max(np.linalg.norm(q[3] - q[0]), np.linalg.norm(q[2] - q[1]))
            sc = target_w / wt
            dst = np.float32([[0, 0], [wt * sc, 0], [wt * sc, ht * sc], [0, ht * sc]])
            H = cv2.getPerspectiveTransform(q, dst)
            size = (int(wt * sc), int(ht * sc))
            method = "page"
    if H is None and mode in ("auto", "lines"):
        small_sc = 1600 / max(h, w)
        g2 = cv2.resize(gray, None, fx=small_sc, fy=small_sc, interpolation=cv2.INTER_AREA)
        Hn, why = rectify_by_lines(g2)
        if Hn is not None:
            Ssm = np.array([[small_sc, 0, 0], [0, small_sc, 0], [0, 0, 1]])
            H, size = _fit_canvas(Hn @ Ssm, w, h, target_w)
            method = "lines" if H is not None else "none"
        else:
            notes.append(f"消失点矫正未用：{why}")
    if H is None:
        sc = target_w / w
        H = np.array([[sc, 0, 0], [0, sc, 0], [0, 0, 1]], float)
        size = (target_w, int(h * sc))
        method = "none"
    rect = cv2.warpPerspective(img, H, size, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    rg = cv2.cvtColor(rect, cv2.COLOR_BGR2GRAY).astype(np.float32)
    bg = _bg(rg, 41)
    dark = np.clip(1 - rg / np.maximum(bg, 1), 0, 1)
    W, Hh = size
    k = max(15, int(P["paper.line_kernel"] * W))
    hmap = cv2.morphologyEx(dark, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (k, 1)))
    ph = hmap.mean(1)
    ys = _peaks(ph, W * 0.008)
    # 竖线可能被行间空带截断（作文稿纸），竖向开运算核取“格高”的 0.6 倍
    kv = k
    if len(ys) >= 3:
        d = np.diff(ys)
        big = d[d >= 0.6 * d.max()]
        kv = max(9, int(0.6 * np.median(big)))
    vmap = cv2.morphologyEx(dark, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, kv)))
    pv = vmap.mean(0)
    xs = _peaks(pv, W * 0.008)
    # 残余旋转：用横线的倾斜在矫正画布里再修一次
    typ = P["paper.type"]
    def regular(pk):
        if len(pk) < 4:
            return False
        d = np.diff(pk)
        m = np.median(d)
        return np.mean(np.abs(d - m) < 0.2 * m) >= 0.6

    if typ == "auto":
        if len(ys) >= 4 and regular(xs):
            typ = "grid"
        elif len(ys) >= 4:
            typ = "ruled"
        else:
            typ = "blank"
    pm = PaperModel(H, size, typ, method=method, notes=notes)
    paper_px = rect[(dark < 0.05)]
    if len(paper_px):
        pm.paper_rgb = tuple(int(v) for v in np.median(paper_px.reshape(-1, 3), 0)[::-1])
    pm.blur_sigma = estimate_blur(gray[int(0.08 * h):int(0.92 * h), int(0.08 * w):int(0.92 * w)])
    ink = np.clip(dark - np.maximum(hmap, vmap) * 1.2, 0, 1)
    if typ == "grid":
        dx = np.diff(xs)
        c = float(np.median(dx))
        pm.cols = [(int(a), int(b)) for a, b in zip(xs[:-1], xs[1:]) if abs((b - a) - c) < 0.25 * c]
        rows, i = [], 0
        while i < len(ys) - 1:
            d = ys[i + 1] - ys[i]
            if abs(d - c) < 0.3 * c:
                rows.append((int(ys[i]), int(ys[i + 1])))
                i += 1
            else:
                i += 1
        pm.rows = rows
        pm.pitch = c
        if rows and len(rows) >= 2:
            gaps = [rows[k + 1][0] - rows[k][1] for k in range(len(rows) - 1)]
            if np.median(gaps) > 0.15 * c:
                notes.append(f"检测到行间空带（约 {np.median(gaps) / c:.2f} 格高），按作文稿纸处理")
        pm.x_range = (pm.cols[0][0], pm.cols[-1][1]) if pm.cols else (0, W)
        occ = []
        for r, (y0, y1) in enumerate(pm.rows):
            for cc, (x0, x1) in enumerate(pm.cols):
                pad = int(0.12 * c)
                cell = ink[y0 + pad:y1 - pad, x0 + pad:x1 - pad]
                if cell.size and (cell > 0.35).mean() > 0.02:
                    occ.append((r, cc))
        pm.occupied = occ
    elif typ == "ruled":
        pitch = float(np.median(np.diff(ys)))
        pm.rows = [int(y) for y in ys if y > 1.2 * pitch]
        pm.pitch = pitch
        left = int(0.06 * W)
        vx = xs[(xs > 0.03 * W) & (xs < 0.3 * W)]
        if len(vx):
            left = int(vx.max() + 0.015 * W)          # 页边竖线（红线）右侧开始写
            notes.append("检测到左页边线")
        pm.x_range = (left, int(0.95 * W))
        occ = []
        for li, y in enumerate(pm.rows):
            band = ink[max(0, int(y - 0.85 * pm.pitch)):int(y - 0.1 * pm.pitch), :]
            colmask = (band > 0.35).mean(0) > 0.02
            if colmask.any():
                occ.append((li, int(np.nonzero(colmask)[0].max())))
        pm.occupied = occ
    else:
        pm.pitch = P["compose.blank_line_pitch"] * W
        n = int((Hh * 0.92 - Hh * 0.08) / pm.pitch)
        pm.rows = [int(Hh * 0.08 + (i + 1) * pm.pitch) for i in range(n)]
        pm.x_range = (int(0.08 * W), int(0.92 * W))
    # 已有笔迹颜色：线性光下 像素/局部纸面 = 墨水透射率（与光照、纸色无关）
    m = ink > 0.6
    if m.sum() > 200:
        lin = (rect.astype(np.float32) / 255) ** 2.2
        bgc = np.stack([_bg(lin[..., k], 41) for k in range(3)], -1)
        ratio = (lin[m] / np.maximum(bgc[m], 1e-4))
        lum = ratio.mean(1)
        core = ratio[lum <= np.percentile(lum, 50)]
        t = np.clip(np.median(core, 0), 0, 1) ** (1 / 2.2) * 255
        pm.ink_rgb_existing = tuple(int(v) for v in t[::-1])
    pm._rect = rect
    pm._ink = ink
    return pm


# =============================================================================== 文本 → 排版单元
@dataclass
class Unit:
    kind: str           # cjk / half / space / math / display / newline / par
    text: str = ""
    box: object = None  # 数学盒子


def tokenize_text(text: str):
    """$...$ 行内公式；$$...$$ 独立公式；空行 = 新段落；段首空白忽略（由缩进参数控制）。"""
    units = []
    parts = re.split(r"(\$\$.+?\$\$|\$.+?\$)", text, flags=re.S)
    for part in parts:
        if not part:
            continue
        if part.startswith("$$"):
            units.append(Unit("display", part[2:-2].strip()))
            continue
        if part.startswith("$"):
            units.append(Unit("math", part[1:-1].strip()))
            continue
        for line_i, line in enumerate(part.split("\n")):
            if line_i > 0:
                units.append(Unit("newline"))
            buf = ""
            for ch in line:
                if ch in " \t　":
                    if buf:
                        units.append(Unit("half", buf))
                        buf = ""
                    units.append(Unit("space"))
                elif script_of(ch) == "cjk":
                    if buf:
                        units.append(Unit("half", buf))
                        buf = ""
                    units.append(Unit("cjk", ch))
                else:
                    buf += ch
            if buf:
                units.append(Unit("half", buf))
    # 合并：newline 后紧跟 newline → 新段落
    out = []
    for u in units:
        if u.kind == "newline" and out and out[-1].kind == "newline":
            out[-1] = Unit("par")
            continue
        out.append(u)
    return out


# =============================================================================== 排版
@dataclass
class Placed:
    kind: str       # glyph / mathbox / rule
    payload: object
    x: float        # 原点（基线左端）在矫正画布中的位置
    y: float
    px_em: float
    rot: float = 0.0
    scale: float = 1.0


class Composer:
    def __init__(self, project: Project, font_path: str):
        self.p = project
        self.P = project.params
        self.F = MathFont(font_path)
        self.F.fallback = self._dynamic_glyph
        self._fac = None
        self.missing = []
        self.L = Layout(self.F, self.P, self.P["style.math.slant_deg"])
        self.rng = np.random.default_rng(self.P["compose.seed"])
        self.placed: list[Placed] = []
        self.alt_counter = {}

    def _dynamic_glyph(self, ch):
        """字体里没有的字：用当前风格参数现场生成（只要基准里有这个字的结构）。"""
        name = f"dyn.{ord(ch):X}"
        if name in self.F._mcache:
            return name
        try:
            from .generate import GlyphFactory
            from .vectorize import flatten_outline
            if self._fac is None:
                self._fac = GlyphFactory(self.p)
            rec = self._fac.gen_glyph(ch)
        except Exception:
            rec = None
        if rec is None or not rec.outline:
            return None
        self.F.register_dynamic(name, flatten_outline(rec.outline, 8), rec.advance)
        self.missing.append(ch)
        return name

    # ---- 字形选择：有手写变体时轮换（避免同一字重复时一模一样）
    def glyph_name(self, ch):
        g = self.F.glyph(ch)
        if g is None:
            return None
        alts = [n for n in (f"{g}.alt1", f"{g}.alt2", f"{g}.alt3") if n in self.F.hmtx]
        if alts:
            k = self.alt_counter.get(g, int(self.rng.integers(0, len(alts) + 1)))
            self.alt_counter[g] = k + 1
            opts = [g] + alts
            return opts[k % len(opts)]
        return g

    def jitter(self):
        P = self.P
        return (self.rng.normal(0, P["compose.jitter_rot"]), 1 + self.rng.normal(0, P["compose.jitter_scale"]),
                self.rng.normal(0, P["compose.jitter_pos"], 2))

    def math_box(self, latex, display):
        try:
            return self.L.layout(latex, display)
        except (ParseError, Exception) as e:  # 公式写错时退化为原文
            return self.L.layout(r"\text{" + latex.replace("\\", "") + "}", False)

    # ---------------------------------------------------------------- 方格纸
    def layout_grid(self, units, pm: PaperModel, plan):
        P = self.P
        rows, cols = pm.rows, pm.cols
        cw = pm.pitch
        em = plan.get("char_in_cell", P["compose.char_in_cell"]) * cw
        hpc = int(plan.get("halfwidth_per_cell", P["compose.halfwidth_per_cell"]))
        r, c = plan.get("start_row", 0), plan.get("start_col", 0)
        skip = set(plan.get("skip_rows", []))
        ncol = len(cols)
        drift = 0.0
        first_in_par = True
        placed_count = 0

        def cell_xy(r_, c_):
            (x0, x1), (y0, y1) = cols[c_], rows[r_]
            return (x0 + x1) / 2, (y0 + y1) / 2, x0, x1, y0, y1

        def advance(n=1):
            nonlocal r, c, drift
            c += n
            if c >= ncol:
                r += 1
                c = 0
                drift = 0.0
                while r in skip:
                    r += 1

        def newline():
            nonlocal r, c, drift
            if c != 0:
                r += 1
                c = 0
            drift = 0.0
            while r in skip:
                r += 1

        i = 0
        indent = P["compose.indent_cells"]
        while i < len(units) and r < len(rows):
            u = units[i]
            if first_in_par and u.kind not in ("par", "newline", "space", "display"):
                if c == 0:
                    advance(indent)
                first_in_par = False
            if u.kind in ("par", "newline"):
                newline()
                first_in_par = u.kind == "par"
                i += 1
                continue
            if u.kind == "space":
                i += 1
                continue
            drift += self.rng.normal(0, P["compose.baseline_drift"] * 0.3)
            drift = float(np.clip(drift, -P["compose.baseline_drift"], P["compose.baseline_drift"]))
            if u.kind == "cjk":
                ch = u.text
                if P["compose.kinsoku"] and c == 0 and ch in NO_START and placed_count:
                    # 避头：挂在上一行行尾格子外侧
                    pr = r - 1
                    while pr in skip:
                        pr -= 1
                    cx, cy, x0, x1, y0, y1 = cell_xy(max(pr, 0), ncol - 1)
                    self._place_cjk(ch, x1 + 0.05 * cw, cy, em, drift, hang=True)
                    i += 1
                    continue
                if P["compose.kinsoku"] and c == ncol - 1 and ch in NO_END:
                    advance(1)
                cx, cy, *_ = cell_xy(r, c)
                self._place_cjk(ch, cx, cy, em, drift)
                placed_count += 1
                advance(1)
            elif u.kind == "half":
                need = math.ceil(len(u.text) / hpc)
                if c + need > ncol and c != 0:
                    newline()
                    if r >= len(rows):
                        break
                cx, cy, x0, x1, y0, y1 = cell_xy(r, c)
                base_y = y1 - 0.2 * (y1 - y0)
                slot = cw / hpc
                for k, ch in enumerate(u.text):
                    cc = c + k // hpc
                    if cc >= ncol:
                        break
                    sx = cols[cc][0] + (k % hpc + 0.5) * slot
                    self._place_half(ch, sx, base_y + drift * em, em)
                placed_count += len(u.text)
                advance(need)
            elif u.kind == "math":
                box = self.math_box(u.text, False)
                s = em * P["compose.math_scale"] / 1000
                need = max(1, math.ceil((box.w * s + 0.15 * cw) / cw))
                if c + need > ncol and c != 0:
                    newline()
                    if r >= len(rows):
                        break
                cx, cy, x0, x1, y0, y1 = cell_xy(r, c)
                span = cols[min(c + need - 1, ncol - 1)][1] - x0
                base_y = y1 - 0.2 * (y1 - y0)
                self.placed.append(Placed("mathbox", box, x0 + (span - box.w * s) / 2, base_y + drift * em,
                                          em * P["compose.math_scale"], *self.jitter()[:2]))
                placed_count += 1
                advance(need)
            elif u.kind == "display":
                newline()
                if r >= len(rows):
                    break
                box = self.math_box(u.text, True)
                s = em * P["compose.math_scale"] / 1000
                tot = (box.h + box.d) * s
                row_h = rows[r][1] - rows[r][0]
                nrows = 1
                while nrows < 4 and r + nrows - 1 < len(rows) and (rows[r + nrows - 1][1] - rows[r][0]) < tot * 1.05:
                    nrows += 1
                top = rows[r][0]
                bot = rows[min(r + nrows - 1, len(rows) - 1)][1]
                base_y = (top + bot) / 2 + (box.h - box.d) / 2 * s
                x_mid = (pm.x_range[0] + pm.x_range[1]) / 2
                self.placed.append(Placed("mathbox", box, x_mid - box.w * s / 2, base_y, em * P["compose.math_scale"],
                                          self.rng.normal(0, 0.5), 1.0))
                r += nrows
                c = 0
                placed_count += 1
                first_in_par = False
            i += 1
        return {"end_row": r, "end_col": c, "rows_total": len(rows)}

    def _place_cjk(self, ch, cx, cy, em, drift, hang=False):
        g = self.glyph_name(ch)
        if g is None:
            return
        rot, sc, (jx, jy) = self.jitter()
        # 汉字 em 框中心（字体坐标 500, 380）对准格心
        x = cx - 0.5 * em + jx * em
        y = cy + 0.38 * em + (jy + drift) * em
        if hang:
            x = cx - 0.15 * em
        self.placed.append(Placed("glyph", g, x, y, em, rot, sc))

    def _place_half(self, ch, sx, base_y, em):
        g = self.glyph_name(ch)
        if g is None:
            return
        adv = self.F.metrics(g)[0] / 1000 * em
        rot, sc, (jx, jy) = self.jitter()
        self.placed.append(Placed("glyph", g, sx - adv / 2 + jx * em * 0.5, base_y + jy * em * 0.5, em, rot, sc))

    # ---------------------------------------------------------------- 横线纸 / 白纸
    def layout_lines(self, units, pm: PaperModel, plan):
        P = self.P
        pitch = pm.pitch
        em = P["compose.line_char_height"] * pitch / 0.9
        x0, x1 = pm.x_range
        li = plan.get("start_row", 0)
        x = x0 + plan.get("start_x", 0)
        lines = pm.rows
        first_in_par = True
        drift = 0.0
        i = 0
        while i < len(units) and li < len(lines):
            u = units[i]
            base = lines[li] - 0.06 * em + drift * em
            if first_in_par and u.kind in ("cjk", "half", "math"):
                x += P["compose.indent_cells"] * em
                first_in_par = False
            if u.kind in ("par", "newline"):
                li += 1
                x = x0
                first_in_par = u.kind == "par"
                drift = 0
                i += 1
                continue
            drift = float(np.clip(drift + self.rng.normal(0, P["compose.baseline_drift"] * 0.3),
                                  -P["compose.baseline_drift"], P["compose.baseline_drift"]))
            if u.kind == "space":
                x += P["spacing.space_width"] * em
                i += 1
                continue
            if u.kind == "display":
                box = self.math_box(u.text, True)
                s = em * P["compose.math_scale"] / 1000
                if x > x0:
                    li += 1
                nl = max(1, math.ceil((box.h + box.d) * s / pitch))
                if li + nl - 1 >= len(lines):
                    break
                base_y = (lines[li] + lines[li + nl - 1]) / 2 - 0.1 * pitch + (box.h - box.d) / 2 * s * 0.0
                self.placed.append(Placed("mathbox", box, (x0 + x1) / 2 - box.w * s / 2, lines[li + nl - 1] - 0.15 * pitch - box.d * s,
                                          em * P["compose.math_scale"], self.rng.normal(0, 0.5), 1.0))
                li += nl
                x = x0
                i += 1
                continue
            if u.kind == "cjk":
                adv = em * P["spacing.cjk_advance"]
                if x + adv > x1:
                    if P["compose.kinsoku"] and u.text in NO_START:
                        g = self.glyph_name(u.text)
                        if g:
                            self.placed.append(Placed("glyph", g, x, base, em, *self.jitter()[:2]))
                        i += 1
                        continue
                    li += 1
                    x = x0
                    continue
                g = self.glyph_name(u.text)
                if g:
                    rot, sc, (jx, jy) = self.jitter()
                    self.placed.append(Placed("glyph", g, x + jx * em, base + jy * em, em, rot, sc))
                x += adv * (1 + self.rng.normal(0, 0.03))
            elif u.kind == "half":
                names = [self.glyph_name(ch) for ch in u.text]
                w = sum(self.F.metrics(n)[0] / 1000 * em for n in names if n)
                if x + w > x1 and x > x0:
                    li += 1
                    x = x0
                    continue
                for n in names:
                    if n is None:
                        continue
                    rot, sc, (jx, jy) = self.jitter()
                    self.placed.append(Placed("glyph", n, x, base + jy * em * 0.4, em, rot, sc))
                    x += self.F.metrics(n)[0] / 1000 * em
            elif u.kind == "math":
                box = self.math_box(u.text, False)
                s = em * P["compose.math_scale"] / 1000
                if x + box.w * s > x1 and x > x0:
                    li += 1
                    x = x0
                    continue
                self.placed.append(Placed("mathbox", box, x + 0.1 * em, base, em * P["compose.math_scale"],
                                          *self.jitter()[:2]))
                x += box.w * s + 0.2 * em
            i += 1
        return {"end_line": li, "lines_total": len(lines)}

    # ---------------------------------------------------------------- 渲染
    def render(self, size, ink_px_hint=None):
        W, H = size
        alpha = np.zeros((H, W), np.float32)
        P = self.P
        ss = P["render.supersample"]
        pen = P["render.pen_scale"]
        for pl in self.placed:
            if pl.kind == "glyph":
                items = [("glyph", 0.0, 0.0, pl.payload, 1.0, 1.0)]
                bw, bh, bd = self.F.metrics(pl.payload)[0], 1000, 300
            else:
                items = pl.payload.items
                bw, bh, bd = pl.payload.w, pl.payload.h, pl.payload.d
            self._render_items(alpha, items, pl, ss, pen)
        return alpha

    def _render_items(self, canvas, items, pl: Placed, ss, pen):
        s = pl.px_em / 1000.0 * pl.scale
        # 收集所有多边形（字体单位 → 局部像素），再整体旋转
        polys, rules = [], []
        for it in items:
            if it[0] == "glyph":
                _, x, y, g, k, sx = it
                for p in self.F.polys(g):
                    polys.append(np.stack([(x + p[:, 0] * k * sx) * s, -(y + p[:, 1] * k) * s], 1))
            else:
                _, x, y, w, t = it
                rules.append((x * s, -(y + t / 2) * s, (x + w) * s, max(1.0, t * s)))
        if not polys and not rules:
            return
        allp = np.vstack(polys) if polys else np.array([[r[0], r[1]] for r in rules] + [[r[2], r[1]] for r in rules])
        x0, y0 = allp.min(0) - 6
        x1, y1 = allp.max(0) + 6
        for r in rules:
            x0, y0 = min(x0, r[0] - 6), min(y0, r[1] - 6)
            x1, y1 = max(x1, r[2] + 6), max(y1, r[1] + 6)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        th = math.radians(pl.rot)
        R = np.array([[math.cos(th), -math.sin(th)], [math.sin(th), math.cos(th)]])
        pw, ph = int((x1 - x0) * 1.15 + 8), int((y1 - y0) * 1.15 + 8)
        patch = np.zeros((ph * ss, pw * ss), np.uint8)
        offx, offy = pw / 2 - cx, ph / 2 - cy

        def tf(pts):
            q = (pts - [cx, cy]) @ R.T + [cx, cy]
            return np.round((q + [offx, offy]) * ss * 16).astype(np.int32)

        if polys:
            cv2.fillPoly(patch, [tf(p) for p in polys], 255, cv2.LINE_AA, 4)
        for rx0, ry, rx1, t in rules:
            n = 6
            xs = np.linspace(rx0 + t / 2, rx1 - t / 2, n)
            ys = ry + self.rng.normal(0, 0.06 * t, n).cumsum() * 0.5
            pts = tf(np.stack([xs, ys], 1))
            cv2.polylines(patch, [pts], False, 255, max(1, int(round(t * ss))), cv2.LINE_AA, 4)
        a = cv2.resize(patch, (pw, ph), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
        if abs(pen - 1) > 0.05:
            rr = max(1, int(round(abs(pen - 1) * 2)))
            ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * rr + 1, 2 * rr + 1))
            a = cv2.dilate(a, ker) if pen > 1 else cv2.erode(a, ker)
        gx = int(round(pl.x - offx))
        gy = int(round(pl.y - offy))
        H, W = canvas.shape
        xa, ya = max(0, -gx), max(0, -gy)
        xb, yb = min(pw, W - gx), min(ph, H - gy)
        if xb > xa and yb > ya:
            reg = canvas[gy + ya:gy + yb, gx + xa:gx + xb]
            np.maximum(reg, a[ya:yb, xa:xb], out=reg)


# =============================================================================== 混合
def _hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def blend_ink(photo_bgr, alpha_photo, ink_rgb, opacity, texture, rng):
    lin = (photo_bgr.astype(np.float32) / 255) ** 2.2
    t = (np.array(ink_rgb[::-1], np.float32) / 255) ** 2.2
    a = alpha_photo * opacity
    if texture > 0:
        h, w = a.shape
        n = cv2.resize(rng.normal(0, 1, (max(2, h // 24), max(2, w // 24))).astype(np.float32), (w, h),
                       interpolation=cv2.INTER_CUBIC)
        a = a * np.clip(1 - texture * 0.5 * (n + 1) * 0.5, 0, 1)
    out = lin * (1 - a[..., None] + a[..., None] * t)
    return np.clip(out ** (1 / 2.2) * 255, 0, 255).astype(np.uint8)


def compose_on_paper(project: Project, paper_path, text: str, out_path=None, font_path=None) -> dict:
    P = project.params
    img = imread(paper_path)
    pm = analyze_paper(img, P)
    out_dir = project.path("outputs")
    out_dir.mkdir(parents=True, exist_ok=True)
    overlay = _overlay(pm)
    ov_path = out_dir / "paper_analysis.jpg"
    imwrite(ov_path, overlay, 85)

    # 决策点：从哪里开始写 / 字多大
    def h_plan(ctx):
        plan = {"start_row": 0, "start_col": 0, "char_in_cell": P["compose.char_in_cell"],
                "halfwidth_per_cell": P["compose.halfwidth_per_cell"], "math_snap_cells": P["compose.math_snap_cells"],
                "skip_rows": []}
        if pm.type == "grid" and pm.occupied:
            r, c = max(pm.occupied)
            last_r = max(o[0] for o in pm.occupied)
            plan["start_row"] = last_r + 1
        elif pm.type == "ruled" and pm.occupied:
            plan["start_row"] = max(o[0] for o in pm.occupied) + 1
        if P["compose.start"] not in ("auto", ""):
            rr, cc = (int(v) for v in str(P["compose.start"]).split(","))
            plan["start_row"], plan["start_col"] = rr, cc
        return plan

    ctx = {"paper": pm.summary(), "text_chars": len(text)}
    plan = decide(project, "compose.layout_plan", ctx, h_plan, [ov_path])

    def h_ink(ctx):
        if pm.ink_rgb_existing is not None:
            return {"ink_color": "#%02x%02x%02x" % pm.ink_rgb_existing, "ink_opacity": P["render.ink_opacity"],
                    "pen_scale": P["render.pen_scale"]}
        return {"ink_color": P["render.ink_color"], "ink_opacity": P["render.ink_opacity"],
                "pen_scale": P["render.pen_scale"]}

    ink = decide(project, "compose.ink", ctx, h_ink, [ov_path])
    comp = Composer(project, font_path)
    units = tokenize_text(text)
    if pm.type == "grid" and pm.rows and pm.cols:
        lay = comp.layout_grid(units, pm, plan)
    else:
        lay = comp.layout_lines(units, pm, plan)
    alpha_rect = comp.render(pm.size)
    Hinv = np.linalg.inv(pm.H)
    h, w = img.shape[:2]
    alpha = cv2.warpPerspective(alpha_rect, Hinv, (w, h), flags=cv2.INTER_LINEAR)
    sig = P["render.blur"]
    if sig < 0:
        sig = float(np.sqrt(max(pm.blur_sigma ** 2 - 0.45 ** 2, 0.0)))
    if sig > 0.05:
        alpha = cv2.GaussianBlur(alpha, (0, 0), sig)
    out = blend_ink(img, alpha, _hex_rgb(ink["ink_color"]), float(ink["ink_opacity"]), P["render.ink_texture"],
                    np.random.default_rng(P["compose.seed"] + 1))
    out_path = Path(out_path) if out_path else out_dir / "composed.jpg"
    imwrite(out_path, out, 93)

    def h_qa(ctx):
        return {"accept": True, "changes": {}}

    qa = decide(project, "compose.qa", {"paper": pm.summary(), "layout": lay}, h_qa, [out_path])
    lay["glyphs"] = len(comp.placed)
    lay["generated_on_the_fly"] = "".join(comp.missing)
    res = {"output": str(out_path), "analysis_overlay": str(ov_path), "paper": pm.summary(), "layout": lay,
           "plan": plan, "ink": ink, "qa": qa, "blur_applied": round(sig, 2)}
    project.log("compose", res)
    return res


def _overlay(pm: PaperModel):
    img = pm._rect.copy()
    if pm.type == "grid":
        occ = set(pm.occupied)
        for r, (y0, y1) in enumerate(pm.rows):
            for c, (x0, x1) in enumerate(pm.cols):
                col = (0, 0, 255) if (r, c) in occ else (0, 180, 0)
                cv2.rectangle(img, (x0 + 2, y0 + 2), (x1 - 2, y1 - 2), col, 1)
    else:
        for i, y in enumerate(pm.rows):
            cv2.line(img, (pm.x_range[0], y), (pm.x_range[1], y), (0, 180, 0), 1)
    cv2.putText(img, f"type={pm.type} rectify={pm.method} rows={len(pm.rows)} cols={len(pm.cols)} "
                     f"occupied={len(pm.occupied)} blur={pm.blur_sigma:.2f}", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8,
                (200, 0, 0), 2, cv2.LINE_AA)
    return img
