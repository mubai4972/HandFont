"""组装字体（机械层）：OTF(CFF) + cmap + 间距 + 手写变体(salt) + OpenType MATH 表。

MATH 表借鉴 TeX 的数学字体参数（OpenType MATH 就是 TeX fontdimen 的标准化版本）：
轴高、分数线粗、根号间隙、上下标缩放/位移、大型运算符最小高度…… 以及可伸缩符号的尺寸变体。
外部排版器对这些表的支持各异，Word 与 TeX 的完整兼容性须单独验证。
"""
from __future__ import annotations

import hashlib
import json
import os
import pickle
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from fontTools.fontBuilder import FontBuilder
from fontTools.otlLib.builder import buildMathTable
from fontTools.pens.t2CharStringPen import T2CharStringPen

from .charsets import (ACCENT_MARKS, ASCII_PUNCT, CJK_PUNCT, COMPOSED_LATIN, DIGITS, EQUIVALENT, GREEK_LOWER,
                       GREEK_UPPER, LATIN_LOWER, LATIN_UPPER, MATH_TABLE, ROMAN_NUMERALS, cjk_charset, glyph_name)
from .generate import STRETCHY, GlyphFactory, GlyphRec
from .project import Project

ALIASES = {"µ": "μ", "Ω": "Ω", "Å": "Å", "·": "⋅", "∣": "|", "－": "−", "ϵ": "ε", "ϕ": "φ"}


def _style_hash(P, norm):
    keys = {k: v for k, v in ((k, P.get(k)) for k in P.values) if k.startswith(("style.", "glyph.", "spacing.", "math."))}
    blob = json.dumps([keys, norm], sort_keys=True, default=str)
    return hashlib.md5(blob.encode()).hexdigest()[:12]


def _gen_worker(args):
    root, chars = args
    from .project import Project as _P
    f = GlyphFactory(_P(root))
    out = []
    for ch in chars:
        try:
            r = f.gen_glyph(ch)
        except Exception as e:  # 单字失败不影响整体
            r = None
        out.append((ch, r))
    return out


def required_chars(P) -> list[str]:
    s = DIGITS + LATIN_UPPER + LATIN_LOWER + ASCII_PUNCT + GREEK_LOWER + GREEK_UPPER + ACCENT_MARKS + CJK_PUNCT
    s += "".join(c for c, *_ in MATH_TABLE)
    s += cjk_charset(P["font.charset"])
    return list(dict.fromkeys(s))


