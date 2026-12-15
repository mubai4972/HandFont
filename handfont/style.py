"""风格拟合（= 本项目的“训练”）与留出评估。

做法：对每个手写样本，取其骨架点；对同一个字的基准笔画中线施加 7 参数几何风格变换
（缩放、宽高比、竖画倾斜、横画上扬、偏移 x/y、中宫收放 γ），用对称倒角距离（chamfer）做目标、
Powell 法优化，得到“这一个字”的风格参数；再对同脚本（汉字/拉丁/数字/符号）所有样本取稳健中位数，
写入参数层（来源标记为 fit）。笔宽取骨架距离变换中位数 ×2。

留出评估：先分组再拟合。相同字符的所有写法进入同一组，未见字只用于评估，
并与“不加风格的基准”对比 —— 给出一个可被 AI/优化器使用的客观分数。
"""
from __future__ import annotations

import math
import hashlib

import numpy as np
from scipy.optimize import minimize
from scipy.spatial import cKDTree

from .basesource import BaseGlyphs, default_base
from .charsets import keeps_position, script_of
from .project import Project, Sample
from .strokes import geometric_transform, glyph_center, skeleton_and_width, smooth_polyline

FIT_KEYS = ["scale", "aspect", "slant_deg", "rise_deg", "offset_x", "offset_y", "tightness"]
CAP = 0.12  # chamfer 截断（em），防止离群点主导


def resample_strokes(strokes, step=0.012):
    pts = []
    for s in strokes:
        q = smooth_polyline(np.asarray(s, float), 0, step)
        pts.append(q)
    return np.vstack(pts) if pts else np.zeros((0, 2))


def sample_points(project: Project, s: Sample, max_pts=260):
    a = project.load_alpha(s)
    sk, wpx, _ = skeleton_and_width(a)
    ys, xs = np.nonzero(sk)
    if len(xs) == 0:
        return None, 0.0
    ox, oy = s.origin_px()
    pts = np.stack([(xs - ox) / s.em_px, (oy - ys) / s.em_px], 1)
    if len(pts) > max_pts:
        idx = np.random.default_rng(0).choice(len(pts), max_pts, replace=False)
        pts = pts[idx]
    return pts, wpx / s.em_px


def _theta_to_style(th, script):
    # 内部参数尺度大致统一：角度以 10° 为单位
    st = {"scale": math.exp(th[0]), "aspect": math.exp(th[1]), "slant_deg": th[2] * 10, "rise_deg": th[3] * 10,
          "offset_x": th[4], "offset_y": th[5], "tightness": math.exp(th[6]) if script == "cjk" else 1.0}
    return st


def chamfer(A, B, treeB=None, cap=CAP):
    if len(A) == 0 or len(B) == 0:
        return cap
    tb = treeB or cKDTree(B)
    d1 = np.minimum(tb.query(A)[0], cap)
    d2 = np.minimum(cKDTree(A).query(B)[0], cap)
    return 0.5 * (d1.mean() + d2.mean())


def fit_one(user_pts, base_strokes, script):
    bp = resample_strokes(base_strokes)
    if len(bp) < 3 or user_pts is None or len(user_pts) < 3:
        return None
    if len(bp) > 260:
        bp = bp[np.linspace(0, len(bp) - 1, 260).astype(int)]
    c, R = glyph_center(base_strokes, script)
    tree = cKDTree(user_pts)
    # 初值：尺度=包围盒比，偏移=中心差
    ub0, ub1 = user_pts.min(0), user_pts.max(0)
    bb0, bb1 = bp.min(0), bp.max(0)
    sc = max(1e-3, np.linalg.norm(ub1 - ub0)) / max(1e-3, np.linalg.norm(bb1 - bb0))
    th0 = np.array([math.log(np.clip(sc, 0.3, 3)), 0, 0, 0, 0, 0, 0.0])
    if script == "cjk":
        ucen = (ub0 + ub1) / 2
        th0[4:6] = ucen - c
    else:
        th0[4] = ((ub0 + ub1) / 2 - (bb0 + bb1) / 2)[0]

    def f(th):
        st = _theta_to_style(th, script)
        q = geometric_transform(bp, st, c, R, script)
        reg = 0.002 * (th[1] ** 2 + (th[2] / 2) ** 2 + (th[3] / 2) ** 2 + th[6] ** 2)
        return chamfer(q, user_pts, tree) + reg

    bounds = [(-1.2, 1.2), (-0.35, 0.35), (-2.5, 2.5), (-1.2, 1.5), (-0.3, 0.3), (-0.3, 0.3),
              (-0.35, 0.4) if script == "cjk" else (0, 0)]
    th0 = np.clip(th0, [b[0] for b in bounds], [b[1] for b in bounds])
    best = minimize(f, th0, method="Powell", bounds=bounds, options={"maxiter": 2000, "xtol": 2e-3, "ftol": 2e-5})
    st = _theta_to_style(best.x, script)
    base_err = chamfer(geometric_transform(bp, {"scale": 1}, c, R, script), user_pts, tree)
    return {"style": st, "residual": float(best.fun), "base_residual": float(base_err)}


