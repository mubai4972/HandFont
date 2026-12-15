"""学习按字面、笔画方向和行笔位置变化的残差。只作用于补出的汉字。"""
import numpy as np
from scipy.spatial import cKDTree


def _fields(strokes):
    pts = np.vstack(strokes)
    lo, hi = pts.min(0), pts.max(0)
    mid = (hi + lo) / 2
    x, y = ((pts - mid) / .37).T
    n = len(pts)
    common = [np.ones(n), x, y, x*y, x*x-.26, y*y-.26, x**3-.5*x, y**3-.5*y]
    lengths = [np.linalg.norm(np.diff(s, axis=0), axis=1) for s in strokes]
    total = max(sum(w.sum() for w in lengths), 1e-8)
    center = sum(w @ ((s[1:]+s[:-1])/2) for w,s in zip(lengths,strokes)) / total
    aspect = (hi-lo-.75)/.14
    for v in np.clip([*aspect, (len(strokes)-8)/7, (total-3.2)/2], -2, 2):
        common.extend([v*x, v*y])
    c,d = (center-mid)/.08
    common.extend([np.full(n,c), np.full(n,d), x*c, y*d, x*d, y*c])

    local = []
    for s,w in zip(strokes,lengths):
        length = max(w.sum(), 1e-6)
        t = 2*np.r_[0.,np.cumsum(w)]/length - 1
        a,b = (s[-1]-s[0])/length
        direction = [a,b,a*b,a*a,b*b,length-.4]
        pivot = (s[0]+s[-1])/2
        u,v = (pivot-mid)/.37
        chord = pivot + np.outer(.5*t, s[-1]-s[0])
        local.append(np.column_stack([
            (s-pivot)/.22, np.outer(t,direction), np.outer(1-.9*t*t,direction),
            (s-chord)/.15, np.outer(t,[u,v,a*u,b*v,a*v,b*u]),
            np.outer(np.ones(len(t)),[a*u,b*v,a*v,b*u])]))
    return np.column_stack([*common, np.vstack(local)])


def _design(strokes):
    """把顶点特征沿每条原中线插值，保持推理时使用的折线与训练时一致。"""
    raw = _fields(strokes)
    samples = []
    j = 0
    for s in strokes:
        z = np.column_stack([s, raw[j:j+len(s)]])
        j += len(s)
        if len(s) < 2:
            samples.append(z)
            continue
        u = np.r_[0., np.cumsum(np.linalg.norm(np.diff(s, axis=0),axis=1))]
        w = np.linspace(0,u[-1],max(int(np.ceil(u[-1]/.012))+1,2))
        i = np.searchsorted(u,w,side='right').clip(1,len(s)-1)
        t = ((w-u[i-1])/np.maximum(u[i]-u[i-1],1e-9))[:,None]
        samples.append(z[i-1]*(1-t) + z[i]*t)
    a = np.vstack(samples)
    return a[:,:2],a[:,2:]


def fit(rows):
    """rows 中每个训练字一项，包含同位部件变换后的笔画列表与目标骨架点。"""
    dataset = [(*_design(strokes), target, cKDTree(target)) for strokes,target in rows]
    if len(dataset) < 80:
        return {}
    n = dataset[0][1].shape[1]
    coef = np.zeros((n,2))

    def weights(dist):
        return .05 / (np.hypot(dist,.018)*len(dist)) * (dist < .12)

    # 双向最近点配准与带岭惩罚的最小二乘交替迭代，每字等权。
    for _ in range(18):
        gram = np.eye(n)*.005*len(dataset)
        rhs = np.zeros_like(coef)
        for p,F,target,tree in dataset:
            q = p + F @ coef
            d,j = tree.query(q)
            e,i = cKDTree(q).query(target)
            a,b = weights(d),weights(e)
            w = a + np.bincount(i,b,minlength=len(p))
            y = (target[j]-p)*a[:,None]
            y += np.column_stack([np.bincount(i,b*(target[:,k]-p[i,k]),minlength=len(p))
                                  for k in (0,1)])
            gram += F.T @ (w[:,None]*F)
            rhs += F.T @ y
        coef = np.linalg.solve(gram,rhs)
    return dict(method='stroke_pose_v1', n=len(dataset), limit=.045,
                coef=np.round(coef,7).tolist())


def apply(strokes, model):
    if not strokes or not model or model.get('method') != 'stroke_pose_v1':
        return strokes
    z = _fields(strokes) @ np.asarray(model['coef'])
    z *= np.minimum(1, model['limit']/np.maximum(np.linalg.norm(z,axis=1,keepdims=True),1e-5))
    cuts = np.cumsum([len(s) for s in strokes])[:-1]
    return [s+d for s,d in zip(strokes,np.split(z,cuts))]


def learn(project, components):
    from .basesource import default_base
    from .charsets import hanzi_medians
    from .components import _posed, transform
    from .style import sample_points
    split = project.read_json('style','style_fit.json')['summary']['split']
    chars = set(split['train_chars']) & set(hanzi_medians())
    assert not chars.intersection(split['test_chars'])
    samples = project.by_char()
    st = project.params.style('cjk')
    strength = project.params['style.component_strength']
    base_model = {k:v for k,v in components.items() if k!='pose'}
    rows = []
    for ch in sorted(chars & samples.keys()):
        pts,_ = sample_points(project,min(samples[ch],key=lambda s:s.variant))
        orig,_ = default_base().strokes(ch)
        if pts is not None and orig:
            posed = _posed(orig,st,base_model.get('face'))
            posed,_ = transform(ch,posed,base_model,strength)
            rows.append((posed,pts))
    return fit(rows)
