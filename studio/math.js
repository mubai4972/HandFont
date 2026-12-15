/* InkMath · 离线 Canvas 公式排版。调用 layout 前先加载工作台字体。
 * 所有渲染参数用 em。公开接口使用像素，y 为字母基线，画布坐标向下为正。
 */
(() => {
  'use strict';
  const defaults = Object.freeze({
    font: 'HandFontPreview', display: true, rule: .05, numGap: .12, denGap: .10,
    radicalGap: .10, scriptScale: .70, axis: .25, operatorSpace: 1,
    timesSize: 1, cdotSize: 1, // 相对该级字号的倍数，范围 0.5–2。
    supShift: .36, subShift: .16, accentGap: .085, fracOverhang: .065,
    radicalOverhang: .055, space: .30
  });
  const symbols = Object.assign(Object.create(null), {
    times:'×', div:'÷', cdot:'⋅', cdotp:'⋅', pm:'±', mp:'∓', ast:'*', star:'⋆',
    circ:'∘', bullet:'•', oplus:'⊕', otimes:'⊗', cup:'∪', cap:'∩', setminus:'∖',
    wedge:'∧', land:'∧', vee:'∨', lor:'∨', neg:'¬', lnot:'¬',
    ne:'≠', neq:'≠', approx:'≈', equiv:'≡', leq:'≤', le:'≤', leqslant:'≤', geq:'≥', ge:'≥', geqslant:'≥',
    lt:'<', gt:'>', ll:'≪', gg:'≫', propto:'∝', sim:'∼', simeq:'≃', cong:'≅',
    in:'∈', notin:'∉', ni:'∋', subset:'⊂', subseteq:'⊆', supset:'⊃', supseteq:'⊇',
    perp:'⊥', parallel:'∥', mid:'∣', to:'→', rightarrow:'→', leftarrow:'←',
    gets:'←', leftrightarrow:'↔', Rightarrow:'⇒', implies:'⇒', Leftrightarrow:'⇔',
    Leftarrow:'⇐', iff:'⇔', rightleftharpoons:'⇌', uparrow:'↑', downarrow:'↓',
    longrightarrow:'→', longleftarrow:'←', mapsto:'↦', infty:'∞', partial:'∂',
    nabla:'∇', hbar:'ℏ', degree:'°', prime:'′', angle:'∠', triangle:'△', approxcolon:'≈',
    emptyset:'∅', varnothing:'∅', forall:'∀', exists:'∃', therefore:'∴', because:'∵',
    cdots:'⋯', ldots:'…', dots:'…', vdots:'⋮', ddots:'⋱', permil:'‰', celsius:'℃',
    angstrom:'Å', dagger:'†', colon:':', micro:'μ', ohm:'Ω', ell:'l', surd:'√',
    varepsilon:'ε', varphi:'φ', vartheta:'θ', varrho:'ρ', varpi:'π', varsigma:'σ',
    int:'∫', iint:'∬', oint:'∮', iiint:'∭', sum:'∑', prod:'∏', coprod:'∐', bigcup:'∪', bigcap:'∩',
    lbrack:'[', rbrack:']', lbrace:'{', rbrace:'}', langle:'⟨', rangle:'⟩',
    lfloor:'⌊', rfloor:'⌋', lceil:'⌈', rceil:'⌉', lvert:'|', rvert:'|', vert:'|',
    Vert:'‖', lVert:'‖', rVert:'‖', '|':'‖', backslash:'\\', '{':'{', '}':'}',
    '%':'%', '$':'$', '&':'&', '#':'#', '_':'_', '^':'^'
  });
  const names = 'alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron pi rho sigma tau upsilon phi chi psi omega'.split(' ');
  const equivalent = Object.assign(Object.create(null), {
    '-':'−','－':'−','—':'−','·':'⋅','∙':'⋅','µ':'μ','ϕ':'φ','ϵ':'ε','ϑ':'θ','＋':'+','＝':'=',
    '（':'(', '）':')', '，':',', '：':':', '；':';', 'Ω':'Ω','∗':'*','Å':'Å','ℓ':'l'
  });
  names.forEach((name, i) => {
    const ch = 'αβγδεζηθικλμνξοπρστυφχψω'[i], cap = 'ABΓΔEZHΘIKΛMNΞOΠPΣTΥΦXΨΩ'[i];
    symbols[name] = ch;
    symbols[name[0].toUpperCase()+name.slice(1)] = cap;
    equivalent[ch.toUpperCase()] = cap;
  });
  const spaces = Object.assign(Object.create(null), {
    ',':3/18, ':':4/18, ';':5/18, '!':-3/18, quad:1, qquad:2, enspace:.5, enskip:.5,
    thinspace:3/18, negthinspace:-3/18, medspace:4/18, thickspace:5/18
  });
  const fun = new Set(('sin cos tan cot sec csc sinh cosh tanh coth arcsin arccos arctan atan log ln lg ' +
                        'exp lim max min sup inf det arg deg gcd lcm Pr dim ker hom mod bmod sgn').split(' '));
  const accents = new Set(('vec overrightarrow overleftarrow overleftrightarrow hat widehat check bar ' +
                            'dot ddot tilde widetilde overline underline').split(' '));
  const limits = new Set('∑ ∏ ∐ ∪ ∩ lim max min sup inf'.split(' '));
  const big = new Set([...'∑∏∫∬∮∭∐']);
  const delimiters = new Set([...'()[]{}⟨⟩|‖⌈⌉⌊⌋.<>∣']);
  const styles = new Map([['\\displaystyle',0],['\\textstyle',1],['\\scriptstyle',2],['\\scriptscriptstyle',3]]);
  const matrices = new Map([
    ['matrix',['','']], ['pmatrix',['(',')']], ['bmatrix',['[',']']], ['Bmatrix',['{','}']],
    ['vmatrix',['|','|']], ['Vmatrix',['‖','‖']], ['cases',['{','']], ['aligned',['','']], ['split',['','']]
  ]);
  function atomClass(ch) {
    if ('+−×÷⋅*±∓∘⊕⊗∪∩∧∨⋆•∖'.includes(ch)) return 'bin';
    if ('=<>≠≈≡≤≥≪≫∝∼≃≅∈∉∋⊂⊆⊃⊇⊥∥→←↔⇒⇔⇐⇌↑↓↦∴∵∣'.includes(ch)) return 'rel';
    if ('([{⟨⌊⌈'.includes(ch)) return 'open';
    if (')]}⟩⌋⌉!'.includes(ch)) return 'close';
    if (',;:'.includes(ch)) return 'punct';
    if ('⋯…'.includes(ch)) return 'inner';
    return 'ord';
  }
  function symbol(ch, forceOp=false) {
    ch = equivalent[ch] || ch;
    return big.has(ch) || forceOp ? {type:'op', text:ch, big:true} : {type:'symbol', text:ch};
  }
  const supers = new Map(), subs = new Map();
  for (const [target, from, to] of [
    [supers,'⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ','0123456789+−=()ni'],
    [subs,'₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ','0123456789+−=()aehijklmnoprstuvx']
  ]) [...from].forEach((ch,i) => target.set(ch,to[i]));

  class Parser {
    constructor(text, warn) {
      this.t = text.match(/\\[a-zA-Z]+|\\[\s\S]|[\s\S]/gu) || [];
      this.i = 0;
      this.warn = warn;
    }
    peek() {
      while (this.i < this.t.length && /^\s$/u.test(this.t[this.i])) this.i++;
      return this.t[this.i] || '';
    }
    take() {
      const t = this.peek();
      if (t) this.i++;
      return t;
    }
    need(t, message) { if (this.take() !== t) throw Error(message); }
    raw() {
      this.need('{', '文本命令需要用花括号括起来');
      let s = '', depth = 1;
      while (this.i < this.t.length) {
        let t = this.t[this.i++];
        if (t === '{') depth++;
        if (t === '}' && --depth === 0) return s;
        if (/^\\[{}%#$&_ ]$/.test(t)) t = t[1];
        s += t;
      }
      throw Error('文本末尾缺少右花括号');
    }
    delim() {
      let t = this.take();
      if (t.startsWith('\\')) t = symbols[t.slice(1)];
      if (!delimiters.has(t)) throw Error('伸缩符号需要配合括号或竖线使用');
      return t === '.' ? '' : t === '<' ? '⟨' : t === '>' ? '⟩' : t === '∣' ? '|' : t;
    }
    rootGroup(depth) {
      this.take();
      const body = this.list(depth+1, [')','）']);
      if (!this.take()) throw Error('根号内缺少右括号');
      return body;
    }
    list(depth=0, stops=[]) {
      if (depth > 32) throw Error('公式嵌套过深，请拆分成较短的式子');
      const items = [];
      while (this.peek() && !stops.includes(this.peek())) {
        if (styles.has(this.peek())) {
          items.push({type:'style', level:styles.get(this.take())});
          continue;
        }
        // 根式外层圆括号仅界定范围，内部圆括号需要保留并逐层匹配。
        const nested = stops.includes(')') && ['(', '（'].includes(this.peek());
        const base = nested ? {type:'pair', left:'(', right:')', body:this.rootGroup(depth)} : this.atom(depth);
        let sup=null, sub=null, limit=null, primes='';
        for (;;) {
          const t = this.peek();
          if (t === '\\limits' || t === '\\nolimits') {
            limit = this.take() === '\\limits';
          } else if (t === "'" || t === '′' || t === '″') {
            primes += this.take() === '″' ? '′′' : '′';
          } else if (t === '^' || t === '_' || supers.has(t) || subs.has(t)) {
            const up = t === '^' || supers.has(t);
            let arg;
            if (t === '^' || t === '_') {
              this.take();
              arg = this.atom(depth+1);
            } else {
              const table = up ? supers : subs, run = [];
              while (table.has(this.peek())) run.push(symbol(table.get(this.take())));
              arg = {type:'row', items:run};
            }
            if (up ? sup : sub) throw Error('同一处出现重复上下标，请用花括号分组');
            if (up) sup = arg; else sub = arg;
          } else break;
        }
        items.push(sup || sub || primes ? {type:'scripts', base, sup, sub, limit, primes} : base);
      }
      return {type:'row', items};
    }
    matrix(depth) {
      const name = this.raw();
      if (!matrices.has(name)) throw Error('暂不支持环境 ' + name);
      const rows = [];
      let row = [];
      for (;;) {
        row.push(this.list(depth+1, ['&', '\\\\', '\\end']));
        let tok = this.take();
        if (!tok) throw Error('缺少 \\end{' + name + '}');
        if (tok === '&') continue;
        rows.push(row);
        row = [];
        if (tok === '\\end') break;
        if (this.peek() === '\\end') { this.take(); break; }
      }
      if (this.raw() !== name) throw Error('矩阵环境的首尾不匹配');
      return {type:'matrix', rows, name};
    }
    atom(depth) {
      if (depth > 32) throw Error('公式嵌套过深，请拆分成较短的式子');
      const tok = this.take(), arg = () => this.atom(depth+1);
      if (!tok) throw Error('公式末尾缺少参数');
      if (tok === '{') {
        const inner = this.list(depth+1, ['}']);
        this.need('}', '花括号没有配对');
        return inner;
      }
      if (tok === '}') throw Error('多余的右花括号');
      if (tok === '^' || tok === '_') throw Error('上下标前缺少主体');
      if (tok === '~' || tok === '\\ ' || tok === '\\space') return {type:'space'};
      if (tok === '√' || tok === '∛' || tok === '∜' || tok === '\\sqrt') {
        let index = tok === '∛' ? symbol('3') : tok === '∜' ? symbol('4') : null;
        if (this.peek() === '[') {
          this.take();
          index = this.list(depth+1, [']']);
          this.need(']', '根指数缺少右方括号');
        }
        const body = ['(', '（'].includes(this.peek()) ? this.rootGroup(depth) : arg();
        return {type:'sqrt', body, index};
      }
      if (/^[¼½¾⅐-⅞↉]$/u.test(tok)) {
        const [num, den] = tok.normalize('NFKD').split('⁄');
        return {type:'fraction', name:'tfrac', num:{type:'literal', text:num}, den:{type:'literal', text:den}};
      }
      if (!tok.startsWith('\\')) return symbol(tok);
      const name = tok.slice(1);
      if (name === 'left') {
        const left = this.delim(), body = this.list(depth+1, ['\\right']);
        this.need('\\right', '\\left 缺少对应的 \\right');
        return {type:'pair', left, right:this.delim(), body};
      }
      if (name === 'right') throw Error('\\right 缺少对应的 \\left');
      if (name === 'begin') return this.matrix(depth);
      if (/^[dtc]?(frac|binom)$/.test(name))
        return {type:'fraction', num:arg(), den:arg(), name};
      if (accents.has(name)) return {type:'accent', body:arg(), name};
      if (name === 'overset' || name === 'underset') {
        const note = arg(), base = arg(), above = name === 'overset';
        return {type:'scripts', base, sup:above ? note : null, sub:above ? null : note, limit:true};
      }
      if (name === 'operatorname') {
        const limit = this.peek() === '*';
        if (limit) this.take();
        return {type:'op', text:this.raw(), limit};
      }
      if (name === 'text' || name === 'textrm' || name === 'mbox')
        return {type:'literal', text:this.raw()};
      if (/^(mathrm|mathbf|mathit|mathsf|boldsymbol|bm|mathcal|mathbb|mathnormal)$/.test(name))
        return arg();
      if (name === 'boxed') return {type:'boxed', body:arg()};
      if (/^(big|Big|bigg|Bigg)[lr]?$/.test(name)) {
        const size = {big:1.08,Big:1.45,bigg:1.85,Bigg:2.3}[name.replace(/[lr]$/, '')];
        return {type:'delim', ch:this.delim(), size};
      }
      if (name in spaces) return {type:'space', amount:spaces[name]};
      if (fun.has(name)) return {type:'op', text:name};
      if (name in symbols) return symbol(symbols[name], name === 'bigcup' || name === 'bigcap');
      if (!name) throw Error('末尾反斜杠后缺少命令');
      this.warn('未识别命令 ' + tok + '，已按原文显示');
      return {type:'literal', text:tok};
    }
  }

  // 所有盒子以 x=0 为左边界，y=0 为基线。a 和 d 是墨迹到基线的有向距离。
  // 组合时仅平移子盒，绘制规则线也使用相同坐标。
  const empty = (w=0, cls='ord') => ({w, a:0, d:0, cls, chars:'', paint() {}});
  function pack(w, pieces, cls='ord', chars=null) {
    let a=-Infinity, d=-Infinity, letters='';
    for (const [item, , y] of pieces) {
      a = Math.max(a,item.a-y);
      d = Math.max(d,item.d+y);
      letters += item.chars;
    }
    if (!pieces.length) return empty(w,cls);
    return {w, a, d, cls, chars:chars ?? letters, paint(ctx, x, y) {
      for (const [it, dx, dy] of pieces) it.paint(ctx,x+dx,y+dy);
    }};
  }
  function stroke(w, a, d, thick, trace, chars='') {
    return {w, a, d, cls:'ord', chars, paint(ctx,x,y) {
      // Path2D 避免清空调用方仍在编辑的画布路径。
      const path = new Path2D();
      ctx.save();
      try {
        ctx.translate(x,y);
        ctx.lineWidth = thick;
        trace(path);
        ctx.stroke(path);
      } finally { ctx.restore(); }
    }};
  }
  function rule(w,thick) {
    return stroke(w,.7*thick,.62*thick,thick,p => {
      p.moveTo(.35*thick,.08*thick);
      p.bezierCurveTo(.26*w,-.18*thick,.82*w,.02*thick,w-.35*thick,-.07*thick);
    });
  }
  const clamp = (v,min,max) => Math.max(min,Math.min(max,v));
  const measurable = 256;
  function family(name) {
    return String(name || defaults.font).replace(/["'\\\n\r]/g,'').trim() || defaults.font;
  }
  function setup(ctx,font) {
    ctx.font = measurable + 'px "' + font + '", "Segoe UI Symbol", "Microsoft YaHei", sans-serif';
    ctx.direction = 'ltr';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
    if ('letterSpacing' in ctx) ctx.letterSpacing = '0px';
    if ('wordSpacing' in ctx) ctx.wordSpacing = '0px';
    if ('fontKerning' in ctx) ctx.fontKerning = 'none';
  }
  function kindSpacing(left,right) {
    if (!left || !right || left==='open' || right==='close' || right==='punct') return 0;
    if (left==='rel' || right==='rel') return left===right ? 0 : 5;
    if (left==='bin' || right==='bin') return 4;
    if (left==='op' && right==='open') return 0;
    if (left==='op' || right==='op' || left==='punct') return 3;
    if (right==='inner' || left==='inner') return 2;
    return 0;
  }
  class Typesetter {
    constructor(options) {
      const p = {...defaults};
      for (const [key, val] of Object.entries(defaults)) {
        const v = options[key];
        if (typeof val !== 'number' || !Number.isFinite(v)) continue;
        p[key] = key==='timesSize' || key==='cdotSize' ? clamp(v,.5,2) : clamp(v,0,1.5);
      }
      p.display = options.display !== false;
      p.font = family(options.font);
      p.rule = clamp(p.rule,.012,.14);
      p.scriptScale = clamp(p.scriptScale,.42,.92);
      p.axis = clamp(p.axis,.05,.55);
      p.operatorSpace = clamp(Number.isFinite(options.operatorSpace) ? options.operatorSpace : p.operatorSpace,0,3);
      this.p = p;
      this.measurer = document.createElement('canvas').getContext('2d');
      setup(this.measurer,p.font);
      this.metrics = new Map();
    }
    scale(s) {
      if (s < 2) return 1;
      if (s === 2) return this.p.scriptScale;
      return Math.max(.36, this.p.scriptScale*.74);
    }
    glyph(ch,size,cls='ord',stretch=1) {
      if (!ch) return empty();
      const key = ch;
      if (!this.metrics.has(key)) this.metrics.set(key,this.measurer.measureText(ch));
      const v = this.metrics.get(key);
      const k = size/measurable, sx=k, sy=k*stretch;
      const pad = Math.max(0, v.actualBoundingBoxLeft || 0) * sx;
      const w = pad + Math.max(v.width, v.actualBoundingBoxRight || 0) * sx;
      const a = (v.actualBoundingBoxAscent ?? .72*measurable)*sy;
      const d = (v.actualBoundingBoxDescent ?? .16*measurable)*sy;
      return {w,a,d,cls,chars:ch,paint(ctx,x,y) {
        ctx.save();
        try {
          ctx.translate(x+pad,y);
          ctx.scale(sx,sy);
          if (ctx.handFontColor) ctx.fillStyle=ctx.handFontColor(ch);
          ctx.fillText(ch,0,0);
        } finally { ctx.restore(); }
      }};
    }
    literal(text,size,cls='ord') {
      const pieces = [];
      let w=0;
      for (const ch of text) {
        if (/\s/u.test(ch)) { w += this.p.space*size; continue; }
        const item = this.glyph(ch,size);
        pieces.push([item,w,0]);
        w += item.w;
      }
      return pack(w,pieces,cls);
    }
    row(items,style) {
      const boxes = [];
      let active = style;
      for (const item of items) {
        if (item.type==='style') { active = item.level; continue; }
        const b = this.typeset(item,active);
        boxes.push({b,cls:b.cls,level:active});
      }
      if (boxes.length===1 && boxes[0].cls!=='space') return boxes[0].b;
      const real=boxes.filter(x=>x.cls!=='space');
      // 开头和等号后的负号是一元运算，避免多加一段二元运算符间距。
      for (let i=0; i<real.length; i++) {
        if (real[i].cls!=='bin') continue;
        if (!i || i===real.length-1 || ['bin','op','rel','open','punct'].includes(real[i-1].cls) ||
            ['rel','close','punct'].includes(real[i+1].cls)) real[i].cls='ord';
      }
      const pieces=[];
      let prev='', w=0, minX=0, maxX=0;
      for (const {b,cls,level} of boxes) {
        if (cls==='space') { w+=b.w; continue; }
        const mu=kindSpacing(prev,cls);
        w += (mu/18)*this.p.operatorSpace*this.scale(level)*(level>1 ? .42 : 1);
        pieces.push([b,w,0]);
        minX=Math.min(minX,w);
        w+=b.w;
        maxX=Math.max(maxX,w);
        prev=cls;
      }
      if (minX<0) for (const part of pieces) part[1]-=minX;
      return pack(Math.max(w,maxX)-minX,pieces);
    }
    fraction(node,style) {
      if (node.name.startsWith('d') || node.name.startsWith('c')) style=0;
      if (node.name.startsWith('t')) style=1;
      const e=this.scale(style), part=Math.min(style+1,3);
      const num=this.typeset(node.num,part), den=this.typeset(node.den,part);
      const binom=node.name.endsWith('binom');
      const axis=this.p.axis*e, t=binom?0:this.p.rule*e;
      const gap=(style===0 ? 1 : .83)*e, pad=.055*e;
      const inner=Math.max(num.w,den.w)+2*this.p.fracOverhang*e;
      const w=Math.max(inner+2*pad, .24*e);
      const pieces=[
        [num,(w-num.w)/2, -axis-t/2-this.p.numGap*gap-num.d],
        [den,(w-den.w)/2, -axis+t/2+this.p.denGap*gap+den.a]
      ];
      if (!binom) pieces.push([rule(w-2*pad,t),pad,-axis]);
      const result=pack(w,pieces,'inner');
      return binom ? this.pair('(',result,')',style) : result;
    }
    radical(node,style) {
      const e=this.scale(style), body=this.typeset(node.body,style);
      const idx=node.index ? this.typeset(node.index,3) : null;
      const t=this.p.rule*e, gap=this.p.radicalGap*e;
      const high=Math.max(body.a,.45*e)+gap+t/2, low=Math.max(.035*e,body.d+.018*e);
      const height=high+low, hook=(.45+.14*Math.sqrt(height/e))*e;
      const pad=Math.max(0,(idx?.w||0)-.29*e);
      const outer=hook+Math.max(.12*e,body.w)+this.p.radicalOverhang*e;
      const shape=stroke(outer,high+.7*t,low+.58*t,t,p=>{
        // 长斜笔随被开方项涨高，短勾和横线笔宽保持不变。
        const join=.91*hook, foot=.35*hook;
        p.moveTo(.035*e,low-.25*e);
        p.quadraticCurveTo(.115*e,low-.31*e,.148*e,low-.297*e);
        p.lineTo(foot,low);
        p.quadraticCurveTo(foot+.28*(join-foot),low-.34*height,join,-high);
        p.bezierCurveTo(join+.26*(outer-join),-high-.11*t,outer-.21*(outer-join),-high+.1*t,outer-.45*t,-high-.14*t);
      },'√');
      const parts=[[shape,pad,0],[body,pad+hook,0]];
      if (idx) parts.push([idx,pad+.30*e-idx.w,-high+.31*height-idx.d]);
      return pack(pad+outer+.025*e,parts);
    }
    delimiter(ch,height,axis,e) {
      if (!ch) return empty();
      const natural=this.glyph(ch,e,atomClass(ch));
      const ratio=Math.max(1,height/Math.max(natural.a+natural.d,.5*e));
      const wide=Math.pow(ratio,.20);
      const b=this.glyph(ch,e*wide,natural.cls,ratio/wide);
      return pack(b.w,[[b,0,(b.a-b.d)/2-axis]],natural.cls);
    }
    pair(left,body,right,style) {
      const e=this.scale(style), axis=this.p.axis*e;
      const height=Math.max(.865*e,2*Math.max(body.a-axis,body.d+axis)+.05*e);
      const l=this.delimiter(left,height,axis,e), r=this.delimiter(right,height,axis,e);
      const start=l.w+(left ? .03*e : 0), end=start+body.w+(right ? .03*e : 0);
      return pack(end+r.w,[[l,0,0],[body,start,0],[r,end,0]],'inner');
    }
    op(node,style) {
      const e=this.scale(style);
      if (!node.big) return this.literal(node.text,e,'op');
      const display=style===0;
      const b=this.glyph(node.text,e*(display?1.30:1),'op',display?1.10:1);
      return pack(b.w,[[b,0,(b.a-b.d)/2-this.p.axis*e]],'op');
    }
    scripts(n,style) {
      const e=this.scale(style), substyle=style<2 ? 2 : 3;
      let base=this.typeset(n.base,style);
      if (n.primes) {
        const primes=this.literal(n.primes,e);
        base=pack(base.w+primes.w,[[base,0,0],[primes,base.w,0]],base.cls);
      }
      const up=n.sup ? this.typeset(n.sup,substyle) : null;
      const down=n.sub ? this.typeset(n.sub,substyle) : null;
      const underOver=n.limit ?? (style===0 && n.base.type==='op' && (n.base.limit ?? limits.has(n.base.text)));
      if (underOver) {
        const w=Math.max(base.w,up?.w||0,down?.w||0);
        const parts=[[base,(w-base.w)/2,0]];
        if (up) parts.push([up,(w-up.w)/2,-base.a-.112*e-up.d]);
        if (down) parts.push([down,(w-down.w)/2,base.d+.14*e+down.a]);
        return pack(w,parts,base.cls);
      }
      const integral=n.base.type==='op' && '∫∬∮∭'.includes(n.base.text);
      let u=up ? Math.max(this.p.supShift*e,base.a-.235*e,up.d+.12*e) : 0;
      let v=down ? Math.max(this.p.subShift*e,base.d+.048*e,down.a-.336*e) : 0;
      if (up && down) {
        const missing=.18*e-(u+v-up.d-down.a);
        if (missing>0) { u+=missing*.59; v+=missing*.41; }
      }
      const parts=[[base,0,0]];
      const sx=base.w+.017*e, bx=base.w-(integral ? .085 : 0)*e;
      let w=base.w;
      if (up) { parts.push([up,sx,-u]); w=Math.max(w,sx+up.w); }
      if (down) { parts.push([down,bx,v]); w=Math.max(w,bx+down.w); }
      return pack(w+(up||down ? .043*e : 0),parts,base.cls);
    }

    accent(n,style) {
      const b=this.typeset(n.body,style), e=this.scale(style), t=this.p.rule*e*.80;
      const w=Math.max(.35*e,b.w), gap=this.p.accentGap*e;
      const under=n.name==='underline';
      let mark;
      if (['overline','underline','bar'].includes(n.name)) {
        mark=rule(n.name==='bar' ? Math.min(.63*e,.88*w) : w,t);
      } else if (n.name==='dot' || n.name==='ddot') {
        const width=n.name==='dot' ? .10*e : .28*e;
        mark=stroke(width,.055*e,.055*e,.087*e,p=>{
          p.moveTo(.045*e,0); p.lineTo(.054*e,0);
          if (n.name==='ddot') { p.moveTo(.225*e,0); p.lineTo(.234*e,0); }
        },'˙'.repeat(n.name==='dot' ? 1 : 2));
      } else if (n.name==='vec' || n.name.endsWith('arrow')) {
        const len=Math.max(n.name==='vec' ? .50*e : .68*e,w-.04*e);
        const arrowWidth=Math.min(.17*e,len*.30), arrowHeight=.092*e;
        const left=n.name.includes('left'), right=n.name!=='overleftarrow';
        mark=stroke(len,arrowHeight+t,arrowHeight+t,t,p=>{
          const a=t/2, r=len-t/2;
          p.moveTo(a,.01*e); p.quadraticCurveTo(len*.47,-.013*e,r,0);
          if (right) { p.moveTo(r-arrowWidth,-arrowHeight); p.lineTo(r,0); p.lineTo(r-arrowWidth,arrowHeight); }
          if (left) { p.moveTo(a+arrowWidth,-arrowHeight); p.lineTo(a,.01*e); p.lineTo(a+arrowWidth,arrowHeight); }
        },left ? right ? '↔' : '←' : '→');
      } else {
        const len=n.name.startsWith('wide')?w:Math.min(w,.48*e);
        const tilde=n.name.endsWith('tilde'), check=n.name==='check';
        mark=stroke(len,.075*e+t/2,.06*e+t/2,t,p=>{
          if (tilde) {
            p.moveTo(t/2,.043*e); p.bezierCurveTo(.4*len,-.185*e,.62*len,.19*e,len-t/2,-.04*e);
          } else {
            const sign=check?-1:1;
            p.moveTo(t/2,sign*.05*e);
            p.lineTo(.5*len,-sign*.06*e);
            p.lineTo(len-t/2,sign*.05*e);
          }
        },tilde?'˜':check?'ˇ':'ˆ');
      }
      const width=Math.max(mark.w,w);
      return pack(width,[[b,(width-b.w)/2,0],[mark,(width-mark.w)/2,under ? b.d+gap+mark.a : -b.a-gap-mark.d]]);
    }
    matrix(n,style) {
      const e=this.scale(style), align=n.name==='aligned'||n.name==='split', cases=n.name==='cases';
      const grid=n.rows.map(row=>row.map(cell=>this.typeset(cell,align?style:Math.max(1,style))));
      const widths=[], heights=[];
      let total=0;
      for (const row of grid) {
        let a=.49*e, d=.08*e;
        row.forEach((b,j)=>{
          widths[j]=Math.max(widths[j]||0,b.w); a=Math.max(a,b.a); d=Math.max(d,b.d);
        });
        heights.push([a,d]);
        total+=a+d;
      }
      const air=.25*e;
      const starts=[];
      let w=0;
      widths.forEach((width,i)=>{
        if(i) w+=align && i%2===1 ? .15*e : .65*e;
        starts.push(w);
        w+=width;
      });
      const parts=[];
      total+=air*(grid.length-1);
      let y=-this.p.axis*e-total/2;
      grid.forEach((row,i)=>{
        y+=heights[i][0];
        row.forEach((b,j)=>{
          const shift=cases ? 0 : align ? (j%2===0 ? 1:0) : .5;
          parts.push([b,starts[j]+shift*(widths[j]-b.w),y]);
        });
        y+=heights[i][1]+air;
      });
      const [l,r]=matrices.get(n.name);
      return this.pair(l,pack(w,parts),r,style);
    }
    typeset(n,s) {
      const e=this.scale(s);
      switch (n.type) {
        case 'row': return this.row(n.items,s);
        case 'symbol': {
          const cls=atomClass(n.text);
          if (n.text==='…' || n.text==='⋯') {
            const mark=stroke(.75*e,.06*e,.06*e,.074*e,p=>{
              for (const [x,y] of [[.085,0],[.375,-.016],[.665,-.023]]) {
                p.moveTo(x*e,y*e);
                p.lineTo((x+.014)*e,(y+.008)*e);
              }
            },n.text);
            return pack(mark.w,[[mark,0,n.text==='…' ? -.055*e : -this.p.axis*e]],cls);
          }
          if (delimiters.has(n.text) && !'.<>∣'.includes(n.text)) return this.delimiter(n.text,.87*e,this.p.axis*e,e);
          const factor = n.text==='×' ? this.p.timesSize : n.text==='⋅' ? this.p.cdotSize : 1;
          const b=this.glyph(n.text,e*factor,cls);
          if ((cls==='bin' || cls==='rel') && !'↑↓∴∵'.includes(n.text))
            return pack(b.w,[[b,0,(b.a-b.d)/2-this.p.axis*e]],cls);
          return b;
        }
        case 'literal': return this.literal(n.text,e);
        case 'space': return empty((n.amount??this.p.space)*e,'space');
        case 'pair': return this.pair(n.left,this.typeset(n.body,s),n.right,s);
        case 'delim': return this.delimiter(n.ch,n.size*e,this.p.axis*e,e);
        case 'matrix': return this.matrix(n,s);
        case 'op': return this.op(n,s);
        case 'scripts': return this.scripts(n,s);
        case 'fraction': return this.fraction(n,s);
        case 'sqrt': return this.radical(n,s);
        case 'accent': return this.accent(n,s);
        case 'boxed': {
          const b=this.typeset(n.body,s), p=.15*e;
          const border=stroke(b.w+2*p,b.a+p,b.d+p,this.p.rule*e*.7,path=>{
            path.rect(.02*e,-b.a-p+.02*e,b.w+2*p-.04*e,b.a+b.d+2*p-.04*e);
          });
          return pack(border.w,[[border,0,0],[b,p,0]]);
        }
        default: throw Error('暂时无法排版此表达式');
      }
    }
  }

  function layout(tex,px,options={}) {
    let text=String(tex??'');
    px=Number.isFinite(px) && px>0 ? px : 32;
    const warnings=[];
    const warn=s=>{ if (warnings.length<8 && !warnings.includes(s)) warnings.push(s); };
    if (text.length>4096) {
      text=text.slice(0,4096);
      warn('公式超过 4096 个字符，已截断');
    }
    const engine=new Typesetter(options||{});
    let root;
    try {
      const tree=new Parser(text,warn).list();
      root=engine.typeset(tree,engine.p.display ? 0 : 1);
    } catch (error) {
      warn((error.message||'公式有误')+'，已按原文显示');
      root=engine.literal(text,1);
    }
    const pad=root.chars ? .012*px : 0;
    return {
      width:Math.max(0,root.w*px)+pad*2,
      ascent:Math.max(0,root.a*px)+pad,
      descent:Math.max(0,root.d*px)+pad,
      chars:root.chars, warnings,
      draw(ctx,x,y,color='#171a23') {
        ctx.save();
        try {
          setup(ctx,engine.p.font);
          ctx.strokeStyle=color;
          ctx.fillStyle=color;
          ctx.lineCap='round'; ctx.lineJoin='round';
          ctx.setLineDash([]);
          ctx.translate(x+pad,y);
          ctx.scale(px,px);
          root.paint(ctx,0,0);
        } finally { ctx.restore(); }
      }
    };
  }
  window.InkMath=Object.freeze({layout,defaults});
})();
