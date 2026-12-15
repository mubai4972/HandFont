"""字形工厂：把“手写样本 / 风格生成 / 组合字 / 数学尺寸变体”统一成字体单位下的 GlyphRec。

坐标链：样本盒内 em → (全局映射 norm: 缩放 g + 汉字居中) → 字体 em → ×1000 字体单位。
生成字与手写字走同一条映射，保证混排时大小、粗细一致。
"""
from __future__ import annotations

import hashlib
import math
import unicodedata
from dataclasses import dataclass, field

import cv2
import numpy as np

from .basesource import BaseGlyphs, default_base
from .charsets import MATH_CLASS, glyph_name, keeps_position, script_of
from .project import Project, Sample
from .strokes import (WobbleField, alpha_to_strokes_em, geometric_transform, glyph_center, render_strokes,
                      stroke_jitter)
from .style import compute_norm
from .vectorize import alpha_to_outline, outline_bounds, transform_outline

AXIS_CENTERED = {"bin", "rel", "op", "radical_no"}
COMBINING_TO_SPACING = {"̄": "ˉ", "́": "ˊ", "̌": "ˇ", "̀": "ˋ", "̈": "¨", "̂": "ˆ",
                        "̃": "˜", "̇": "˙", "̊": "˚"}
ROMAN = {"Ⅰ": "I", "Ⅱ": "II", "Ⅲ": "III", "Ⅳ": "IV", "Ⅴ": "V", "Ⅵ": "VI", "Ⅶ": "VII", "Ⅷ": "VIII", "Ⅸ": "IX",
         "Ⅹ": "X", "Ⅺ": "XI", "Ⅻ": "XII", "ⅰ": "i", "ⅱ": "ii", "ⅲ": "iii", "ⅳ": "iv", "ⅴ": "v", "ⅵ": "vi",
         "ⅶ": "vii", "ⅷ": "viii", "ⅸ": "ix", "ⅹ": "x", "ⅺ": "xi", "ⅻ": "xii"}
STRETCHY = {"(": "delim", ")": "delim", "[": "delim", "]": "delim", "{": "delim", "}": "delim", "⟨": "delim",
            "⟩": "delim", "|": "bar", "‖": "bar", "√": "radical", "∫": "integral", "∮": "integral",
            "∬": "integral", "∑": "bigop", "∏": "bigop"}


@dataclass
class GlyphRec:
    name: str
    char: str | None
    outline: list
    advance: int
    source: str
    script: str
    meta: dict = field(default_factory=dict)

    def bounds(self):
        return outline_bounds(self.outline)


def _seed(ch, variant=0):
    return int(hashlib.md5(f"{ch}:{variant}".encode()).hexdigest()[:8], 16)


def _affine(sx, tx, sy, ty):
    return np.array([[sx, 0, tx], [0, sy, ty]], float)


