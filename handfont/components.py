"""从照片骨架学习同位置部件的形变和各类笔画的相对宽度。

形变模板只在分解、笔数、结构位置相同的情况下复用。弱匹配向零收缩。
每个部件的每一笔沿弧长保留 5 个偏移。笔宽只分几何方向，不猜测笔顺。
"""
from __future__ import annotations

from collections import defaultdict

import numpy as np
from scipy.spatial import cKDTree
from scipy.optimize import minimize

from .basesource import default_base
from .charsets import hanzi_decomposition, hanzi_medians
from .strokes import geometric_transform, glyph_center, skeleton_and_width
from .style import chamfer, resample_strokes, sample_points


def _parts(ch, n):
    row = hanzi_decomposition().get(ch, {})
    desc = row.get("d", "")
    match = row.get("m", [])
    if len(desc) != 3 or desc[0] not in '⿰⿱' or len(match) != n:
        return
    for i in (0, 1):
        name = desc[i+1]
        indices = [j for j, path in enumerate(match) if path and path[0] == i]
        if name not in "？?" and 2 <= len(indices) <= 13:
            yield f"{desc[0]}{i}{name}/{len(indices)}", indices


def _category(stroke):
    x, y = stroke[-1] - stroke[0]
    length = max(1e-6, np.linalg.norm(np.diff(stroke,axis=0), axis=1).sum())
    if length <= .13:
        return 'dot'
    if np.hypot(x,y)/length < .86:
        return 'turn'
    if abs(y) < abs(x)*.34:
        return 'horizontal'
    if abs(x) < abs(y)*.34:
        return 'vertical'
    return 'fall_left' if x*y > 0 else 'fall_right'


def _arc(stroke):
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(stroke, axis=0),axis=1))]
    return d / max(d[-1],1e-6)


def _sample(stroke,n=17):
    t = np.linspace(0, 1, n)
    u = _arc(stroke)
    return np.stack([np.interp(t,u,stroke[:,i]) for i in (0,1)],axis=1)


def normalize_photo(strokes, script, style, center, radius, model):
    """只对自然笔记拟合字面。保留结构本身的宽窄、左右和上下不对称。"""
    if script != "cjk" or not model:
        return strokes
    pts = np.vstack(strokes)
    lo, hi = pts.min(0),pts.max(0)
    mid = (lo+hi)/2
    factor = np.clip(model['span'] / max(1e-8, np.max(hi-lo)),.86,1.16)
    target = np.array([.50,.38])
    at = target + np.array([style.get("offset_x",0),style.get("offset_y",0)])
    at += (mid-target)*np.asarray(model["center_weight"])
    return [(stroke-mid)*factor+at for stroke in strokes]


def fit_photo(project):
    """只使用训练组，按字符等权最小化全局笔形误差。"""
    P = project.params
    split = project.read_json("style","style_fit.json")["summary"]["split"]
    by_char = project.by_char()
    data = []
    for ch in sorted(set(split['train_chars']) & set(hanzi_medians()) & by_char.keys()):
        sample = min(by_char[ch],key=lambda s:s.variant)
        pts,_ = sample_points(project,sample)
        orig,_ = default_base().strokes(ch)
        if pts is None or not orig:
            continue
        data.append((pts,cKDTree(pts),resample_strokes(orig),*glyph_center(orig,'cjk')))
    if len(data)<20:
        return {}
    # 变量的刻度接近，最后两项为中心偏移。
    def loss(theta):
        span, aspect, slant, rise, tight, wx, wy, ox, oy = theta
        st = dict(aspect=aspect, scale=1., slant_deg=slant*10, rise_deg=rise*10,
                  tightness=tight,offset_x=0.,offset_y=0.)
        values = []
        for pts,tree,d,c,r in data:
            g = geometric_transform(d,st,c,r,'cjk')
            lo,hi = g.min(0),g.max(0)
            mid = (lo+hi)/2
            scale=np.clip(span/max(hi-lo),.86,1.16)
            q=(g-mid)*scale+np.array([.5+ox,.38+oy])+(mid-[.5,.38])*[wx,wy]
            values.append(chamfer(q, pts, tree))
        return float(np.mean(values))
    st = P.style("cjk")
    start = [.79,st["aspect"],st['slant_deg']/10,st['rise_deg']/10,st['tightness'],.4,.4,.01,-.01]
    result=minimize(loss,start,method="Powell",bounds=[(.70,.84),(.80,1.13),(-.2,1.4),
          (-.5,1.1),(.86,1.14),(-.1,.9),(-.1,.9),(-.05,.05),(-.05,.05)],
          options={'ftol':.00015,'xtol':.002,'maxiter':5})
    size,aspect,slant,rise,tight,wx,wy,ox,oy = [float(x) for x in result.x]
    settings=dict(scale=1.0,aspect=aspect,slant_deg=slant*10,rise_deg=rise*10,
                  tightness=tight,offset_x=ox,offset_y=oy)
    for key,value in settings.items():
        full = "style.cjk."+key
        if P.source(full) not in ("user","agent"):
            P.set(full,round(value,5),"fit","训练组等权全局几何拟合")
    P.save()
    cfg={"n": len(data),"center_weight":[wx,wy],"span":size,
         "provenance":"train_chars_only", "train_loss":float(result.fun)}
    project.write_json(cfg,"style","face.json")
    return cfg


def _posed(strokes, st, model=None):
    c, radius = glyph_center(strokes, 'cjk')
    if model:
        bare = dict(st,offset_x=0,offset_y=0)
        out = [geometric_transform(s, bare, c, radius, 'cjk') for s in strokes]
        return normalize_photo(out,"cjk",st,c,radius,model)
    return [geometric_transform(s, st, c, radius, 'cjk') for s in strokes]


