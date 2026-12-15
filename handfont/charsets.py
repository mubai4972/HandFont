"""字符集与数学符号表。

- 汉字：按字频排序的 GB2312（data/cjk_freq_gb2312.txt，由 jieba 词频折算）
- 拉丁/希腊/数字/ASCII 标点/拼音声调符号/罗马数字
- 数学物理符号：每个符号带 TeX 数学类（Ord/Op/Bin/Rel/Open/Close/Punct）与命令名，
  供数学排版引擎决定原子间距（借鉴 TeX 的间距表）。
"""
from __future__ import annotations

import gzip
import json
import unicodedata
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).parent / "data"

DIGITS = "0123456789"
LATIN_UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
LATIN_LOWER = "abcdefghijklmnopqrstuvwxyz"
ASCII_PUNCT = ",.;:!?'\"()[]{}-_/\\@#$%&*+=<>~^|`"
GREEK_LOWER = "αβγδεζηθικλμνξοπρστυφχψω"
GREEK_UPPER = "ΓΔΘΛΞΠΣΥΦΨΩ"
CJK_PUNCT = "，。、；：？！“”‘’（）《》【】—…·「」～"
# 拼音/西文重音：手写一次“附加符号”，带调字母由组合生成
ACCENT_MARKS = "ˉˊˇˋ¨ˆ˜˙˚"
COMPOSED_LATIN = "āáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜüÜÄÖäöñÑçÇêëâîïôûÉÈÊËÀÂÎÏÔÛÙ"
ROMAN_NUMERALS = "ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫⅰⅱⅲⅳⅴⅵⅶⅷⅸⅹⅺⅻ"

# (字符, TeX 命令名(可多个), 数学类, 模板提示)
MATH_TABLE = [
    ("+", "", "bin", "加"), ("−", "", "bin", "减号(比连字符长)"), ("×", "times", "bin", "乘"),
    ("÷", "div", "bin", "除"), ("⋅", "cdot", "bin", "点乘(写在中间高度)"), ("±", "pm", "bin", "正负"),
    ("∓", "mp", "bin", "负正"), ("∘", "circ", "bin", "复合/度"), ("⊕", "oplus", "bin", ""),
    ("⊗", "otimes", "bin", ""), ("∪", "cup", "bin", "并"), ("∩", "cap", "bin", "交"),
    ("∧", "wedge land", "bin", "且"), ("∨", "vee lor", "bin", "或"),
    ("=", "", "rel", "等号"), ("≠", "neq ne", "rel", "不等"), ("≈", "approx", "rel", "约等"),
    ("≡", "equiv", "rel", "恒等"), ("≤", "leq le", "rel", ""), ("≥", "geq ge", "rel", ""),
    ("<", "lt", "rel", ""), (">", "gt", "rel", ""), ("≪", "ll", "rel", ""), ("≫", "gg", "rel", ""),
    ("∝", "propto", "rel", "正比"), ("∼", "sim", "rel", ""), ("≅", "cong", "rel", "全等"),
    ("∈", "in", "rel", "属于"), ("∉", "notin", "rel", ""), ("⊂", "subset", "rel", ""),
    ("⊆", "subseteq", "rel", ""), ("⊥", "perp", "rel", "垂直"), ("∥", "parallel", "rel", "平行"),
    ("→", "to rightarrow", "rel", ""), ("←", "leftarrow gets", "rel", ""), ("↔", "leftrightarrow", "rel", ""),
    ("⇒", "Rightarrow implies", "rel", ""), ("⇔", "Leftrightarrow iff", "rel", ""),
    ("⇌", "rightleftharpoons", "rel", "可逆反应"), ("↑", "uparrow", "rel", "气体"), ("↓", "downarrow", "rel", "沉淀"),
    ("∞", "infty", "ord", "无穷"), ("∂", "partial", "ord", "偏导"), ("∇", "nabla", "ord", "梯度"),
    ("ℏ", "hbar", "ord", "约化普朗克"), ("°", "degree", "ord", "度"), ("′", "prime", "ord", "撇"),
    ("∠", "angle", "ord", "角"), ("△", "triangle", "ord", "三角形"), ("∅", "emptyset varnothing", "ord", "空集"),
    ("∀", "forall", "ord", ""), ("∃", "exists", "ord", ""), ("¬", "neg lnot", "ord", ""),
    ("∴", "therefore", "rel", "所以"), ("∵", "because", "rel", "因为"), ("⋯", "cdots", "inner", "居中省略号"),
    ("…", "ldots dots", "inner", "底部省略号"), ("%", "%", "ord", ""), ("‰", "permil", "ord", ""),
    ("℃", "celsius", "ord", "摄氏度"), ("Å", "angstrom", "ord", "埃"), ("†", "dagger", "ord", ""),
    ("∫", "int", "op", "积分"), ("∬", "iint", "op", "二重积分"), ("∮", "oint", "op", "环路积分"),
    ("∑", "sum", "op", "求和"), ("∏", "prod", "op", "求积"),
    ("√", "surd", "radical", "根号(只写对勾+一小段横线)"),
    ("(", "", "open", ""), (")", "", "close", ""), ("[", "lbrack", "open", ""), ("]", "rbrack", "close", ""),
    ("{", "lbrace", "open", ""), ("}", "rbrace", "close", ""), ("⟨", "langle", "open", ""),
    ("⟩", "rangle", "close", ""), ("|", "vert", "ord", "绝对值竖线"), ("‖", "Vert", "ord", "范数双竖线"),
    (",", "", "punct", ""), (";", "", "punct", ""), (":", "colon", "punct", ""), ("!", "", "close", ""),
]
MATH_CLASS = {c: cls for c, _, cls, _ in MATH_TABLE}
TEX_COMMANDS: dict[str, str] = {}
for c, names, cls, _ in MATH_TABLE:
    for n in names.split():
        if n.isalpha():
            TEX_COMMANDS[n] = c