def _agg(vals, how="median"):
    v = np.asarray(vals, float)
    if how == "trimmed_mean" and len(v) >= 5:
        lo, hi = np.percentile(v, [15, 85])
        v = v[(v >= lo) & (v <= hi)]
        return float(v.mean())
    return float(np.median(v))


def _fit_job(args):
    return fit_one(*args)


def _run_parallel(args, workers=None, progress=None):
    import os
    from concurrent.futures import ProcessPoolExecutor
    workers = workers or max(1, min(8, (os.cpu_count() or 2)))
    if workers <= 1 or len(args) < 16:
        out = []
        for i, a in enumerate(args):
            out.append(_fit_job(a))
            if progress:
                progress(i + 1, len(args))
        return out
    out = []
    with ProcessPoolExecutor(workers) as ex:
        for i, r in enumerate(ex.map(_fit_job, args, chunksize=8)):
            out.append(r)
            if progress:
                progress(i + 1, len(args))
    return out



def split_for_validation(samples):
    """按脚本、字符划分。每组至少 6 个字符才保留验证组，防止小样本被抽空。"""
    chars = {}
    for item in samples:
        chars.setdefault(script_of(item.char), set()).add(item.char)
    hold = set()
    for group in chars.values():
        if len(group) >= 6:
            stable = sorted(group, key=lambda c: hashlib.sha256(("HandFont.2/"+c).encode()).digest())
            hold.update(stable[:max(1, round(len(group)/5))])
    return [s for s in samples if s.char not in hold], sorted(hold)


def fit_style(project: Project, base: BaseGlyphs | None = None, progress=None, workers=None) -> dict:
    base = base or default_base()
    P = project.params
    samples = [s for s in project.good_samples() if not keeps_position(s.char)]
    samples, held_out = split_for_validation(samples)
    train_chars = sorted(set(s.char for s in samples))
    # 个人字库优先拟合每个字的最佳样本，防止高频字过度影响整体风格。
    if any("photo_score" in s.metrics for s in samples):
        representatives = {}
        for item in samples:
            if item.char not in representatives or item.variant < representatives[item.char].variant:
                representatives[item.char] = item
        samples = list(representatives.values())
    maxn = P["style.fit.max_samples"]
    rng = np.random.default_rng(0)
    if len(samples) > maxn:
        samples = list(rng.choice(samples, maxn, replace=False))
    per = []
    widths: dict[str, list] = {}
    jobs = []
    for s in samples:
        sc = script_of(s.char)
        pts, w = sample_points(project, s)
        if pts is None:
            continue
        widths.setdefault(sc, []).append(w)
        bs, info = base.strokes(s.char)
        if not bs:
            continue
        jobs.append((s, sc, pts, bs, w))
    results = _run_parallel([(pts, bs, sc) for _, sc, pts, bs, _ in jobs], workers, progress)
    for (s, sc, pts, bs, w), r in zip(jobs, results):
        if r is None:
            continue
        r.update({"id": s.id, "char": s.char, "script": sc, "stroke_width": w})
        per.append(r)
    summary = {"n_samples": len(per), "scripts": {},
               "split": {"method": "character_sha256_v1", "train_chars": train_chars,
                         "test_chars": held_out, "used_chars": sorted({e["char"] for e in per})}}
    changes = {}
    for sc in ("cjk", "latin", "digit", "math"):
        rows = [r for r in per if r["script"] == sc]
        if widths.get(sc):
            changes[f"style.{sc}.stroke_width"] = round(_agg(widths[sc]), 4)
        if not rows:
            continue
        res = np.array([r["residual"] for r in rows])
        lim = min(2.5 * np.median(res), 0.06)
        good = [r for r in rows if r["residual"] <= lim] or rows
        agg = {}
        for k in FIT_KEYS:
            if sc != "cjk" and k == "tightness":
                continue
            if sc != "cjk" and k in ("offset_y",):
                continue
            vals = [r["style"][k] for r in good]
            agg[k] = round(_agg(vals, P["style.fit.robust"]), 4)
            agg[k + "_std"] = round(float(np.std(vals)), 4)
        summary["scripts"][sc] = {"n": len(rows), "n_used": len(good), "median_residual": round(float(np.median(res)), 4),
                                  "median_base_residual": round(float(np.median([r["base_residual"] for r in rows])), 4),
                                  **agg}
        for k in FIT_KEYS:
            if k in agg:
                key = f"style.{sc}.{k}"
                from .params import REGISTRY
                p = REGISTRY[key]
                lo, hi = p.rng
                changes[key] = float(np.clip(agg[k], lo, hi))
    # 拉丁的风格对数字/符号做先验（样本少时）
    for sc in ("digit", "math"):
        if sc not in summary["scripts"] and "latin" in summary["scripts"]:
            for k in ("slant_deg", "aspect"):
                if f"style.latin.{k}" in changes:
                    changes[f"style.{sc}.{k}"] = changes[f"style.latin.{k}"]
    for k, v in changes.items():
        if project.params.source(k) in ("user", "agent"):
            continue        # 用户/AI 手动定过的值不被自动拟合覆盖
        project.params.set(k, v, "fit", "fit_style")
    project.params.save()
    project.write_json({"summary": summary, "per_sample": per}, "style", "style_fit.json")
    # 新的训练划分和参数下不能沿用旧部件，个人项目随后会重新学习这些文件。
    for stale in ("components.json", "component_eval.json", "face.json", "evaluation.json"):
        project.path("style", stale).unlink(missing_ok=True)
    compute_norm(project)
    return summary


