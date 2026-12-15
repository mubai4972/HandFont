"""构建可双击的离线网页。无外部资源，HTML 中的私用区映射仅服务于预览。"""
from __future__ import annotations
import argparse
import base64
import io
import json
import math
import sys
from pathlib import Path

from PIL import Image
from fontTools.ttLib import TTFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
from handfont.project import Project
from handfont.synth import make_paper
from handfont.charsets import cjk_by_frequency


def b64(buf):
    return base64.b64encode(buf).decode("ascii")


def jpg(im, quality=88):
    buf = io.BytesIO()
    im.convert("RGB").save(buf, format="JPEG", quality=quality, optimize=True)
    return "data:image/jpeg;base64,"+b64(buf.getvalue())


def atlas(p):
    """仅收录单字墨迹。按来源分组时丢弃原始文件名与目录。"""
    samples = sorted(p.good_samples(), key=lambda s: (s.char, s.variant))
    side, columns = 112, 32
    rows = max(1, math.ceil(len(samples) / columns))
    grid = Image.new("RGB", (columns * side, rows * side), (249, 248, 245))
    groups, meta = {}, {}
    for idx, sample in enumerate(samples):
        mask = Image.fromarray((p.load_alpha(sample) * 255).astype("uint8"))
        mask.thumbnail((side - 8, side - 8), Image.Resampling.LANCZOS)
        x = idx % columns * side + (side - mask.width) // 2
        y = idx // columns * side + (side - mask.height) // 2
        grid.paste((32, 52, 68), (x, y, x + mask.width, y + mask.height), mask)
        group = groups.setdefault(sample.source, len(groups) + 1)
        variants = meta.setdefault(sample.char, [])
        variants.append([len(variants), idx, group])
    return dict(grid=jpg(grid), columns=columns, rows=rows, samples=meta,
                count=dict(unique=len(meta), samples=len(samples)))


def editing_info(font, src):
    """仅描述本工程自产的 CFF1 结构，为离线页面重建个人修订版提供字形索引。"""
    from fontTools.pens.recordingPen import RecordingPen
    cff = font["CFF "].cff
    top = cff.topDictIndex[0]
    assert not top.Private.rawDict and not len(cff.GlobalSubrs)
    cmap = font.getBestCmap()
    outlines = {}
    glyphs = font.getGlyphSet()
    for ch in "×⋅":
        if ch not in src:
            continue
        for name in [src[ch]["name"]]+src[ch]["alternates"]:
            pen = RecordingPen()
            glyphs[name].draw(pen)
            outlines[str(font.getGlyphID(name))] = pen.value
    return dict(gids=[font.getGlyphID(cmap[k]) for k in sorted(cmap)],
        alt={c:[font.getGlyphID(k) for k in row["alternates"]] for c,row in src.items() if row["alternates"]},
        sids=[cff.strings.getSID(name) for name in font.getGlyphOrder()[1:]],
        outlines=outlines, family=cff.strings.getSID(top.FamilyName),
        charStrings=int(top.rawDict["CharStrings"]), bbox=list(top.FontBBox))


def payload(p, *, synthetic=False):
    info = p.read_json("build", "build_info.json")
    if not info:
        raise ValueError("请先用 handfont build 构建字体。")
    otf = p.root / info["path"]
    font = TTFont(otf, recalcTimestamp=False)
    names = set(font.getGlyphOrder())
    src = {}
    for code, name in font.getBestCmap().items():
        alternates = []
        while (alt := f"{name}.alt{len(alternates) + 1}") in names:
            alternates.append(alt)
        src[chr(code)] = {"name": name, "alternates": alternates}
    editing = editing_info(font,src)
    supported = "".join(chr(code) for code in sorted(font.getBestCmap()))
    # 仅对工作台显示字体开放私用区。另存的 OTF 不包含私用映射。
    alts, idx = {}, 0xE000
    for ch,entry in src.items():
        for name in entry["alternates"]:
            if idx > 0xF8FF or idx in font.getBestCmap():
                break
            for t in font["cmap"].tables:
                if t.isUnicode() and t.format in (4,12):
                    t.cmap[idx]=name
            alts[ch] = alts.get(ch,"")+chr(idx)
            idx += 1
    font.flavor = "woff2"
    bf = io.BytesIO()
    font.save(bf)
    rule = font["MATH"].table.MathConstants.FractionRuleThickness.Value / 1000
    font.close()
    paper = Image.fromarray(make_paper("grid", existing="", dpi=165)[:, :, ::-1])
    values = {"rule": "math.rule_thickness","numGap": "math.frac_num_gap",
              "denGap": "math.frac_den_gap","scriptScale":"math.script_scale",
              "radicalGap":"math.radical_gap","axis":"math.axis_height","space":"spacing.space_width",
              "supShift":"math.sup_shift","subShift":"math.sub_shift","operatorSpace":"spacing.math_space_scale"}
    params = {key: p.params[value] for key, value in values.items()}
    params["rule"] = params["rule"] or rule
    return dict(editing=editing, font=b64(bf.getvalue()), otf=b64(otf.read_bytes()),
                alt=alts, supported=supported, synthetic=synthetic, stats=info["stats"],
                codepoints=info["codepoints"], glyphs=info["glyphs"], params=params,
                han="".join(c for c in cjk_by_frequency() if c in supported),
                paper=jpg(paper), **atlas(p))


def read(name):
    return (HERE/name).read_text(encoding="utf-8-sig")


def pack(project, output, *, synthetic=False):
    data = json.dumps(payload(Project(project), synthetic=synthetic),
                      ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    html=read("index.html").replace("/*CSS*/",read("style.css"))
    js="\n".join(read(f) for f in ("math.js","photo.js","calibration.js","supplement.js","layout.js","app.js","calibrate_ui.js","fontedit.js","supplement_ui.js","library.js"))
    assert "</script" not in js.lower()
    html=html.replace("/*LOGIC*/",js).replace("/*ASSETS*/",data)
    output = Path(output)
    output.parent.mkdir(exist_ok=True, parents=True)
    output.write_text(html, encoding="utf8")
    print(f"已构建 {output} · {output.stat().st_size / 1024**2:.1f} MiB")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    pack(args.project, args.out)
