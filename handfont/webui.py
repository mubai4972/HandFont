"""图形界面（可选，需要 pip install gradio）：python -m handfont ui -p 项目目录"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from .project import Project


def _j(x):
    return json.dumps(x, ensure_ascii=False, indent=1, default=str)


def build_ui(default_project="myfont"):
    import gradio as gr
    from .agent import tools as T

    state = {"p": None}

    def P():
        if state["p"] is None:
            raise gr.Error("先在“项目”页打开或新建项目")
        return state["p"]

    def open_project(path, name):
        p = Project.init(path, name or "MyHand") if not Path(path, "project.json").exists() else Project(path)
        state["p"] = p
        return _j(T.project_status(p))

    def make_template(cjk, samples, cell_mm, math):
        from .template import build_template
        p = P()
        p.params.update({"capture.cjk_count": int(cjk), "capture.samples_per_char": int(samples),
                         "capture.cell_mm": float(cell_mm), "capture.math_calibration": bool(math)}, "user", "界面")
        m = build_template(p.params, p.path("template"))
        return str(p.path("template", "page_01.png")), str(p.path("template", "template.pdf")), \
            f"共 {len(m['pages'])} 页"

    def do_scan(files, page):
        from .scan import scan_image
        p = P()
        reps = []
        for f in files or []:
            dst = p.path("scans", Path(f).name)
            if str(dst) != str(f):
                shutil.copy(f, dst)
            try:
                reps.append(scan_image(p, dst, int(page) - 1 if page else None))
            except Exception as e:  # noqa
                reps.append({"image": Path(f).name, "error": str(e)})
        sheet = T.sample_sheet(p, chars="") if any(s.flags for s in p.samples.values()) else {}
        return _j(reps), (sheet.get("images") or [None])[0]

    def do_fit():
        p = P()
        r = T.run_fit(p)
        c = T.compare_sheet(p)
        return _j(r), c["images"][0]

    def do_calib():
        p = P()
        r = T.run_calibration(p)
        return _j({k: r[k] for k in ("applied", "errors", "rejected_out_of_range")}), (r.get("images") or [None])[0]

    def do_build(charset):
        p = P()
        if charset and p.params["font.charset"]!=charset:
            p.params.update({"font.charset":charset},"user","图形界面指定字符集")
        info = T.build_font_tool(p)
        spec = T.render_text(p, "我的手写字体 Handwriting 0123456789\nαβγ ∫∑√ ±×÷ ≤≥≠ ∞∂∇ →⇌ ℃\n永和九年，岁在癸丑。āáǎà ü Ⅳ")
        return _j(info), spec["images"][0], info["path"]

    def do_math(latex, display):
        r = T.render_math(P(), latex, display)
        if "error" in r:
            raise gr.Error(r["error"])
        return r["images"][0]

    def do_compose(paper, text):
        p = P()
        if not paper:
            raise gr.Error("请上传纸张照片")
        r = T.compose_tool(p, paper, text)
        if "error" in r:
            raise gr.Error(r["error"])
        return r["output"], r["analysis_overlay"], _j({k: r[k] for k in ("paper", "layout", "plan", "ink")})

    def list_params(prefix):
        rows = P().params.describe(prefix or "")
        return [[r["key"], str(r["value"]), r["source"], str(r["choices"] or r["rng"] or ""), r["unit"], r["desc"]]
                for r in rows]

    def set_param(key, value):
        p = P()
        try:
            v = json.loads(value)
        except Exception:
            v = value
        p.params.update({key: v}, "user", "界面")
        return list_params(key.rsplit(".", 1)[0] + ".")

    def run_agent(provider, base_url, model, key_env, vision, mode, task, goal):
        from .agent.runner import run_task
        p = P()
        p.params.update({"agent.provider": provider, "agent.base_url": base_url, "agent.model": model,
                         "agent.api_key_env": key_env, "agent.vision": bool(vision), "agent.mode": mode}, "user", "界面")
        lines = []
        r = run_task(p, task, goal, log=lines.append)
        return r["final"], "\n".join(lines)

    with gr.Blocks(title="HandFont Studio") as ui:
        gr.Markdown("## HandFont Studio · 参数化 + AI 辅助的手写字体生成器")
        with gr.Tab("项目"):
            with gr.Row():
                path = gr.Textbox(default_project, label="项目目录")
                name = gr.Textbox("MyHand", label="字体名")
            b = gr.Button("打开 / 新建")
            st = gr.Code(label="状态", language="json")
            b.click(open_project, [path, name], st)
        with gr.Tab("1 采集模板"):
            with gr.Row():
                cjk = gr.Number(300, label="手写汉字数（按字频）")
                smp = gr.Number(1, label="每字写几遍")
                cell = gr.Number(17, label="格子边长 mm")
                mth = gr.Checkbox(True, label="附数学校准页")
            b = gr.Button("生成模板")
            with gr.Row():
                im = gr.Image(label="第 1 页预览", type="filepath")
                pdf = gr.File(label="模板 PDF")
            msg = gr.Textbox(label="")
            b.click(make_template, [cjk, smp, cell, mth], [im, pdf, msg])
        with gr.Tab("2 扫描识别"):
            files = gr.File(file_count="multiple", label="手写后的照片/扫描件（四角标记要入镜）", type="filepath")
            page = gr.Number(None, label="页码（标记丢失时才填）")
            b = gr.Button("识别")
            with gr.Row():
                rep = gr.Code(label="报告", language="json")
                sheet = gr.Image(label="待复核样本", type="filepath")
            b.click(do_scan, [files, page], [rep, sheet])
        with gr.Tab("3 训练与校准"):
            with gr.Row():
                b1 = gr.Button("风格拟合 + 评估")
                b2 = gr.Button("数学校准页测量")
            with gr.Row():
                o1 = gr.Code(label="结果", language="json")
                i1 = gr.Image(label="对比图 / 校准图", type="filepath")
            b1.click(do_fit, None, [o1, i1])
            b2.click(do_calib, None, [o1, i1])
        with gr.Tab("4 生成字体"):
            cs = gr.Dropdown(["sample-only", "common-1000", "common-3500", "gb2312-1", "gb2312"], value="gb2312-1",
                             label="汉字范围")
            b = gr.Button("生成 OTF（含 MATH 表）")
            with gr.Row():
                info = gr.Code(label="信息", language="json")
                spec = gr.Image(label="字样", type="filepath")
            otf = gr.File(label="字体文件")
            b.click(do_build, cs, [info, spec, otf])
        with gr.Tab("5 公式"):
            tex = gr.Textbox(r"x=\frac{-b\pm\sqrt{b^2-4ac}}{2a}", label="LaTeX")
            dsp = gr.Checkbox(True, label="独立公式（display）")
            b = gr.Button("排版")
            fim = gr.Image(type="filepath")
            b.click(do_math, [tex, dsp], fim)
        with gr.Tab("6 写到纸上"):
            with gr.Row():
                paper = gr.Image(label="纸张照片（方格/横线/白纸，可倾斜、有阴影）", type="filepath")
                txt = gr.Textbox(lines=8, label="内容（$行内公式$，$$独立公式$$，空行分段）",
                                 value="今天的物理作业：由能量守恒得 $v=\\sqrt{2gh}$。\n$$E_k=\\frac{1}{2}mv^2$$")
            b = gr.Button("写上去")
            with gr.Row():
                out = gr.Image(label="结果", type="filepath")
                ov = gr.Image(label="纸张分析", type="filepath")
            rj = gr.Code(label="分析与排版", language="json")
            b.click(do_compose, [paper, txt], [out, ov, rj])
        with gr.Tab("参数"):
            pre = gr.Textbox("style.cjk.", label="前缀过滤")
            tbl = gr.Dataframe(headers=["参数", "值", "来源", "范围", "单位", "说明"], wrap=True)
            gr.Button("刷新").click(list_params, pre, tbl)
            with gr.Row():
                k = gr.Textbox(label="参数名")
                v = gr.Textbox(label="新值（JSON）")
            gr.Button("修改").click(set_param, [k, v], tbl)
        with gr.Tab("AI 助手"):
            with gr.Row():
                prov = gr.Dropdown(["openai", "anthropic", "mock"], value="openai", label="接口")
                base = gr.Textbox("https://api.deepseek.com/v1", label="OpenAI 兼容地址")
                mdl = gr.Textbox("deepseek-chat", label="模型")
                kenv = gr.Textbox("HANDFONT_API_KEY", label="API Key 环境变量名")
            with gr.Row():
                vis = gr.Checkbox(False, label="发送图片（视觉模型）")
                mode = gr.Dropdown(["suggest", "auto", "off"], value="suggest", label="权限")
                task = gr.Dropdown(["tune", "qa", "calibrate", "compose", "free"], value="tune", label="任务")
            goal = gr.Textbox(label="补充目标（可选）")
            b = gr.Button("运行")
            fin = gr.Textbox(label="AI 总结", lines=6)
            tr = gr.Textbox(label="工具调用轨迹", lines=10)
            b.click(run_agent, [prov, base, mdl, kenv, vis, mode, task, goal], [fin, tr])
    return ui


def allowed_paths(project):
    """Gradio 只允许返回白名单目录里的文件：项目目录、当前目录、用户主目录。"""
    return [str(Path(project).resolve().parent), str(Path.cwd()), str(Path.home())]


def launch(project="myfont", port=7860, share=False):
    ui = build_ui(project)
    ui.launch(server_name="127.0.0.1", server_port=port, share=share, inbrowser=True,
              allowed_paths=allowed_paths(project), show_error=True)
