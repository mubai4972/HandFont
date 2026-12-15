"""数学校准页测量（参数层的“自动拟合”部分）。

每个校准格知道自己写的是什么（模板里记录了 LaTeX 和解析器类型），因此用连通域 + 简单几何规则即可量出：
  分数：分数线粗细、分子/分母间隙、分数线外伸        → math.rule_thickness / frac_num_gap / frac_den_gap / frac_overhang
  根号：横线与被开方式间隙、横线右端外伸、对勾下探     → math.radical_gap / radical_overhang
  a−b / a×b / a·b：运算符中心高度（数学轴）、大小、两侧间距 → math.axis_height / times_size / cdot_size / spacing.math_space_scale
  x+y=z：二元运算/关系符两侧间距                      → spacing.math_space_scale
  x² / aₙ：上下标缩放与位移                          → math.script_scale / sup_shift / sub_shift
  a bad cab：词间空格与字母留白                       → spacing.space_width / latin_sidebearing
  F→：矢量箭头与字母的间隙                           → math.accent_gap
解析失败或数值离谱时不改参数，并在报告里标出（交给决策层：用户或 AI 复核 overlay 图）。
所有长度先在“盒内 em”量，再乘全局映射系数 g 换算成字体 em。
"""
from __future__ import annotations

import numpy as np
from scipy import ndimage

from .params import REGISTRY
from .project import Project, Sample
from .strokes import skeleton_and_width

TEX_MU = 1 / 18


class Comp:
    def __init__(self, mask, em_px, origin):
        ys, xs = np.nonzero(mask)
        ox, oy = origin
        self.x0, self.x1 = (xs.min() - ox) / em_px, (xs.max() + 1 - ox) / em_px
        self.y0, self.y1 = (oy - ys.max() - 1) / em_px, (oy - ys.min()) / em_px
        self.area = len(xs) / em_px ** 2
        self.cx, self.cy = (xs.mean() - ox) / em_px, (oy - ys.mean()) / em_px
        _, wpx, _ = skeleton_and_width(mask.astype(np.float32))
        self.thick = wpx / em_px
        self.mask = mask

    @property
    def w(self):
        return self.x1 - self.x0

    @property
    def h(self):
        return self.y1 - self.y0


def components(alpha, em_px, origin, min_area=0.0008):
    lab, n = ndimage.label(alpha > 0.5, structure=np.ones((3, 3)))
    out = []
    for i in range(1, n + 1):
        m = lab == i
        if m.sum() / em_px ** 2 < min_area:
            continue
        out.append(Comp(m, em_px, origin))
    return out


def groups_by_x(comps, gap=0.06):
    """按水平方向聚成“字”：x 范围重叠或间隙很小的连通域归为一组（如 = 的两横、i 的点）。"""
    cs = sorted(comps, key=lambda c: c.x0)
    groups = []
    for c in cs:
        if groups:
            g = groups[-1]
            gx1 = max(k.x1 for k in g)
            if c.x0 < gx1 + gap * 0.3 or (c.x0 < gx1 and True):
                g.append(c)
                continue
        groups.append([c])
    return [Bbox(g) for g in groups]


class Bbox:
    def __init__(self, comps):
        self.comps = comps
        self.x0 = min(c.x0 for c in comps)
        self.x1 = max(c.x1 for c in comps)
        self.y0 = min(c.y0 for c in comps)
        self.y1 = max(c.y1 for c in comps)

    @property
    def w(self):
        return self.x1 - self.x0

    @property
    def h(self):
        return self.y1 - self.y0

    @property
    def cy(self):
        return (self.y0 + self.y1) / 2

    @property
    def cx(self):
        return (self.x0 + self.x1) / 2


# ------------------------------------------------------------------ 各类解析器（盒内 em）
def parse_frac(cs):
    cand = [c for c in cs if c.w > 0.3 and c.w > 4 * c.h]
    if not cand:
        return None, "没找到分数线"
    bar = max(cand, key=lambda c: c.w)
    num = [c for c in cs if c is not bar and c.cy > bar.cy]
    den = [c for c in cs if c is not bar and c.cy < bar.cy]
    if not num or not den:
        return None, "分子或分母缺失"
    nb, db = Bbox(num), Bbox(den)
    return {"rule": bar.h if bar.h < 2.5 * bar.thick else bar.thick, "num_gap": nb.y0 - bar.y1,
            "den_gap": bar.y0 - db.y1, "overhang": (bar.w - max(nb.w, db.w)) / 2,
            "bar_center_x_offset": bar.cx - (nb.cx + db.cx) / 2}, None


