"""界面/模板用的文字绘制：优先系统中文字体，找不到就用笔画中线自绘（保证任何机器都能出模板）。"""
from __future__ import annotations

from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .basesource import find_font
from .charsets import hanzi_medians

UI_CJK_FONTS = ["NotoSansCJK-Regular.ttc", "msyh.ttc", "msyh.ttf", "simhei.ttf", "PingFang.ttc",
                "wqy-zenhei.ttc", "NotoSansCJK-Medium.ttc", "LXGWWenKai-Light.ttf", "simsun.ttc"]


@lru_cache(maxsize=1)
def ui_cjk_font_path():
    for n in UI_CJK_FONTS:
        p = find_font(n)
        if p:
            return str(p)
    return None


@lru_cache(maxsize=1)
def ui_latin_font_path():
    p = find_font("DejaVuSans.ttf")
    return str(p) if p else None


@lru_cache(maxsize=64)
def _font(path, size):
    return ImageFont.truetype(path, size)


def draw_text(draw: ImageDraw.ImageDraw, xy, text: str, size: int, fill=0, anchor="ls"):
    """在 (x, 基线 y) 处绘制混排文字，返回结束 x。"""
    x, y = xy
    cjk = ui_cjk_font_path()
    lat = ui_latin_font_path()
    for ch in text:
        is_cjk = ord(ch) >= 0x2E80
        path = cjk if (is_cjk and cjk) else lat
        if is_cjk and not cjk:
            x = _draw_median_char(draw, x, y, ch, size, fill)
            continue
        if path is None:
            continue
        f = _font(path, size)
        draw.text((x, y), ch, font=f, fill=fill, anchor="ls")
        x += f.getlength(ch)
    return x


def _draw_median_char(draw, x, y, ch, size, fill):
    med = hanzi_medians().get(ch)
    if not med:
        return x + size
    w = max(1, int(size * 0.07))
    for s in med:
        pts = [(x + px / 1024 * size, y - (py / 1024 + 0.12) * size + 0.12 * size) for px, py in s]
        if len(pts) == 1:
            pts = pts * 2
        draw.line(pts, fill=fill, width=w, joint="curve")
    return x + size


def text_width(text, size):
    cjk = ui_cjk_font_path()
    lat = ui_latin_font_path()
    w = 0.0
    for ch in text:
        is_cjk = ord(ch) >= 0x2E80
        if is_cjk:
            w += _font(cjk, size).getlength(ch) if cjk else size
        elif lat:
            w += _font(lat, size).getlength(ch)
    return w


def contact_sheet(items, cols=10, cell=120, label_size=16, title=None):
    """items: [(label, 灰度/彩色 np 图像)] → 拼图（供人或 AI 审阅）。"""
    rows = (len(items) + cols - 1) // cols
    top = 40 if title else 0
    sheet = Image.new("RGB", (cols * cell, rows * (cell + label_size + 6) + top), "white")
    d = ImageDraw.Draw(sheet)
    if title:
        draw_text(d, (8, 28), title, 20, fill=(0, 0, 0))
    for i, (label, img) in enumerate(items):
        r, c = divmod(i, cols)
        x0, y0 = c * cell, top + r * (cell + label_size + 6)
        if img is not None:
            im = Image.fromarray(img if img.dtype == np.uint8 else (np.clip(img, 0, 1) * 255).astype(np.uint8))
            im.thumbnail((cell - 6, cell - 6))
            sheet.paste(im.convert("RGB"), (x0 + (cell - im.width) // 2, y0 + 3 + (cell - 6 - im.height) // 2))
        d.rectangle([x0, y0, x0 + cell - 1, y0 + cell + label_size + 5], outline=(220, 220, 220))
        draw_text(d, (x0 + 4, y0 + cell + label_size), str(label)[:14], label_size, fill=(30, 30, 160))
    return sheet
