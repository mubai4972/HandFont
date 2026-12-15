"""采集模板生成（机械层）。

每页四角 ArUco 标记（ID 0-3，用于透视校正）+ 页码标记（ID = 10 + 页序）。
书写框分三类：
  cjk   方框 + 田字格虚线；框 = 1 em，em 坐标 y∈[-0.12, 0.88]
  latin 方框 + 基线(实线)/x 高线(虚线)/大写线(点线)；em 坐标 y∈[-0.24, 0.76]
  calib 宽框（数学校准），带基线与 x 高线
所有辅助线用浅红色（默认），扫描时按颜色滤除。
"""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from .charsets import MATH_TABLE, script_of, template_groups
from .textdraw import draw_text

ARUCO_DICT = cv2.aruco.DICT_4X4_250
PAGE_ID_BASE = 10
CJK_EM = (-0.12, 0.88)
LATIN_EM = (-0.24, 0.76)
XHEIGHT_GUIDE = 0.42
CAP_GUIDE = 0.68

# 数学校准项：(id, 提示, 参考写法, (宽 em, 高 em, 基线距底 em), 解析器)
CALIB_ITEMS = [
    ("frac1", "竖式分数：a 在上，b 在下", r"\frac{a}{b}", (2.6, 2.6, 1.15), "frac"),
    ("frac2", "竖式分数：(x+1)/(x-1)", r"\frac{x+1}{x-1}", (4.2, 2.6, 1.15), "frac"),
    ("sqrt1", "根号盖住 x", r"\sqrt{x}", (2.6, 1.7, 0.45), "sqrt"),
    ("sqrt2", "根号盖住 a²+b²", r"\sqrt{a^2+b^2}", (4.6, 1.9, 0.45), "sqrt"),
    ("sqrt3", "根号盖住分数 1/2", r"\sqrt{\frac{1}{2}}", (2.8, 2.8, 1.15), "sqrt"),
    ("minus", "a − b（减号）", r"a-b", (2.8, 1.3, 0.35), "binop"),
    ("times", "a × b（乘号）", r"a\times b", (2.8, 1.3, 0.35), "binop"),
    ("cdot", "a · b（点写在中间高度）", r"a\cdot b", (2.8, 1.3, 0.35), "binop"),
    ("rel", "x + y = z（按平时间距）", r"x+y=z", (4.6, 1.3, 0.35), "spacing"),
    ("sup", "x²（平方）", r"x^2", (2.2, 1.5, 0.35), "sup"),
    ("sub", "aₙ（下标）", r"a_n", (2.2, 1.5, 0.45), "sub"),
    ("words", "a bad cab（英文词间空格）", r"\text{a bad cab}", (5.6, 1.3, 0.35), "words"),
    ("paren", "(a+b)（括号）", r"(a+b)", (3.6, 1.5, 0.4), "paren"),
    ("vec", "矢量 F（箭头写在上方）", r"\vec{F}", (2.2, 1.8, 0.35), "accent"),
]


def _hex(c):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _dashed(d, p0, p1, color, width=1, dash=10, gap=8):
    p0, p1 = np.array(p0, float), np.array(p1, float)
    L = np.linalg.norm(p1 - p0)
    if L < 1:
        return
    u = (p1 - p0) / L
    t = 0.0
    while t < L:
        a = p0 + u * t
        b = p0 + u * min(t + dash, L)
        d.line([tuple(a), tuple(b)], fill=color, width=width)
        t += dash + gap


def _marker(id_, size):
    dic = cv2.aruco.getPredefinedDictionary(ARUCO_DICT)
    return Image.fromarray(cv2.aruco.generateImageMarker(dic, id_, size))


