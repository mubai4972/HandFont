"""决策层：所有“需要判断”的地方都登记为决策点。

每个决策点 = 说明 + 期望的输出结构 + 一个启发式兜底函数。
  agent.mode = off      只用启发式（完全离线可用）
  agent.mode = suggest  同时询问 AI，但执行启发式结果；AI 的建议记入 logs/decisions.jsonl 供用户采纳
  agent.mode = auto     AI 的结果（经校验）覆盖启发式结果；AI 出错时自动回退启发式
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field


@dataclass
class DecisionPoint:
    id: str
    stage: str
    question: str
    output_schema: dict
    needs_vision: bool = False
    notes: str = ""


DECISIONS: dict[str, DecisionPoint] = {}


def register(dp: DecisionPoint):
    DECISIONS[dp.id] = dp
    return dp


register(DecisionPoint(
    "scan.page_fallback", "预处理",
    "定位标记不全或页码丢失时，这张照片是模板第几页？四角在哪里？",
    {"page": "int, 从 1 开始", "corners": "可选 [[x,y]*4] 左上起顺时针"}, True,
    "启发式：只有一页时默认第 1 页；否则报错提示用户 --page"))
register(DecisionPoint(
    "samples.qa", "预处理",
    "审阅样本联系表：哪些样本需要剔除（写错字、涂改、出框、残缺）或修复？",
    {"reject": "[样本id]", "fix": "{样本id: 操作列表 e.g. ['erase_border','close_gaps','remove_specks']}",
     "relabel": "{样本id: 正确字符}", "comment": "str"}, True,
    "启发式：空格子自动跳过；出框/碎片过多的样本标记为待复核但不剔除"))
register(DecisionPoint(
    "calibration.review", "预处理",
    "数学校准测量是否可信？哪些值应改用默认或修正？",
    {"override": "{参数名: 数值}", "distrust": "[校准项id]", "comment": "str"}, True,
    "启发式：超出参数范围的测量值不采用"))
register(DecisionPoint(
    "style.tune_plan", "训练",
    "根据留出评估与对比图，下一步调哪些风格参数、调多少？",
    {"changes": "{参数名: 新值}", "free_params": "[交给自动优化器的参数]", "comment": "str"}, True,
    "启发式：几何参数交给 chamfer 优化器；纹理类参数（抖动/笔压）保持"))
register(DecisionPoint(
    "compose.layout_plan", "应用",
    "在这张纸上从哪里开始写？字多大？方格纸里字母/数字一格几个？公式是否按格对齐？",
    {"start_row": "int", "start_col": "int", "char_in_cell": "float", "halfwidth_per_cell": "int",
     "math_snap_cells": "bool", "skip_rows": "[int]", "comment": "str"}, True,
    "启发式：接在已有笔迹之后；参数表里的字号"))
register(DecisionPoint(
    "compose.ink", "应用",
    "墨水颜色/浓淡怎么选，才能与纸上已有字迹一致？",
    {"ink_color": "#rrggbb", "ink_opacity": "float", "pen_scale": "float", "comment": "str"}, True,
    "启发式：纸上有已有笔迹时取其颜色，否则用参数表"))
register(DecisionPoint(
    "compose.qa", "应用",
    "成品是否自然？需要调整哪些渲染参数后重画？",
    {"accept": "bool", "changes": "{参数名: 新值}", "comment": "str"}, True,
    "启发式：直接接受"))


def decide(project, point_id: str, context: dict, heuristic, images=()) -> dict:
    """统一决策入口。heuristic: callable(context)->dict。返回最终决策（含 _source 字段）。"""
    dp = DECISIONS[point_id]
    P = project.params
    mode = P["agent.mode"]
    h = heuristic(context) or {}
    rec = {"point": point_id, "mode": mode, "heuristic": h}
    result = dict(h)
    result["_source"] = "heuristic"
    if mode != "off":
        try:
            from .runner import ask_json
            ans = ask_json(project, dp, context, h, images if P["agent.vision"] else ())
            rec["agent"] = ans
            if mode == "auto" and isinstance(ans, dict):
                result.update({k: v for k, v in ans.items() if k in dp.output_schema or k == "comment"})
                result["_source"] = "agent"
            elif mode == "suggest":
                result["_suggestion"] = ans
        except Exception as e:  # AI 不可用 → 启发式兜底
            rec["error"] = f"{type(e).__name__}: {e}"
            result["_agent_error"] = rec["error"]
    project.log("decisions", rec)
    return result


def describe_all() -> list[dict]:
    return [{"id": d.id, "stage": d.stage, "question": d.question, "output": d.output_schema,
             "needs_vision": d.needs_vision, "fallback": d.notes} for d in DECISIONS.values()]


def as_markdown() -> str:
    lines = ["| 决策点 | 阶段 | 要判断什么 | 启发式兜底 |", "|---|---|---|---|"]
    for d in DECISIONS.values():
        lines.append(f"| `{d.id}` | {d.stage} | {d.question} | {d.notes} |")
    return "\n".join(lines)


def _dump(x):
    return json.dumps(x, ensure_ascii=False, default=str)
