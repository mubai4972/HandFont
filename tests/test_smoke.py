"""冒烟测试：python tests/test_smoke.py（或 pytest）。约 1–2 分钟，覆盖全流程每个阶段。"""
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def test_pipeline():
    from handfont.project import Project
    from handfont.template import build_template
    from handfont.synth import fill_template_page, simulate_photo, make_paper_photo
    from handfont.scan import imread, imwrite, scan_image
    from handfont.calibrate import synth_calib_writer, calibrate
    from handfont.style import fit_style, evaluate_style
    from handfont.fontbuild import build_font
    from handfont.mathlayout import render_latex
    from handfont.compose import compose_on_paper
    from handfont.agent.runner import run_task

    root = Path(tempfile.mkdtemp()) / "t"
    p = Project.init(root, "T")
    p.params.update({"capture.cjk_count": 20, "font.charset": "sample-only"}, "user", "test")
    man = build_template(p.params, p.path("template"))
    writer = synth_calib_writer(p)
    for pg in man["pages"]:
        page = imread(p.path("template", f"page_{pg['index'] + 1:02d}.png"))
        photo, _ = simulate_photo(fill_template_page(page, pg, man["em_px"], seed=pg["index"], calib_writer=writer),
                                  seed=pg["index"])
        f = p.path("scans", f"{pg['index']}.jpg")
        imwrite(f, photo)
        r = scan_image(p, f)
        assert r["reproj_err_px"] < 8, r
    s = fit_style(p, workers=1)
    assert "cjk" in s["scripts"] and abs(s["scripts"]["cjk"]["rise_deg"] - 6.0) < 3.5
    e = evaluate_style(p)
    assert e["cjk"]["improvement"] > 0.3
    c = calibrate(p)
    assert "math.axis_height" in c["applied"]
    info = build_font(p, workers=1) if "workers" in build_font.__code__.co_varnames else build_font(p)
    assert info["glyphs"] > 300 and "uni221A" in info["math_variants"]
    (a, _), box = render_latex(info["path"], r"\frac{a}{b}+\sqrt{x^2+1}", True, 80, p.params)
    assert a.max() > 0.9 and box.w > 0
    ph = p.path("scans", "paper.jpg")
    imwrite(ph, make_paper_photo("grid", seed=1))
    r = compose_on_paper(p, ph, "测试$x^2$", font_path=info["path"])
    assert r["paper"]["type"] == "grid" and r["layout"]["glyphs"] >= 2
    p.params.update({"agent.provider": "mock", "agent.mode": "suggest"}, "user", "test")
    r = run_task(p, "tune", log=lambda *_: None)
    assert r["steps"] >= 3
    shutil.rmtree(root.parent, ignore_errors=True)


if __name__ == "__main__":
    import time
    t = time.time()
    test_pipeline()
    print(f"全部通过（{time.time() - t:.0f} 秒）")