class GlyphFactory:
    def __init__(self, project: Project, base: BaseGlyphs | None = None):
        self.project = project
        self.P = project.params
        self.base = base or default_base()
        self.norm = project.read_json("style", "norm.json") or compute_norm(project)
        self.g = self.norm["g"]
        self.em_px = self.P["glyph.raster_em"]
        self.err = self.P["glyph.fit_error"]
        self.corner = self.P["glyph.corner_deg"]
        self._cache: dict[str, GlyphRec] = {}
        self.components = project.read_json("style", "components.json", default={})

    # ------------------------------------------------------------ 坐标映射
    def box_to_font_matrix(self, script) -> np.ndarray:
        """盒内 em → 字体 em 的 2x3 矩阵。"""
        g = self.g
        if script == "cjk":
            cx, cy = self.norm["cjk_center"]
            return _affine(g, 0.5 - g * cx, g, 0.38 - g * cy)
        return _affine(g, 0.0, g, 0.0)

    @staticmethod
    def _units(m_em):
        m = m_em.copy()
        m[:, 2] *= 1000.0
        return m

    # ------------------------------------------------------------ 手写样本 → 字形
    def user_glyph(self, s: Sample, name=None) -> GlyphRec:
        a = self.project.load_alpha(s)
        up = 2
        a2 = cv2.resize(a, None, fx=up, fy=up, interpolation=cv2.INTER_CUBIC)
        ox, oy = s.origin_px()
        out = alpha_to_outline(a2, s.em_px * up, (ox * up, oy * up), self.err / self.g, self.corner)
        sc = script_of(s.char)
        out = transform_outline(out, self._units(self.box_to_font_matrix(sc)))
        rec = GlyphRec(name or glyph_name(s.char), s.char, out, 0, "user", sc, {"sample": s.id})
        if sc == "cjk" and not keeps_position(s.char):
            self._fidelity_shift(rec)
        return self.finalize(rec)

    def _fidelity_shift(self, rec: GlyphRec):
        f = self.P["preprocess.position_fidelity"]
        b = rec.bounds()
        if not b:
            return
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        dx, dy = (1 - f) * (500 - cx), (1 - f) * (380 - cy)
        rec.outline = transform_outline(rec.outline, _affine(1, dx, 1, dy))

    # ------------------------------------------------------------ 风格生成
    def styled_strokes(self, ch, variant=0, deterministic=False):
        strokes, info = self.base.strokes(ch)
        sc = script_of(ch)
        if not strokes:
            return [], sc, info
        st = self.P.style(sc)
        rng = np.random.default_rng(_seed(ch, variant))
        if deterministic:
            st = dict(st, wobble=0, stroke_jitter=0, stroke_rot_jitter=0, pressure_var=0)
        c, R = glyph_center(strokes, sc)
        wob = WobbleField(st["wobble"], st["wobble_freq"], rng)
        out = []
        face = (self.components.get("face") if sc == "cjk" and info.get("source") == "makemeahanzi" else None)
        params = dict(st,offset_x=0,offset_y=0) if face else st
        for s in strokes:
            s2 = stroke_jitter(s, st, rng) if sc == "cjk" and not deterministic else s
            out.append(wob(geometric_transform(s2, params, c, R, sc)))
        if face:
            from .components import normalize_photo
            out = normalize_photo(out,sc,st,c,R,face)
        if sc == 'cjk' and self.components and info.get("source")=="makemeahanzi":
            from .components import transform
            out, parts = transform(ch,out,self.components,self.P["style.component_strength"])
            info = dict(info,parts=parts)
        m = self.box_to_font_matrix(sc)
        out = [s @ m[:, :2].T + m[:, 2] for s in out]
        return out, sc, info

    def strokes_to_outline(self, strokes_font_em, width_font_em, st: dict, seed=0, widths=None):
        """字体 em 坐标下的笔画 → 字体单位轮廓（笔宽恒定，用于生成与尺寸变体）。"""
        rng = np.random.default_rng(seed)
        a, org = render_strokes(strokes_font_em, st, self.em_px, rng, width_em=width_font_em, widths=widths)
        return alpha_to_outline(a, self.em_px, org, self.err, self.corner)

    def gen_glyph(self, ch, variant=0, name=None) -> GlyphRec | None:
        strokes, sc, info = self.styled_strokes(ch, variant)
        if not strokes:
            return None
        st = self.P.style(sc)
        w = st["stroke_width"] * self.g
        widths = None
        if sc == 'cjk' and self.components and info.get("source")=="makemeahanzi":
            from .components import pen_widths
            orig, _ = self.base.strokes(ch)
            widths = pen_widths(orig, self.components, w, self.P["style.component_strength"])
        out = self.strokes_to_outline(strokes, w, st, _seed(ch, variant) + 1, widths=widths)
        rec = GlyphRec(name or glyph_name(ch) + (f".alt{variant}" if variant else ""), ch if not variant else None,
                       out, 0, "generated", sc, {"base": info["source"],"components":info.get("parts",[])})
        return self.finalize(rec)

    # ------------------------------------------------------------ 间距与定位
    def finalize(self, rec: GlyphRec, axis_center: bool | None = None) -> GlyphRec:
        P = self.P
        b = rec.bounds()
        ch = rec.char or ""
        if b is None:
            rec.advance = int(P["spacing.space_width"] * 1000)
            return rec
        x0, y0, x1, y1 = b
        if rec.script == "cjk":
            rec.advance = int(P["spacing.cjk_advance"] * 1000)
            return rec
        sb = P["spacing.latin_sidebearing"] * 1000
        cls = MATH_CLASS.get(ch)
        if axis_center is None:
            axis_center = rec.script == "math" and cls in ("bin", "rel") and ch not in "<>"
        dy = 0.0
        if axis_center:
            dy = P["math.axis_height"] * 1000 - (y0 + y1) / 2
        if cls in ("bin", "rel"):
            sb *= 1.2
        dx = sb - x0
        rec.outline = transform_outline(rec.outline, _affine(1, dx, 1, dy))
        rec.advance = int(round(x1 - x0 + 2 * sb))
        if rec.script == "digit" and P["spacing.digit_tabular"]:
            rec.meta["tabular"] = True
        return rec

    # ------------------------------------------------------------ 组合字：带调拼音/西文重音、罗马数字
    def compose(self, ch, get) -> GlyphRec | None:
        """get(char) -> GlyphRec（已完成的基础字形）。"""
        if ch in ROMAN:
            parts = [get(c) for c in ROMAN[ch]]
            if any(p is None for p in parts):
                return None
            out, x = [], 0.0
            sb = self.P["spacing.latin_sidebearing"] * 1000
            for k, p in enumerate(parts):
                out += transform_outline(p.outline, _affine(1, x - (sb * 0.6 if k else 0), 1, 0))
                x += p.advance - (sb * 1.2 if k else sb * 0.6)
            rec = GlyphRec(glyph_name(ch), ch, out, 0, "composed", "latin", {"parts": ROMAN[ch]})
            return self.finalize(rec)
        d = unicodedata.normalize("NFD", ch)
        if len(d) < 2 or d[0] == ch:
            return None
        base = get(d[0])
        marks = [get(COMBINING_TO_SPACING.get(m, m)) for m in d[1:]]
        if base is None or any(m is None for m in marks):
            return None
        out = list(base.outline)
        if d[0] in "ij":
            # 去掉 i/j 的点（最高的小轮廓）
            bs = [outline_bounds([c]) for c in out]
            top = max(range(len(out)), key=lambda i: bs[i][1])
            if len(out) > 1 and (bs[top][3] - bs[top][1]) < 250:
                out = [c for i, c in enumerate(out) if i != top]
        bb = outline_bounds(out)
        cx = (bb[0] + bb[2]) / 2
        y = bb[3] + 50
        for m in marks:
            mb = m.bounds()
            if mb is None:
                continue
            dx = cx - (mb[0] + mb[2]) / 2
            dy = y - mb[1]
            out += transform_outline(m.outline, _affine(1, dx, 1, dy))
            y += (mb[3] - mb[1]) + 40
        rec = GlyphRec(glyph_name(ch), ch, out, 0, "composed", script_of(d[0]), {"parts": d})
        return self.finalize(rec)

    # ------------------------------------------------------------ 数学：保笔宽的尺寸变体
    def source_strokes(self, ch, sample: Sample | None):
        """可伸缩符号的骨架（字体 em 坐标）+ 笔宽（字体 em）。优先用手写样本。"""
        sc = script_of(ch)
        if sample is not None:
            a = self.project.load_alpha(sample)
            strokes, w = alpha_to_strokes_em(a, sample.em_px, sample.origin_px(), smooth_sigma_em=0.01)
            m = self.box_to_font_matrix(sc)
            strokes = [s @ m[:, :2].T + m[:, 2] for s in strokes]
            return strokes, w * self.g
        strokes, sc, _ = self.styled_strokes(ch, deterministic=True)
        return strokes, self.P.style("math")["stroke_width"] * self.g

    def math_variants(self, ch, sample: Sample | None, base_name: str) -> tuple[list[GlyphRec], list]:
        kind = STRETCHY.get(ch)
        if kind is None:
            return [], []
        strokes, w = self.source_strokes(ch, sample)
        if not strokes:
            return [], []
        P = self.P
        st = dict(P.style("math"), wobble=0, pressure_var=0.04)
        pts = np.vstack(strokes)
        y0, y1 = pts[:, 1].min(), pts[:, 1].max()
        x0, x1 = pts[:, 0].min(), pts[:, 0].max()
        h0 = max(y1 - y0, 1e-3)
        axis = P["math.axis_height"]
        growth = P["math.variant_growth"]
        n = P["math.variant_count"]
        recs, table = [], []
        hink = h0 + w
        if kind in ("delim", "bar"):
            plan = [(k, hink * growth ** k) for k in range(1, n)]
        elif kind == "radical":
            plan = [(k, 0.75 * growth ** k) for k in range(n)]      # k=0 替换文本里的 √，保证横线衔接
        elif kind == "integral":
            plan = [(1, P["math.display_op_height"] * 1.45)]
        else:
            plan = [(1, P["math.display_op_height"])]
        for k, H in plan:
            sy = (H - w) / max(h0, 1e-3)
            new = []
            for s in strokes:
                q = s.copy()
                if kind == "radical":
                    q = self._radical_warp(q, pts, sy)
                else:
                    sx = {"delim": sy ** 0.35, "bar": 1.0, "integral": sy ** 0.55, "bigop": sy ** 0.85}[kind]
                    q[:, 0] = (q[:, 0] - (x0 + x1) / 2) * sx + (x0 + x1) / 2
                    q[:, 1] = (q[:, 1] - (y0 + y1) / 2) * sy + (y0 + y1) / 2
                new.append(q)
            out = self.strokes_to_outline(new, w, st, 1000 + k)
            nm = base_name if k == 0 else f"{base_name}.v{k}"
            rec = GlyphRec(nm, None, out, 0, "variant", "math", {"of": ch, "size": k})
            rec = self.finalize(rec, axis_center=False)
            b = rec.bounds()
            if kind == "radical":
                # 顶端与横线衔接：前进宽度 = 右上端点；k=0 坐在基线附近，变体以数学轴为中心
                ty = (-0.05 * 1000 - b[1]) if k == 0 else (axis * 1000 - (b[1] + b[3]) / 2)
                rec.outline = transform_outline(rec.outline, _affine(1, 0, 1, ty))
                b = rec.bounds()
                rec.advance = int(b[2] - w * 1000 * 0.35)
                rec.meta["rule_top"] = b[3]
                if k == 0:
                    rec.char = ch
            else:
                ty = axis * 1000 - (b[1] + b[3]) / 2
                rec.outline = transform_outline(rec.outline, _affine(1, 0, 1, ty))
            b = rec.bounds()
            recs.append(rec)
            table.append((nm, int(round(b[3] - b[1]))))
        return recs, table

    @staticmethod
    def _radical_warp(q, allpts, sy):
        """根号：对勾小幅放大，长斜笔按目标高度拉长（手写里大根号的“勾”并不跟着等比变大）。"""
        ib = int(np.argmin(allpts[:, 1]))
        xb, yb = allpts[ib]
        q = q.copy()
        left = q[:, 0] < xb
        tick_s = sy ** 0.35
        q[left, 0] = xb + (q[left, 0] - xb) * tick_s
        q[left, 1] = yb + (q[left, 1] - yb) * tick_s
        r = ~left
        q[r, 0] = xb + (q[r, 0] - xb) * sy ** 0.3
        q[r, 1] = yb + (q[r, 1] - yb) * sy
        return q