def collect_glyphs(project: Project, progress=None, workers=None) -> dict:
    P = project.params
    fac = GlyphFactory(project)
    recs: dict[str, GlyphRec] = {}
    alts: dict[str, list[str]] = {}
    stats = {"user": 0, "generated": 0, "composed": 0, "variant": 0, "alternate": 0}
    # 1) 手写样本优先
    by_char = project.by_char() if P["style.prefer_user_glyph"] else {}
    for ch, ss in by_char.items():
        ss = sorted(ss, key=lambda s: s.variant)
        nm = glyph_name(ch)
        try:
            recs[nm] = fac.user_glyph(ss[0], nm)
        except Exception:
            continue
        stats["user"] += 1
        for k, s in enumerate(ss[1:P["glyph.max_variants"]]):
            a = fac.user_glyph(s, f"{nm}.alt{k + 1}")
            a.char = None
            recs[a.name] = a
            alts.setdefault(nm, []).append(a.name)
            stats["alternate"] += 1
    # 2) 生成缺字（带缓存，多进程）
    need = [c for c in required_chars(P) if glyph_name(c) not in recs and c not in ROMAN_NUMERALS]
    cache_f = project.path("build", "glyph_cache.pkl")
    h = _style_hash(P, [fac.norm, project.read_json("style", "components.json", default={}), "2026.4"])
    cache = {}
    if cache_f.exists():
        try:
            data = pickle.loads(cache_f.read_bytes())
            if data.get("hash") == h:
                cache = data["glyphs"]
        except Exception:
            cache = {}
    todo = [c for c in need if c not in cache]
    if todo:
        workers = workers or max(1, min(8, os.cpu_count() or 2))
        chunks = [todo[i:i + 40] for i in range(0, len(todo), 40)]
        done = 0
        if workers > 1 and len(todo) > 60:
            with ProcessPoolExecutor(workers) as ex:
                for res in ex.map(_gen_worker, [(str(project.root), c) for c in chunks]):
                    for ch, r in res:
                        cache[ch] = r
                    done += len(res)
                    if progress:
                        progress(done, len(todo))
        else:
            for c in chunks:
                for ch, r in _gen_worker((str(project.root), c)):
                    cache[ch] = r
                done += len(c)
                if progress:
                    progress(done, len(todo))
        cache_f.write_bytes(pickle.dumps({"hash": h, "glyphs": cache}))
    for c in need:
        r = cache.get(c)
        if r is not None:
            recs[r.name] = r
            stats["generated"] += 1

    # 纯点号在字体骨架提取中易消失。保留点号并将尺寸和 × 的高度交给独立参数。
    from .vectorize import transform_outline
    for sym in "⋅×":
        name = glyph_name(sym)
        if sym in by_char:
            continue
        radius = P["math.cdot_size"] * P["style.math.stroke_width"] / 2
        if sym == "⋅":
            theta = np.arange(17) * np.pi / 8
            shape = np.array([.18 + .46 * radius * np.cos(theta), P["math.axis_height"]+
                              .46 * radius * np.sin(theta)]).T
            ol = fac.strokes_to_outline([shape], radius*1.10, dict(P.style("math"),end_taper=0,pressure_var=0), 93)
            if name not in recs:
                stats["generated"] += 1
            recs[name] = fac.finalize(GlyphRec(name, sym, ol, 0, "generated", "math"))
        elif name in recs and recs[name].bounds():
            rec = recs[name]
            x0,y0,x1,y1 = rec.bounds()
            scale = P["math.times_size"] * 1000 / max(1, y1-y0)
            rec.outline = transform_outline(rec.outline, np.array([[scale,0,0],[0,scale,0]],float))
            recs[name] = fac.finalize(rec)

    # 3) 组合字
    def get(c):
        return recs.get(glyph_name(c))

    for ch in COMPOSED_LATIN + ROMAN_NUMERALS:
        if glyph_name(ch) in recs:
            continue
        r = fac.compose(ch, get)
        if r is not None:
            recs[r.name] = r
            stats["composed"] += 1
    # 4) 空格
    recs["space"] = GlyphRec("space", " ", [], int(P["spacing.space_width"] * 1000), "spacing", "latin")
    recs["uni3000"] = GlyphRec("uni3000", "　", [], int(P["spacing.cjk_advance"] * 1000), "spacing", "cjk")
    recs["uni00A0"] = GlyphRec("uni00A0", " ", [], int(P["spacing.space_width"] * 1000), "spacing", "latin")
    # 5) 数学尺寸变体
    variants = {}
    samples = project.by_char()
    for ch in STRETCHY:
        nm = glyph_name(ch)
        smp = samples.get(ch, [None])[0]
        vr, _ = fac.math_variants(ch, smp, nm)
        if not vr:
            continue
        lst = []
        if STRETCHY[ch] != "radical" and nm in recs:
            b = recs[nm].bounds()
            if b:
                lst.append((nm, int(b[3] - b[1])))
        for r in vr:
            recs[r.name] = r
            b = r.bounds()
            lst.append((r.name, int(b[3] - b[1])))
            stats["variant"] += 1
        variants[nm] = sorted(lst, key=lambda t: t[1])
    # 等宽数字
    if P["spacing.digit_tabular"]:
        ds = [r for r in recs.values() if r.script == "digit"]
        wmax = max(d.advance for d in ds)
        for d in ds:
            from .vectorize import transform_outline
            dx = (wmax - d.advance) / 2
            d.outline = transform_outline(d.outline, np.array([[1, 0, dx], [0, 1, 0]], float))
            d.advance = wmax
    return {"recs": recs, "alternates": alts, "variants": variants, "stats": stats}