def build_template(params, out_dir: Path) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    dpi = params["capture.dpi"]
    mm = dpi / 25.4
    W, H = (int(210 * mm), int(297 * mm)) if params["capture.page"] == "A4" else (int(215.9 * mm), int(279.4 * mm))
    em = params["capture.cell_mm"] * mm
    guide = _hex(params["capture.guide_color"])
    msize = int(10 * mm)
    mpad = int(6 * mm)
    left, right = int(14 * mm), W - int(14 * mm)
    top, bottom = int(27 * mm), H - int(20 * mm)
    label_h = 0.32 * em
    gap_x, gap_y = 0.20 * em, 0.14 * em
    cols = int(min(params["capture.cols"], (right - left + gap_x) // (em + gap_x)))
    pitch_x = (right - left - cols * em) / max(cols - 1, 1) + em
    pitch_y = label_h + em + gap_y
    rows = int((bottom - top + gap_y) // pitch_y)

    # ---- 待写条目
    hints = {c: h for c, _, _, h in MATH_TABLE}
    entries = []
    spc = params["capture.samples_per_char"]
    seen = set()
    for gname, chars in template_groups(params["capture.cjk_count"], params["capture.math_calibration"]):
        for ch in dict.fromkeys(chars):
            if ch in seen:
                continue
            seen.add(ch)
            for k in range(spc):
                entries.append({"char": ch, "variant": k, "group": gname,
                                "type": "cjk" if script_of(ch) == "cjk" else "latin", "hint": hints.get(ch, "")})
    per_page = cols * rows
    pages_cells = [entries[i:i + per_page] for i in range(0, len(entries), per_page)]

    manifest = {"version": 1, "dpi": dpi, "page_px": [W, H], "em_px": em, "aruco": "DICT_4X4_250",
                "page_id_base": PAGE_ID_BASE, "guide_color": params["capture.guide_color"], "pages": []}

    def corner_markers():
        return {0: (mpad, mpad), 1: (W - mpad - msize, mpad), 2: (W - mpad - msize, H - mpad - msize),
                3: (mpad, H - mpad - msize)}

    n_pages = len(pages_cells) + (1 if params["capture.math_calibration"] else 0)
    images = []

    def new_page(pi, title):
        img = Image.new("RGB", (W, H), "white")
        d = ImageDraw.Draw(img)
        mk = {}
        for mid, (x, y) in corner_markers().items():
            img.paste(_marker(mid, msize), (x, y))
            mk[mid] = [[x, y], [x + msize, y], [x + msize, y + msize], [x, y + msize]]
        pid = PAGE_ID_BASE + pi
        px, py = mpad + msize + int(4 * mm), mpad
        img.paste(_marker(pid, int(msize * 0.8)), (px, py))
        s8 = int(msize * 0.8)
        mk[pid] = [[px, py], [px + s8, py], [px + s8, py + s8], [px, py + s8]]
        tx = px + s8 + int(4 * mm)
        draw_text(d, (tx, mpad + int(5 * mm)), f"HandFont 手写采集模板 · 第 {pi + 1}/{n_pages} 页 · {title}",
                  int(4.2 * mm), fill=(0, 0, 0))
        draw_text(d, (tx, mpad + int(10.5 * mm)),
                  "用平时的笔在框内自然书写，别出框；浅红色辅助线会被自动滤除。拍照时让四角黑色标记完整入镜。",
                  int(3.0 * mm), fill=(90, 90, 90))
        return img, d, mk

    def label(d, x, y, text, hint=""):
        size = int(0.24 * em)
        draw_text(d, (x + 4, y + label_h - 0.08 * em), text, size, fill=(110, 110, 110))
        if hint:
            draw_text(d, (x + 0.42 * em, y + label_h - 0.1 * em), hint[:12], int(0.13 * em), fill=(150, 150, 150))

    def box(d, x, y, w, h, kind, em_box):
        d.rectangle([x, y, x + w, y + h], outline=guide, width=3)
        if kind == "cjk":
            _dashed(d, (x + w / 2, y + 4), (x + w / 2, y + h - 4), guide, 1)
            _dashed(d, (x + 4, y + h / 2), (x + w - 4, y + h / 2), guide, 1)
        else:
            y_top_em = em_box[3]
            base = y + (y_top_em - 0.0) * em
            d.line([(x + 2, base), (x + w - 2, base)], fill=guide, width=3)
            _dashed(d, (x + 2, base - XHEIGHT_GUIDE * em), (x + w - 2, base - XHEIGHT_GUIDE * em), guide, 2)
            if kind == "latin":
                _dashed(d, (x + 2, base - CAP_GUIDE * em), (x + w - 2, base - CAP_GUIDE * em), guide, 1, 3, 7)

    for pi, cells in enumerate(pages_cells):
        groups = list(dict.fromkeys(c["group"] for c in cells))
        img, d, mk = new_page(pi, "、".join(groups))
        recs = []
        for i, c in enumerate(cells):
            r, k = divmod(i, cols)
            x = left + k * pitch_x
            y = top + r * pitch_y
            bx, by = x, y + label_h
            em_y = CJK_EM if c["type"] == "cjk" else LATIN_EM
            em_box = [0.0, em_y[0], 1.0, em_y[1]]
            lab = c["char"] + (f" ({c['variant'] + 1})" if spc > 1 else "")
            label(d, x, y, lab, c["hint"])
            box(d, bx, by, em, em, c["type"], em_box)
            recs.append({"id": f"p{pi}_c{i}", "char": c["char"], "variant": c["variant"], "type": c["type"],
                         "box": [bx, by, em, em], "em_box": em_box})
        manifest["pages"].append({"index": pi, "marker_id": PAGE_ID_BASE + pi, "markers": mk, "cells": recs})
        images.append(img)

    if params["capture.math_calibration"]:
        pi = len(pages_cells)
        img, d, mk = new_page(pi, "数学校准页（根号/分数/乘号/上下标/间距）")
        recs = []
        x, y = left, top
        row_h = 0
        for cid, hint, latex, (wem, hem, base_em), parser in CALIB_ITEMS:
            w, h = wem * em, hem * em
            if x + w > right:
                x = left
                y += row_h + label_h + gap_y * 2
                row_h = 0
            draw_text(d, (x + 4, y + label_h - 0.08 * em), hint, int(0.2 * em), fill=(90, 90, 90))
            em_box = [0.0, -base_em, wem, hem - base_em]
            box(d, x, y + label_h, w, h, "calib", em_box)
            recs.append({"id": f"cal_{cid}", "char": cid, "variant": 0, "type": "calib", "latex": latex,
                         "parser": parser, "box": [x, y + label_h, w, h], "em_box": em_box})
            x += w + gap_x * 2
            row_h = max(row_h, h)
        manifest["pages"].append({"index": pi, "marker_id": PAGE_ID_BASE + pi, "markers": mk, "cells": recs})
        images.append(img)

    for i, im in enumerate(images):
        im.save(out_dir / f"page_{i + 1:02d}.png")
    images[0].save(out_dir / "template.pdf", save_all=True, append_images=images[1:], resolution=dpi)
    (out_dir / "template.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    return manifest
