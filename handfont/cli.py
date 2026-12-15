"""命令行入口：python -m handfont <命令> ...（所有命令都支持 --json，方便 AI Agent 调用）"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from .project import Project


def _out(args, data, human=None):
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=1, default=str))
    else:
        print(human if human is not None else json.dumps(data, ensure_ascii=False, indent=1, default=str))


def _progress(label):
    last = [0.0]

    def f(i, n):
        now = time.time()
        if now - last[0] > 1.0 or i == n:
            last[0] = now
            print(f"\r{label} {i}/{n}", end="" if i < n else "\n", file=sys.stderr, flush=True)
    return f


def cmd_init(a):
    p = Project.init(a.project, a.name)
    _out(a, {"project": str(p.root), "name": a.name}, f"已创建项目 {p.root}")


def cmd_template(a):
    from .template import build_template
    p = Project(a.project)
    ch = {}
    if a.cjk is not None:
        ch["capture.cjk_count"] = a.cjk
    if a.samples is not None:
        ch["capture.samples_per_char"] = a.samples
    if a.cell_mm is not None:
        ch["capture.cell_mm"] = a.cell_mm
    if a.no_math:
        ch["capture.math_calibration"] = False
    if ch:
        p.params.update(ch, "user", "template 命令")
    m = build_template(p.params, p.path("template"))
    n = sum(len(pg["cells"]) for pg in m["pages"])
    _out(a, {"pages": len(m["pages"]), "cells": n, "pdf": str(p.path("template", "template.pdf"))},
         f"模板共 {len(m['pages'])} 页、{n} 个书写格 → {p.path('template', 'template.pdf')}")


def cmd_scan(a):
    from .agent.decisions import decide
    from .scan import ScanError, scan_image
    p = Project(a.project)
    reps = []
    for img in a.images:
        try:
            r = scan_image(p, img, page_hint=(a.page - 1) if a.page else None)
        except ScanError as e:
            # 决策点：页码/标记丢失 —— 启发式无解时交给 AI 看图判断
            d = decide(p, "scan.page_fallback", {"image": img, "error": str(e)}, lambda c: {"page": None}, [img])
            if d.get("page"):
                try:
                    r = scan_image(p, img, page_hint=int(d["page"]) - 1)
                except Exception as e2:  # noqa
                    r = {"image": img, "error": str(e2)}
            else:
                r = {"image": img, "error": str(e)}
        except Exception as e:  # noqa
            r = {"image": img, "error": str(e)}
        reps.append(r)
        if not a.json:
            if "error" in r:
                print(f"[失败] {img}: {r['error']}")
            else:
                print(f"[第{r['page']}页] {Path(img).name}: {r['cells']} 格，空 {r['empty']}，"
                      f"需复查 {len(r['flagged'])}，标记重投影误差 {r['reproj_err_px']}px")
    # 决策点：样本质检（启发式=只标记不剔除；auto 模式下执行 AI 的剔除/修复结论）
    from .agent.tools import call_tool, sample_sheet
    flagged = [s.id for s in p.samples.values() if s.flags and s.status == "ok"]
    if flagged:
        imgs = sample_sheet(p, ids=flagged).get("images", [])
        d = decide(p, "samples.qa", {"flagged": [(s.id, s.char, s.flags) for s in p.samples.values()
                                                  if s.id in flagged][:80]},
                   lambda c: {"reject": [], "fix": {}, "relabel": {}}, imgs)
        if d.get("_source") == "agent":
            call_tool(p, "review_samples", {"reject": d.get("reject", []), "fix": d.get("fix", {}),
                                            "relabel": d.get("relabel", {}), "reason": "samples.qa 决策"})
        if not a.json:
            print(f"待复核样本 {len(flagged)} 个：联系表 {imgs[0] if imgs else ''}（可用 agent qa 让 AI 审阅）")
    if a.json:
        _out(a, reps)


def cmd_fit(a):
    from .style import evaluate_style, fit_style
    p = Project(a.project)
    s = fit_style(p, progress=_progress("拟合"))
    if a.components:
        from .components import fit_photo, learn, validate
        fit_photo(p)
        model = learn(p)
        validate(p, model)
    e = evaluate_style(p)
    _out(a, {"fit": s, "evaluation": e})


def cmd_calibrate(a):
    from .agent.decisions import decide
    from .calibrate import calibrate
    p = Project(a.project)
    rep = calibrate(p)
    sheet = p.path("calibration", "calibration_sheet.png")
    d = decide(p, "calibration.review", {"measured": rep["measured"], "applied": rep["applied"],
                                         "errors": rep["errors"]}, lambda c: {"override": {}},
               [sheet] if sheet.exists() else [])
    if d.get("_source") == "agent" and d.get("override"):
        from .agent.tools import set_params
        rep["agent_override"] = set_params(p,d["override"],d.get("comment","calibration.review"))
    _out(a, rep)


def cmd_build(a):
    from .fontbuild import build_font
    p = Project(a.project)
    if a.charset:
        p.params.update({"font.charset": a.charset}, "user", "build 命令")
    info = build_font(p, a.out, progress=_progress("生成缺字"))
    _out(a, {k: v for k, v in info.items() if k != "math_constants"},
         f"字体已生成：{info['path']}（{info['glyphs']} 个字形，{info['size_kb']} KB）\n统计：{info['stats']}")


def _font_path(p: Project, override=None):
    if override:
        return override
    fam = "".join(ch for ch in p.params["font.family"] if ch.isalnum()) or "MyHand"
    f = p.path("build", f"{fam}.otf")
    if not f.exists():
        raise SystemExit("还没有字体文件：先运行 build")
    return str(f)


def cmd_math(a):
    import cv2
    import numpy as np
    from .mathlayout import render_latex
    p = Project(a.project)
    (alpha, _), box = render_latex(_font_path(p, a.font), a.latex, not a.inline, a.size, p.params,
                                   p.params["style.math.slant_deg"])
    out = a.out or str(p.path("outputs", "formula.png"))
    img = (255 - alpha * 255).astype(np.uint8)
    cv2.imencode(Path(out).suffix or ".png", img)[1].tofile(out)
    _out(a, {"image": out, "width_em": box.w / 1000, "height_em": box.h / 1000, "depth_em": box.d / 1000},
         f"公式已渲染 → {out}")


def cmd_compose(a):
    from .compose import compose_on_paper
    p = Project(a.project)
    text = Path(a.text).read_text(encoding="utf-8") if a.text and Path(a.text).exists() else (a.text or "")
    res = compose_on_paper(p, a.paper, text, out_path=a.out, font_path=_font_path(p, a.font))
    _out(a, res, f"已融合 → {res['output']}（纸型 {res['paper']['type']}，排了 {res['layout']['glyphs']} 个字）")


def cmd_params(a):
    from .params import REGISTRY, params_markdown
    p = Project(a.project) if a.project else None
    store = p.params if p else None
    if a.action == "list":
        rows = (store.describe(a.prefix or "") if store else [])
        if a.json:
            _out(a, rows)
        else:
            for r in rows:
                print(f"{r['key']:<36} = {r['value']!s:<12} [{r['source']}]  {r['desc']}")
    elif a.action == "get":
        _out(a, {k: store.get(k) for k in a.keys})
    elif a.action == "set":
        ch = {}
        for kv in a.keys:
            k, v = kv.split("=", 1)
            try:
                ch[k] = json.loads(v)
            except json.JSONDecodeError:
                ch[k] = v
        _out(a, store.update(ch, "user", a.reason or "命令行"))
    elif a.action == "markdown":
        print(params_markdown())


def cmd_status(a):
    from .agent.tools import project_status
    _out(a, project_status(Project(a.project)))


def cmd_demo(a):
    from .demo import run_demo
    res = run_demo(a.dir, cjk=a.cjk, charset=a.charset, paper=a.paper)
    _out(a, res)


def cmd_agent(a):
    from .agent.runner import run_task
    p = Project(a.project)
    res = run_task(p, a.task, goal=a.goal, provider=a.provider)
    _out(a, res)


def cmd_ui(a):
    from .webui import launch
    launch(a.project, a.port)


def cmd_mcp(a):
    from .agent.mcp_server import serve
    serve(a.project)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="handfont", description="HandFont Studio：参数化 + AI 辅助的个人手写字体生成器")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出（便于 AI Agent 解析）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def P(name, f, help_):
        sp = sub.add_parser(name, help=help_)
        sp.set_defaults(func=f)
        sp.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return sp

    sp = P("init", cmd_init, "新建项目目录")
    sp.add_argument("project")
    sp.add_argument("--name", default="MyHand")
    sp = P("template", cmd_template, "生成采集模板 PDF（含数学校准页）")
    sp.add_argument("-p", "--project", required=True)
    sp.add_argument("--cjk", type=int, help="手写常用汉字数（按字频）")
    sp.add_argument("--samples", type=int, help="每字写几遍（>1 时字体带随机变体）")
    sp.add_argument("--cell-mm", type=float, dest="cell_mm")
    sp.add_argument("--no-math", action="store_true")
    sp = P("scan", cmd_scan, "识别扫描件/照片，切出样本")
    sp.add_argument("-p", "--project", required=True)
    sp.add_argument("images", nargs="+")
    sp.add_argument("--page", type=int, help="页码标记丢失时手动指定（从 1 开始）")
    sp = P("fit", cmd_fit, "风格拟合（训练）+ 留出评估")
    sp.add_argument("-p", "--project", required=True)
    sp.add_argument("--components", action="store_true", help="额外学习汉字部件和笔画粗细")
    sp = P("calibrate", cmd_calibrate, "从数学校准页测量根号/分数/上下标/间距参数")
    sp.add_argument("-p", "--project", required=True)
    sp = P("build", cmd_build, "生成字体（OTF + MATH 表）")
    sp.add_argument("-p", "--project", required=True)
    sp.add_argument("--charset", help="sample-only/common-1000/common-3500/gb2312-1/gb2312")
    sp.add_argument("--out")
    sp = P("math", cmd_math, "用手写字体排版 LaTeX 公式")
    sp.add_argument("-p", "--project", required=True)
    sp.add_argument("latex")
    sp.add_argument("-o", "--out")
    sp.add_argument("--inline", action="store_true")
    sp.add_argument("--size", type=int, default=140, help="每 em 像素数")
    sp.add_argument("--font")
    sp = P("compose", cmd_compose, "把文字/公式“写”到纸张照片上")
    sp.add_argument("-p", "--project", required=True)
    sp.add_argument("paper", help="纸张照片（方格纸/横线纸/白纸）")
    sp.add_argument("text", help="文本或 .md/.txt 文件；$...$ 行内公式，$$...$$ 独立公式")
    sp.add_argument("-o", "--out")
    sp.add_argument("--font")
    sp = P("params", cmd_params, "查看/修改参数")
    sp.add_argument("action", choices=["list", "get", "set", "markdown"])
    sp.add_argument("keys", nargs="*")
    sp.add_argument("-p", "--project")
    sp.add_argument("--prefix")
    sp.add_argument("--reason")
    sp = P("status", cmd_status, "项目状态总览")
    sp.add_argument("-p", "--project", required=True)
    sp = P("demo", cmd_demo, "用合成笔迹跑通全流程（不需要自己写字）")
    sp.add_argument("--dir", default="demo_project")
    sp.add_argument("--cjk", type=int, default=150)
    sp.add_argument("--charset", default="common-1000")
    sp.add_argument("--paper", default="grid", choices=["grid", "ruled", "none"])
    sp = P("agent", cmd_agent, "让 AI Agent 执行任务（qa / calibrate / tune / compose / 自由目标）")
    sp.add_argument("-p", "--project", required=True)
    sp.add_argument("task")
    sp.add_argument("--goal", default="")
    sp.add_argument("--provider")
    sp = P("ui", cmd_ui, "打开图形界面（需要 pip install gradio）")
    sp.add_argument("-p", "--project", default="myfont")
    sp.add_argument("--port", type=int, default=7860)
    sp = P("mcp", cmd_mcp, "以 MCP Server（stdio）方式暴露工具给 Claude Desktop / Cursor 等")
    sp.add_argument("-p", "--project", required=True)
    a, unknown = ap.parse_known_args(argv)
    if unknown and getattr(a,'func',None) is cmd_params and all(not v.startswith('-') for v in unknown):
        a.keys.extend(unknown)
    elif unknown:
        ap.error("无法识别的参数 " + " ".join(unknown))
    a.json = a.json or getattr(a, "json", False)
    a.func(a)


if __name__ == "__main__":
    main()
