"""MCP Server：把同一套工具暴露给 Claude Desktop / Claude Code / Cursor / Cline 等支持 MCP 的 Agent。

用法：
    python -m handfont mcp -p 项目目录
兼容 mcp 1.x（FastMCP）与 2.x（MCPServer）。
"""
from __future__ import annotations

import inspect
import json

from ..project import Project
from .tools import TOOLS, call_tool

_TYPES = {"string": str, "integer": int, "number": float, "boolean": bool, "array": list, "object": dict}


def _server_cls():
    try:
        from mcp.server.mcpserver import Image, MCPServer
        return MCPServer, Image
    except ImportError:
        from mcp.server.fastmcp import FastMCP, Image
        return FastMCP, Image


def build_server(project_root):
    Server, Image = _server_cls()
    p = Project(project_root)
    srv = Server("handfont", instructions="HandFont Studio：个人手写字体生成器。先调用 project_status；"
                                          "参数名用 list_params 查询；需要看图的判断先取图。")

    def make(t):
        props = t.parameters.get("properties", {})
        req = set(t.parameters.get("required", []))
        params, ann = [], {}
        for name, spec in props.items():
            typ = _TYPES.get(spec.get("type"), str)
            ann[name] = typ if name in req else (typ | None)
            params.append(inspect.Parameter(name, inspect.Parameter.KEYWORD_ONLY,
                                            default=inspect.Parameter.empty if name in req else None,
                                            annotation=ann[name]))

        def fn(**kw):
            args = {k: v for k, v in kw.items() if v is not None}
            res = call_tool(p, t.name, args, suggest_only=p.params["agent.mode"] == "suggest")
            imgs = res.pop("images", []) if isinstance(res, dict) else []
            out = [json.dumps(res, ensure_ascii=False, default=str)]
            out += [Image(path=x) for x in imgs]
            return out if imgs else out[0]

        fn.__name__ = t.name
        fn.__doc__ = t.description
        fn.__signature__ = inspect.Signature(params)
        fn.__annotations__ = ann
        return fn

    for t in TOOLS.values():
        srv.tool(name=t.name, description=t.description)(make(t))
    return srv


def serve(project_root):
    build_server(project_root).run()
