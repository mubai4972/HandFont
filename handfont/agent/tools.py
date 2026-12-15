"""AI Agent 工具集（一份定义，三种接入：CLI --json / MCP Server / 内置 runner）。

约定：每个工具返回 JSON 可序列化的 dict；需要给模型看的图片放在 "images": [路径] 里，
runner 会把它们转成多模态消息，MCP Server 会转成 ImageContent。
会修改项目状态的工具标记 mutating=True：agent.mode=suggest 时只记录为“建议”，不执行。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..project import Project


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict
    fn: callable
    mutating: bool = False


TOOLS: dict[str, Tool] = {}


def tool(name, description, properties=None, required=(), mutating=False):
    def deco(fn):
        TOOLS[name] = Tool(name, description, {"type": "object", "properties": properties or {},
                                               "required": list(required)}, fn, mutating)
        return fn
    return deco


def _font_path(p: Project):
    fam = "".join(ch for ch in p.params["font.family"] if ch.isalnum()) or "MyHand"
    f = p.path("build", f"{fam}.otf")
    return str(f) if f.exists() else None


# ------------------------------------------------------------------ 查询类
@tool("project_status", "项目总览：样本数量/覆盖、拟合结果、校准结果、字体信息、最近评估分数。任何任务都先调用它。")
def project_status(p: Project):
    sm = list(p.samples.values())
    by = {}
    for s in sm:
        by.setdefault(s.type, {}).setdefault(s.status, 0)
        by[s.type][s.status] += 1
    flagged = [s.id for s in sm if s.flags and s.status == "ok"]
    fit = (p.read_json("style", "style_fit.json") or {}).get("summary")
    if fit and fit.get("split"):
        fit = dict(fit, split={k:(len(v) if isinstance(v,list) else v) for k,v in fit['split'].items()})
    return {"project": str(p.root), "samples": by, "flagged_count": len(flagged), "flagged_examples": flagged[:12],
            "fit_summary": fit, "evaluation": p.read_json("style", "evaluation.json"),
            "calibration_applied": (p.read_json("calibration", "calibration.json") or {}).get("applied"),
            "font": p.read_json("build", "build_info.json"), "agent_mode": p.params["agent.mode"]}


@tool("list_params", "列出参数（含当前值、来源、范围、调参提示）。prefix 如 'style.cjk.'、'math.'、'compose.'",
      {"prefix": {"type": "string"}, "agent_tunable_only": {"type": "boolean"}})
def list_params(p: Project, prefix: str = "", agent_tunable_only: bool = True):
    rows = p.params.describe(prefix, "a" if agent_tunable_only else None)
    return {"params": [{k: r[k] for k in ("key", "value", "source", "rng", "choices", "unit", "desc", "hint")}
                       for r in rows]}


@tool("list_samples", "列出样本。filter: flagged(待复核)/rejected/all；可按字符过滤。",
      {"filter": {"type": "string", "enum": ["flagged", "rejected", "all"]}, "chars": {"type": "string"},
       "limit": {"type": "integer"}})
def list_samples(p: Project, filter: str = "flagged", chars: str = "", limit: int = 60):
    out = []
    for s in p.samples.values():
        if chars and s.char not in chars:
            continue
        if filter == "flagged" and not (s.flags and s.status == "ok"):
            continue
        if filter == "rejected" and s.status != "rejected":
            continue
        out.append({"id": s.id, "char": s.char, "status": s.status, "flags": s.flags, "metrics": s.metrics})
    return {"count": len(out), "samples": out[:limit]}


@tool("sample_sheet", "生成样本联系表图片（供看图审阅）。ids 或 chars 二选一；都不给时显示待复核样本。",
      {"ids": {"type": "array", "items": {"type": "string"}}, "chars": {"type": "string"}})
def sample_sheet(p: Project, ids=None, chars: str = ""):
    from ..textdraw import contact_sheet
    sel = []
    for s in p.samples.values():
        if ids and s.id in ids or chars and s.char in chars or (not ids and not chars and s.flags and s.status == "ok"):
            sel.append(s)
    sel = sel[:80]
    items = [(f"{s.id.split('_', 1)[-1]} {s.char}", 1 - p.load_alpha(s)) for s in sel]
    if not items:
        return {"note": "没有符合条件的样本"}
    f = p.path("outputs", "agent_sample_sheet.png")
    contact_sheet(items, cols=10, cell=110, title="样本审阅").save(f)
    return {"count": len(items), "ids": [s.id for s in sel], "images": [str(f)]}


@tool("compare_sheet", "风格对比图：每个字左=手写样本，右=按当前风格参数从基准生成（假装没写过）。用于判断风格参数是否需要调整。",
      {"chars": {"type": "string", "description": "要对比的已手写字符，留空自动挑 24 个"}})
def compare_sheet(p: Project, chars: str = ""):
    from ..generate import GlyphFactory
    from ..textdraw import contact_sheet
    from ..vectorize import flatten_outline
    import cv2
    fac = GlyphFactory(p)
    bc = p.by_char()
    pool = [c for c in (chars or "") if c in bc] or [c for c in bc if '一' <= c <= '鿿'][:16] + \
        [c for c in bc if c.isalpha() and c.isascii()][:8]
    items = []
    for ch in pool[:30]:
        u = fac.user_glyph(bc[ch][0])
        g = fac.gen_glyph(ch)
        pair = [(t, r) for t, r in (("手写", u), ("生成", g))]
        bs = [r.bounds() for _, r in pair if r is not None and r.bounds()]
        if not bs:
            continue
        x0 = min(b[0] for b in bs)
        y0 = min(b[1] for b in bs)
        x1 = max(b[2] for b in bs)
        y1 = max(b[3] for b in bs)
        sc = 190 / max(x1 - x0, y1 - y0, 1)
        for tag, rec in pair:
            img = np.full((220, 220), 255, np.uint8)
            if rec is not None:
                polys = [np.stack([15 + (q[:, 0] - x0) * sc, 205 - (q[:, 1] - y0) * sc], 1) for q in flatten_outline(rec.outline)]
                if polys:
                    cv2.fillPoly(img, [np.round(q * 16).astype(np.int32) for q in polys], 0, cv2.LINE_AA, 4)
            items.append((f"{ch} {tag}", img))
    f = p.path("outputs", "agent_compare_sheet.png")
    contact_sheet(items, cols=8, cell=130, title="左：手写  右：当前风格生成").save(f)
    return {"chars": "".join(pool[:30]), "images": [str(f)], "evaluation": p.read_json("style", "evaluation.json")}


@tool("list_decision_points", "列出所有决策点（哪里需要 AI 判断、启发式兜底是什么）。")
def list_decision_points(p: Project):
    from .decisions import describe_all
    return {"decision_points": describe_all()}


@tool("read_log", "读取日志：param_changes / decisions / scans / builds / compose。",
      {"kind": {"type": "string"}, "n": {"type": "integer"}}, ["kind"])
def read_log(p: Project, kind: str, n: int = 20):
    f = p.path("logs", f"{kind}.jsonl")
    if not f.exists():
        return {"lines": []}
    lines = f.read_text(encoding="utf-8").strip().splitlines()[-n:]
    return {"lines": [json.loads(x) for x in lines]}


# ------------------------------------------------------------------ 修改类
@tool("set_params", "修改参数（来源记为 agent，写入变更日志）。只能改 tunable 含 a 的参数。",
      {"changes": {"type": "object", "description": "{参数名: 新值}"}, "reason": {"type": "string"}},
      ["changes", "reason"], mutating=True)
def set_params(p: Project, changes: dict, reason: str):
    done, errors = {}, {}
    for k, v in changes.items():
        try:
            if p.params.source(k)=="user":
                raise PermissionError("此参数已由用户固定。用户解除固定后才可由助手调整。")
            done[k] = p.params.set(k, v, "agent", reason)
        except Exception as e:
            errors[k] = str(e)
    p.params.save()
    return {"applied": done, "errors": errors}


@tool("review_samples", "执行样本审阅结论：reject 剔除；accept 撤销剔除/清除标记；relabel 改字符；fix 修复操作"
      "（remove_specks / erase_border / close_gaps / thicken / thin）。",
      {"reject": {"type": "array", "items": {"type": "string"}}, "accept": {"type": "array", "items": {"type": "string"}},
       "relabel": {"type": "object"}, "fix": {"type": "object"}, "reason": {"type": "string"}}, mutating=True)
def review_samples(p: Project, reject=(), accept=(), relabel=None, fix=None, reason: str = ""):
    import cv2
    from scipy import ndimage
    log = {"reject": [], "accept": [], "relabel": {}, "fix": {}}
    for i in reject or ():
        if i in p.samples:
            p.samples[i].status = "rejected"
            p.samples[i].notes = reason
            log["reject"].append(i)
    for i in accept or ():
        if i in p.samples:
            p.samples[i].status = "ok"
            p.samples[i].flags = []
            log["accept"].append(i)
    for i, ch in (relabel or {}).items():
        if i in p.samples and isinstance(ch,str) and len(ch)==1 and not ch.isspace():
            p.samples[i].char = ch
            log["relabel"][i] = ch
    for i, ops in (fix or {}).items():
        s = p.samples.get(i)
        if s is None:
            continue
        a = p.load_alpha(s)
        ops = [ops] if isinstance(ops, str) else ops
        for op in ops:
            if op == "remove_specks":
                lab, n = ndimage.label(a > 0.5)
                if n > 1:
                    sizes = ndimage.sum(np.ones_like(a), lab, range(1, n + 1))
                    keep = np.r_[False, sizes >= 0.15 * sizes.max()]
                    a = a * ndimage.binary_dilation(keep[lab], iterations=2)
            elif op == "erase_border":
                m = int(0.05 * a.shape[0])
                a[:m] = a[-m:] = 0
                a[:, :m] = a[:, -m:] = 0
            elif op == "close_gaps":
                a = cv2.morphologyEx(a, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
            elif op == "thicken":
                a = cv2.dilate(a, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
            elif op == "thin":
                a = cv2.erode(a, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
        p.save_alpha(s, a)
        s.flags = [f for f in s.flags if f not in ("touches_border", "fragmented")]
        log["fix"][i] = ops
    p.save_samples()
    p.log("sample_reviews", {"reason": reason, **log})
    return log


# ------------------------------------------------------------------ 运行类
@tool("run_fit", "运行风格拟合（训练）与留出评估，返回各脚本的风格参数与 chamfer 分数（越小越像）。", mutating=True)
def run_fit(p: Project):
    from ..style import evaluate_style, fit_style
    s = fit_style(p)
    return {"fit": s, "evaluation": evaluate_style(p)}


@tool("evaluate_style", "只做留出评估（不改参数）：全局风格生成 vs 真笔迹的 chamfer 距离，及最差的几个字。")
def evaluate_style_tool(p: Project):
    from ..style import evaluate_style
    return evaluate_style(p)


@tool("run_calibration", "测量数学校准页（分数/根号/轴高/×·/上下标/空格），返回测量值、已采用参数与审阅图。", mutating=True)
def run_calibration(p: Project):
    from ..calibrate import calibrate
    r = calibrate(p)
    img = p.path("calibration", "calibration_sheet.png")
    r["images"] = [str(img)] if img.exists() else []
    return r


@tool("build_font", "生成字体 OTF（含 MATH 表）。charset: sample-only/common-1000/common-3500/gb2312-1/gb2312",
      {"charset": {"type": "string"}}, mutating=True)
def build_font_tool(p: Project, charset: str = ""):
    from ..fontbuild import build_font
    if charset and charset!=p.params["font.charset"]:
        raise PermissionError("字符集由用户设置。请先在设置里选择该字符集。")
    info = build_font(p)
    return {k: v for k, v in info.items() if k != "math_constants"}


@tool("render_math", "用当前手写字体排版一条 LaTeX 公式，返回图片。", {"latex": {"type": "string"},
                                                              "display": {"type": "boolean"}}, ["latex"])
def render_math(p: Project, latex: str, display: bool = True):
    import cv2
    from ..mathlayout import render_latex
    fp = _font_path(p)
    if not fp:
        return {"error": "还没有字体，先 build_font"}
    (a, _), box = render_latex(fp, latex, display, 110, p.params, p.params["style.math.slant_deg"])
    f = p.path("outputs", "agent_formula.png")
    cv2.imencode(".png", (255 - a * 255).astype(np.uint8))[1].tofile(str(f))
    return {"images": [str(f)], "width_em": round(box.w / 1000, 3), "height_em": round((box.h + box.d) / 1000, 3)}


@tool("render_text", "用当前字体把一段文字渲染成图片（白底，便于整体观感检查）。", {"text": {"type": "string"}}, ["text"])
def render_text(p: Project, text: str):
    from PIL import Image, ImageDraw, ImageFont
    fp = _font_path(p)
    if not fp:
        return {"error": "还没有字体，先 build_font"}
    f = ImageFont.truetype(fp, 64)
    lines = text.split("\n")
    img = Image.new("L", (1600, 100 * len(lines) + 40), 255)
    d = ImageDraw.Draw(img)
    for i, t in enumerate(lines):
        d.text((20, 20 + i * 100), t, font=f, fill=0)
    out = p.path("outputs", "agent_text.png")
    img.save(out)
    return {"images": [str(out)]}


@tool("analyze_paper", "分析一张纸的照片：纸型（方格/横线/白纸）、透视矫正方式、格子行列、已占用格、已有墨色、模糊程度。",
      {"image": {"type": "string"}}, ["image"])
def analyze_paper_tool(p: Project, image: str):
    from ..compose import _overlay, analyze_paper
    from ..scan import imread, imwrite
    pm = analyze_paper(imread(image), p.params)
    f = p.path("outputs", "paper_analysis.jpg")
    imwrite(f, _overlay(pm), 85)
    return {"analysis": pm.summary(), "images": [str(f)]}


@tool("compose", "把文字（可含 $行内公式$ 与 $$独立公式$$）用手写字体写到纸张照片上，返回结果图。",
      {"image": {"type": "string"}, "text": {"type": "string"}, "out": {"type": "string"}}, ["image", "text"], mutating=True)
def compose_tool(p: Project, image: str, text: str, out: str = ""):
    from ..compose import compose_on_paper
    fp = _font_path(p)
    if not fp:
        return {"error": "还没有字体，先 build_font"}
    r = compose_on_paper(p, image, text, out_path=out or None, font_path=fp)
    r["images"] = [r["output"]]
    return r


def tool_schemas(fmt="openai"):
    out = []
    for t in TOOLS.values():
        if fmt == "openai":
            out.append({"type": "function", "function": {"name": t.name, "description": t.description,
                                                          "parameters": t.parameters}})
        else:
            out.append({"name": t.name, "description": t.description, "input_schema": t.parameters})
    return out


def call_tool(p: Project, name: str, args: dict, suggest_only=False):
    t = TOOLS.get(name)
    if t and t.mutating and p.params["agent.mode"]=="off":
        return {"error": "项目已关闭 AI 修改。可使用本地命令行直接操作，或在项目中开启建议模式。"}
    suggest_only = suggest_only or p.params["agent.mode"]=="suggest"
    if t is None:
        return {"error": f"未知工具 {name}"}
    if suggest_only and t.mutating:
        p.log("agent_proposals", {"tool": name, "args": args})
        return {"proposed": True, "note": "suggest 模式：已记录为建议，等待用户确认后执行", "tool": name, "args": args}
    try:
        return t.fn(p, **(args or {}))
    except TypeError as e:
        return {"error": f"参数错误：{e}"}
    except Exception as e:  # noqa
        return {"error": f"{type(e).__name__}: {e}"}
