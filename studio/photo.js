/* 实拍纸张。输入均为已解码、转正的本地图像。坐标顺序为左上、右上、右下、左下。
 * analyze(image) 返回可书写区域及行列。render(ctx,image,layer,quad,options) 重绘底图与透明字层。
 * 本模块无网络请求、文件依赖或界面依赖，可直接内嵌在离线页面。
 */
(() => {
  "use strict";
  const clamp = (n, lo=0, hi=1) => Math.min(hi, Math.max(lo, n));
  const mix = (a, b, t) => a+(b-a)*t;
  const mixLine = (a, b, t) => ({m: mix(a.m,b.m,t), b: mix(a.b,b.b,t)});
  const at = (l, x) => l.b+l.m*x;
  const mid = (p, q) => [(p[0]+q[0])/2, (p[1]+q[1])/2];
  const dist = (a,b) => Math.hypot(a[0]-b[0], a[1]-b[1]);
  const quantile = (a,k=.5) => a.slice().sort((x,y)=>x-y)[Math.floor((a.length-1)*k)];
  const fallbackInk = '#26241f';
  const crossing = (h,v) => {
    const x = (v.b+v.m*h.b)/(1-h.m*v.m);
    return [x,at(h,x)];
  };
  const box = (top,bottom,left,right) =>
    [crossing(top,left), crossing(top,right), crossing(bottom,right), crossing(bottom,left)];

  function surface(w,h) {
    const c = document.createElement('canvas');
    c.width = w;
    c.height = h;
    return c.getContext('2d',{willReadFrequently:true});
  }

  // 在长边 1280 像素的副本上检测。归一化亮度差使阴影内的格线也有投票权。
  function sample(image) {
    const width = image.naturalWidth || image.width;
    const height = image.naturalHeight || image.height;
    if (!(width>0 && height>0)) throw new RangeError('请先加载纸张图片');
    const scale = Math.min(1,1280/Math.max(width,height));
    const w = Math.max(1,Math.round(width*scale)), h = Math.max(1,Math.round(height*scale));
    const ctx = surface(w,h);
    ctx.fillStyle = 'white';
    ctx.fillRect(0,0,w,h);
    ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(image,0,0,w,h);
    const rgb = ctx.getImageData(0,0,w,h).data;
    const lum = new Uint8Array(w*h);
    for (let i=0;i<lum.length;i++) lum[i] = (rgb[4*i]*77+rgb[4*i+1]*150+rgb[4*i+2]*29)>>8;
    return {w,h,rgb,lum};
  }

  // 分别找近水平和近竖直的细暗线。仅对局部波谷累加直线票数，再用原始采样点回归，
  // 不强求同一组格线互相平行，因此可保留手机拍摄产生的透视收缩。
  function detect({w,h,lum},vertical) {
    const len = vertical?h:w, span = vertical?w:h;
    const dx = vertical?w:1, dy = vertical?1:w;
    const stride = len>560 ? 2:1;
    const weight = new Uint8Array(w*h);
    const xs = [], ys = [], ws = [];
    for (let x=0; x<len; x++) {
      const base = x*dx;
      for (let y=4; y<span-4; y++) {
        const p = base+y*dy, v = lum[p];
        if (v>lum[p-dy] || v>=lum[p+dy]) continue;
        const lo = Math.max(lum[p-4*dy],lum[p-2*dy]);
        const hi = Math.max(lum[p+4*dy],lum[p+2*dy]);
        const ref = Math.min(lo,hi);
        if (ref-v<Math.max(5,ref*.05)) continue;
        const score = Math.min(255, Math.round((ref-v)*1640/(ref+32)));
        weight[p] = score;
        if (!(x%stride)) {
          xs.push(x-len/2);
          ys.push(y+.5);
          ws.push(score/255);
        }
      }
    }
    if (xs.length < len*.17/stride) return [];
    // 噪点很多的背景优先保留高对比度响应，控制直线搜索的工作量。
    if (xs.length>125000) {
      let n=0;
      for (let i=0;i<xs.length;i++) if (ws[i]>.63) {
        xs[n]=xs[i]; ys[n]=ys[i]; ws[n]=ws[i]; n++;
      }
      if (n>125000) return [];
      xs.length=ys.length=ws.length=n;
    }
    const votes = new Float32Array(span);
    const candidates = [];
    const minVotes = (vertical ? .155 : .23)*len/stride;
    const slopes = Math.ceil(.20*len);
    for (let k=-slopes; k<=slopes; k++) {
      votes.fill(0);
      const m = k*2/len;
      for (let i=0; i<xs.length; i++) {
        const bin = (ys[i]-xs[i]*m)|0;
        if (bin>=0 && bin<span) votes[bin] += ws[i];
      }
      for (let b=2; b<span-2; b++) {
        const val = votes[b]+.8*(votes[b-1]+votes[b+1]);
        if (val>=minVotes && votes[b]>=votes[b-1] && votes[b]>votes[b+1]) {
          candidates.push({val,m,b:b-m*len/2,center:b});
        }
      }
    }
    candidates.sort((a,b)=>b.val-a.val);
    const selected = [], rejected = [];
    for (const c of candidates.slice(0,4000)) {
      if (selected.some(l=>Math.abs(l.center-c.center)<5) ||
          rejected.some(l=>Math.abs(l.center-c.center)<3 && Math.abs(l.m-c.m)*len<9)) continue;
      let {m,b}=c;
      let hits;
      for (let it=0; it<3; it++) {
        let s=0,sx=0,sy=0,sxx=0,sxy=0;
        hits = [];
        const rad = it===0 ? 4 : 2;
        for (let x=0; x<len; x++) {
          const y0=m*x+b, y1=Math.round(y0);
          let best = 0, bestY=0;
          for (let y=Math.max(0,y1-rad); y<=Math.min(span-1,y1+rad); y++) {
            const q = weight[x*dx+y*dy]/(255+44*(y-y0)*(y-y0));
            if (q>best) {best=q; bestY=y;}
          }
          if (best===0) continue;
          hits.push(x);
          s+=best; sx+=x*best; sy+=bestY*best;
          sxx+=x*x*best; sxy+=x*bestY*best;
        }
        if (s*sxx-sx*sx<1) break;
        m=(s*sxy-sx*sy)/(s*sxx-sx*sx);
        b=(sy-m*sx)/s;
      }
      const center=m*len/2+b;
      const support=hits.length/len;
      if (support<(vertical ? .225 : .33) || Math.abs(m)>.43) {rejected.push(c);continue;}
      if (selected.some(l=>Math.abs(l.center-center)<5)) continue;
      // 取连续可见区段的两端。零星文字交点可能伸到真正的格线以外。
      const count=Math.max(4,Math.round(.009*len));
      let i=0,j=hits.length-1;
      while (i+count<j && hits[i+count]-hits[i]>2*count) i++;
      while (j-count>i && hits[j]-hits[j-count]>2*count) j--;
      if (hits[j]-hits[i] < .26*len) {rejected.push(c);continue;}
      selected.push({m,b,center,support,start:hits[i],end:hits[j]});
    }
    return selected.sort((a,b)=>a.center-b.center);
  }

  // 同一直线簇的“斜率－中点截距”应近似共线。按支持长度加权，筛掉横穿字迹的伪直线。
  function family(lines,len,span) {
    if (lines.length<3) return lines;
    const level=quantile(lines.map(l=>l.support),.87);
    const keep=lines.filter(l=>l.support>=.51*level);
    let best=[], score=-1;
    for (const a of keep) for (const b of keep) {
      if (b.center-a.center<.22*span) continue;
      const k=(b.m-a.m)/(b.center-a.center);
      let s=0;
      const group=[];
      for (const c of keep) {
        const err=Math.abs(c.m-a.m-k*(c.center-a.center))*len;
        if (err<10) {
          group.push(c);
          s+=c.support**3*(1-.5*(err/10)**2);
        }
      }
      if (s>score) { score=s; best=group; }
    }
    return best;
  }

  // 普通方格及横线纸的行距相近，作文纸则是长短间隔交替，空带一分为二。
  function intervals(lines,allowBands) {
    const delta=lines.slice(1).map((l,i)=>l.center-lines[i].center);
    if (delta.length<2) return [];
    const typical=quantile(delta,.72);
    const bands=allowBands && delta.filter(d=>d<typical*.60).length>=.29*delta.length;
    const parts=[];
    for (let i=0;i<delta.length;i++) {
      const d=delta[i];
      if (d<typical*.61 || d>typical*1.55) continue;
      const smallLeft = delta[i-1]<d*.65, smallRight = delta[i+1]<d*.65;
      const up=bands ? smallLeft ? delta[i-1] : smallRight ? delta[i+1] : 0 : 0;
      const down=bands ? smallRight ? delta[i+1] : up : 0;
      const a=lines[i], b=lines[i+1];
      parts.push({a,b,i,d,top:mixLine(a,b,-up/(2*d)),bottom:mixLine(a,b,1+down/(2*d))});
    }
    return longest(parts,(a,b)=>
      b.i-a.i===(bands?2:1) && Math.abs(Math.log(a.d/b.d))<.31);
  }

  // 作文纸最外侧常有双线边框。若首末格比邻格显著更宽，按相邻格距恢复内边界。
  function correctOuterRules(parts) {
    const n=parts.length;
    const start=parts[0],end=parts[n-1];
    if (start.d>parts[1].d*1.095) {
      const ratio=parts[1].d/start.d;
      start.a=mixLine(start.b,start.a,ratio);
      start.top=mixLine(start.bottom,start.top,ratio);
    }
    if (end.d>parts[n-2].d*1.095) {
      const ratio=parts[n-2].d/end.d;
      end.b=mixLine(end.a,end.b,ratio);
      end.bottom=mixLine(end.top,end.bottom,ratio);
    }
  }

  function longest(items,together) {
    let first=0,best=0,size=0;
    for (let i=0;i<items.length;i++) {
      if (i && !together(items[i-1],items[i])) first=i;
      if (i-first+1>=size) {best=first;size=i-first+1;}
    }
    return items.slice(best,best+size);
  }

  function fitEdge(points, fallback, tol) {
    let best=[];
    for (let i=0;i<points.length;i+=2) {
      for (let j=i+4;j<points.length;j+=2) {
        const a=points[i], b=points[j];
        const slope=(b[1]-a[1])/(b[0]-a[0]);
        if (Math.abs(slope)>.45) continue;
        const good=points.filter(p=>Math.abs(p[1]-a[1]-slope*(p[0]-a[0]))<tol);
        if (good.length>best.length) best=good;
      }
    }
    if (best.length<Math.max(4,points.length*.46)) return {m:0,b:fallback};
    let x=0,y=0,xx=0,xy=0;
    for (const [u,v] of best) {x+=u;y+=v;xx+=u*u;xy+=u*v;}
    const n=best.length;
    const m=(n*xy-x*y)/(n*xx-x*x);
    return {m,b:(y-m*x)/n};
  }

  function ruledEdges(lines,vertical,w) {
    const endpoints=side=>lines.map(l=>[at(l,l[side]),l[side]]);
    let left=fitEdge(endpoints('start'),quantile(lines.map(l=>l.start)),.012*w);
    const right=fitEdge(endpoints('end'),quantile(lines.map(l=>l.end)),.012*w);
    const margin=vertical.find(l=>l.center/w<.32 && l.support>.42 && l.center>left.b);
    if (margin) left=margin;
    return [mixLine(left,right,.018),mixLine(right,left,.018)];
  }

  // 无格线时沿四边向内寻找“暗桌面 → 亮纸张”的一致过渡。未拍到的边沿用图像边界代替。
  function blankEdges({w,h,lum}) {
    function edge(vertical,flip) {
      const len=vertical?h:w, span=vertical?w:h;
      const dx=vertical?w:1,dy=vertical?1:w;
      const points=[];
      for (let i=0;i<53;i++) {
        const x=Math.floor(len*(.19+.62*i/52));
        const pos=x*dx+(flip?span-1:0)*dy, step=flip?-dy:dy;
        for (let j=4;j<span*.32;j++) {
          const p=pos+j*step;
          const lo=lum[p-4*step]+lum[p-2*step],hi=lum[p+4*step]+lum[p+2*step];
          if (hi-lo>Math.max(70,.27*hi)) {
            points.push([x,flip?span-1-j:j]);
            break;
          }
        }
      }
      const fallback=flip?span:0;
      return points.length>17 ? fitEdge(points,fallback,span*.01) : {m:0,b:fallback};
    }
    const l=edge(true,false), r=edge(true,true), t=edge(false,false), b=edge(false,true);
    return [mixLine(l,r,.07),mixLine(r,l,.07),mixLine(t,b,.07),mixLine(b,t,.07)];
  }

  // 在每格或每个虚拟字位的内部采样，排除格框。除了整行密度，还检查孤立字和短算式。
  function probe({w,h,lum,rgb}, row, columns, colors, grid) {
    let active=0, total=0, strongest=0;
    const cells=[];
    for (let i=1;i<columns.length;i++) {
      const [a,b,c,d]=box(row.a,row.b,columns[i-1],columns[i]);
      const nx=clamp(Math.ceil(dist(a,b)),8,58), ny=clamp(Math.ceil(dist(a,d)),8,52);
      const padX=grid?clamp(3/nx,.085,.24):.02;
      const padY=clamp(3/ny,.085,.24);
      let dark=0,count=0;
      for (let iy=0;iy<ny;iy++) {
        const v=(iy+.5)/ny;
        if (v<padY || v>1-padY) continue;
        const x0=mix(a[0],d[0],v),x1=mix(b[0],c[0],v);
        const y0=mix(a[1],d[1],v),y1=mix(b[1],c[1],v);
        for (let ix=0;ix<nx;ix++) {
          const u=(ix+.5)/nx;
          if (u<padX || u>1-padX) continue;
          const x=Math.round(mix(x0,x1,u)), y=Math.round(mix(y0,y1,u));
          if (x<6 || x>=w-6 || y<6 || y>=h-6) continue;
          const p=y*w+x;
          const bg=Math.max(lum[p-6],lum[p+6],lum[p-6*w],lum[p+6*w]);
          count++;
          if (bg-lum[p]<Math.max(16,bg*.36)) continue;
          dark++;
          if ((dark&3)===1 && colors[0].length<15000) {
            for (let k=0;k<3;k++) {
              const t=4*p+k;
              const ref=Math.max(rgb[t-24],rgb[t+24],rgb[t-24*w],rgb[t+24*w]);
              colors[k].push(Math.round(rgb[t]*255/Math.max(1,ref)));
            }
          }
        }
      }
      strongest=Math.max(strongest,dark/Math.max(1,count));
      total+=count;
      active+=dark;
      cells.push(dark/Math.max(count,1)<.012);
    }
    row.density=active/Math.max(1,total);
    row.empty=strongest<.024 && row.density<.003;
    row.cells=cells;
  }

  function analyze(image) {
    const src=sample(image);
    const {w,h}=src;
    const hLines=family(detect(src,false),w,h);
    const vFound=detect(src,true), vLines=family(vFound,h,w);
    let rows=intervals(hLines,true);
    if (rows.length>=4) correctOuterRules(rows);
    const gridColumns=intervals(vLines,false);
    if (gridColumns.length>=4) correctOuterRules(gridColumns);
    let kind='blank', columns=[], left,right,confidence=.37;
    if (rows.length>=3 && gridColumns.length>=3) {
      columns=[gridColumns[0].a,...gridColumns.map(c=>c.b)];
      left=columns[0]; right=columns[columns.length-1];
      kind='grid';
      confidence=.96;
    } else if (rows.length>=3) {
      [left,right]=ruledEdges(hLines,vFound,w);
      kind='ruled';
      confidence=.84;
    } else {
      let top,bottom;
      [left,right,top,bottom]=blankEdges(src);
      const nr=clamp(Math.round(14*h/w),4,55);
      rows=Array.from({length:nr},(_,i)=>{
        const a=mixLine(top,bottom,i/nr), b=mixLine(top,bottom,(i+1)/nr);
        return {a,b,top:a,bottom:b};
      });
    }
    if (!columns.length) {
      const q=box(rows[0].top,rows[rows.length-1].bottom,left,right);
      const width=dist(mid(q[0],q[3]),mid(q[1],q[2]));
      const height=dist(mid(q[0],q[1]),mid(q[2],q[3]));
      const n=clamp(Math.round(width*rows.length/Math.max(1,height)*1.14),4,80);
      columns=Array.from({length:n+1},(_,j)=>mixLine(left,right,j/n));
    }
    const colors=[[],[],[]];
    rows.forEach((r,i)=>{
      r.order=i;
      probe(src,r,columns,colors,kind==='grid');
    });
    const ink=colors[0].length>26 ?
      '#'+colors.map(c=>clamp(quantile(c,.16),16,194).toString(16).padStart(2,'0')).join('') :
      fallbackInk;
    let free=longest(rows.filter(r=>r.empty),(a,b)=>b.order===a.order+1);
    if (!free.length) {
      // 没有整行空位时给出最长的连续空格，并降低可信度，提醒人工复核。
      confidence=.12;
      let best=[];
      for (const row of rows) {
        const available=row.cells.map((f,i)=>f?i:-1).filter(i=>i>=0);
        const run=longest(available,(a,b)=>a+1===b);
        if (run.length>=best.length) {best=run;free=[row];}
      }
      if (best.length) columns=columns.slice(best[0],best[0]+best.length+1);
      else confidence=0;
    }
    if (free.length<2) confidence=Math.min(confidence,.42);
    const top=free[0].top,bottom=free[free.length-1].bottom;
    const visible=l=>[crossing(top,l),crossing(bottom,l)].every(
      p=>p[0]>=-.016*w && p[0]<=1.016*w);
    while (columns.length>2 && !visible(columns[0])) columns.shift();
    while (columns.length>2 && !visible(columns[columns.length-1])) columns.pop();
    const quad=box(top,bottom,columns[0],columns[columns.length-1])
      .map(([x,y])=>[clamp((x+.5)/w),clamp((y+.5)/h)]);
    if (!valid(quad)) {
      return {quad:[[.08,.65],[.92,.65],[.92,.92],[.08,.92]],rows:5,cols:16,kind:'blank',confidence:0,ink};
    }
    return {quad,rows:free.length,cols:columns.length-1,kind,confidence,ink};
  }
  function valid(quad) {
    return Array.isArray(quad) && quad.length===4 && quad.every((a,i)=>{
      const b=quad[(i+1)%4], c=quad[(i+2)%4];
      return a && b && c && Number.isFinite(a[0]) && Number.isFinite(a[1]) &&
        (b[0]-a[0])*(c[1]-b[1])-(b[1]-a[1])*(c[0]-b[0])>1e-8;
    });
  }
  // 单位正方形到实拍四边形的单应矩阵。用它的伴随矩阵做逆向采样，
  // 只把笔迹投到原图上，不矫正或重新采样照片的其他部分。
  function homography([a,b,c,d]) {
    const X=b[0]-c[0],Y=b[1]-c[1],U=d[0]-c[0],V=d[1]-c[1];
    const dx=a[0]-b[0]+c[0]-d[0], dy=a[1]-b[1]+c[1]-d[1];
    const g=(dx*V-dy*U)/(X*V-Y*U), h=(dy*X-dx*Y)/(X*V-Y*U);
    return [b[0]-a[0]+g*b[0],d[0]-a[0]+h*d[0],a[0],
            b[1]-a[1]+g*b[1],d[1]-a[1]+h*d[1],a[1],g,h,1];
  }
  function inverse([a,b,c,d,e,f,g,h,i]) {
    return [e*i-f*h,c*h-b*i,b*f-c*e,f*g-d*i,a*i-c*g,c*d-a*f,d*h-e*g,b*g-a*h,a*e-b*d];
  }
  function project(quad,u,v) {
    const [a,b,c,d,e,f,g,h]=homography(quad);
    return [(a*u+b*v+c)/(g*u+h*v+1),(d*u+e*v+f)/(g*u+h*v+1)];
  }

  const linear=Float32Array.from({length:256},(_,i)=>{
    const v=i/255;
    return v<=.04045 ? v/12.92 : ((v+.055)/1.055)**2.4;
  });
  const srgb=Uint8ClampedArray.from({length:65536},(_,i)=>{
    const v=i/65535;
    return 255*(v<=.0031308 ? v*12.92 : 1.055*v**(1/2.4)-.055);
  });

  // 只对笔迹层做相机模糊，预乘 alpha 的中间图不会在透明区引入底色。
  function inkLayer(layer,q,blur,ink) {
    const sw=layer.width,sh=layer.height;
    const tw=.5*(dist(q[0],q[1])+dist(q[3],q[2]));
    const th=.5*(dist(q[0],q[3])+dist(q[1],q[2]));
    const scale=Math.min(1,Math.sqrt(12000000/(sw*sh)));
    const w=Math.max(1,Math.ceil(Math.min(scale*sw,tw*1.65)));
    const h=Math.max(1,Math.ceil(Math.min(scale*sh,th*1.65)));
    const x=surface(w,h);
    x.imageSmoothingQuality='high';
    const sigma=blur*.5*(w/tw+h/th);
    if (sigma>.3) x.filter='blur('+Math.min(8,sigma).toFixed(2)+'px)';
    x.drawImage(layer,0,0,w,h);
    const pix=x.getImageData(0,0,w,h).data;
    const fixed=/^#[a-f\d]{6}$/i.test(ink);
    const trans=fixed ? [1,3,5].map(i=>1-linear[parseInt(ink.slice(i,i+2),16)]) : null;
    return {w,h,pix,trans};
  }

  // options.ink 为 #rrggbb，省略时逐像素沿用字层 RGB。opacity 取 0~1，
  // blur 为目标画布像素，传 0 可关闭。导出原尺寸时由调用方设置 canvas 的宽和高。
  function render(ctx,image,transparentCanvas,quad,options={}) {
    const W=ctx.canvas.width,H=ctx.canvas.height;
    if (!W || !H) return ctx;
    ctx.save();
    try {
      ctx.setTransform(1,0,0,1,0,0);
      ctx.filter='none';
      ctx.globalAlpha=1;
      ctx.globalCompositeOperation='source-over';
      if (image!==ctx.canvas) ctx.clearRect(0,0,W,H);
      ctx.shadowColor='transparent';
      ctx.imageSmoothingEnabled=true;
      ctx.imageSmoothingQuality='high';
      ctx.drawImage(image,0,0,W,H);
    } finally {ctx.restore();}
    if (!transparentCanvas || !transparentCanvas.width || !transparentCanvas.height || !valid(quad)) return ctx;
    const opacity=Number.isFinite(options.opacity) ? clamp(options.opacity) : 1;
    if (opacity<=0) return ctx;
    const blur=Number.isFinite(options.blur)?clamp(options.blur,0,4):clamp(Math.max(W,H)*.00031,0,1.25);
    const q=quad.map(([x,y])=>[x*W,y*H]);
    const xs=q.map(p=>p[0]),ys=q.map(p=>p[1]);
    const left=Math.max(0,Math.floor(Math.min(...xs))),right=Math.min(W,Math.ceil(Math.max(...xs)));
    const top=Math.max(0,Math.floor(Math.min(...ys))),bottom=Math.min(H,Math.ceil(Math.max(...ys)));
    const width=right-left;
    if (width<=0 || bottom<=top) return ctx;
    const {w,h,pix,trans}=inkLayer(transparentCanvas,q,blur,options.ink);
    const [a,b,c,d,e,f,g,j,k]=inverse(homography(q));
    const stripe=Math.max(1,Math.floor(1400000/width));
    // 分块读写，限制手机原尺寸图的内存占用。每个目标像素只处理一次。
    for (let y0=top;y0<bottom;y0+=stripe) {
      const y1=Math.min(bottom,y0+stripe);
      const patch=ctx.getImageData(left,y0,width,y1-y0), out=patch.data;
      let touched=false;
      for (let y=y0;y<y1;y++) {
        let u=a*(left+.5)+b*(y+.5)+c;
        let v=d*(left+.5)+e*(y+.5)+f;
        let z=g*(left+.5)+j*(y+.5)+k;
        for (let x=left, i=4*width*(y-y0);x<right;x++,i+=4,u+=a,v+=d,z+=g) {
          const s=u/z,t=v/z;
          if (!(s>=0 && s<1 && t>=0 && t<1)) continue;
          const px=clamp(s*w-.5,0,w-1),py=clamp(t*h-.5,0,h-1);
          const ix=px|0,iy=py|0,fx=px-ix,fy=py-iy;
          const p=4*(iy*w+ix), r=p+(ix<w-1?4:0);
          const row=iy<h-1?w*4:0;
          if (!(pix[p+3]|pix[r+3]|pix[p+row+3]|pix[r+row+3])) continue;
          const aa=(1-fx)*(1-fy),bb=fx*(1-fy),cc=(1-fx)*fy,dd=fx*fy;
          // 先将双线性采样权重乘上透明度，再在浮点线性光下计算墨水吸光量。
          const ap=pix[p+3]*aa/255,ar=pix[r+3]*bb/255,aq=pix[p+row+3]*cc/255,as=pix[r+row+3]*dd/255;
          const alpha=ap+ar+aq+as;
          for (let channel=0;channel<3;channel++) {
            const absorb=trans ? alpha*trans[channel] :
              alpha-(linear[pix[p+channel]]*ap+linear[pix[r+channel]]*ar+
                     linear[pix[p+row+channel]]*aq+linear[pix[r+row+channel]]*as);
            const value=linear[out[i+channel]]*(1-opacity*absorb);
            out[i+channel]=srgb[Math.round(value*65535)];
          }
          touched=true;
        }
      }
      if (touched) ctx.putImageData(patch,left,y0);
    }
    return ctx;
  }
  window.PhotoPaper = {analyze,render,project,valid};
})();