def compute_norm(project: Project) -> dict:
    """盒内坐标 → 字体坐标的全局映射（所有字形共用，保证手写字与生成字一致）。"""
    P = project.params
    split = (project.read_json("style", "style_fit.json", default={})
             .get("summary", {}).get("split", {}))
    excluded = set(split.get("test_chars", []))
    cjk = [s for s in project.good_samples(("cjk",)) if s.char not in excluded and not keeps_position(s.char) and s.metrics.get("bbox_em")]
    lat = [s for s in project.good_samples(("latin",)) if s.char not in excluded and s.char.isupper() and s.metrics.get("bbox_em")]
    norm = {"g": 1.0, "cjk_center": [0.5, 0.38], "face": 0.90}
    if cjk:
        bb = np.array([s.metrics["bbox_em"] for s in cjk])
        size = np.maximum(bb[:, 2] - bb[:, 0], bb[:, 3] - bb[:, 1])
        norm["cjk_center"] = [float(np.median((bb[:, 0] + bb[:, 2]) / 2)), float(np.median((bb[:, 1] + bb[:, 3]) / 2))]
        norm["mean_size"] = float(np.median(size))
        # 与 楷体基准的典型字面（约 0.86 em 的最大边）对齐，再乘以 0.9/0.86 的目标字面
        norm["g"] = float(np.clip(0.86 / max(norm["mean_size"], 0.2), 0.6, 1.8))
    elif lat:
        caps = np.array([s.metrics["bbox_em"][3] for s in lat])
        norm["g"] = float(np.clip(0.70 / max(np.median(caps), 0.2), 0.6, 1.8))
    project.write_json(norm, "style", "norm.json")
    return norm


def evaluate_style(project: Project, base: BaseGlyphs | None = None, max_n=120) -> dict:
    """留出评估：全局风格生成 vs 真笔迹；越小越像。"""
    base = base or default_base()
    P = project.params
    rows = []
    pool = [s for s in project.good_samples() if not keeps_position(s.char)]
    split = (project.read_json("style", "style_fit.json", default={})
             .get("summary", {}).get("split", {}))
    part_model = project.read_json("style","components.json",default={})
    test_chars = set(split.get("test_chars", []))
    if split:
        pool = [s for s in pool if s.char in test_chars]
    samples = []
    for sc in ("cjk", "latin", "digit", "math"):
        # 每个测试字符只计一次。新提交样本须在再次拟合后进入统计。
        by_char = {}
        for sample in sorted(pool, key=lambda item: item.variant):
            if script_of(sample.char) == sc:
                by_char.setdefault(sample.char, sample)
        samples += list(by_char.values())[:max_n]
    for s in samples:
        sc = script_of(s.char)
        pts, _ = sample_points(project, s)
        bs, _ = base.strokes(s.char)
        if pts is None or not bs:
            continue
        bp = resample_strokes(bs)
        c, R = glyph_center(bs, sc)
        st = P.style(sc)
        styled = geometric_transform(bp, st, c, R, sc)
        if part_model.get("face") and sc=="cjk":
            from .components import _posed,transform
            posed = _posed(bs,st,part_model["face"])
            local,_ = transform(s.char,posed,part_model,P["style.component_strength"])
            styled = resample_strokes(local)
        plain = geometric_transform(bp, {"scale": 1.0}, c, R, sc)
        tree = cKDTree(pts)
        rows.append({"char": s.char, "script": sc, "styled": chamfer(styled, pts, tree), "plain": chamfer(plain, pts, tree)})
    out = {"n": len(rows), "protocol": "character_holdout" if split else "reconstruction_only",
           "test_chars": sorted({r["char"] for r in rows})}
    for sc in ("cjk", "latin", "digit", "math"):
        r = [x for x in rows if x["script"] == sc]
        if r:
            a = np.mean([x["styled"] for x in r])
            b = np.mean([x["plain"] for x in r])
            out[sc] = {"n": len(r), "styled_chamfer": round(float(a), 4), "plain_chamfer": round(float(b), 4),
                       "improvement": round(float(1 - a / b), 3) if b > 0 else 0}
    worst = sorted(rows, key=lambda x: -x["styled"])[:8]
    out["worst"] = [(w["char"], round(w["styled"], 4)) for w in worst]
    project.write_json(out, "style", "evaluation.json")
    return out
