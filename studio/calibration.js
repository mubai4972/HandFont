/* 试写台的五种单次测量。坐标单位为 em，y 向下，每笔是一组 [x,y]。
 * 测量笔迹形状和间距，不识别文字。输入按几何位置分组，笔顺不限。
 */
(() => {
  'use strict';
  const error = message => ({ok:false, values:{}, message});
  const bounds = {
    radicalGap:[.025,.30], timesSize:[.5,2], cdotSize:[.5,2],
    space:[.12,.95], rule:[.016,.085], numGap:[.025,.28], denGap:[.025,.28]
  };
  function result(values,message) {
    let clipped=false;
    for (const [key, v] of Object.entries(values)) {
      const [min,max]=bounds[key];
      if (!Number.isFinite(v) || v<=0) return error('没能量出间隙，请把各部分分开写。');
      const value=Math.min(max,Math.max(min,v));
      clipped ||= Math.abs(value-v)>.0001;
      values[key]=Math.round(value*10000)/10000;
    }
    return {ok:true,values,message:message+(clipped?' 数值已限制到滑杆范围内。':'')};
  }

  const dist=(a,b)=>Math.hypot(b[0]-a[0],b[1]-a[1]);
  // 沿笔迹等距取样，减小鼠标停顿和输入设备采样率对拟合的影响。单击仍保留为一个点。
  function resample(line) {
    const output=[line[0]];
    const step=.006;
    let offset=step;
    for(let i=1;i<line.length;i++){
      const a=line[i-1], b=line[i], len=dist(a,b);
      for(;offset<len;offset+=step) {
        output.push([a[0]+(b[0]-a[0])*offset/len, a[1]+(b[1]-a[1])*offset/len]);
      }
      // 保留真实拐点，尤其是直径只有几像素的点乘号。
      if (i+1<line.length && dist(b,output[output.length-1])>.0025) output.push(b);
      offset-=len;
    }
    const end=line[line.length-1];
    if (dist(end,output[output.length-1])>1e-6) output.push(end);
    return output;
  }

  function box(points,r) {
    let l=Infinity,t=Infinity,b=-Infinity,right=-Infinity;
    for(const [x,y] of points){
      l=Math.min(l,x-r);right=Math.max(right,x+r);
      t=Math.min(t,y-r);b=Math.max(b,y+r);
    }
    return {l,r:right,t,b,w:right-l,h:b-t,x:(l+right)/2,y:(t+b)/2,points};
  }
  const letter=s=>s.h>=.16 && s.h<=1.22 && s.w>=.075 && s.w/s.h<2.15;
  function cross(s) {
    // 检查两条交叉斜笔的四个端点区域和交汇区，排除单斜线、加号与圆圈。
    let arms=0,join=false;
    for(const [x,y] of s.points) {
      const u=(x-s.x)/s.w,v=(y-s.y)/s.h;
      if(Math.abs(u)>.185 && Math.abs(v)>.185) arms |= 1<<((u>0?2:0)+(v>0?1:0));
      if(Math.hypot(u,v)<.22) join=true;
    }
    return arms===15 && join && s.w/s.h>.34 && s.w/s.h<2.1;
  }
  function groups(lines,r) {
    const sorted=lines.map(p=>box(p,r)).sort((a,b)=>a.l-b.l);
    const out=[];
    for(const item of sorted) {
      const prev=out[out.length-1];
      if(prev && item.l<=prev.r+.006) out[out.length-1]=box(prev.points.concat(item.points),r);
      else out.push(item);
    }
    return out;
  }
  function inline(kind,lines,r) {
    const parts=groups(lines,r);
    if(kind==='space'){
      if(parts.length!==4 || !parts.every(letter))
        return error('请逐个写出 a、b、c、d，字母之间抬笔，留出小缝。');
      const [a,b,c,d]=parts;
      const ordinary=((b.l-a.r)+(d.l-c.r))/2;
      const gap=c.l-b.r;
      if(gap<Math.max(b.l-a.r,d.l-c.r)*1.25 || gap-ordinary<.062)
        return error('请在 b 和 c 之间留出明显的词间空格。');
      if (gap-ordinary>1.16 || Math.max(...parts.map(s=>s.b))-Math.min(...parts.map(s=>s.b))>.38)
        return error('请把 ab cd 写在同一行，两个词稍微靠近些。');
      // 字形自带左右留白。空格宽度是词间间距中超出普通字间距的部分。
      return result({space:gap-ordinary},'已扣除两个词内部的平均字母间距。');
    }
    const [a,s,b]=parts;
    if(parts.length!==3 || !letter(a) || !letter(b) || Math.abs(a.b-b.b)>.35)
      return error('请把 a、'+(kind==='times'?'×':'点乘号')+' 和 b 分开写在同一行。');
    // 同一次试写中用两侧字母恢复字号，使整行放大或缩小时测得的倍数稳定。
    const scale=(a.h+b.h)/(.46+.68);
    if(s.y<Math.min(a.t,b.t)-.03 || s.y>Math.max(a.b,b.b)-.02)
      return error('请把运算符写在两个字母中间，离开基线。');
    if(kind==='times'){
      const timesSize=s.h/(scale*.38);
      if(!cross(s) || timesSize<.34 || timesSize>2.6)
        return error('请在 a 和 b 之间写两条相交的斜笔，形成 ×。');
      return result({timesSize},'已按两侧字母的高度换算乘号大小。');
    }
    const cdotSize=s.h/(scale*.076);
    if(cdotSize>2.6 || s.w/s.h>2.35 || s.h/s.w>2.35)
      return error('请把点乘号写成一个小圆点，可轻点一下或小幅描粗。');
    return result({cdotSize},'已按两侧字母的高度换算点乘号大小。');
  }

  // 拟合横线方向，然后在垂直于该线的方向量取笔画与可见间隙。
  function lineFit(points) {
    if(points.length<2) return null;
    let xx=0,xy=0,x=0,y=0;
    const n=points.length;
    for(const [u,v] of points){x+=u;y+=v;xx+=u*u;xy+=u*v;}
    if(n*xx-x*x<1e-7) return null;
    const slope=(n*xy-x*y)/(n*xx-x*x);
    if(Math.abs(slope)>.32) return null;
    const center=(y-slope*x)/n, length=Math.hypot(1,slope);
    const rotate=([u,v])=>[(u+slope*(v-center))/length,(v-center-slope*u)/length];
    const b=box(points.map(rotate),0);
    if(b.w<.25 || b.h>Math.min(.105,b.w*.15)) return null;
    return {...b,rotate};
  }
  function fraction(lines,r) {
    const ref=lines.map(lineFit).filter(Boolean).sort((a,b)=>b.w-a.w)[0];
    if(!ref) return error('请单独画一条较平直的分数线，略宽于上下字母。');
    const upper=[],lower=[],rules=[];
    for(const line of lines) {
      const p=line.map(ref.rotate),b=box(p,r);
      if (b.w>.48*ref.w && Math.abs(b.y)<.056 && b.h<.12+2*r) rules.push(p);
      else if (b.b<0) upper.push(...p);
      else if (b.t>0) lower.push(...p);
      else return error('字母碰到了分数线，请在分子和分母旁各留一条缝。');
    }
    if(!upper.length || !lower.length || !rules.length)
      return error('请把 a 写在横线上方，b 写在下方，三部分都要写全。');
    const a=box(upper,r),b=box(lower,r);
    if(![a,b].every(s=>letter(s) && s.l>ref.l-.08 && s.r<ref.r+.08))
      return error('请把 a 和 b 对齐在分数线中间，横线要覆盖字母。');
    // 在横线中段按小区间测上下缘，再取厚度中位数。重复描线按可见笔宽计入。
    const bins=Array.from({length:31},()=>[]);
    for(const p of rules) for(const [x,y] of p) {
      const k=Math.floor((x-ref.l)/ref.w*bins.length);
      if(k>=0 && k<bins.length) bins[k].push(y);
    }
    const edges=bins.map(ys=>[Math.min(...ys)-r,Math.max(...ys)+r]);
    const widths=edges.slice(3,-3).map(([lo,hi])=>hi-lo).sort((x,y)=>x-y);
    const rule=widths[widths.length>>1];
    function gap(s,above) {
      let value=Infinity;
      for(const [x,y] of s.points) {
        const k=Math.max(0,Math.min(bins.length-1,Math.floor((x-ref.l)/ref.w*bins.length)));
        const [top,bottom]=edges[k];
        value=Math.min(value,(above ? top-y : y-bottom)-r);
      }
      return value;
    }
    const numGap=gap(a,true),denGap=gap(b,false);
    if(Math.min(numGap,denGap)<.012 || Math.max(numGap,denGap)>.39 || rule>.108)
      return error('上下留白过小或过大，请写成紧凑的分式，避免字母碰线。');
    return result({rule,numGap,denGap},'已测量分数线中段笔宽和上下两侧的可见间隙。');
  }

  // 在每笔的两端找近水平的长段。根号可连写，也可先画勾再补横线。
  function roof(lines) {
    let best=null;
    for(const [index,line] of lines.entries()){
      for(const points of [line,line.slice().reverse()]) {
        // 由横线右端向左回溯，以局部方向变化区分根号的长斜笔与横线。
        const flat=i=>{
          const dx=points[i][0]-points[i+12][0],dy=points[i][1]-points[i+12][1];
          return dx>.023 && Math.abs(dy)<dx*.76;
        };
        // 允许横线末尾有短促的收笔。
        let start=0;
        while(start+12<points.length && start<22 && !flat(start)) start++;
        let i=start;
        while(i+12<points.length && flat(i)) i++;
        if(i-start<20) continue;
        let end=Math.min(points.length-1,i+11);
        while(end>i && Math.abs(points[end][1]-points[end-1][1])>.0035) end--;
        const fit=lineFit(points.slice(start,end+1));
        if(fit && (!best || fit.w>best.w))
          best={...fit,index,tail:points.slice(end)};
      }
    }
    return best;
  }
  function radical(lines,r) {
    const bar=roof(lines);
    if(!bar) return error('根号上方需要一条完整横线，请从左勾向右画过 x。');
    const hook=bar.tail.length>1 ? bar.tail.map(bar.rotate) : [],body=[];
    for(const [i,line] of lines.entries()) {
      if(i===bar.index) continue;
      const p=line.map(bar.rotate),s=box(p,r);
      if(s.x<bar.l+.01 && s.r<bar.l+.17) hook.push(...p);
      else body.push(...p);
    }
    const tick=box(hook,r),x=box(body,r);
    if(!body.length || !letter(x) || !cross(x))
      return error('请在根号横线下方另写一个完整的 x，斜笔要交叉。');
    const linked=hook.some(([u,v])=>Math.hypot(u-bar.l,v)<.14);
    if(!linked || tick.w<.14 || tick.b<x.y || tick.l>bar.l-.09 || tick.t>.12 || tick.r<bar.l-.12)
      return error('请先写出根号左侧的勾，再向右画横线。');
    if(x.l<bar.l-.065 || x.r>bar.r+.07)
      return error('根号横线应盖住整个 x，请把横线向右延长。');
    // 只取 x 正上方的真实横线下缘，排除与左侧斜笔的圆角连接。
    const edge=bar.points.filter(([u])=>u>=x.l && u<=x.r);
    if(!edge.length) return error('请把 x 写在横线正下方。');
    const gap=x.t-box(edge,r).b;
    if(gap<.012 || gap>.40) return error('请在 x 与根号横线之间留下清楚的小缝。');
    return result({radicalGap:gap},'已测量根号横线下缘与 x 上缘的距离。');
  }

  function measure(kind,lines,weight=1) {
    if(!['times','dot','root','space','frac'].includes(kind)) return error('请选择要测量的写法。');
    if(!Array.isArray(lines) || !lines.length) return error('请先在试写区写下示例。');
    if(!Number.isFinite(weight) || weight<=0 || weight>4) return error('请检查笔宽。');
    const strokes=[];
    for(const line of lines) {
      if(!Array.isArray(line) || line.some(p=>!Array.isArray(p) || !Number.isFinite(p[0]) ||
          !Number.isFinite(p[1]) || p[0]<0 || p[1]<0 || p[0]>3.4 || p[1]>1.6))
        return error('笔迹超出试写区域，请在框内重新书写。');
      if(line.length) strokes.push(resample(line));
    }
    if(!strokes.length) return error('请先在试写区写下示例。');
    const r=.018*weight;
    if(kind==='frac') return fraction(strokes,r);
    if(kind==='root') return radical(strokes,r);
    return inline(kind,strokes,r);
  }
  window.InkCal={measure};
})();