def math_constants(P, recs, g=1.0) -> dict:
    def ink_top(c, default):
        r = recs.get(glyph_name(c))
        b = r.bounds() if r else None
        return int(b[3]) if b else default

    xh = ink_top("x", 450)
    cap = ink_top("H", 680)
    sw = P["style.math.stroke_width"] * 1000 * g
    rule = int(P["math.rule_thickness"] * 1000) or int(round(sw * 0.9))
    ax = int(P["math.axis_height"] * 1000)
    ng, dg = int(P["math.frac_num_gap"] * 1000), int(P["math.frac_den_gap"] * 1000)
    rg = int(P["math.radical_gap"] * 1000)
    return {
        "ScriptPercentScaleDown": int(P["math.script_scale"] * 100),
        "ScriptScriptPercentScaleDown": int(P["math.scriptscript_scale"] * 100),
        "DelimitedSubFormulaMinHeight": 1300,
        "DisplayOperatorMinHeight": int(P["math.display_op_height"] * 1000),
        "MathLeading": 150,
        "AxisHeight": ax,
        "AccentBaseHeight": xh,
        "FlattenedAccentBaseHeight": cap,
        "SubscriptShiftDown": int(P["math.sub_shift"] * 1000),
        "SubscriptTopMax": int(xh * 0.8),
        "SubscriptBaselineDropMin": 50,
        "SuperscriptShiftUp": int(P["math.sup_shift"] * 1000),
        "SuperscriptShiftUpCramped": int(P["math.sup_shift"] * 1000 * 0.8),
        "SuperscriptBottomMin": int(xh / 4),
        "SuperscriptBaselineDropMax": 250,
        "SubSuperscriptGapMin": 4 * rule,
        "SuperscriptBottomMaxWithSubscript": int(xh * 0.8),
        "SpaceAfterScript": 50,
        "UpperLimitGapMin": 110,
        "UpperLimitBaselineRiseMin": 200,
        "LowerLimitGapMin": 170,
        "LowerLimitBaselineDropMin": 600,
        "StackTopShiftUp": 450, "StackTopDisplayStyleShiftUp": 700, "StackBottomShiftDown": 350,
        "StackBottomDisplayStyleShiftDown": 700, "StackGapMin": 3 * rule, "StackDisplayStyleGapMin": 7 * rule,
        "StretchStackTopShiftUp": 300, "StretchStackBottomShiftDown": 600, "StretchStackGapAboveMin": 150,
        "StretchStackGapBelowMin": 150,
        # 校准量到的是“实际可见间隙”，这里反推位移，使典型分子/分母恰好得到该间隙（GapMin 只作下限）
        "FractionNumeratorShiftUp": ax + rule // 2 + int(ng * 0.8),
        "FractionNumeratorDisplayStyleShiftUp": ax + rule // 2 + ng,
        "FractionDenominatorShiftDown": cap - ax + rule // 2 + int(dg * 0.8),
        "FractionDenominatorDisplayStyleShiftDown": cap - ax + rule // 2 + dg,
        "FractionNumeratorGapMin": int(ng * 0.5), "FractionNumDisplayStyleGapMin": int(ng * 0.7),
        "FractionRuleThickness": rule,
        "FractionDenominatorGapMin": int(dg * 0.5), "FractionDenomDisplayStyleGapMin": int(dg * 0.7),
        "SkewedFractionHorizontalGap": 350, "SkewedFractionVerticalGap": 100,
        "OverbarVerticalGap": 3 * rule, "OverbarRuleThickness": rule, "OverbarExtraAscender": rule,
        "UnderbarVerticalGap": 3 * rule, "UnderbarRuleThickness": rule, "UnderbarExtraDescender": rule,
        "RadicalVerticalGap": rg, "RadicalDisplayStyleVerticalGap": int(rg * 1.15),
        "RadicalRuleThickness": rule, "RadicalExtraAscender": int(P["math.radical_extra_ascender"] * 1000),
        "RadicalKernBeforeDegree": 280, "RadicalKernAfterDegree": -520,
        "RadicalDegreeBottomRaisePercent": int(P["math.radical_degree_raise"] * 100),
    }


