"""参数注册表（参数层）。

每个参数都声明：默认值、取值范围、单位、所属阶段、谁可以改（fit=自动拟合 / agent=AI / user=用户），
以及给 AI 的调参提示。ParamStore 保存当前值，并记录每次修改的来源与理由（可审计、可回滚）。

单位约定：
  em      —— 相对字身（1 em = 字体 1000 单位；汉字格子边长 = 1 em）
  xstroke —— 相对用户笔宽
  mu      —— TeX 数学单位，1 mu = 1/18 em
  frac    —— 相对某个参考尺寸的比例（在说明里写明参考）
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any


@dataclass
class Param:
    key: str
    default: Any
    rng: tuple | None = None          # (min, max) 数值范围
    choices: list | None = None       # 枚举
    unit: str = ""
    desc: str = ""
    tunable: str = "ua"               # u=user a=agent f=fit
    hint: str = ""                    # 给 AI 的调参提示
    stage: str = ""

    @property
    def group(self) -> str:
        return self.key.split(".")[0]

    def validate(self, v):
        if self.choices is not None:
            if v not in self.choices:
                raise ValueError(f"{self.key}: {v!r} 不在可选值 {self.choices}")
            return v
        if isinstance(self.default, bool):
            if isinstance(v, str):
                return v.lower() in ("1", "true", "yes", "on")
            return bool(v)
        if isinstance(self.default, int) and not isinstance(self.default, bool):
            v = int(round(float(v)))
        elif isinstance(self.default, float):
            v = float(v)
        if self.rng is not None and isinstance(v, (int, float)):
            lo, hi = self.rng
            if not (lo <= v <= hi):
                raise ValueError(f"{self.key}: {v} 超出范围 [{lo}, {hi}]")
        return v


REGISTRY: dict[str, Param] = {}


def P(key, default, rng=None, unit="", desc="", tunable="ua", hint="", choices=None, stage=None):
    REGISTRY[key] = Param(key, default, rng, choices, unit, desc, tunable, hint,
                          stage or key.split(".")[0])


# ---------------------------------------------------------------- capture（模板）
P("capture.page", "A4", choices=["A4", "Letter"], desc="模板纸张")
P("capture.dpi", 300, (150, 600), "dpi", "模板/扫描内部分辨率", tunable="u")
P("capture.cell_mm", 17.0, (10.0, 30.0), "mm", "书写格边长（=1 em 的物理尺寸）", tunable="u")
P("capture.cols", 9, (4, 14), "", "每页列数", tunable="u")
P("capture.cjk_count", 300, (0, 6763), "字", "模板里要手写的常用汉字数（按字频）", tunable="u",
  hint="写得越多，真笔迹覆盖越高；300 字约覆盖日常文本 70%+ 的字次")
P("capture.samples_per_char", 1, (1, 4), "次", "每个字写几遍（>1 时字体内置随机替换变体）", tunable="u")
P("capture.guide_color", "#f2a0a0", desc="格线/辅助线颜色（滤色用，默认浅红，适合蓝/黑笔）", tunable="u")
P("capture.math_calibration", True, desc="是否附带数学校准页（根号/分数/×·/上下标/间距）", tunable="u")

# ---------------------------------------------------------------- preprocess（扫描/预处理）
P("preprocess.dropout", "auto", choices=["auto", "red", "gray"], desc="滤色通道：auto 按格线颜色自动选")
P("preprocess.illum_kernel", 0.25, (0.05, 1.0), "frac(格边长)", "背景光照估计核大小（相对格边长）",
  hint="阴影边缘很硬时调小；笔画很粗时调大")
P("preprocess.ink_threshold", 0.55, (0.2, 0.9), "frac", "二值化阈值（相对纸面亮度，越小越严格）",
  hint="笔迹发虚/断笔时调大；格线残留/噪点多时调小")
P("preprocess.min_speck", 0.0006, (0.0, 0.01), "em²", "小于此面积的墨点视为噪点")
P("preprocess.box_inset", 0.035, (0.0, 0.15), "em", "切格时向内收缩，避开格框残留")
P("preprocess.position_fidelity", 0.35, (0.0, 1.0), "frac",
  "保留书写时的位置/大小偏差的比例：0=完全归一化，1=原样保留", tunable="uaf",
  hint="字体文件建议 0.2~0.4；想要更‘随手’的效果可调高")

# ---------------------------------------------------------------- style（风格，按脚本分组）
for s, name in (("cjk", "汉字"), ("latin", "拉丁字母"), ("digit", "数字"), ("math", "数学符号")):
    P(f"style.{s}.stroke_width", 0.055 if s == "cjk" else 0.06, (0.015, 0.16), "em",
      f"{name}笔宽", tunable="uaf", hint="由样本骨架距离变换的中位数自动拟合")
    P(f"style.{s}.slant_deg", 0.0, (-25.0, 25.0), "deg", f"{name}竖画倾斜（正=右倾）", tunable="uaf")
    P(f"style.{s}.rise_deg", 0.0 if s != "cjk" else 3.0, (-12.0, 15.0), "deg",
      f"{name}横画上扬角（左低右高）", tunable="uaf")
    P(f"style.{s}.aspect", 1.0, (0.7, 1.4), "frac", f"{name}宽高比修正（>1 更宽）", tunable="uaf")
    P(f"style.{s}.scale", 0.86 if s == "cjk" else 1.0, (0.5, 1.2), "frac", f"{name}字面大小", tunable="uaf")
    P(f"style.{s}.offset_x", 0.0, (-0.15, 0.15), "em", f"{name}重心水平偏移", tunable="uaf")
    P(f"style.{s}.offset_y", 0.0, (-0.15, 0.15), "em", f"{name}重心垂直偏移", tunable="uaf")
    P(f"style.{s}.tightness", 1.0, (0.7, 1.5), "γ", f"{name}中宫收放（>1 收紧，<1 放开）", tunable="uaf",
      hint="欧体式中宫紧收约 1.15~1.3；圆胖字体 <1")
    P(f"style.{s}.wobble", 0.006, (0.0, 0.03), "em", f"{name}笔画抖动幅度（低频）",
      hint="看起来太‘机打’时调大；太乱时调小")
    P(f"style.{s}.wobble_freq", 1.6, (0.5, 5.0), "周/em", f"{name}抖动频率")
    P(f"style.{s}.stroke_jitter", 0.012, (0.0, 0.05), "em", f"{name}单笔随机位移（笔画间不严格对齐）")
    P(f"style.{s}.stroke_rot_jitter", 2.0, (0.0, 10.0), "deg", f"{name}单笔随机旋转")
    P(f"style.{s}.end_extend", 0.0, (-0.3, 0.3), "frac(笔长)", f"{name}笔画两端伸缩（负=笔画短、不搭接）")
    P(f"style.{s}.pressure_var", 0.10, (0.0, 0.5), "frac", f"{name}笔压（宽度）变化")
    P(f"style.{s}.end_taper", 0.25, (0.0, 0.9), "frac", f"{name}起收笔收细程度")
    P(f"style.{s}.nib_roundness", 1.0, (0.2, 1.0), "frac", f"{name}笔尖圆度（1=圆珠/中性笔，<1=扁笔尖）")
    P(f"style.{s}.nib_angle", 35.0, (0.0, 180.0), "deg", f"{name}扁笔尖角度")
    P(f"style.{s}.smooth", 0.35, (0.0, 1.0), "frac", f"{name}中线平滑程度")

P("style.fit.max_samples", 400, (20, 5000), "个", "风格拟合最多使用多少个样本", tunable="u")
P("style.component_strength", 0.68, (0.0, 1.0), "frac", "部件位移的混合强度，0 时同时关闭笔画位置调整")
P("style.fit.robust", "median", choices=["median", "trimmed_mean"], desc="样本参数汇总方式")
P("style.prefer_user_glyph", True, desc="有手写样本时优先使用样本（否则一律用生成字）")

# ---------------------------------------------------------------- glyph（矢量化/字形）
P("glyph.raster_em", 384, (128, 1024), "px/em", "内部栅格分辨率", tunable="u")
P("glyph.fit_error", 1.6, (0.3, 6.0), "font units", "贝塞尔拟合最大误差（越小越精细、文件越大）")
P("glyph.corner_deg", 55.0, (20.0, 120.0), "deg", "角点判定阈值")
P("glyph.max_variants", 3, (1, 6), "个", "字体中每字最多保留几个手写变体")

# ---------------------------------------------------------------- spacing（间距）
P("spacing.space_width", 0.30, (0.1, 0.8), "em", "英文词间空格宽度", tunable="uaf",
  hint="由校准页“a bad cab”量出；手写通常 0.3~0.45 em")
P("spacing.latin_sidebearing", 0.045, (0.0, 0.2), "em", "拉丁字母左右留白", tunable="uaf")
P("spacing.digit_tabular", False, desc="数字是否等宽（表格对齐）")
P("spacing.cjk_advance", 1.0, (0.8, 1.2), "em", "汉字步进宽度")
P("spacing.math_space_scale", 1.0, (0.5, 2.5), "×", "数学间距（TeX 的 3/4/5mu）整体缩放",
  tunable="uaf", hint="手写公式的运算符两侧通常比印刷体松，校准页“x + y = z”量出")

# ---------------------------------------------------------------- math（数学排版参数，对应 OpenType MATH）
P("math.axis_height", 0.25, (0.1, 0.45), "em", "数学轴高（分数线、减号中心的高度）", tunable="uaf")
P("math.rule_thickness", 0.0, (0.0, 0.15), "em", "分数线/根号横线粗细；0=跟随数学笔宽", tunable="uaf")
P("math.script_scale", 0.70, (0.4, 0.95), "frac", "一级上下标缩放", tunable="uaf")
P("math.scriptscript_scale", 0.55, (0.3, 0.9), "frac", "二级上下标缩放", tunable="uaf")
P("math.sup_shift", 0.36, (0.1, 0.8), "em", "上标基线抬升", tunable="uaf")
P("math.sub_shift", 0.16, (0.0, 0.6), "em", "下标基线下沉", tunable="uaf")
P("math.frac_num_gap", 0.12, (0.0, 0.4), "em", "分子底部到分数线的最小间隙", tunable="uaf")
P("math.frac_den_gap", 0.10, (0.0, 0.4), "em", "分数线到分母顶部的最小间隙", tunable="uaf")
P("math.frac_overhang", 0.06, (0.0, 0.4), "em", "分数线比分子/分母各多出的长度（手写常见）", tunable="uaf")
P("math.radical_gap", 0.10, (0.0, 0.4), "em", "根号横线与被开方式顶部的间隙", tunable="uaf")
P("math.radical_extra_ascender", 0.06, (0.0, 0.3), "em", "根号横线上方留白")
P("math.radical_overhang", 0.05, (0.0, 0.4), "em", "根号横线超出被开方式右端的长度", tunable="uaf")
P("math.radical_degree_raise", 0.6, (0.3, 0.9), "frac", "根次数（如∛的3）抬高比例")
P("math.display_op_height", 1.5, (1.0, 3.0), "em", "行间公式中∑∫等大型运算符的最小高度")
P("math.variant_growth", 1.18, (1.05, 1.6), "×", "可伸缩符号（括号/根号）每级尺寸增长比")
P("math.variant_count", 10, (3, 16), "级", "可伸缩符号尺寸变体级数")
P("math.delimiter_factor", 901, (500, 1000), "‰", "自适应括号最少覆盖内容高度的比例（TeX \\delimiterfactor）")
P("math.delimiter_shortfall", 0.1, (0.0, 0.5), "em", "自适应括号允许短缺量（TeX \\delimitershortfall）")
P("math.accent_gap", 0.05, (0.0, 0.3), "em", "重音（如矢量箭头）与字母的间隙")
P("math.cdot_size", 1.6, (0.8, 4.0), "xstroke", "点乘·的点径（未手写时合成用）")
P("math.times_size", 0.42, (0.2, 0.8), "em", "×的大小（未手写时合成用）")

# ---------------------------------------------------------------- font（字体输出）
P("font.family", "MyHand", desc="字体家族名", tunable="u")
P("font.context_alternates", True, desc="支持上下文替换的软件中交替使用同字的不同写法")
P("font.charset", "gb2312-1", choices=["sample-only", "common-1000", "common-3500", "gb2312-1", "gb2312"],
  desc="汉字生成范围（gb2312-1=一级字库3755字）", tunable="u")
P("font.cjk_ascent", 880, (700, 1000), "units", "汉字字身上沿（em=1000）", tunable="u")

# ---------------------------------------------------------------- paper（纸张分析）
P("paper.type", "auto", choices=["auto", "grid", "ruled", "blank"], desc="纸张类型（auto=自动识别）")
P("paper.detect_page", True, desc="尝试检测纸张四边进行透视校正")
P("paper.rectify", "auto", choices=["auto", "page", "lines", "none"], desc="透视矫正方式")
P("paper.line_kernel", 0.06, (0.01, 0.3), "frac(图宽)", "格线增强核长度")
P("paper.existing_ink", True, desc="检测纸上已有笔迹并避让")

# ---------------------------------------------------------------- compose（版面）
P("compose.char_in_cell", 0.80, (0.5, 1.0), "frac(格)", "方格纸上汉字相对格子的大小",
  hint="小学作文纸习惯 0.75~0.85")
P("compose.halfwidth_per_cell", 2, (1, 3), "个", "方格纸上一格写几个半角字符（字母/数字）")
P("compose.line_char_height", 0.72, (0.4, 1.2), "frac(行距)", "横线纸上汉字高度相对行距")
P("compose.blank_line_pitch", 0.06, (0.02, 0.2), "frac(纸宽)", "白纸时的虚拟行距")
P("compose.margin_cells", 0, (0, 4), "格", "左侧额外空格数")
P("compose.indent_cells", 2, (0, 4), "格", "段首缩进格数")
P("compose.kinsoku", True, desc="避头尾：标点不出现在行首（悬挂到上一行末）")
P("compose.punct_own_cell", True, desc="方格纸上中文标点单独占一格")
P("compose.math_snap_cells", False, desc="公式是否按格对齐（默认不对齐，直接跨格书写）")
P("compose.math_scale", 0.9, (0.5, 1.5), "×", "公式相对正文字号的缩放")
P("compose.jitter_pos", 0.04, (0.0, 0.2), "frac(字号)", "每字位置随机抖动")
P("compose.jitter_rot", 1.8, (0.0, 8.0), "deg", "每字随机旋转")
P("compose.jitter_scale", 0.05, (0.0, 0.2), "frac", "每字大小随机变化")
P("compose.baseline_drift", 0.03, (0.0, 0.2), "frac(字号)", "一行内基线缓慢漂移")
P("compose.start", "auto", desc="起始位置：auto / 'r,c'（第 r 行第 c 格，从 0 计）")
P("compose.seed", 7, (0, 2**31 - 1), "", "随机种子", tunable="u")

# ---------------------------------------------------------------- render（墨迹与融合）
P("render.ink_color", "#1b2550", desc="墨水颜色（在白纸上的颜色，默认蓝黑中性笔）")
P("render.ink_opacity", 1.0, (0.3, 1.0), "frac", "墨色浓度（线性光下的覆盖率；1=墨芯完全遮盖纸面）")
P("render.ink_texture", 0.12, (0.0, 0.6), "frac", "墨色深浅不匀程度")
P("render.pen_scale", 1.0, (0.4, 2.5), "×", "笔画粗细整体缩放（换笔）")
P("render.blur", -1.0, (-1.0, 5.0), "px", "墨迹模糊（-1=自动匹配照片清晰度）")
P("render.supersample", 3, (1, 4), "×", "渲染超采样倍数", tunable="u")

# ---------------------------------------------------------------- agent（AI 接入）
P("agent.mode", "off", choices=["off", "suggest", "auto"],
  desc="决策点交给 AI 的程度：off=只用启发式，suggest=AI 给建议需确认，auto=AI 直接执行", tunable="u")
P("agent.provider", "openai", choices=["openai", "anthropic", "mock"], desc="接口类型（openai=任何 OpenAI 兼容接口）",
  tunable="u")
P("agent.base_url", "https://api.deepseek.com/v1", desc="OpenAI 兼容接口地址", tunable="u")
P("agent.model", "deepseek-chat", desc="模型名（需要看图的决策点请换成支持视觉的模型）", tunable="u")
P("agent.api_key_env", "HANDFONT_API_KEY", desc="存放 API Key 的环境变量名", tunable="u")
P("agent.vision", True, desc="是否向模型发送图片（模型不支持视觉时关掉）", tunable="u")
P("agent.max_steps", 12, (1, 60), "步", "Agent 单次任务最多工具调用轮数", tunable="u")


SOURCES = ("default", "fit", "user", "agent", "heuristic")


class ParamStore:
    """当前参数值 + 来源追踪 + 变更日志。"""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else None
        self.values: dict[str, dict] = {}
        if self.path and self.path.exists():
            self.values = json.loads(self.path.read_text(encoding="utf-8"))

    # -- access
    def get(self, key, default=None):
        if key in self.values:
            return self.values[key]["value"]
        if key in REGISTRY:
            return REGISTRY[key].default
        if default is not None:
            return default
        raise KeyError(key)

    __getitem__ = get

    def source(self, key):
        return self.values.get(key, {}).get("source", "default")

    def group(self, prefix: str) -> dict:
        out = {}
        for k, p in REGISTRY.items():
            if k.startswith(prefix):
                out[k[len(prefix):].lstrip(".")] = self.get(k)
        return out

    def style(self, script: str) -> dict:
        return self.group(f"style.{script}.")

    # -- mutation
    def set(self, key, value, source="user", reason=""):
        if key not in REGISTRY:
            raise KeyError(f"未知参数 {key}")
        p = REGISTRY[key]
        if source == "agent" and self.source(key)=="user":
            raise PermissionError(f"{key} 已由用户固定")
        if source == "agent" and "a" not in p.tunable:
            raise PermissionError(f"{key} 不允许 AI 修改（tunable={p.tunable}）")
        v = p.validate(value)
        old = self.get(key)
        self.values[key] = {"value": v, "source": source, "reason": reason, "time": time.strftime("%Y-%m-%d %H:%M:%S")}
        self._log({"key": key, "old": old, "new": v, "source": source, "reason": reason})
        return v

    def update(self, changes: dict, source="user", reason=""):
        done = {}
        for k, v in changes.items():
            done[k] = self.set(k, v, source, reason)
        self.save()
        return done

    def reset(self, key):
        self.values.pop(key, None)

    def save(self):
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.values, ensure_ascii=False, indent=1), encoding="utf-8")

    def _log(self, rec):
        if not self.path:
            return
        rec["time"] = time.strftime("%Y-%m-%d %H:%M:%S")
        log = self.path.parent / "logs" / "param_changes.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    # -- introspection (for agents / docs)
    def describe(self, prefix="", only_tunable_by=None) -> list[dict]:
        rows = []
        for k, p in REGISTRY.items():
            if prefix and not k.startswith(prefix):
                continue
            if only_tunable_by and only_tunable_by not in p.tunable:
                continue
            d = asdict(p)
            d["value"] = self.get(k)
            d["source"] = self.source(k)
            rows.append(d)
        return rows


def params_markdown() -> str:
    """生成参数表格。"""
    lines = ["# 参数总表（自动生成）", "",
             "tunable：u=用户可改，a=AI 可改，f=可由样本自动拟合。单位说明见 handfont/params.py 顶部。", ""]
    cur = None
    for k, p in REGISTRY.items():
        g = k.split(".")[0]
        if g != cur:
            cur = g
            lines += ["", f"## {g}", "", "| 参数 | 默认 | 范围/可选 | 单位 | tunable | 说明 |", "|---|---|---|---|---|---|"]
        r = p.choices if p.choices else (p.rng if p.rng else "")
        desc = p.desc + (f"<br>提示：{p.hint}" if p.hint else "")
        lines.append(f"| `{k}` | {p.default} | {r} | {p.unit} | {p.tunable} | {desc} |")
    return "\n".join(lines) + "\n"
