"""内置 Agent 运行器：OpenAI 兼容接口（DeepSeek/通义/Kimi/智谱/Ollama/OpenAI…）与 Anthropic 接口，
工具调用循环 + 看图（视觉模型）+ suggest/auto 两种权限 + 会话日志。也提供 ask_json 给决策点做单次结构化判断。

离线测试：agent.provider = mock 时用规则脚本代替大模型，验证整条工具链。
"""
from __future__ import annotations

import base64
import json
import os
import re
import time
from pathlib import Path

from ..project import Project
from .tools import TOOLS, call_tool, tool_schemas

SYSTEM = """你是 HandFont Studio 的 AI 助手，负责“判断类”工作；机械处理由程序完成，数值旋钮在参数表里。
原则：
1. 先 project_status 了解现状；用 list_params 看可调参数（含范围与提示），不要编造参数名。
2. 需要“看”的判断（样本是否写错/出框、生成字像不像本人、成品是否自然）先取图（sample_sheet / compare_sheet /
   run_calibration / analyze_paper / render_math），再下结论。
3. 每次 set_params 只改少量参数并写清理由；改完用 evaluate_style 或重新出图验证，变差就改回。
4. 用户手动设定过的参数（来源 user）除非明确要求，不要覆盖。
5. 结束时用中文简要总结：做了什么、改了哪些参数、还需要用户做什么。"""

TASKS = {
    "qa": "审阅待复核的手写样本：用 list_samples 与 sample_sheet 查看，决定剔除（写错字/严重涂改/残缺）、"
          "修复（出框残线 erase_border、碎点 remove_specks、断笔 close_gaps）或保留，然后用 review_samples 执行。",
    "calibrate": "运行 run_calibration，看审阅图判断各测量值是否可信；对明显不合理的值用 set_params 改为合理值并说明。"
                 "然后用 render_math 渲染 \\frac{a+b}{c}+\\sqrt{x^2+1}\\times y_n^2 检查观感。",
    "tune": "目标：让“生成的字”更像本人手写。先 evaluate_style 与 compare_sheet，观察差异（大小、倾斜、上扬、"
            "中宫松紧、笔画抖动、粗细），每轮改 1~3 个 style.* 参数，再 compare_sheet/evaluate_style 验证，最多 4 轮。",
    "compose": "把用户给的文字写到纸张照片上：先 analyze_paper 看纸型与已占用区域，必要时调整 compose.* / render.* 参数，"
               "再 compose，最后看结果图判断是否自然，必要时调整后重做一次。",
}


# =============================================================================== 模型客户端
class LLMError(RuntimeError):
    pass


def _img_b64(path):
    data = Path(path).read_bytes()
    ext = Path(path).suffix.lower().lstrip(".")
    mt = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png"}.get(ext, "image/png")
    return mt, base64.b64encode(data).decode()


def _shrink(path, max_side=1400):
    """发给模型的图片先缩小（省 token）。"""
    import cv2
    import numpy as np
    from ..scan import imread
    img = imread(path)
    h, w = img.shape[:2]
    s = min(1.0, max_side / max(h, w))
    if s < 1:
        img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    out = Path(path).with_suffix(".llm.jpg")
    cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tofile(str(out))
    return out