def parse_sqrt(cs):
    if not cs:
        return None, "空"
    rad = max(cs, key=lambda c: c.w * c.h)
    parts = [rad]
    for c in cs:   # 抬笔分开写的横线
        if c is not rad and c.w > 3 * c.h and c.y0 > rad.y1 - 0.2 and c.x0 < rad.x1 + 0.15:
            parts.append(c)
    R = Bbox(parts)
    body = [c for c in cs if c not in parts and c.x0 > R.x0 + 0.05 and c.y1 < R.y1 - 0.02]
    if not body:
        return None, "根号下内容缺失"
    B = Bbox(body)
    t = np.median([p.thick for p in parts])
    return {"gap": (R.y1 - t) - B.y1, "overhang": R.x1 - B.x1, "tick_below": B.y0 - R.y0, "rule": t,
            "body_h": B.h}, None


def _letters_and_op(cs):
    gs = groups_by_x(cs)
    if len(gs) < 3:
        return None
    # 运算符 = 中间那组；字母 = 两侧
    return gs[0], gs[1], gs[-1], gs


def parse_binop(cs, kind):
    r = _letters_and_op(cs)
    if r is None:
        return None, "应为 3 组（字母 运算符 字母）"
    a, op, b, gs = r
    base = np.median([a.y0, b.y0])
    xh = np.median([a.h, b.h])
    out = {"axis": op.cy - base, "op_w": op.w, "op_h": op.h, "x_height": xh,
           "gap_l": op.x0 - a.x1, "gap_r": b.x0 - op.x1}
    if kind == "cdot":
        out["dot_d"] = max(op.w, op.h)
    return out, None


def parse_spacing(cs):
    gs = groups_by_x(cs)
    if len(gs) != 5:
        return None, f"应为 5 组（x + y = z），实际 {len(gs)}"
    x, plus, y, eq, z = gs
    base = np.median([x.y0, y.y0, z.y0])
    return {"bin_gaps": [plus.x0 - x.x1, y.x0 - plus.x1], "rel_gaps": [eq.x0 - y.x1, z.x0 - eq.x1],
            "axis_plus": plus.cy - base, "axis_eq": eq.cy - base}, None


def parse_sup(cs):
    gs = groups_by_x(cs, 0.02)
    if len(gs) < 2:
        return None, "应为 底 + 上标"
    base, sup = gs[0], gs[-1]
    return {"shift": sup.y0 - base.y0, "sup_h": sup.h, "base_h": base.h}, None


def parse_sub(cs):
    gs = groups_by_x(cs, 0.02)
    if len(gs) < 2:
        return None, "应为 底 + 下标"
    base, sub = gs[0], gs[-1]
    return {"shift": base.y0 - sub.y0, "sub_h": sub.h, "base_h": base.h}, None


def parse_words(cs):
    gs = groups_by_x(cs, 0.0)
    if len(gs) < 6:
        return None, "字母太少"
    gaps = np.array([gs[i + 1].x0 - gs[i].x1 for i in range(len(gs) - 1)])
    k = 2  # “a bad cab” 有两个词间空格
    idx = np.argsort(gaps)
    words = gaps[idx[-k:]]
    letters = gaps[idx[:-k]]
    if words.min() < letters.max() * 1.3:
        return None, "词间距与字母间距区分不开"
    return {"word_gap": float(words.mean()), "letter_gap": float(np.median(letters))}, None


def parse_paren(cs):
    gs = groups_by_x(cs)
    if len(gs) < 3:
        return None, "应为 ( 内容 )"
    l, r = gs[0], gs[-1]
    mid = Bbox([c for g in gs[1:-1] for c in g.comps])
    return {"paren_h": (l.h + r.h) / 2, "content_h": mid.h, "below": mid.y0 - min(l.y0, r.y0)}, None


