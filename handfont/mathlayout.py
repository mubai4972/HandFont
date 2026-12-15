"""迷你 TeX：LaTeX 子集 → 盒子排版 → 绘制清单（机械层，参数来自字体 MATH 表 + 参数层）。

借鉴：
  - TeX 的原子分类与间距表（TeXbook 第 18 章 / 附录 G：Ord/Op/Bin/Rel/Open/Close/Punct/Inner，3/4/5 mu）
  - 样式切换 D→T→S→SS，上下标/分子分母用“压缩样式”(cramped)
  - OpenType MATH（MathML Core 的排版算法）：分数/根号/上下标/大型运算符/自适应括号 的各项常数与尺寸变体
任何带 MATH 表的字体都能用（可用 DejaVu Math TeX Gyre 做对照验证），用户手写字体当然也行。

绘制清单单位：字体单位（em=1000），y 向上，基线 y=0。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np
from fontTools.pens.basePen import BasePen
from fontTools.pens.boundsPen import BoundsPen
from fontTools.ttLib import TTFont

from .charsets import EQUIVALENT, MATH_CLASS, TEX_COMMANDS

D, T, S, SS = 0, 1, 2, 3
FUNCS = set("sin cos tan cot sec csc sinh cosh tanh arcsin arccos arctan log ln lg exp lim max min sup inf det "
            "arg deg gcd Pr dim ker hom mod".split())
LIMIT_FUNCS = {"lim", "max", "min", "sup", "inf", "det", "gcd", "Pr"}
BIG_OPS = {"sum": "∑", "prod": "∏", "int": "∫", "iint": "∬", "oint": "∮", "bigcup": "∪", "bigcap": "∩"}
ACCENTS = {"vec": "→", "hat": "ˆ", "widehat": "ˆ", "bar": "ˉ", "dot": "˙", "ddot": "¨", "tilde": "˜",
           "widetilde": "˜", "check": "ˇ"}
SPACES = {",": 3 / 18, ":": 4 / 18, ";": 5 / 18, "!": -3 / 18, " ": 0.3, "quad": 1.0, "qquad": 2.0,
          "enspace": 0.5, "thinspace": 3 / 18}
SP_TABLE = {
    "ord": {"ord": 0, "op": 1, "bin": -2, "rel": -3, "open": 0, "close": 0, "punct": 0, "inner": -1},
    "op": {"ord": 1, "op": 1, "bin": 0, "rel": -3, "open": 0, "close": 0, "punct": 0, "inner": -1},
    "bin": {"ord": -2, "op": -2, "bin": 0, "rel": 0, "open": -2, "close": 0, "punct": 0, "inner": -2},
    "rel": {"ord": -3, "op": -3, "bin": 0, "rel": 0, "open": -3, "close": 0, "punct": 0, "inner": -3},
    "open": {k: 0 for k in ("ord", "op", "bin", "rel", "open", "close", "punct", "inner")},
    "close": {"ord": 0, "op": 1, "bin": -2, "rel": -3, "open": 0, "close": 0, "punct": 0, "inner": -1},
    "punct": {"ord": -1, "op": -1, "bin": 0, "rel": -1, "open": -1, "close": -1, "punct": -1, "inner": -1},
    "inner": {"ord": -1, "op": 1, "bin": -2, "rel": -3, "open": -1, "close": 0, "punct": -1, "inner": -1},
}  # 负数 = 仅在 D/T 样式生效（TeX 表里带括号的项）；绝对值 1/2/3 = 3/4/5 mu
MU = {1: 3, 2: 4, 3: 5}


# =============================================================================== 字体
class _FlattenPen(BasePen):
    def __init__(self, glyphSet, steps=8):
        super().__init__(glyphSet)
        self.polys, self.cur, self.steps = [], [], steps

    def _moveTo(self, p):
        self.cur = [p]

    def _lineTo(self, p):
        self.cur.append(p)

    def _curveToOne(self, p1, p2, p3):
        p0 = self.cur[-1]
        for t in np.linspace(0, 1, self.steps + 1)[1:]:
            mt = 1 - t
            self.cur.append(tuple(mt ** 3 * np.array(p0) + 3 * mt ** 2 * t * np.array(p1) +
                                  3 * mt * t ** 2 * np.array(p2) + t ** 3 * np.array(p3)))

    def _qCurveToOne(self, p1, p2):
        p0 = self.cur[-1]
        for t in np.linspace(0, 1, self.steps + 1)[1:]:
            mt = 1 - t
            self.cur.append(tuple(mt ** 2 * np.array(p0) + 2 * mt * t * np.array(p1) + t ** 2 * np.array(p2)))

    def _closePath(self):
        if len(self.cur) > 2:
            self.polys.append(np.array(self.cur, float))
        self.cur = []

    _endPath = _closePath


class MathFont:
    def __init__(self, path):
        self.path = str(path)
        self.tt = TTFont(self.path, fontNumber=0)
        self.upm = self.tt["head"].unitsPerEm
        self.k = 1000.0 / self.upm                     # 统一换算到 em=1000
        self.cmap = self.tt.getBestCmap()
        self.hmtx = self.tt["hmtx"].metrics
        self.gs = self.tt.getGlyphSet()
        self.const = {}
        self.vvar: dict[str, list[tuple[str, float]]] = {}
        self.hvar: dict[str, list[tuple[str, float]]] = {}
        if "MATH" in self.tt:
            m = self.tt["MATH"].table
            c = m.MathConstants
            from fontTools.ttLib.tables import otData
            names = [f[1] for nm, fields in otData.otData if nm == "MathConstants" for f in fields]
            for name in names:
                v = getattr(c, name, None)
                if v is None:
                    continue
                v = getattr(v, "Value", v)
                if isinstance(v, (int, float)):
                    self.const[name] = v * (1 if "Percent" in name else self.k)
            mv = m.MathVariants
            if mv:
                for cov, cons, dst in ((mv.VertGlyphCoverage, mv.VertGlyphConstruction, self.vvar),
                                       (mv.HorizGlyphCoverage, mv.HorizGlyphConstruction, self.hvar)):
                    if cov is None:
                        continue
                    for g, gc in zip(cov.glyphs, cons):
                        dst[g] = [(r.VariantGlyph, r.AdvanceMeasurement * self.k) for r in (gc.MathGlyphVariantRecord or [])]
        self._defaults()
        self._mcache = {}
        self._pcache = {}
        self.fallback = None          # callable(ch) -> 动态生成的字形名（字体里缺字时现场生成）

    def _defaults(self):
        dflt = {"ScriptPercentScaleDown": 70, "ScriptScriptPercentScaleDown": 50, "AxisHeight": 250,
                "FractionRuleThickness": 50, "FractionNumeratorShiftUp": 450, "FractionDenominatorShiftDown": 350,
                "FractionNumeratorDisplayStyleShiftUp": 680, "FractionDenominatorDisplayStyleShiftDown": 690,
                "FractionNumeratorGapMin": 50, "FractionDenominatorGapMin": 50,
                "FractionNumDisplayStyleGapMin": 150, "FractionDenomDisplayStyleGapMin": 150,
                "RadicalVerticalGap": 60, "RadicalDisplayStyleVerticalGap": 150, "RadicalRuleThickness": 50,
                "RadicalExtraAscender": 50, "RadicalKernBeforeDegree": 280, "RadicalKernAfterDegree": -500,
                "RadicalDegreeBottomRaisePercent": 60, "SuperscriptShiftUp": 360, "SuperscriptShiftUpCramped": 290,
                "SuperscriptBottomMin": 110, "SuperscriptBaselineDropMax": 250, "SubscriptShiftDown": 160,
                "SubscriptTopMax": 360, "SubscriptBaselineDropMin": 50, "SubSuperscriptGapMin": 200,
                "SuperscriptBottomMaxWithSubscript": 360, "SpaceAfterScript": 50, "UpperLimitGapMin": 110,
                "UpperLimitBaselineRiseMin": 200, "LowerLimitGapMin": 170, "LowerLimitBaselineDropMin": 600,
                "DisplayOperatorMinHeight": 1300, "DelimitedSubFormulaMinHeight": 1300, "AccentBaseHeight": 450,
                "OverbarVerticalGap": 150, "OverbarRuleThickness": 50, "OverbarExtraAscender": 50}
        for k, v in dflt.items():
            self.const.setdefault(k, v)

    def glyph(self, ch: str) -> str | None:
        for c in (ch, EQUIVALENT.get(ch, ch)):
            if len(c) == 1 and ord(c) in self.cmap:
                return self.cmap[ord(c)]
        if self.fallback is not None and len(ch) == 1:
            return self.fallback(ch)
        return None

    def register_dynamic(self, name, polys, advance):
        """注册一个不在字体文件里的字形（字体单位，em=1000 下的折线）。"""
        pts = np.vstack(polys) if polys else np.zeros((1, 2))
        self._pcache[name] = polys
        self._mcache[name] = (advance, float(pts[:, 0].min()), float(pts[:, 1].min()),
                              float(pts[:, 0].max()), float(pts[:, 1].max()))
        self.hmtx[name] = (int(advance / self.k), 0)

    def metrics(self, g):
        """(advance, xmin, ymin, xmax, ymax)，em=1000 单位。"""
        if g in self._mcache:
            return self._mcache[g]
        bp = BoundsPen(self.gs)
        self.gs[g].draw(bp)
        adv = self.hmtx[g][0] * self.k
        b = bp.bounds or (0, 0, 0, 0)
        r = (adv, b[0] * self.k, b[1] * self.k, b[2] * self.k, b[3] * self.k)
        self._mcache[g] = r
        return r

    def polys(self, g):
        if g not in self._pcache:
            p = _FlattenPen(self.gs)
            self.gs[g].draw(p)
            self._pcache[g] = [q * self.k for q in p.polys]
        return self._pcache[g]

    def variant_for_height(self, g, need):
        """最小的、总高度 ≥ need 的竖直变体；没有则返回最大的，并给出补充缩放比。"""
        lst = self.vvar.get(g) or [(g, self._height(g))]
        for name, h in lst:
            if h >= need - 1e-6:
                return name, 1.0
        name, h = lst[-1]
        return name, max(1.0, need / max(h, 1.0))

    def _height(self, g):
        m = self.metrics(g)
        return m[4] - m[2]


# =============================================================================== 解析
class ParseError(ValueError):
    pass


def tokenize(s: str):
    toks, i = [], 0
    while i < len(s):
        c = s[i]
        if c == "\\":
            j = i + 1
            if j < len(s) and s[j].isalpha():
                while j < len(s) and s[j].isalpha():
                    j += 1
                toks.append(s[i:j])
                i = j
            else:
                toks.append(s[i:j + 1])
                i = j + 1
            continue
        if c.isspace():
            toks.append(" ")
            i += 1
            continue
        toks.append(c)
        i += 1
    return toks


class Parser:
    def __init__(self, s):
        self.t = tokenize(s)
        self.i = 0

    def peek(self, skip_ws=True):
        while skip_ws and self.i < len(self.t) and self.t[self.i] == " ":
            self.i += 1
        return self.t[self.i] if self.i < len(self.t) else None

    def next(self):
        tok = self.peek()
        self.i += 1
        return tok

    def parse(self):
        nodes = self.parse_list()
        if self.peek() is not None:
            raise ParseError(f"多余的符号：{self.peek()}")
        return ("group", nodes)

    def parse_list(self, stop=("}",)):
        nodes = []
        while True:
            tok = self.peek()
            if tok is None or tok in stop or tok == "\\right":
                return nodes
            atom = self.parse_atom()
            if atom is None:
                continue
            atom = self.parse_scripts(atom)
            nodes.append(atom)

    def parse_scripts(self, base):
        sup = sub = None
        limits = None
        while True:
            tok = self.peek()
            if tok in ("\\limits", "\\nolimits"):
                self.next()
                limits = tok == "\\limits"
                continue
            if tok == "^":
                self.next()
                sup = self.parse_arg()
            elif tok == "_":
                self.next()
                sub = self.parse_arg()
            elif tok == "'":
                n = 0
                while self.peek() == "'":
                    self.next()
                    n += 1
                base = ("group", [base] + [("prime",)] * n)
            else:
                break
        if sup is None and sub is None and limits is None:
            return base
        if base[0] == "op":
            base = ("op", base[1], base[2] if limits is None else limits)
        return ("scripts", base, sup, sub)

    def parse_arg(self):
        tok = self.peek()
        if tok is None:
            raise ParseError("缺少参数")
        if tok == "{":
            self.next()
            nodes = self.parse_list()
            if self.next() != "}":
                raise ParseError("花括号不匹配")
            return ("group", nodes)
        return self.parse_atom()

    def raw_arg(self):
        if self.peek() != "{":
            return self.next() or ""
        self.next()
        depth, out = 1, []
        while self.i < len(self.t):
            tok = self.t[self.i]
            self.i += 1
            if tok == "{":
                depth += 1
            elif tok == "}":
                depth -= 1
                if depth == 0:
                    break
            out.append(tok)
        return "".join(out)

    def delim(self):
        tok = self.next()
        if tok is None:
            raise ParseError("\\left/\\right 后缺定界符")
        if tok == ".":
            return None
        if tok.startswith("\\"):
            name = tok[1:]
            return {"{": "{", "}": "}", "|": "‖", "langle": "⟨", "rangle": "⟩", "lbrace": "{", "rbrace": "}",
                    "vert": "|", "Vert": "‖", "lvert": "|", "rvert": "|", "lfloor": "⌊", "rfloor": "⌋",
                    "lceil": "⌈", "rceil": "⌉"}.get(name, TEX_COMMANDS.get(name, "("))
        return tok

    def parse_atom(self):
        tok = self.next()
        if tok == "{":
            nodes = self.parse_list()
            if self.next() != "}":
                raise ParseError("花括号不匹配")
            return ("group", nodes)
        if tok in ("^", "_"):
            raise ParseError("上下标前缺少底")
        if tok.startswith("\\") and len(tok) > 1:
            name = tok[1:]
            if name in ("frac", "dfrac", "tfrac", "cfrac"):
                a, b = self.parse_arg(), self.parse_arg()
                return ("frac", a, b, {"dfrac": D, "tfrac": T}.get(name))
            if name == "sqrt":
                idx = None
                if self.peek() == "[":
                    self.next()
                    idx = ("group", self.parse_list(stop=("]",)))
                    self.next()
                return ("sqrt", self.parse_arg(), idx)
            if name == "left":
                l = self.delim()
                body = self.parse_list()
                if self.next() != "\\right":
                    raise ParseError("\\left 缺少对应的 \\right")
                r = self.delim()
                return ("leftright", l, ("group", body), r)
            if name in ACCENTS:
                return ("accent", name, self.parse_arg())
            if name in ("overline", "underline"):
                return (name, self.parse_arg())
            if name in ("text", "mathrm", "textrm", "operatorname", "mathit", "mbox"):
                txt = self.raw_arg()
                if name == "operatorname":
                    return ("op", txt, None)
                return ("text", txt)
            if name in ("mathbf", "boldsymbol", "mathbb", "mathcal", "mathsf", "bm"):
                return self.parse_arg()
            if name in FUNCS:
                return ("op", name, name in LIMIT_FUNCS or None)
            if name in BIG_OPS:
                return ("op", BIG_OPS[name], name in ("sum", "prod", "bigcup", "bigcap"))
            if name in SPACES:
                return ("space", SPACES[name])
            if name in ("displaystyle", "textstyle", "scriptstyle"):
                return ("style", {"displaystyle": D, "textstyle": T, "scriptstyle": S}[name])
            if name in ("left", "right", "big", "Big", "bigg", "Bigg", "bigl", "bigr", "Bigl", "Bigr"):
                return None
            if name in TEX_COMMANDS:
                return ("sym", TEX_COMMANDS[name])
            if name in ("{", "}", "|", "%", "$", "#", "&", "_"):
                return ("sym", {"|": "‖"}.get(name, name))
            raise ParseError(f"不支持的命令 \\{name}")
        if tok == "\\,":
            return ("space", SPACES[","])
        if tok in ("\\:", "\\;", "\\!", "\\ "):
            return ("space", SPACES[tok[1]])
        if tok == " ":
            return None
        if tok == "-":
            return ("sym", "−")
        if tok == "*":
            return ("sym", "∗") if False else ("sym", "*")
        return ("sym", tok)


def parse(latex: str):
    return Parser(latex).parse()


# =============================================================================== 盒子
@dataclass
class Box:
    w: float = 0.0
    h: float = 0.0
    d: float = 0.0
    items: list = field(default_factory=list)  # (kind, x, y, payload...)
    cls: str = "ord"
    is_char: bool = False

    def add(self, other: "Box", x, y):
        for it in other.items:
            kind = it[0]
            if kind == "glyph":
                _, gx, gy, g, s, sx = it
                self.items.append(("glyph", gx + x, gy + y, g, s, sx))
            elif kind == "rule":
                _, rx, ry, rw, rt = it
                self.items.append(("rule", rx + x, ry + y, rw, rt))


def _scale(style, F):
    if style <= T:
        return 1.0
    if style == S:
        return F.const["ScriptPercentScaleDown"] / 100.0
    return F.const["ScriptScriptPercentScaleDown"] / 100.0


def _sup_style(s):
    return S if s <= T else SS


def _num_style(s):
    return {D: T, T: S, S: SS, SS: SS}[s]


class Layout:
    def __init__(self, font: MathFont, params=None, slant_deg=0.0):
        self.F = font
        self.P = params
        self.slant = math.tan(math.radians(slant_deg))

    def p(self, key, default):
        try:
            return self.P[key] if self.P is not None else default
        except Exception:
            return default

    def c(self, name):
        return self.F.const[name]

    # -------------------------------------------------------------- 入口
    def layout(self, latex: str, display=False) -> Box:
        ast = parse(latex)
        return self.node(ast, D if display else T, False)

    def node(self, n, style, cramped) -> Box:
        kind = n[0]
        f = getattr(self, "lay_" + kind)
        return f(n, style, cramped)

    # -------------------------------------------------------------- 原子
    def glyph_box(self, ch, style, scale_extra=1.0, cls=None):
        F = self.F
        s = _scale(style, F) * scale_extra
        g = F.glyph(ch)
        if g is None:
            g = F.glyph("?") or ".notdef"
        adv, x0, y0, x1, y1 = F.metrics(g)
        b = Box(adv * s, max(y1, 0) * s, max(-y0, 0) * s, [("glyph", 0.0, 0.0, g, s, 1.0)],
                cls or MATH_CLASS.get(ch, "ord"), True)
        return b

    def lay_sym(self, n, style, cramped):
        ch = n[1]
        cls = MATH_CLASS.get(ch, "ord")
        if cls == "radical":
            cls = "ord"
        return self.glyph_box(ch, style, cls=cls)

    def lay_text(self, n, style, cramped):
        s = _scale(style, self.F)
        box = Box(cls="ord")
        x = 0.0
        sp = self.F.metrics(self.F.glyph(" "))[0] if self.F.glyph(" ") else 300
        for ch in n[1]:
            if ch == " ":
                x += sp * s
                continue
            gb = self.glyph_box(ch, style)
            box.add(gb, x, 0)
            box.h, box.d = max(box.h, gb.h), max(box.d, gb.d)
            x += gb.w
        box.w = x
        return box

    def lay_prime(self, n, style, cramped):
        """撇号：手写时直接写在字母右上角，用正文字号，不做上标位移。"""
        b = self.glyph_box("′", style, cls="ord")
        return b

    def lay_space(self, n, style, cramped):
        return Box(w=n[1] * 1000 * _scale(style, self.F), cls="space")

    def lay_style(self, n, style, cramped):
        return Box(cls="style:" + str(n[1]))

    def lay_group(self, n, style, cramped):
        return self.hlist(n[1], style, cramped)

    def hlist(self, nodes, style, cramped) -> Box:
        boxes = []
        st = style
        for nd in nodes:
            if nd[0] == "style":
                st = nd[1]
                continue
            boxes.append((self.node(nd, st, cramped), st))
        # Bin → Ord 规则
        clss = [b.cls for b, _ in boxes]
        real = [i for i, c in enumerate(clss) if c != "space"]
        for k, i in enumerate(real):
            if clss[i] != "bin":
                continue
            prev = clss[real[k - 1]] if k > 0 else None
            nxt = clss[real[k + 1]] if k + 1 < len(real) else None
            if prev in (None, "bin", "op", "rel", "open", "punct") or nxt in ("rel", "close", "punct"):
                clss[i] = "ord"
        out = Box(cls="ord")
        x = 0.0
        prev_cls = None
        scale_sp = self.p("spacing.math_space_scale", 1.0)
        for (b, st), c in zip(boxes, clss):
            if c != "space" and prev_cls is not None:
                v = SP_TABLE.get(prev_cls, {}).get(c, 0)
                if v != 0 and (v > 0 or st <= T):
                    x += MU[abs(v)] / 18 * 1000 * _scale(st, self.F) * scale_sp
            out.add(b, x, 0)
            out.h, out.d = max(out.h, b.h), max(out.d, b.d)
            x += b.w
            if c != "space":
                prev_cls = c
        out.w = x
        if len(boxes) == 1:
            out.cls = clss[0]
            out.is_char = boxes[0][0].is_char
        return out

    # -------------------------------------------------------------- 分数
    def lay_frac(self, n, style, cramped):
        _, num, den, force = n
        if force is not None:
            style = force
        s = _scale(style, self.F)
        disp = style == D
        nb = self.node(num, _num_style(style), cramped)
        db = self.node(den, _num_style(style), True)
        t = self.c("FractionRuleThickness") * s
        a = self.c("AxisHeight") * s
        u = self.c("FractionNumeratorDisplayStyleShiftUp" if disp else "FractionNumeratorShiftUp") * s
        v = self.c("FractionDenominatorDisplayStyleShiftDown" if disp else "FractionDenominatorShiftDown") * s
        gn = self.c("FractionNumDisplayStyleGapMin" if disp else "FractionNumeratorGapMin") * s
        gd = self.c("FractionDenomDisplayStyleGapMin" if disp else "FractionDenominatorGapMin") * s
        if (u - nb.d) - (a + t / 2) < gn:
            u = a + t / 2 + gn + nb.d
        if (a - t / 2) - (db.h - v) < gd:
            v = db.h - (a - t / 2) + gd
        ov = self.p("math.frac_overhang", 0.06) * 1000 * s
        pad = 0.06 * 1000 * s
        W = max(nb.w, db.w) + 2 * ov
        box = Box(W + 2 * pad, u + nb.h, v + db.d, cls="inner")
        box.add(nb, pad + (W - nb.w) / 2, u)
        box.add(db, pad + (W - db.w) / 2, -v)
        box.items.append(("rule", pad, a - t / 2, W, t))
        return box

    # -------------------------------------------------------------- 根号
    def lay_sqrt(self, n, style, cramped):
        _, body, idx = n
        F = self.F
        s = _scale(style, F)
        bb = self.node(body, style, True)
        t = self.c("RadicalRuleThickness") * s
        gap = self.c("RadicalDisplayStyleVerticalGap" if style == D else "RadicalVerticalGap") * s
        if self.P is not None:
            gap = max(gap, self.p("math.radical_gap", 0.08) * 1000 * s)
        extra = self.c("RadicalExtraAscender") * s
        target = bb.h + bb.d + gap + t
        g0 = F.glyph("√")
        if g0 is None:
            raise ParseError("字体里没有根号 √")
        g, sx = F.variant_for_height(g0, target / s)
        adv, x0, y0, x1, y1 = F.metrics(g)
        k = s * sx
        tot = (y1 - y0) * k
        if tot > target:
            gap += (tot - target) / 2
        top = bb.h + gap + t
        dy = top - y1 * k
        over = self.p("math.radical_overhang", 0.05) * 1000 * s
        box = Box(cls="ord")
        x = 0.0
        if idx is not None:
            ib = self.node(idx, SS, True)
            kb = self.c("RadicalKernBeforeDegree") * s
            ka = self.c("RadicalKernAfterDegree") * s
            raise_ = self.c("RadicalDegreeBottomRaisePercent") / 100 * tot
            iy = dy + y0 * k + raise_ + ib.d
            box.add(ib, kb, iy)
            box.h = max(box.h, iy + ib.h)
            x = max(0.0, kb + ib.w + ka)
        box.items.append(("glyph", x, dy, g, k, 1.0))
        rx = x + adv * k
        box.items.append(("rule", rx - t * 0.3, top - t, bb.w + over + t * 0.3, t))
        box.add(bb, rx, 0)
        box.w = rx + bb.w + over
        box.h = max(box.h, top + extra)
        box.d = max(bb.d, -(dy + y0 * k))
        return box

    # -------------------------------------------------------------- 上下标 / 大型运算符
    def lay_op(self, n, style, cramped):
        _, what, limits = n
        F = self.F
        s = _scale(style, F)
        if len(what) == 1:           # ∑ ∫ 等
            g0 = F.glyph(what)
            if g0 is None:
                return self.glyph_box(what, style, cls="op")
            g, sx = g0, 1.0
            if style == D:
                g, sx = F.variant_for_height(g0, self.c("DisplayOperatorMinHeight"))
            adv, x0, y0, x1, y1 = F.metrics(g)
            k = s * sx
            a = self.c("AxisHeight") * s
            dy = a - (y0 + y1) / 2 * k
            b = Box(adv * k, y1 * k + dy, -(y0 * k + dy), [("glyph", 0.0, dy, g, k, 1.0)], "op", False)
            b.limits = limits if limits is not None else False
            b.is_int = what in "∫∬∮"
            return b
        b = self.lay_text(("text", what), style, cramped)   # sin/lim 等直立函数名
        b.cls = "op"
        b.limits = bool(limits)
        b.is_int = False
        return b

    def lay_scripts(self, n, style, cramped):
        _, base, sup, sub = n
        F = self.F
        bb = self.node(base, style, cramped)
        s = _scale(style, F)
        if base[0] == "op" and getattr(bb, "limits", False) and style == D:
            return self._limits(bb, sup, sub, style, cramped)
        ss = _scale(_sup_style(style), F)
        box = Box(cls=bb.cls)
        box.add(bb, 0, 0)
        is_char = bb.is_char or base[0] == "sym"
        x = bb.w
        sup_x = x + (0.12 * 1000 * s if getattr(bb, "is_int", False) else 0) + self.slant * bb.h * 0.5
        sub_x = x - (0.08 * 1000 * s if getattr(bb, "is_int", False) else 0)
        u = v = 0.0
        spb = sbb = None
        if sup is not None:
            spb = self.node(sup, _sup_style(style), cramped)
            u = max(self.c("SuperscriptShiftUpCramped" if cramped else "SuperscriptShiftUp") * s,
                    spb.d + self.c("SuperscriptBottomMin") * s)
            if self.P is not None:
                u = max(u, self.p("math.sup_shift", 0.36) * 1000 * s * (0.8 if cramped else 1.0))
            if not is_char:
                u = max(u, bb.h - self.c("SuperscriptBaselineDropMax") * ss)
        if sub is not None:
            sbb = self.node(sub, _sup_style(style), True)
            v = max(self.c("SubscriptShiftDown") * s, sbb.h - self.c("SubscriptTopMax") * s)
            if self.P is not None:
                v = max(v, self.p("math.sub_shift", 0.16) * 1000 * s)
            if not is_char:
                v = max(v, bb.d + self.c("SubscriptBaselineDropMin") * ss)
        if spb is not None and sbb is not None:
            gap = (u - spb.d) - (sbb.h - v)
            gmin = self.c("SubSuperscriptGapMin") * s
            if gap < gmin:
                v += gmin - gap
                lim = self.c("SuperscriptBottomMaxWithSubscript") * s
                delta = lim - (u - spb.d)
                if delta > 0:
                    u += delta
                    v -= delta
        w = bb.w
        if spb is not None:
            box.add(spb, sup_x, u)
            box.h = max(bb.h, u + spb.h)
            w = max(w, sup_x + spb.w)
        if sbb is not None:
            box.add(sbb, sub_x, -v)
            box.d = max(bb.d, v + sbb.d)
            w = max(w, sub_x + sbb.w)
        box.h = max(box.h, bb.h)
        box.d = max(box.d, bb.d)
        box.w = w + self.c("SpaceAfterScript") * s
        return box

    def _limits(self, ob, sup, sub, style, cramped):
        s = _scale(style, self.F)
        box = Box(cls="op")
        parts = [ob]
        up = lo = None
        if sup is not None:
            up = self.node(sup, _sup_style(style), cramped)
            parts.append(up)
        if sub is not None:
            lo = self.node(sub, _sup_style(style), True)
            parts.append(lo)
        W = max(p.w for p in parts)
        box.add(ob, (W - ob.w) / 2, 0)
        box.h, box.d = ob.h, ob.d
        if up is not None:
            y = ob.h + max(self.c("UpperLimitBaselineRiseMin") * s, self.c("UpperLimitGapMin") * s + up.d)
            box.add(up, (W - up.w) / 2, y)
            box.h = y + up.h
        if lo is not None:
            y = ob.d + max(self.c("LowerLimitBaselineDropMin") * s, self.c("LowerLimitGapMin") * s + lo.h)
            box.add(lo, (W - lo.w) / 2, -y)
            box.d = y + lo.d
        box.w = W
        return box

    # -------------------------------------------------------------- 自适应括号
    def lay_leftright(self, n, style, cramped):
        _, l, body, r = n
        F = self.F
        s = _scale(style, F)
        bb = self.node(body, style, cramped)
        a = self.c("AxisHeight") * s
        delta = max(bb.h - a, bb.d + a)
        factor = self.p("math.delimiter_factor", 901)
        short = self.p("math.delimiter_shortfall", 0.1) * 1000 * s
        need = max(2 * delta * factor / 1000, 2 * delta - short)
        box = Box(cls="inner")
        x = 0.0
        for side, ch in (("l", l), ("body", None), ("r", r)):
            if side == "body":
                box.add(bb, x, 0)
                box.h, box.d = max(box.h, bb.h), max(box.d, bb.d)
                x += bb.w
                continue
            if ch is None:
                x += 0.12 * 1000 * s
                continue
            g0 = F.glyph(ch)
            if g0 is None:
                continue
            g, sx = F.variant_for_height(g0, need / s)
            adv, x0, y0, x1, y1 = F.metrics(g)
            k = s * sx
            dy = a - (y0 + y1) / 2 * k
            box.items.append(("glyph", x, dy, g, k, 1.0))
            box.h = max(box.h, y1 * k + dy)
            box.d = max(box.d, -(y0 * k + dy))
            x += adv * k
        box.w = x
        return box

    # -------------------------------------------------------------- 重音 / 上划线
    def lay_accent(self, n, style, cramped):
        _, name, body = n
        F = self.F
        s = _scale(style, F)
        bb = self.node(body, style, True)
        ch = ACCENTS[name]
        g = F.glyph(ch)
        box = Box(cls="ord")
        box.add(bb, 0, 0)
        box.w, box.h, box.d = bb.w, bb.h, bb.d
        if g is None:
            return box
        adv, x0, y0, x1, y1 = F.metrics(g)
        k = s
        sx = 1.0
        if name == "vec":
            k = s * 0.62
            target = max(0.42 * 1000 * s, bb.w * 0.85)
            sx = max(1.0, target / max((x1 - x0) * k, 1))
        base_h = max(bb.h, self.c("AccentBaseHeight") * s)
        gap = self.p("math.accent_gap", 0.05) * 1000 * s
        dy = base_h + gap - y0 * k
        cx = bb.w / 2 + self.slant * base_h * 0.6
        dx = cx - (x0 + x1) / 2 * k * sx
        box.items.append(("glyph", dx, dy, g, k, sx))
        box.h = max(bb.h, dy + y1 * k)
        return box

    def lay_overline(self, n, style, cramped):
        s = _scale(style, self.F)
        bb = self.node(n[1], style, True)
        t = self.c("OverbarRuleThickness") * s
        gap = self.c("OverbarVerticalGap") * s
        box = Box(bb.w, bb.h + gap + t + self.c("OverbarExtraAscender") * s, bb.d, cls="ord")
        box.add(bb, 0, 0)
        box.items.append(("rule", 0, bb.h + gap, bb.w, t))
        return box

    def lay_underline(self, n, style, cramped):
        s = _scale(style, self.F)
        bb = self.node(n[1], style, cramped)
        t = self.c("OverbarRuleThickness") * s
        gap = self.c("OverbarVerticalGap") * s
        box = Box(bb.w, bb.h, bb.d + gap + t, cls="ord")
        box.add(bb, 0, 0)
        box.items.append(("rule", 0, -bb.d - gap - t, bb.w, t))
        return box


# =============================================================================== 栅格化（预览/导出）
def render_box(font: MathFont, box: Box, px_per_em=120, margin=0.25, rule_round=True):
    """把排版结果画成墨迹覆盖率图（0..1）。规则线画成圆头粗线以接近手写。返回 (alpha, origin_px)。"""
    import cv2
    s = px_per_em / 1000.0
    m = margin * px_per_em
    W = int(math.ceil(box.w * s + 2 * m)) + 2
    H = int(math.ceil((box.h + box.d) * s + 2 * m)) + 2
    ox, oy = m, m + box.h * s
    img = np.zeros((H, W), np.uint8)
    SH = 4
    for it in box.items:
        if it[0] == "glyph":
            _, x, y, g, k, sx = it
            polys = []
            for p in font.polys(g):
                q = np.stack([(ox + (x + p[:, 0] * k * sx) * s), (oy - (y + p[:, 1] * k) * s)], 1)
                polys.append(np.round(q * (1 << SH)).astype(np.int32))
            if polys:
                cv2.fillPoly(img, polys, 255, cv2.LINE_AA, SH)
        else:
            _, x, y, w, t = it
            yc = oy - (y + t / 2) * s
            x0, x1 = ox + x * s, ox + (x + w) * s
            th = max(1, int(round(t * s)))
            if rule_round:
                cv2.line(img, (int(x0 * 16 + th * 8), int(yc * 16)), (int(x1 * 16 - th * 8), int(yc * 16)), 255, th,
                         cv2.LINE_AA, 4)
            else:
                cv2.rectangle(img, (int(x0), int(yc - t * s / 2)), (int(x1), int(yc + t * s / 2)), 255, -1)
    return img.astype(np.float32) / 255.0, (ox, oy)


def render_latex(font_path, latex, display=True, px_per_em=120, params=None, slant_deg=0.0):
    F = MathFont(font_path) if not isinstance(font_path, MathFont) else font_path
    L = Layout(F, params, slant_deg)
    box = L.layout(latex, display)
    return render_box(F, box, px_per_em), box