class Client:
    def __init__(self, project: Project, provider=None):
        P = project.params
        self.provider = provider or P["agent.provider"]
        self.model = P["agent.model"]
        self.base = P["agent.base_url"].rstrip("/")
        self.key = os.environ.get(P["agent.api_key_env"], "")
        self.vision = P["agent.vision"]
        self.mock_state = 0

    # 统一消息格式：[{"role": "user"/"assistant"/"tool", "text":..., "images":[...], "tool_calls":[...], "tool_call_id":...}]
    def chat(self, system, msgs, tools=True):
        if self.provider == "mock":
            return self._mock(msgs)
        if not self.key:
            raise LLMError("没有 API Key：请设置环境变量（参数 agent.api_key_env 指定的名字）")
        import requests
        if self.provider == "anthropic":
            body = {"model": self.model, "max_tokens": 2048, "system": system, "messages": self._to_anthropic(msgs)}
            if tools:
                body["tools"] = tool_schemas("anthropic")
            r = requests.post("https://api.anthropic.com/v1/messages", json=body, timeout=180,
                              headers={"x-api-key": self.key, "anthropic-version": "2023-06-01",
                                       "content-type": "application/json"})
            if r.status_code >= 400:
                raise LLMError(f"HTTP {r.status_code}: {r.text[:300]}")
            d = r.json()
            text = "".join(b.get("text", "") for b in d["content"] if b["type"] == "text")
            calls = [{"id": b["id"], "name": b["name"], "args": b.get("input", {})} for b in d["content"]
                     if b["type"] == "tool_use"]
            return {"text": text, "tool_calls": calls}
        body = {"model": self.model, "messages": [{"role": "system", "content": system}] + self._to_openai(msgs)}
        if tools:
            body["tools"] = tool_schemas("openai")
            body["tool_choice"] = "auto"
        r = requests.post(f"{self.base}/chat/completions", json=body, timeout=180,
                          headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"})
        if r.status_code >= 400:
            raise LLMError(f"HTTP {r.status_code}: {r.text[:300]}")
        m = r.json()["choices"][0]["message"]
        calls = []
        for tc in m.get("tool_calls") or []:
            try:
                args = json.loads(tc["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            calls.append({"id": tc["id"], "name": tc["function"]["name"], "args": args})
        return {"text": m.get("content") or "", "tool_calls": calls}

    def _to_openai(self, msgs):
        out = []
        attachments = []
        for index,m in enumerate(msgs):
            if m["role"] == "tool":
                out.append({"role": "tool", "tool_call_id": m["tool_call_id"], "content": m["text"]})
                if m.get("images") and self.vision:      # 工具消息只能是文本，图片补一条 user 消息
                    content = [{"type": "text", "text": "（上一个工具返回的图片）"}]
                    for p in m["images"]:
                        mt, b = _img_b64(_shrink(p))
                        content.append({"type": "image_url", "image_url": {"url": f"data:{mt};base64,{b}"}})
                    attachments.extend(content)
                if attachments and (index+1==len(msgs) or msgs[index+1]["role"]!="tool"):
                    out.append({"role":"user","content":attachments})
                    attachments=[]
            elif m["role"] == "assistant":
                d = {"role": "assistant", "content": m.get("text") or ""}
                if m.get("tool_calls"):
                    d["tool_calls"] = [{"id": c["id"], "type": "function",
                                        "function": {"name": c["name"], "arguments": json.dumps(c["args"], ensure_ascii=False)}}
                                       for c in m["tool_calls"]]
                out.append(d)
            else:
                if m.get("images") and self.vision:
                    content = [{"type": "text", "text": m["text"]}]
                    for p in m["images"]:
                        mt, b = _img_b64(_shrink(p))
                        content.append({"type": "image_url", "image_url": {"url": f"data:{mt};base64,{b}"}})
                    out.append({"role": "user", "content": content})
                else:
                    out.append({"role": "user", "content": m["text"]})
        return out

    def _to_anthropic(self, msgs):
        out = []
        for m in msgs:
            if m["role"] == "tool":
                content = [{"type": "text", "text": m["text"]}]
                if self.vision:
                    for p in m.get("images") or []:
                        mt, b = _img_b64(_shrink(p))
                        content.append({"type": "image", "source": {"type": "base64", "media_type": mt, "data": b}})
                block = {"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": content}
                if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list) and \
                        out[-1]["content"] and out[-1]["content"][0].get("type") == "tool_result":
                    out[-1]["content"].append(block)
                else:
                    out.append({"role": "user", "content": [block]})
            elif m["role"] == "assistant":
                content = []
                if m.get("text"):
                    content.append({"type": "text", "text": m["text"]})
                for c in m.get("tool_calls") or []:
                    content.append({"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["args"]})
                out.append({"role": "assistant", "content": content or [{"type": "text", "text": "…"}]})
            else:
                content = [{"type": "text", "text": m["text"]}]
                if self.vision:
                    for p in m.get("images") or []:
                        mt, b = _img_b64(_shrink(p))
                        content.append({"type": "image", "source": {"type": "base64", "media_type": mt, "data": b}})
                out.append({"role": "user", "content": content})
        return out

    def _mock(self, msgs):
        """离线规则脚本：status → evaluate → compare → 小改一个参数 → evaluate → 总结。"""
        script = [("project_status", {}), ("evaluate_style", {}), ("compare_sheet", {}),
                  ("set_params", {"changes": {"style.cjk.wobble": 0.007}, "reason": "mock：示例性微调抖动"}),
                  ("evaluate_style", {})]
        if msgs and msgs[0].get("text", "").startswith("【决策】"):
            return {"text": '{"comment": "mock 决策：同意启发式结果"}', "tool_calls": []}
        if self.mock_state < len(script):
            name, args = script[self.mock_state]
            self.mock_state += 1
            return {"text": "", "tool_calls": [{"id": f"m{self.mock_state}", "name": name, "args": args}]}
        return {"text": "离线 mock 测试已结束，已模拟检查项目、提出参数调整和评估的流程。实际修改请以项目设置和日志为准。",
                "tool_calls": []}


# =============================================================================== 任务循环
def _short(res, limit=6000):
    r = dict(res) if isinstance(res, dict) else {"result": res}
    r.pop("images", None)
    s = json.dumps(r, ensure_ascii=False, default=str)
    return s if len(s) <= limit else s[:limit] + "…(截断)"


def run_task(project: Project, task: str, goal: str = "", provider=None, max_steps=None, log=print) -> dict:
    P = project.params
    if P["agent.mode"] == "off":
        return {"final": "AI 已关闭，未创建客户端或发送请求。可在设置中选择 suggest 或 auto。", "steps": 0, "trace": []}
    cl = Client(project, provider)
    suggest = P["agent.mode"] == "suggest"
    instr = TASKS.get(task, "")
    user = (instr + ("\n用户目标：" + goal if goal else "")) if instr else (goal or task)
    msgs = [{"role": "user", "text": user}]
    steps = max_steps or P["agent.max_steps"]
    trace = []
    final = ""
    for k in range(steps):
        resp = cl.chat(SYSTEM + ("\n当前为 suggest 模式：修改类工具只会被记录为建议。" if suggest else ""), msgs)
        msgs.append({"role": "assistant", "text": resp["text"], "tool_calls": resp["tool_calls"]})
        if not resp["tool_calls"]:
            final = resp["text"]
            break
        for c in resp["tool_calls"]:
            res = call_tool(project, c["name"], c["args"], suggest_only=suggest)
            trace.append({"step": k, "tool": c["name"], "args": c["args"], "result": _short(res, 800)})
            log(f"  · {c['name']}({_short(c['args'], 120)})")
            msgs.append({"role": "tool", "tool_call_id": c["id"], "text": _short(res),
                         "images": (res.get("images") if isinstance(res, dict) else None) or []})
    sess = {"task": task, "goal": goal, "provider": cl.provider, "model": cl.model, "mode": P["agent.mode"],
            "trace": trace, "final": final}
    d = project.path("logs", "agent_sessions")
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{time.strftime('%Y%m%d_%H%M%S')}_{task}.json").write_text(
        json.dumps(sess, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return {"final": final, "steps": len(trace), "trace": [(t["tool"], t["args"]) for t in trace]}


# =============================================================================== 决策点：单次结构化判断
def ask_json(project: Project, dp, context: dict, heuristic: dict, images=()) -> dict:
    if project.params["agent.mode"] == "off":
        return dict(heuristic)
    cl = Client(project)
    text = (f"【决策】{dp.id}（{dp.stage}）\n问题：{dp.question}\n"
            f"请只输出一个 JSON 对象，字段：{json.dumps(dp.output_schema, ensure_ascii=False)}\n"
            f"不需要改动的字段可以省略。启发式方案（可直接沿用）：{json.dumps(heuristic, ensure_ascii=False, default=str)}\n"
            f"上下文：{json.dumps(context, ensure_ascii=False, default=str)[:6000]}")
    resp = cl.chat("你是 HandFont 的决策助手，回答必须是合法 JSON。", [{"role": "user", "text": text,
                                                              "images": list(images)}], tools=False)
    return parse_decision(resp["text"],dp.output_schema)


def parse_decision(text, schema):
    """允许代码围栏及短说明，拒绝不完整、歧义或全部为未知字段的回答。"""
    decoder = json.JSONDecoder()
    objects=[]
    start=0
    while True:
        i=text.find("{",start)
        if i<0:break
        try:
            parsed,start=decoder.raw_decode(text,i)
        except json.JSONDecodeError:
            raise LLMError("模型返回的 JSON 不完整")
        allowed={k:v for k,v in parsed.items() if k in schema or k=="comment"}
        if parsed and not allowed:
            continue
        objects.append(allowed)
    if len(objects)!=1:
        raise LLMError("模型必须返回唯一的 JSON 决策对象")
    return objects[0]