_GREEK_NAMES = ("alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron pi rho sigma "
                "tau upsilon phi chi psi omega").split()
for n, c in zip(_GREEK_NAMES, GREEK_LOWER):
    TEX_COMMANDS[n] = c
for n, c in zip("Gamma Delta Theta Lambda Xi Pi Sigma Upsilon Phi Psi Omega".split(), GREEK_UPPER):
    TEX_COMMANDS[n] = c
TEX_COMMANDS.update({"varepsilon": "ε", "varphi": "φ", "vartheta": "θ", "ell": "l", "lbrace": "{", "rbrace": "}",
                     "{": "{", "}": "}", "|": "‖", "lvert": "|", "rvert": "|", "ohm": "Ω", "micro": "μ"})
# 同形/等价字符：排版时统一映射到用户写过的那一个
EQUIVALENT = {"-": "−", "·": "⋅", "µ": "μ", "Ω": "Ω", "Å": "Å", "ϵ": "ε", "ϕ": "φ", "∣": "|", "∗": "*",
              "ﬁ": "fi", "－": "−", "＋": "+", "＝": "="}
MATH_TEMPLATE = [c for c, *_ in MATH_TABLE if c not in ",;:!()[]{}|<>=+%"]


def script_of(ch: str) -> str:
    """返回风格分组：cjk / latin / digit / math。"""
    o = ord(ch)
    if 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF or 0x20000 <= o <= 0x2FFFF or ch in CJK_PUNCT \
            or 0x3000 <= o <= 0x303F or 0xFF00 <= o <= 0xFFEF:
        return "cjk"
    if ch in DIGITS:
        return "digit"
    if ch in MATH_CLASS and ch not in ASCII_PUNCT:
        return "math"
    cat = unicodedata.category(ch)
    if cat.startswith("S"):
        return "math"
    return "latin"


def is_punct(ch: str) -> bool:
    return ch in CJK_PUNCT or ch in ASCII_PUNCT or unicodedata.category(ch).startswith("P")


def keeps_position(ch: str) -> bool:
    """书写位置有意义的字符（标点、引号、上标类），归一化时不移动。"""
    return is_punct(ch) or ch in "°′\"'`^~_ˉˊˇˋ¨ˆ˜˙˚"


@lru_cache(maxsize=1)
def cjk_by_frequency() -> str:
    return (DATA / "cjk_freq_gb2312.txt").read_text(encoding="utf-8").strip()


@lru_cache(maxsize=1)
def gb2312_level1() -> str:
    out = []
    for b1 in range(0xB0, 0xD8):
        for b2 in range(0xA1, 0xFF):
            try:
                out.append(bytes([b1, b2]).decode("gb2312"))
            except UnicodeDecodeError:
                pass
    return "".join(out)


def cjk_charset(name: str) -> str:
    freq = cjk_by_frequency()
    if name == "sample-only":
        return ""
    if name == "common-1000":
        return freq[:1000]
    if name == "common-3500":
        return freq[:3500]
    if name == "gb2312-1":
        return gb2312_level1()
    if name == "gb2312":
        return freq
    p = Path(name)
    if p.exists():
        return "".join(dict.fromkeys(p.read_text(encoding="utf-8").strip()))
    raise ValueError(f"未知汉字集 {name}")


@lru_cache(maxsize=1)
def hanzi_medians() -> dict:
    with gzip.open(DATA / "hanzi_medians.json.gz", "rt", encoding="utf-8") as f:
        return json.load(f)


@lru_cache(maxsize=1)
def hanzi_decomposition() -> dict:
    with gzip.open(DATA / "hanzi_decomp.json.gz", "rt", encoding="utf-8") as f:
        return json.load(f)


def template_groups(cjk_count: int, math: bool = True) -> list[tuple[str, str]]:
    """模板分组：(组名, 字符串)。顺序 = 先少而关键（数字/字母/符号），再汉字。"""
    groups = [("数字", DIGITS), ("大写字母", LATIN_UPPER), ("小写字母", LATIN_LOWER),
              ("西文标点", ASCII_PUNCT), ("中文标点", CJK_PUNCT)]
    if math:
        groups += [("数学物理符号", "".join(MATH_TEMPLATE)), ("希腊字母", GREEK_LOWER + GREEK_UPPER),
                   ("附加符号(拼音声调等)", ACCENT_MARKS)]
    if cjk_count > 0:
        groups.append(("常用汉字", cjk_by_frequency()[:cjk_count]))
    return groups


def glyph_name(ch: str) -> str:
    o = ord(ch)
    return f"uni{o:04X}" if o <= 0xFFFF else f"u{o:05X}"
