"""基准字形来源（机械层）：给“没手写过的字”提供结构骨架。

- 汉字：Make Me a Hanzi 的笔画中线（按笔顺、真笔画，源自文鼎楷体；9574 字，覆盖 GB2312 全部）
- 拉丁/希腊/数字/符号：把细字重字体（DejaVu Sans ExtraLight → Regular 兜底）栅格化后取骨架
- 其他：任意用户提供的字体（handfont/data/fonts 或项目 fonts/ 目录）骨架兜底
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from fontTools.ttLib import TTFont

from .charsets import hanzi_medians, script_of
from .strokes import alpha_to_strokes_em
from .marks import punctuation

FONT_DIR = Path(__file__).parent / "data" / "fonts"
LATIN_FONTS = ["DejaVuSans-ExtraLight.ttf", "DejaVuSans.ttf", "DejaVuMathTeXGyre.ttf"]
CJK_FALLBACK_FONTS = ["LXGWWenKai-Light.ttf", "NotoSansCJK-Thin.ttc", "NotoSansCJK-Light.ttc", "simkai.ttf",
                      "msyhl.ttc", "msyh.ttc", "wqy-zenhei.ttc"]
SYSTEM_DIRS = [Path("/usr/share/fonts"), Path("C:/Windows/Fonts"), Path("/System/Library/Fonts"),
               Path("/Library/Fonts"), Path.home() / "Library/Fonts", Path.home() / ".fonts"]


def find_font(name: str, extra_dirs=()) -> Path | None:
    for d in [*extra_dirs, FONT_DIR, *SYSTEM_DIRS]:
        d = Path(d)
        if not d.exists():
            continue
        p = d / name
        if p.exists():
            return p
        hits = list(d.rglob(name)) if d in SYSTEM_DIRS else []
        if hits:
            return hits[0]
    return None


@lru_cache(maxsize=16)
def _cmap(path: str):
    return TTFont(path, fontNumber=0, lazy=True).getBestCmap()


@lru_cache(maxsize=16)
def _upm_adv(path: str):
    f = TTFont(path, fontNumber=0, lazy=True)
    return f["head"].unitsPerEm, f["hmtx"].metrics, f.getBestCmap()


class BaseGlyphs:
    """统一接口：strokes(ch) -> (笔画折线列表[em 坐标], 信息)。"""

    def __init__(self, extra_font_dirs=(), em_px=256):
        self.extra = [Path(d) for d in extra_font_dirs]
        self.em_px = em_px
        self.latin_fonts = [p for n in LATIN_FONTS if (p := find_font(n, self.extra))]
        self.cjk_fonts = [p for n in CJK_FALLBACK_FONTS if (p := find_font(n, self.extra))]
        self._cache: dict[str, tuple] = {}

    def has(self, ch: str) -> bool:
        if ch in hanzi_medians() or punctuation(ch):
            return True
        return any(ord(ch) in _cmap(str(p)) for p in self.latin_fonts + self.cjk_fonts)

    def strokes(self, ch: str):
        if ch in self._cache:
            return self._cache[ch]
        med = hanzi_medians().get(ch)
        if med is not None:
            strokes = [np.array(s, float) / 1024.0 for s in med]
            res = (strokes, {"source": "makemeahanzi", "script": "cjk", "advance": 1.0, "width": None})
        else:
            res = punctuation(ch) or self._font_skeleton(ch)
        self._cache[ch] = res
        return res

    def _font_skeleton(self, ch):
        fonts = self.latin_fonts + self.cjk_fonts if script_of(ch) != "cjk" else self.cjk_fonts + self.latin_fonts
        for p in fonts:
            if ord(ch) not in _cmap(str(p)):
                continue
            upm, hm, cmap = _upm_adv(str(p))
            adv = hm[cmap[ord(ch)]][0] / upm
            em = self.em_px
            pad = int(0.6 * em)
            W, H = int(adv * em + 2 * pad) + 1, int(2.4 * em)
            img = Image.new("L", (W, H), 0)
            f = ImageFont.truetype(str(p), em)
            ox, oy = pad, int(1.6 * em)
            ImageDraw.Draw(img).text((ox, oy), ch, font=f, fill=255, anchor="ls")
            a = np.asarray(img, np.float32) / 255.0
            if a.max() < 0.5:
                continue
            strokes, w = alpha_to_strokes_em(a, em, (ox, oy), smooth_sigma_em=0.006, spur_factor=0.6)
            if strokes:
                return strokes, {"source": f"skeleton:{p.name}", "script": script_of(ch), "advance": adv, "width": w}
        return [], {"source": "missing", "script": script_of(ch), "advance": 0.5, "width": None}


@lru_cache(maxsize=1)
def default_base() -> BaseGlyphs:
    return BaseGlyphs()
