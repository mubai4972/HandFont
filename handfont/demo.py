"""一键演示：合成“用户笔迹”→ 模板 → 模拟拍照 → 扫描 → 校准 → 拟合 → 建字体 → 公式 → 纸张融合。"""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np

from .project import Project


def run_demo(root="demo_project", cjk=150, charset="common-1000", paper="grid", log=print):
    from .scan import imread, imwrite, scan_image
    from .synth import fill_template_page, simulate_photo
    from .template import build_template
    t0 = time.time()
    root = Path(root)
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise FileExistsError(f"演示需要空目录，请另选 --dir 路径：{root}")
    p = Project.init(root, "DemoHand")
    p.params.update({"capture.cjk_count": cjk, "font.charset": charset}, "user", "demo")
    man = build_template(p.params, p.path("template"))
    log(f"[1/7] 模板 {len(man['pages'])} 页")
    writer = None
    try:
        from .calibrate import synth_calib_writer
        writer = synth_calib_writer(p)
    except Exception:
        writer = None
    for pg in man["pages"]:
        page = imread(p.path("template", f"page_{pg['index'] + 1:02d}.png"))
        filled = fill_template_page(page, pg, man["em_px"], seed=pg["index"], calib_writer=writer)
        photo, _ = simulate_photo(filled, seed=pg["index"] + 10)
        imwrite(p.path("scans", f"photo_{pg['index'] + 1}.jpg"), photo, 88)
    log("[2/7] 已合成手写并模拟手机拍照（透视 + 阴影 + 色偏 + 噪声）")
    reps = [scan_image(p, p.path("scans", f"photo_{i + 1}.jpg")) for i in range(len(man["pages"]))]
    log(f"[3/7] 扫描完成：{sum(r['cells'] for r in reps)} 格")
    res = {"project": str(root), "scans": [{k: r[k] for k in ('page', 'cells', 'empty', 'reproj_err_px')} for r in reps]}
    from .style import evaluate_style, fit_style
    res["fit"] = fit_style(p)
    res["evaluation"] = evaluate_style(p)
    log("[4/7] 风格拟合完成")
    try:
        from .calibrate import calibrate
        res["calibration"] = calibrate(p)
        log("[5/7] 数学校准完成")
    except ImportError:
        pass
    from .fontbuild import build_font
    info = build_font(p)
    res["font"] = {k: v for k, v in info.items() if k != "math_constants"}
    log(f"[6/7] 字体：{info['path']}")
    from .mathlayout import render_latex
    import cv2
    fp = info["path"]
    for i, tex in enumerate([r"x=\frac{-b\pm\sqrt{b^2-4ac}}{2a}", r"\int_0^{\infty}e^{-x^2}\,dx=\frac{\sqrt{\pi}}{2}",
                             r"\vec{F}=m\vec{a}=\frac{d\vec{p}}{dt}", r"\sum_{n=1}^{\infty}\frac{1}{n^2}=\frac{\pi^2}{6}"]):
        (a, _), _ = render_latex(fp, tex, True, 120, p.params, p.params["style.math.slant_deg"])
        out = p.path("outputs", f"formula_{i + 1}.png")
        cv2.imencode(".png", (255 - a * 255).astype(np.uint8))[1].tofile(str(out))
    try:
        from .compose import compose_on_paper
        from .synth import make_paper_photo
        if paper != "none":
            ph = p.path("scans", f"paper_{paper}.jpg")
            imwrite(ph, make_paper_photo(paper, seed=3), 90)
            text = DEMO_TEXT
            r = compose_on_paper(p, ph, text, out_path=p.path("outputs", f"composed_{paper}.jpg"), font_path=fp)
            res["compose"] = r
            log(f"[7/7] 纸张融合：{r['output']}")
    except ImportError:
        pass
    res["seconds"] = round(time.time() - t0, 1)
    return res


DEMO_TEXT = r"""    在纸上画一个边长为 $a$ 的正方形。
连接一组对角，得到两个相同的直角三角形。
$$d=\sqrt{a^2+a^2}=\sqrt{2}a$$
取 $a=3$，对角线长约为 $4.24$。"""