def _charstring(rec: GlyphRec):
    pen = T2CharStringPen(rec.advance, None)
    for c in rec.outline:
        if not c:
            continue
        p0 = np.round(c[0][0]).astype(int)
        pen.moveTo(tuple(int(v) for v in p0))
        for seg in c:
            a, b, cc, d = (np.round(np.asarray(seg)).astype(int))
            # 近似直线的段写成 lineTo，节省体积
            if _is_line(seg):
                pen.lineTo((int(d[0]), int(d[1])))
            else:
                pen.curveTo((int(b[0]), int(b[1])), (int(cc[0]), int(cc[1])), (int(d[0]), int(d[1])))
        pen.closePath()
    return pen.getCharString()


def _is_line(seg, tol=0.6):
    p0, p1, p2, p3 = (np.asarray(x, float) for x in seg)
    v = p3 - p0
    L = np.linalg.norm(v)
    if L < 1e-6:
        return True
    n = np.array([-v[1], v[0]]) / L
    return abs(np.dot(p1 - p0, n)) < tol and abs(np.dot(p2 - p0, n)) < tol


def notdef():
    o = [[np.array([[50, 0], [50, 0], [450, 0], [450, 0]], float),
          np.array([[450, 0], [450, 0], [450, 700], [450, 700]], float),
          np.array([[450, 700], [450, 700], [50, 700], [50, 700]], float),
          np.array([[50, 700], [50, 700], [50, 0], [50, 0]], float)]]
    return GlyphRec(".notdef", None, o, 500, "builtin", "latin")