def parse_accent(cs):
    if len(cs) < 2:
        return None, "应为 字母 + 上方箭头"
    arrow_parts = [c for c in cs if c.cy > max(k.cy for k in cs) - 0.12]
    rest = [c for c in cs if c not in arrow_parts]
    if not rest:
        return None, "分不出字母与箭头"
    A, L = Bbox(arrow_parts), Bbox(rest)
    return {"gap": A.y0 - L.y1, "width_ratio": A.w / max(L.w, 1e-3), "skew": A.cx - L.cx}, None


PARSERS = {"frac": parse_frac, "sqrt": parse_sqrt, "binop": parse_binop, "spacing": parse_spacing,
           "sup": parse_sup, "sub": parse_sub, "words": parse_words, "paren": parse_paren, "accent": parse_accent}


def measure_sample(project: Project, s: Sample):
    a = project.load_alpha(s)
    cs = components(a, s.em_px, s.origin_px())
    f = PARSERS.get(s.parser)
    if f is None:
        return None, "未知解析器", cs
    if s.parser == "binop":
        r, err = f(cs, s.char)
    else:
        r, err = f(cs)
    return r, err, cs


def calibrate(project: Project, apply=True) -> dict:
    P = project.params
    norm = project.read_json("style", "norm.json") or {"g": 1.0}
    g = norm["g"]
    samples = [s for s in project.samples.values() if s.type == "calib" and s.status == "ok"]
    meas, errors = {}, {}
    for s in samples:
        r, err, cs = measure_sample(project, s)
        if r is None:
            errors[s.char] = err
        else:
            meas[s.char] = {k: (round(float(v), 4) if np.isscalar(v) else [round(float(x), 4) for x in v])
                            for k, v in r.items()}
        _overlay(project, s, cs, r, err)
    prop = {}

    def med(vals):
        vals = [v for v in vals if v is not None]
        return float(np.median(vals)) if vals else None

    fr = [meas[k] for k in ("frac1", "frac2") if k in meas]
    if fr:
        prop["math.frac_num_gap"] = med([m["num_gap"] for m in fr]) * g
        prop["math.frac_den_gap"] = med([m["den_gap"] for m in fr]) * g
        prop["math.frac_overhang"] = med([m["overhang"] for m in fr]) * g
        prop["math.rule_thickness"] = med([m["rule"] for m in fr]) * g
    sq = [meas[k] for k in ("sqrt1", "sqrt2", "sqrt3") if k in meas]
    if sq:
        prop["math.radical_gap"] = med([m["gap"] for m in sq]) * g
        prop["math.radical_overhang"] = med([m["overhang"] for m in sq]) * g
    axes = [meas[k]["axis"] for k in ("minus", "times", "cdot") if k in meas]
    if "rel" in meas:
        axes += [meas["rel"]["axis_plus"], meas["rel"]["axis_eq"]]
    if axes:
        prop["math.axis_height"] = med(axes) * g
    if "times" in meas:
        prop["math.times_size"] = max(meas["times"]["op_w"], meas["times"]["op_h"]) * g
    sw = P["style.math.stroke_width"]
    if "cdot" in meas and sw > 0:
        prop["math.cdot_size"] = meas["cdot"]["dot_d"] / sw
    # 运算符间距 → TeX 3/4/5mu 的缩放；可见墨迹间隙 = 空白 + 两侧字形留白
    sb = P["spacing.latin_sidebearing"] * (1 + 1.2)
    sc = []
    if "rel" in meas:
        sc += [(np.mean(meas["rel"]["bin_gaps"]) * g - sb) / (4 * TEX_MU),
               (np.mean(meas["rel"]["rel_gaps"]) * g - sb) / (5 * TEX_MU)]
    for k in ("minus", "times", "cdot"):
        if k in meas:
            sc.append(((meas[k]["gap_l"] + meas[k]["gap_r"]) / 2 * g - sb) / (4 * TEX_MU))
    if sc:
        prop["spacing.math_space_scale"] = med(sc)
    ss = []
    if "sub" in meas:
        prop["math.sub_shift"] = meas["sub"]["shift"] * g
        ss.append(meas["sub"]["sub_h"] / max(meas["sub"]["base_h"], 1e-3))
    if "sup" in meas:
        prop["math.sup_shift"] = meas["sup"]["shift"] * g
        r = _digit_over_x(project)
        ss.append(meas["sup"]["sup_h"] / max(meas["sup"]["base_h"] * r, 1e-3))
    if ss:
        prop["math.script_scale"] = med(ss)
        prop["math.scriptscript_scale"] = med(ss) * 0.8
    if "words" in meas:
        w = meas["words"]
        prop["spacing.latin_sidebearing"] = w["letter_gap"] / 2 * g
        prop["spacing.space_width"] = (w["word_gap"] - w["letter_gap"]) * g
    if "vec" in meas:
        prop["math.accent_gap"] = meas["vec"]["gap"] * g
    applied, rejected = {}, {}
    for k, v in prop.items():
        if v is None:
            continue
        p = REGISTRY[k]
        lo, hi = p.rng
        if not (lo <= v <= hi):
            rejected[k] = round(v, 4)
            continue
        v = round(v, 4)
        if apply and project.params.source(k) not in ("user", "agent"):
            project.params.set(k, v, "fit", "calibrate")
        applied[k] = v
    project.params.save()
    rep = {"measured": meas, "errors": errors, "applied": applied, "rejected_out_of_range": rejected, "g": g,
           "overlays": str(project.path("calibration"))}
    project.write_json(rep, "calibration", "calibration.json")
    _sheet(project, samples)
    return rep


