"""合成测试数据：用已知“真值风格”假装成用户在模板上书写，再模拟手机拍照（透视/阴影/色偏/噪声/模糊）。

用途：1) 不写字也能跑通全流程演示；2) 验证扫描与风格拟合能否把真值参数“找回来”（参数回收测试）。
"""
from __future__ import annotations

import cv2
import numpy as np

from .basesource import default_base
from .strokes import WobbleField, geometric_transform, glyph_center, render_strokes, stroke_jitter

GT_STYLE = {
    "cjk": dict(stroke_width=0.062, slant_deg=2.5, rise_deg=6.0, aspect=0.93, scale=0.84, offset_x=0.012,
                offset_y=-0.015, tightness=1.18, wobble=0.008, wobble_freq=1.8, stroke_jitter=0.012,
                stroke_rot_jitter=2.5, end_extend=-0.04, pressure_var=0.12, end_taper=0.3, nib_roundness=1.0,
                nib_angle=35, smooth=0.3),
    "latin": dict(stroke_width=0.066, slant_deg=9.0, rise_deg=0.0, aspect=0.95, scale=0.88, offset_x=0.0,
                  offset_y=0.0, tightness=1.0, wobble=0.008, wobble_freq=1.8, stroke_jitter=0.0,
                  stroke_rot_jitter=0.0, end_extend=0.0, pressure_var=0.1, end_taper=0.2, nib_roundness=1.0,
                  nib_angle=35, smooth=0.3),
}
GT_STYLE["digit"] = dict(GT_STYLE["latin"])
GT_STYLE["math"] = dict(GT_STYLE["latin"], slant_deg=4.0)
INK_BGR = (88, 40, 26)   # 蓝黑


def styled_strokes(ch, st, script, rng, base=None):
    base = base or default_base()
    strokes, info = base.strokes(ch)
    if not strokes:
        return [], info
    c, R = glyph_center(strokes, script)
    wob = WobbleField(st["wobble"], st["wobble_freq"], rng)
    out = []
    for s in strokes:
        s2 = stroke_jitter(s, st, rng) if script == "cjk" else s
        out.append(wob(geometric_transform(s2, st, c, R, script)))
    return out, info


def paste_ink(page_bgr, alpha, x, y, ink_bgr=INK_BGR, opacity=0.95):
    """把墨迹覆盖率图按乘法混合贴到页面上 (x, y 为 alpha 左上角在页面中的像素位置)。"""
    H, W = page_bgr.shape[:2]
    h, w = alpha.shape
    x0, y0 = int(round(x)), int(round(y))
    xa, ya = max(0, -x0), max(0, -y0)
    xb, yb = min(w, W - x0), min(h, H - y0)
    if xb <= xa or yb <= ya:
        return
    a = alpha[ya:yb, xa:xb, None] * opacity
    reg = page_bgr[y0 + ya:y0 + yb, x0 + xa:x0 + xb].astype(np.float32)
    t = np.array(ink_bgr, np.float32) / 255.0
    page_bgr[y0 + ya:y0 + yb, x0 + xa:x0 + xb] = np.clip(reg * (1 - a + a * t), 0, 255).astype(np.uint8)


def fill_template_page(page_bgr, page_manifest, em_px, seed=0, gt=GT_STYLE, skip_prob=0.0, calib_writer=None):
    from .charsets import script_of
    rng = np.random.default_rng(seed)
    img = page_bgr.copy()
    for c in page_manifest["cells"]:
        if c["type"] == "calib":
            if calib_writer is not None:
                calib_writer(img, c, em_px, rng)
            continue
        if rng.random() < skip_prob:
            continue
        sc = script_of(c["char"])
        st = dict(gt[sc])
        # 每次书写的自然波动
        st["slant_deg"] += rng.normal(0, 1.2)
        st["scale"] *= rng.normal(1, 0.03)
        strokes, info = styled_strokes(c["char"], st, sc, rng)
        if not strokes:
            continue
        if sc == "math" and c["char"] in "+−×÷⋅±∓=≠≈≡≤≥≪≫∝∼≅∈∉⊂⊆⊥∥→←↔⇒⇔⇌∪∩∧∨⊕⊗∘":
            # 运算符：用户一般写在 x 高度中部
            pts = np.vstack(strokes)
            dy = 0.23 - (pts[:, 1].min() + pts[:, 1].max()) / 2
            strokes = [s + [0, dy] for s in strokes]
        a, (ox, oy) = render_strokes(strokes, st, em_px, rng)
        bx, by, _, _ = c["box"]
        x0e, _, _, y1e = c["em_box"]
        px = bx + (0 - x0e) * em_px - ox
        py = by + y1e * em_px - oy
        paste_ink(img, a, px, py)
    return img