def build_font(project: Project, out_path=None, progress=None, data=None) -> dict:
    P = project.params
    data = data or collect_glyphs(project, progress)
    recs: dict[str, GlyphRec] = data["recs"]
    fam = P["font.family"]
    ps = "".join(ch for ch in fam if ch.isascii() and ch.isalnum()) or "MyHand"
    order = [".notdef"] + sorted(n for n in recs if n != ".notdef")
    recs = {".notdef": notdef(), **recs}
    cmap = {}
    for n, r in recs.items():
        if r.char and len(r.char) == 1:
            cmap[ord(r.char)] = n
    for a, b in ALIASES.items():
        if ord(a) not in cmap and ord(b) in cmap:
            cmap[ord(a)] = cmap[ord(b)]
    fb = FontBuilder(1000, isTTF=False)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap(cmap)
    cs = {n: _charstring(recs[n]) for n in order}
    fb.setupCFF(ps + "-Regular", {"FullName": ps, "FamilyName": ps, "Weight": "Regular"}, cs, {})
    metrics = {}
    ymax, ymin = 880, -120
    for n in order:
        b = recs[n].bounds()
        metrics[n] = (int(recs[n].advance), int(np.floor(b[0])) if b else 0)
        if b and recs[n].char:
            ymax, ymin = max(ymax, b[3]), min(ymin, b[1])
    fb.setupHorizontalMetrics(metrics)
    asc, dsc = int(np.ceil(ymax)) + 20, int(np.floor(ymin)) - 20
    fb.setupHorizontalHeader(ascent=asc, descent=dsc)
    fb.setupNameTable({"familyName": fam, "styleName": "Regular", "uniqueFontIdentifier": f"HandFont:{ps}",
                       "fullName": fam, "psName": ps + "-Regular", "version": "Version 0.300",
                       "copyright": "Personal handwriting font generated by HandFont Studio",
                       "description": "2026-12-15. HandFont adapted Make Me a Hanzi stroke medians (Arphic PL) and DejaVu skeletons with personal handwriting.",
                       "licenseDescription": "Includes material under the Arphic Public License and DejaVu licenses. See docs/licenses/README.md in the project."})
    fb.setupOS2(version=4, sTypoAscender=P["font.cjk_ascent"], sTypoDescender=P["font.cjk_ascent"] - 1000, sTypoLineGap=200,
                usWinAscent=asc, usWinDescent=-dsc, fsType=0, achVendID="HNDF", fsSelection=0x40 | 0x80,
                ulUnicodeRange1=0b11 | (1 << 7), ulCodePageRange1=(1 << 0) | (1 << 18), sxHeight=450, sCapHeight=700)
    fb.setupPost()
    font = fb.font
    font["head"].fontRevision = 0.3
    font["OS/2"].recalcUnicodeRanges(font)
    # MATH 表
    const = math_constants(P, recs, (project.read_json("style", "norm.json") or {}).get("g", 1.0))
    vv = data["variants"]
    buildMathTable(font, constants=const, vertGlyphVariants=vv, minConnectorOverlap=20)
    # 手写变体：salt / aalt
    alts = data["alternates"]
    if alts:
        from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
        lines = ["languagesystem DFLT dflt;", "languagesystem latn dflt;", "languagesystem hani dflt;",
                 "feature salt {"]
        for b, al in alts.items():
            lines.append(f"  sub {b} from [{' '.join(al)}];")
        lines.append("} salt;")
        # salt 让排版软件显式选字；calt 按相邻字的稳定类别换写法，连字轮用。
        if P["font.context_alternates"]:
            primary = list(sorted(alts))
            pools = [primary, [alts[g][0] for g in primary]]
            for level in range(1, max(map(len, alts.values()))):
                pools.append([alts[g][level] if len(alts[g])>level else g for g in primary])
            for idx, pool in enumerate(pools):
                lines.append(f"@HAND{idx} = [{' '.join(pool)}];")
            lines.append("feature calt {")
            for idx in range(len(pools)-1, 0, -1):
                prev = [alts[g][idx-1] for g in primary if len(alts[g])>=idx]
                if not prev:
                    continue
                lines.append("  sub ["+" ".join(prev)+"] @HAND0' by @HAND"+str((idx+1)%len(pools))+";")
            lines.append("  sub @HAND0 @HAND0' by @HAND1;")
            lines.append("} calt;")
        addOpenTypeFeaturesFromString(font, "\n".join(lines))
    out = Path(out_path) if out_path else project.path("build", f"{ps}.otf")
    out.parent.mkdir(parents=True, exist_ok=True)
    font.save(str(out))
    info = {"path": str(out), "glyphs": len(order), "codepoints": len(cmap), "stats": data["stats"],
            "math_variants": {k: len(v) for k, v in vv.items()}, "math_constants": const,
            "size_kb": round(out.stat().st_size / 1024, 1)}
    try:
        import brotli  # noqa: F401
        w2 = out.with_suffix(".woff2")
        font.flavor = "woff2"
        font.save(str(w2))
        font.flavor = None
        info["woff2"] = str(w2)
    except ImportError:
        info["woff2"] = "（未安装 brotli，跳过 WOFF2）"
    # 返回值给当前调用者使用，工程内的元数据随目录移动。
    saved = {k: v for k, v in info.items() if k != "math_constants"}
    for k in ("path", "woff2"):
        if k in saved and Path(saved[k]).is_file():
            target = Path(saved[k]).resolve()
            try:
                saved[k] = target.relative_to(project.root.resolve()).as_posix()
            except ValueError:
                pass
    project.write_json(saved, "build", "build_info.json")
    project.log("builds", saved)
    return info
