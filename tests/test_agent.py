"""AI 模式、用户参数优先及两个协议的离线回归。"""
import json
import os
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from handfont.project import Project
from handfont.agent import runner,tools,decisions
from handfont.cli import main


def test_off(tmp_path,monkeypatch):
    p=Project.init(tmp_path/"off")
    def forbidden(*args,**kwargs):
        raise AssertionError("off 模式不应实例化客户端")
    monkeypatch.setattr(runner,"Client",forbidden)
    assert runner.run_task(p,"qa")["steps"]==0
    assert runner.ask_json(p,None,{},{"good":True})=={"good":True}
    assert decisions.decide(p,"samples.qa",{},lambda _: {"reject":[]})["_source"]=="heuristic"
    assert "error" in tools.call_tool(p,"review_samples",{})
    assert not (p.root/"logs/agent_sessions").exists()


def test_cli_and_modes(tmp_path):
    d=tmp_path/"modes";p=Project.init(d)
    main(["params","set","-p",str(d),"agent.provider=mock","agent.mode=suggest","agent.vision=false","agent.model=test"])
    p=Project(d)
    assert not p.params["agent.vision"] and p.params["agent.model"]=="test"
    key="style.cjk.wobble"
    change={"changes":{key:.007},"reason":"test"}
    result=tools.call_tool(p,"set_params",change)
    assert result["proposed"] and p.params.source(key)=="default"
    assert (d/"logs/agent_proposals.jsonl").exists()
    p.params.update({"agent.mode":"auto"})
    assert tools.call_tool(p,"set_params",change)["applied"][key]==.007
    p.params.update({key:.005},"user","笔迹偏好")
    assert key in tools.call_tool(p,"set_params",change)["errors"]
    assert p.params[key]==.005 and p.params.source(key)=="user"
    assert decisions.decide(p,"samples.qa",{},lambda _: {"reject":[]})["_source"]=="agent"


def test_decision_parser():
    schema={"changes":"dict"}
    data=runner.parse_decision('建议 '+json.dumps({"changes":{"a":"}"},"remove":"unused"}),schema)
    assert data=={"changes":{"a":"}"}}
    for text in ['{} {}','{','没有结果','{"bogus": 42}']:
        with pytest.raises(runner.LLMError):
            runner.parse_decision(text,schema)


def test_tools_protocols(tmp_path):
    p=Project.init(tmp_path/"mock")
    p.params.update({"agent.mode":"suggest","agent.provider":"mock"})
    path=p.path("outputs","校准.png")
    Image.new("RGB",(30,30),"white").save(path)
    c=runner.Client(p)
    msgs=[{"role":"user","text":"检查样本"},
          {"role":"assistant","text":"","tool_calls":[{"id":"a","name":"sample_sheet","args":{}},{"id":"b","name":"list_params","args":{}}]},
          {"role":"tool","text":"有图","tool_call_id":"a","images":[str(path)]},
          {"role":"tool","text":"参数","tool_call_id":"b","images":[]}]
    oa=c._to_openai(msgs)
    assert [m["role"] for m in oa]==["user","assistant","tool","tool","user"]
    assert oa[-1]["content"][-1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    an=c._to_anthropic(msgs)
    assert len(an[-1]["content"])==2
    assert an[-1]["content"][0]["content"][1]["type"]=="image"
    c.vision=False
    assert len(c._to_openai(msgs))==4
    assert len(tools.tool_schemas())==len(tools.tool_schemas("anthropic"))==17
    assert len(decisions.DECISIONS)==7