def _digit_over_x(project):
    bc = project.by_char()
    try:
        h2 = np.median([s.metrics["bbox_em"][3] - s.metrics["bbox_em"][1] for s in bc["2"]])
        hx = np.median([s.metrics["bbox_em"][3] - s.metrics["bbox_em"][1] for s in bc["x"]])
        return float(np.clip(h2 / hx, 1.1, 2.2))
    except Exception:
        return 1.55


def _overlay(project, s, cs, r, err):
    import cv2
    a = project.load_alpha(s)
    img = cv2.cvtColor((255 - a * 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)
    rng = np.random.default_rng(1)
    for c in cs:
        col = tuple(int(v) for v in rng.integers(40, 220, 3))
        img[c.mask] = (np.array(img[c.mask]) * 0.3 + np.array(col) * 0.7).astype(np.uint8)
    ox, oy = s.origin_px()
    cv2.line(img, (0, int(oy)), (img.shape[1], int(oy)), (0, 160, 0), 1)
    txt = err if err else ", ".join(f"{k}={v:.3f}" for k, v in (r or {}).items() if np.isscalar(v))[:120]
    cv2.putText(img, s.char + ": " + "".join(ch if ord(ch) < 128 else "?" for ch in txt), (4, 16),
                cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 0, 200) if err else (120, 0, 0), 1, cv2.LINE_AA)
    project.path("calibration").mkdir(parents=True, exist_ok=True)
    cv2.imencode(".png", img)[1].tofile(str(project.path("calibration", f"overlay_{s.char}.png")))


def _sheet(project, samples):
    import cv2
    from .textdraw import contact_sheet
    items = []
    for s in samples:
        f = project.path("calibration", f"overlay_{s.char}.png")
        if f.exists():
            im = cv2.imdecode(np.fromfile(str(f), np.uint8), cv2.IMREAD_COLOR)
            items.append((s.char, im[:, :, ::-1]))
    if items:
        contact_sheet(items, cols=4, cell=360, label_size=18, title="数学校准页测量（彩色=连通域，绿线=基线）").save(
            project.path("calibration", "calibration_sheet.png"))