def simulate_photo(page_bgr, seed=0, out_wh=(3000, 4000), tilt=0.08, shadow=True, zoom=1.0):
    rng = np.random.default_rng(seed)
    H, W = page_bgr.shape[:2]
    ow, oh = out_wh
    s = min(ow / W, oh / H) * 0.86 * zoom
    cx, cy = ow / 2, oh / 2
    src = np.float32([[0, 0], [W, 0], [W, H], [0, H]])
    base = np.float32([[cx - W * s / 2, cy - H * s / 2], [cx + W * s / 2, cy - H * s / 2],
                       [cx + W * s / 2, cy + H * s / 2], [cx - W * s / 2, cy + H * s / 2]])
    jit = rng.uniform(-tilt, tilt, (4, 2)) * np.float32([W * s, H * s])
    dst = (base + jit).astype(np.float32)
    M = cv2.getPerspectiveTransform(src, dst)
    bg = np.full((oh, ow, 3), (70, 95, 120), np.uint8)
    bg = cv2.add(bg, rng.integers(0, 25, (oh, ow, 3), dtype=np.uint8))
    bg = cv2.GaussianBlur(bg, (0, 0), 3)
    photo = cv2.warpPerspective(page_bgr, M, (ow, oh), dst=bg, borderMode=cv2.BORDER_TRANSPARENT)
    yy, xx = np.mgrid[0:oh, 0:ow].astype(np.float32)
    light = 0.80 + 0.22 * (xx / ow) * 0.6 + 0.22 * (1 - yy / oh) * 0.4
    if shadow:
        sx, sy = rng.uniform(0.2, 0.8) * ow, rng.uniform(0.3, 0.8) * oh
        r = 0.35 * ow
        d = np.sqrt((xx - sx) ** 2 + ((yy - sy) * 0.6) ** 2)
        light *= 1 - 0.38 * np.clip(1 - (d - r * 0.4) / (r * 0.6), 0, 1)
    cast = np.float32([0.86, 0.96, 1.0])  # 暖色光（BGR）
    photo = photo.astype(np.float32) * light[..., None] * cast
    photo = cv2.GaussianBlur(photo, (0, 0), 1.1)
    photo += rng.normal(0, 3.0, photo.shape)
    photo = np.clip(photo, 0, 255).astype(np.uint8)
    ok, buf = cv2.imencode(".jpg", photo, [cv2.IMWRITE_JPEG_QUALITY, 86])
    return cv2.imdecode(buf, cv2.IMREAD_COLOR), M


def make_paper(kind="grid", existing="我的周末", seed=0, dpi=300):
    """合成一张空白作文稿纸（20 格 × 若干行，行间有空带）或横线纸，可带少量已有笔迹。"""
    from .charsets import script_of
    rng = np.random.default_rng(seed)
    mm = dpi / 25.4
    W, H = int(210 * mm), int(297 * mm)
    img = np.full((H, W, 3), (232, 242, 247), np.uint8)       # 微黄纸色 (BGR)
    img = np.clip(img.astype(np.int16) + rng.normal(0, 2.5, img.shape), 0, 255).astype(np.uint8)
    green = (120, 170, 110)
    cells = []
    if kind == "grid":
        c = 9 * mm
        gap = 3.5 * mm
        x0 = (W - 20 * c) / 2
        y = 22 * mm
        while y + c < H - 18 * mm:
            for k in range(21):
                xx = int(round(x0 + k * c))
                cv2.line(img, (xx, int(y)), (xx, int(y + c)), green, 3)
            cv2.line(img, (int(x0), int(y)), (int(x0 + 20 * c), int(y)), green, 3)
            cv2.line(img, (int(x0), int(y + c)), (int(x0 + 20 * c), int(y + c)), green, 3)
            cells.append([(x0 + k * c, y, c) for k in range(20)])
            y += c + gap
        cv2.rectangle(img, (int(x0 - 12), int(22 * mm - 12)), (int(x0 + 20 * c + 12), int(y - gap + 12)), green, 4)
    else:
        pitch = 8 * mm
        y = 30 * mm
        while y < H - 15 * mm:
            cv2.line(img, (0, int(y)), (W, int(y)), (200, 170, 140), 3)
            y += pitch
        cv2.line(img, (int(25 * mm), 0), (int(25 * mm), H), (120, 120, 220), 3)
    if existing and kind == "grid" and cells:
        row = cells[0]
        start = (20 - len(existing)) // 2
        for k, ch in enumerate(existing):
            x, y, c = row[start + k]
            st = dict(GT_STYLE["cjk"])
            strokes, _ = styled_strokes(ch, st, "cjk", rng)
            em = c * 0.85
            a, (ox, oy) = render_strokes(strokes, st, em, rng)
            # 字 em 框中心对齐格心
            paste_ink(img, a, x + c / 2 - 0.5 * em - (ox - 0 * em) + 0, y + c / 2 + 0.38 * em - oy, (70, 35, 25))
    return img


def make_paper_photo(kind="grid", seed=0, zoom=1.0):
    page = make_paper(kind, seed=seed)
    photo, _ = simulate_photo(page, seed=seed + 100, zoom=zoom, tilt=0.06)
    return photo