def learn(project):
    summary = project.read_json("style","style_fit.json")["summary"]
    train_chars = set(summary["split"]["train_chars"])
    st = project.params.style("cjk")
    face = project.read_json("style","face.json",default={})
    stats = defaultdict(list)
    profiles = defaultdict(list)
    by_char = project.by_char()
    for ch in sorted(train_chars & set(hanzi_medians()) & by_char.keys()):
        s = min(by_char[ch],key=lambda x:x.variant)
        a = project.load_alpha(s)
        sk, width, dist = skeleton_and_width(a)
        y,x = np.nonzero(sk)
        if len(y) < 12 or width<1:
            continue
        ox,oy = s.origin_px()
        pts = np.array([x-ox,oy-y]).T / s.em_px
        target = cKDTree(pts)
        base,_ = default_base().strokes(ch)
        posed = _posed(base,st,face)
        matches = []
        for stroke, original in zip(posed,base):
            ref = _sample(stroke)
            d, inds = target.query(ref)
            dif = pts[inds]-ref
            # 对偏离目标字太远的骨架点禁用大幅追踪，减弱笔画交叉的影响。
            valid = d < .055
            weights = np.exp(-.5 * (d / .041)**2)
            q = np.linspace(0,1,len(d))
            r = np.linspace(0,1,5)
            kern = np.exp(-.5*((q[None,:]-r[:,None])/.18)**2) * weights
            displacement = (kern @ dif) / (kern.sum(axis=1, keepdims=True) + .8)
            matches.append((displacement, valid.mean()))
            if valid.sum() >= 8:
                near = inds[valid]
                thick = 2*dist[y[near],x[near]]/width
                profiles[_category(original)].append(float(np.mean(np.clip(thick,.65,1.25))))
        for name, idx in _parts(ch,len(base)):
            if min(matches[k][1] for k in idx) < .32 or np.mean([matches[k][1] for k in idx]) < .66:
                continue
            stats[name].append((ch, np.array([matches[k][0] for k in idx])))
    table = {}
    for name, rows in stats.items():
        if len(rows) < 2:
            continue
        arr = np.median([v for _,v in rows],axis=0)
        # 每个轴最多移动 0.028 em。两例时减半，多例逐步增大权重。
        arr = np.clip(arr,-.028,.028) * (len(rows)/(len(rows)+2))
        table[name] = dict(sources=''.join(c for c,_ in rows), xy=np.round(arr,5).tolist())
    widths = {}
    for kind, values in profiles.items():
        if len(values) >= 12:
            v = np.clip(np.percentile(values,38),.80,1.17)
            widths[kind] = dict(n=len(values), factor=round(float(v),4))
    if widths:
        avg = sum(w['n']*w['factor'] for w in widths.values()) / sum(w['n'] for w in widths.values())
        for item in widths.values():
            item['factor'] = round(item['factor']/avg,4)
    model = dict(method='same_side_median_v1', parts=table, widths=widths,face=face)
    if face:
        from .pose import learn as learn_pose
        model['pose']=learn_pose(project,model)
    project.write_json(model,'style','components.json')
    return model


def transform(ch, strokes, model, strength):
    if not strength or not model:
        return strokes, []
    out = list(strokes)
    applied = []
    for key,indices in _parts(ch,len(out)):
        row = model.get("parts",{}).get(key)
        if not row:
            continue
        applied.append(key)
        for i, value in zip(indices,row["xy"]):
            delta = np.asarray(value)
            u = _arc(out[i])
            ts = np.linspace(0,1,len(delta))
            shift = np.stack([np.interp(u,ts,delta[:,d]) for d in (0,1)],axis=1)
            out[i] = out[i] + float(strength)*shift
    if model.get('pose'):
        from .pose import apply
        out=apply(out,model['pose'])
    return out, applied


def pen_widths(strokes, model, width, strength):
    if not model or not strength:
        return None
    lut=model.get("widths",{})
    return [width*(1.+strength*(lut.get(_category(s),{}).get('factor',1.)-1.)) for s in strokes]


def validate(project, model):
    """比较不含笔压的几何误差。所有测试字与部件模型训练字隔离。"""
    split = project.read_json("style","style_fit.json")["summary"]["split"]
    assert not set(split["train_chars"]).intersection(split["test_chars"])
    by_char = project.by_char()
    changes = []
    part_only = {k:v for k,v in model.items() if k!="pose"}
    st = project.params.style("cjk")
    for ch in split["test_chars"]:
        if ch not in hanzi_medians() or ch not in by_char:
            continue
        s = min(by_char[ch],key=lambda x:x.variant)
        pts,_ = sample_points(project, s)
        if pts is None:
            continue
        orig,_ = default_base().strokes(ch)
        posed = _posed(orig,st,model.get('face'))
        new,parts = transform(ch,posed,model,project.params["style.component_strength"])
        partial,_ = transform(ch,posed,part_only,project.params["style.component_strength"])
        tree = cKDTree(pts)
        changes.append({"char":ch,"parts":parts,**{k:float(chamfer(resample_strokes(v),pts,tree))
                        for k,v in (("base",orig),("global",posed),("parts_only",partial),("local",new))}})
    result = {"n":len(changes),"changed":sum(bool(t["parts"]) for t in changes)}
    for k in ("base","global","parts_only","local"):
        result[k] = round(float(np.mean([t[k] for t in changes])),6) if changes else None
    result['improved_after_pose']=sum(t['local'] < t['parts_only'] for t in changes)
    result['results'] = changes
    project.write_json(result,'style','component_eval.json')
    return result