# ------------------------------------------------------------------ 合成“用户”的校准笔迹（演示/测试用）
CALIB_GT = {
    "const": {"AxisHeight": 280, "FractionNumeratorGapMin": 120, "FractionNumDisplayStyleGapMin": 120,
              "FractionDenominatorGapMin": 110, "FractionDenomDisplayStyleGapMin": 110,
              "RadicalVerticalGap": 130, "RadicalDisplayStyleVerticalGap": 130, "ScriptPercentScaleDown": 64,
              "SuperscriptShiftUp": 420, "SubscriptShiftDown": 210, "SubscriptTopMax": 380},
    "params": {"math.frac_overhang": 0.10, "math.radical_overhang": 0.12, "spacing.math_space_scale": 1.5,
               "math.sup_shift": 0.42, "math.sub_shift": 0.21, "math.radical_gap": 0.13, "math.accent_gap": 0.07,
               "math.delimiter_factor": 901, "math.delimiter_shortfall": 0.1},
    "write_scale": 0.95,
}


class _DictParams(dict):
    def __getitem__(self, k):
        if k in self:
            return dict.__getitem__(self, k)
        return REGISTRY[k].default


def synth_calib_writer(project: Project, gt=CALIB_GT):
    """返回 writer(img, cell, em_px, rng)：用“真值风格”的笔画按迷你 TeX 的排版位置写入校准格。"""
    from .basesource import FONT_DIR
    from .mathlayout import Layout, MathFont
    from .strokes import render_strokes
    from .synth import GT_STYLE, paste_ink, styled_strokes
    from .charsets import script_of
    F = MathFont(FONT_DIR / "DejaVuMathTeXGyre.ttf")
    F.const.update(gt["const"])
    L = Layout(F, _DictParams(gt["params"]), slant_deg=0)
    rev = {g: chr(u) for u, g in F.cmap.items()}
    for base, lst in F.vvar.items():
        for vn, _ in lst:
            rev.setdefault(vn, rev.get(base))
    ws = gt["write_scale"] / 1000.0

    def writer(img, cell, em_px, rng):
        disp = "frac" in cell["latex"]
        box = L.layout(cell["latex"], display=disp)
        x_off = 0.22
        bx, by, bw, bh = cell["box"]
        x0e, _, _, y1e = cell["em_box"]
        pen = GT_STYLE["latin"]["stroke_width"]
        strokes_all = []
        for it in box.items:
            if it[0] == "glyph":
                _, x, y, gname, k, sx = it
                ch = rev.get(gname)
                if not ch:
                    continue
                sc = script_of(ch)
                st = dict(GT_STYLE.get(sc, GT_STYLE["latin"]), slant_deg=0 if sc == "math" else 6)
                strokes, _ = styled_strokes(ch, st, sc, rng)
                if not strokes:
                    continue
                adv, gx0, gy0, gx1, gy1 = F.metrics(gname)
                tx0, tx1 = (x + gx0 * k * sx) * ws + x_off, (x + gx1 * k * sx) * ws + x_off
                ty0, ty1 = (y + gy0 * k) * ws, (y + gy1 * k) * ws
                pts = np.vstack(strokes)
                sx0, sy0 = pts.min(0)
                sx1, sy1 = pts.max(0)
                fx = (tx1 - tx0 - pen) / max(sx1 - sx0, 1e-3) if (tx1 - tx0) > pen * 1.5 else 0.0
                fy = (ty1 - ty0 - pen) / max(sy1 - sy0, 1e-3) if (ty1 - ty0) > pen * 1.5 else 0.0
                cxs, cys = (tx0 + tx1) / 2, (ty0 + ty1) / 2
                for s in strokes:
                    q = s.copy()
                    q[:, 0] = (q[:, 0] - (sx0 + sx1) / 2) * fx + cxs
                    q[:, 1] = (q[:, 1] - (sy0 + sy1) / 2) * fy + cys
                    strokes_all.append(q)
            else:
                _, x, y, w, t = it
                yc = (y + t / 2) * ws
                xa, xb = x * ws + x_off + pen / 2, (x + w) * ws + x_off - pen / 2
                strokes_all.append(np.array([[xa, yc], [(xa + xb) / 2, yc + 0.004], [xb, yc]]))
        if not strokes_all:
            return
        a, (ox, oy) = render_strokes(strokes_all, dict(GT_STYLE["latin"], pressure_var=0.05), em_px, rng,
                                     width_em=pen)
        paste_ink(img, a, bx + (0 - x0e) * em_px - ox, by + y1e * em_px - oy)

    return writer
