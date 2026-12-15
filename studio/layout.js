/* 离线渲染器。逻辑像素中断行、分页，预览与导出共用同一个布局。 */
'use strict';
const $=id=>document.getElementById(id), $$=s=>[...document.querySelectorAll(s)];
const D=JSON.parse($('assets').textContent);
$('assets').remove();
const covered=new Set(D.supported), han=new Set(D.han);
const clip=(x,a,b)=>Math.min(b,Math.max(a,x));
const off=(w,h)=>Object.assign(document.createElement('canvas'),{width:Math.max(1,Math.round(w)),height:Math.max(1,Math.round(h))});
const dist=(a,b)=>Math.hypot(a[0]-b[0],a[1]-b[1]);
const chinese=c=>/[\p{Script=Han}\u3000-\u303f\uff00-\uffee“”‘’…—]/u.test(c);
const freal=c=>Object.hasOwn(D.samples,c);
const nomark=c=>/^[\s\u200b-\u200d\ufe00-\ufe0f]+$/u.test(c);
const segmenter=typeof Intl.Segmenter==='function'?new Intl.Segmenter('zh',{granularity:'grapheme'}):null;
const noStart='，。、；：？！）》】”’」…,.!?;:)]}%',
      noEnd='“‘（《【「([{';
function rng(seed) {
  let z=seed>>>0;
  return ()=>{z=(Math.imul(z,1664525)+1013904223)>>>0;return z/4294967296;};
}
const bitmapCache=new WeakMap();
function bitmapOf(strokes){
  if(bitmapCache.has(strokes))return bitmapCache.get(strokes);
  const bitmap=off(160,160),ctx=bitmap.getContext('2d');
  const rgba=ctx.createImageData(160,160);
  const alpha=atob(strokes.mask);
  for(let i=0;i<alpha.length;i++)rgba.data[4*i+3]=alpha.charCodeAt(i);
  ctx.putImageData(rgba,0,0);
  const result={bitmap,colors:new Map()};bitmapCache.set(strokes,result);
  return result;
}
function handStroke(ctx,strokes,weight=1) {
  if(strokes.mask){
    const {bitmap,colors}=bitmapOf(strokes),ink=ctx.strokeStyle;
    if(!colors.has(ink)){
      if(colors.size>4)colors.clear();
      const c=off(160,160),p=c.getContext('2d');p.drawImage(bitmap,0,0);p.globalCompositeOperation='source-in';
      p.fillStyle=ink;p.fillRect(0,0,160,160);colors.set(ink,c);
    }
    const source=colors.get(ink);
    const spread=clip((weight-1)*.017,0,.012);
    if(spread>.0012)for(const [x,y] of [[1,0],[0,1],[-1,0],[0,-1]])ctx.drawImage(source,x*spread,y*spread,1,1);
    ctx.drawImage(source,0,0,1,1);
    return;
  }
  ctx.save();ctx.lineCap='round';ctx.lineJoin='round';
  for(const line of strokes) {
    if (!line.length)continue;
    ctx.beginPath();ctx.moveTo(line[0][0],line[0][1]);
    if (line.length===1)ctx.lineTo(line[0][0]+.0001,line[0][1]);
    for(let k=1;k<line.length;k++){
      const a=line[k-1], b=line[k];
      ctx.quadraticCurveTo(a[0],a[1],(a[0]+b[0])/2,(a[1]+b[1])/2);
    }
    ctx.lineTo(...line.at(-1));
    ctx.lineWidth=.036*weight;ctx.stroke();
  }
  ctx.restore();
}
function getGeom(s) {
  const photo=s.paper==='photo', grid=s.paper==='grid', W=1120, H=798;
  if(photo) {
    const {rows,cols,quad,kind}=s.pic;
    const p=quad.map(([x,y])=>[x*s.image.width,y*s.image.height]);
    const aspect=(dist(p[0],p[1])+dist(p[3],p[2]))/Math.max(1,dist(p[0],p[3])+dist(p[1],p[2]));
    const width=1380, height=clip(width/aspect,110,5600);
    const step=height/rows, cell=width/cols;
    const size=Math.min(cell*.962, step*(kind==='grid'?.704:.80))*s.size/37;
    return {photo,grid:kind==='grid',W:width,H:height,cols,rows,step,cell,size:Math.min(size,step*(kind==='grid'?.783:.944),cell*1.005),
      content:width,top:0,left:0,tonal:kind==='grid'?.45:.50};
  }
  let width=W-144, size=s.size, step=size*s.leading, rows=Math.max(2,Math.floor((H-74)/step));
  let cols=Math.floor(width/(size*1.23));
  const cell=width/cols;
  if(grid) {
    step=Math.max(cell,step*.865);
    rows=Math.max(2,Math.floor((H-80)/step));
  }
  const top=(H-rows*step)/2;
  return {photo,grid,W,H,cols,rows,step,cell,size,content:width,top,left:(W-width)/2,tonal:.5};
}
function layoutDoc(s) {
  const g=getGeom(s), {grid,photo,content,rows,cell,step}=g, normal=g.size;
  const random=rng(s.seed);
  const warnings=new Set(), seen=new Set(), real=new Set(), gen=new Set(), other=new Set();
  const meas=off(8,8).getContext('2d');
  meas.font='256px HandFontPreview,"Segoe UI Symbol","Microsoft YaHei",sans-serif';
  const occurrences=Object.create(null), widths=new Map(), cache=new Map();
  const ranges=[[]];let y=0, formulaCount=0;
  function record(str,math=false) {
    for (const c of str) {
      if(nomark(c))continue;
      seen.add(c);
      if(!math&&s.drawings[c]||freal(c))real.add(c);
      else if(covered.has(c))gen.add(c);
      else other.add(c);
    }
  }
  function warn(msg){if(warnings.size<8)warnings.add(msg);}
  function glyph(ch,size) {
    if([...ch].length>1) {seen.add(ch);other.add(ch);}
    else record(ch);
    const data=s.drawings[ch], chosen=s.favorites[ch];
    let choices=[ch,...(D.alt[ch]||'')], glyph=ch;
    let run=occurrences[ch]||0;
    if(chosen!==undefined)glyph=choices[chosen]||ch;
    else if(choices.length>1 && s.jitter>0) {
      const first=s.seed===82?0:(s.seed+ch.codePointAt(0))%choices.length;
      glyph=choices[(first+run)%choices.length];
      occurrences[ch]=run+1;
    }
    if(!widths.has(glyph))widths.set(glyph,meas.measureText(glyph).width/256);
    let cjk=chinese(ch)||!!data;
    let width=ch===' '?size*s.math.space:(cjk?size:widths.get(glyph)*size);
    if(cjk&&!grid&&'，。：；！、？'.includes(ch))width*=.70;
    if(cjk&&!grid)width*=1.017;
    const jitter=s.jitter/100, amp=nomark(ch)?0:jitter;
    let move=(random()-.5)*.09*amp;
    let lift=(random()-.5)*.173*amp;
    let tilt=(random()-.5)*.131*amp;
    const ratio=1+(random()-.5)*.14*amp;
    if(!grid)width+=size*.043*(random()-.43)*amp;
    let adv=grid&&cjk?cell:width;
    return {ch,glyph,data,size,cjk,move,lift,tilt,ratio,width:adv,asc:size*.865,desc:size*.146};
  }
  function formula(tex,size,display) {
    formulaCount++;
    const key=String(size)+'/'+display+'/'+tex;
    let box=cache.get(key);
    if(!box) {
      box=InkMath.layout(tex,size,{...s.math,display});
      cache.set(key,box);
    }
    box.warnings.forEach(warn);
    record(box.chars,true);
    const h=Math.max(box.ascent+box.descent,1);
    const targetH=grid&&!display?Math.min(normal*1.08,step*(photo?.77:.90)):g.rows*step*.90;
    const k=Math.min(1,content*.963/Math.max(1,box.width),targetH/h);
    if(k<(grid&&!display?.46:.82))warn('较长或较高的公式已缩小以适应纸面。');
    const margin=display?0:Math.min(.115*size,Math.max(0,(content-box.width*k)/2));
    const w=box.width*k+2*margin;
    const adjust=grid&&!display?((box.ascent-box.descent)*k/2-size*.38):0;
    return {box,dx:margin,dy:adjust,k,width:w,asc:box.ascent*k-adjust,desc:box.descent*k+adjust,size,display};
  }
  function flush(items,style) {
    const width=items.reduce((a,b)=>a+b.width,0);
    const hasText=items.some(t=>t.glyph), centered=style===1||style===3;
    let asc=0,desc=0;
    for(const it of items){
      asc=Math.max(asc,it.asc);desc=Math.max(desc,it.desc);
    }
    if(hasText) {
      const center=(items.find(t=>t.glyph)?.size||normal)*.38;
      const half=Math.max(asc-center,desc+center);asc=half+center;desc=half-center;
    }
    let units=Math.max(1,Math.ceil((asc+desc+normal*(photo?.042:.18))/step-.02));
    if(grid&&style!==3)units=1;
    if(photo&&hasText&&!items.some(i=>i.box)&&asc+desc<step*1.13)units=1;
    units=Math.min(rows,units);
    if(y+units>rows){ranges.push([]);y=0;}
    const extra=photo&&units===1?(g.tonal-.5)*step:0;
    const centerY=g.top+(y+units*.5)*step+extra;
    const shrink=Math.min(1,content/Math.max(1,width),
       (units*step-Math.abs(extra)*2-step*.02)/Math.max(1,asc+desc));
    // 横向网格和纵向缩放解耦。对每个线性行的每个占位保持同样的格距。
    const k=grid&&style!==3?1:shrink;
    if(k!==shrink) {
      for(const item of items)item.drawScale=shrink;
    }
    let left=g.left+(centered?(content-width*k)/2:0);
    if(grid&&style===1)left=g.left+Math.floor((content-width)/(2*cell)+.00001)*cell;
    ranges.at(-1).push({items,style,left,width,base:centerY+shrink*(asc-desc)/2,units,k,track:y});
    y+=units;
  }
  function paragraph(str,style) {
    let size=normal*(style===1?(grid||photo?1.035:1.265):style===2&&!grid&&!photo?1.065:1);
    if(style===3){flush([formula(str,normal*(photo?.94:1.09),true)],3);return;}
    const items=[];
    const clusters=segmenter&&/[\u0300-\u036f\u200d\ufe0f\u{1f1e6}-\u{1faff}]/u.test(str)?segmenter.segment(str):null;
    for(let i=0;i<str.length;) {
      if(str[i]==='\\'&&str[i+1]==='$'&&escaped(i+1,str)){items.push(glyph('$',size));i+=2;continue;}
      if(str[i]==='$'){
        let end=i+1;
        while(end<str.length&&(str[end]!=='$'||escaped(end,str)))end++;
        if(end<str.length&&end>i+1){items.push(formula(str.slice(i+1,end),size,false));i=end+1;continue;}
        warn('公式分隔符未配对，保留了原文。');
      }
      const ch=clusters?.containing(i)?.segment||String.fromCodePoint(str.codePointAt(i));
      if(!/^[\u200b-\u200d\ufe00-\ufe0f]+$/u.test(ch))items.push(glyph(ch,size));
      i+=ch.length;
    }
    if(items.length===0){flush([],style);return;}
    if(grid) {
      // 将相邻西文、行内公式视为一段。两侧留白平分剩余空间，下一汉字从格线起笔。
      for(let a=0;a<items.length;){
        if(items[a].cjk){a++;continue;}
        let b=a, w=0;
        while(b<items.length&&!items[b].cjk&&(b===a||w+items[b].width<=content+.0001))w+=items[b++].width;
        const snapped=Math.max(cell,Math.ceil(w/cell-.00001)*cell);
        const pad=Math.max(0,(snapped-w)/2);
        items[a].inset=pad;
        items[a].width+=pad;items[b-1].width+=pad;
        for(let i=a;i<b;i++)items[i].group=a;
        a=b;
      }
    }
    let start=0;
    while(start<items.length) {
      let w=0, to=start;
      while(to<items.length && (to===start||w+items[to].width<=content+.001)){
        w+=items[to++].width;
      }
      if(to<items.length) {
        const word=x=>x&&x.ch&&/^[A-Za-z0-9]$/.test(x.ch);
        if(grid&&items[to].group!==undefined&&items[to].group>start)to=items[to].group;
        if(!grid&&word(items[to])&&word(items[to-1])) {
          let back=to-1;
          while(back>start&&word(items[back-1]))back--;
          if(back>start&&to-back<16)to=back;
        }
        while(to>start+1&&((items[to].ch&&noStart.includes(items[to].ch))||
              (items[to-1].ch&&noEnd.includes(items[to-1].ch)))){
          let back=grid?(items[to-1].group??to-1):to-1;
          if(back<=start)break;
          to=back;
        }
      }
      flush(items.slice(start,to),style);
      start=to;if(!grid)while(items[start]?.ch===' ')start++;
    }
  }
  let raw=s.text.replace(/\r/g,'').replace(/\t/g,'    ');
  // 从左向右区分行内公式与独立公式，避免把相邻的 $a$$b$ 当作独立公式。
  const single=line=>{
    const head=line.match(/^(#{1,2})\s+/);
    paragraph(head?line.slice(head[0].length):line,head?head[1].length:0);
  };
  let cursor=0,begin=0;
  const escaped=(pos,line=raw)=>{
    let count=0;while(pos>0&&line[--pos]==='\\')count++;
    return count%2===1;
  };
  while(cursor<raw.length) {
    if(raw[cursor]==='\n'){single(raw.slice(begin,cursor));begin=++cursor;continue;}
    if(raw[cursor]!=='$'||escaped(cursor)){cursor++;continue;}
    if(raw[cursor+1]!=='$'){
      let end=cursor+1;
      while(end<raw.length&&raw[end]!=='\n'&&(raw[end]!=='$'||escaped(end)))end++;
      cursor=end+(raw[end]==='$'?1:0);
      continue;
    }
    let end=cursor+2;
    while(end<raw.length&&(raw[end]!=='$'||raw[end+1]!=='$'||escaped(end)))end++;
    if(end>=raw.length){cursor+=2;continue;}
    if(begin<cursor)single(raw.slice(begin,cursor));
    paragraph(raw.slice(cursor+2,end).trim(),3);
    cursor=end+2;
    if(raw[cursor]==='\n')cursor++;
    begin=cursor;
  }
  if(begin<raw.length)single(raw.slice(begin));
  if(!ranges[0].length)flush([],0);
  while(ranges.length>1&&ranges.at(-1).every(line=>line.items.every(it=>it.ch&&nomark(it.ch))))ranges.pop();
  if(other.size)warn('字体未收录 '+Array.from(other).slice(0,12).join(' ')+'，已尝试使用本机字体。');
  return {g,pages:ranges,warnings:[...warnings],chars:[...seen],real:[...real],gen:[...gen],other:[...other],formulaCount};
}
function renderInk(doc,s,index,tint=false,scale=2) {
  const g=doc.g, canvas=off(g.W*scale,g.H*scale), ctx=canvas.getContext('2d');
  ctx.scale(scale,scale);
  const hues=c=>freal(c)?'#15645f':covered.has(c)?'#ad5425':'#af2940';
  if(tint)ctx.handFontColor=hues;
  ctx.textAlign='left';ctx.textBaseline='alphabetic';
  ctx.lineCap='round';ctx.lineJoin='round';
  for(const row of doc.pages[index]) {
    ctx.save();
    ctx.translate(row.left,row.base);ctx.scale(row.k,row.k);
    let x=0;
    for(const it of row.items){
      ctx.save();
      const slot=it.drawScale||1;
      ctx.translate(x+it.width*(1-slot)*.5+(it.inset||0)*slot,0);
      ctx.scale(slot,slot);
      if(it.box) {
        ctx.translate(it.dx,it.dy);ctx.scale(it.k,it.k);
        it.box.draw(ctx,0,0,tint?'#596861':s.ink);
      } else if(!nomark(it.ch)) {
        const dim=it.size, col=tint?(it.data?'#15645f':hues(it.ch)):s.ink;
        ctx.fillStyle=ctx.strokeStyle=col;
        const delta=it.cjk&&g.grid?(it.width-dim)/2:0;
        ctx.translate(delta+dim*(.5+it.move),dim*(-.38+it.lift));
        ctx.rotate(it.tilt);ctx.scale(it.ratio,it.ratio);
        ctx.translate(-.5*dim,.38*dim);
        if(it.data) {
          ctx.translate(0,-dim*.88);ctx.scale(dim,dim);
          handStroke(ctx,it.data,1+s.weight*.018);
        } else {
          ctx.font='256px HandFontPreview,"Segoe UI Symbol","Microsoft YaHei",sans-serif';
          ctx.scale(dim/256,dim/256);
          const extra=s.weight*.00064+(row.style===1?.004:row.style===2?.002:0);
          ctx.fillText(it.glyph,0,0);
          if(extra>0){ctx.lineWidth=256*extra;ctx.strokeText(it.glyph,0,0);}
        }
      }
      ctx.restore();x+=it.width;
    }
    ctx.restore();
  }
  return canvas;
}
let texture;
function background(ctx,g,s) {
  const w=g.W,h=g.H;
  if(s.paper==='plain'){ctx.fillStyle='#fff';ctx.fillRect(0,0,w,h);return;}
  const grad=ctx.createLinearGradient(0,0,w,h);
  grad.addColorStop(0,'#fffef8');grad.addColorStop(.55,'#fcfaf2');grad.addColorStop(1,'#faf7ec');
  ctx.fillStyle=grad;ctx.fillRect(0,0,w,h);
  if(!texture){
    texture=off(201,211);const c=texture.getContext('2d'), a=c.createImageData(201,211),r=rng(4801);
    for(let i=0;i<a.data.length;i+=4){a.data[i]=100;a.data[i+1]=85;a.data[i+2]=62;a.data[i+3]=r()*8;}
    c.putImageData(a,0,0);
  }
  ctx.fillStyle=ctx.createPattern(texture,'repeat');ctx.fillRect(0,0,w,h);
  ctx.lineWidth=1.08;
  const line=(x,y,X,Y)=>{ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(X,Y);ctx.stroke();};
  if(g.grid){
    ctx.strokeStyle='#8cbbaeab';
    for(let j=0;j<g.rows;j++) {
      const y=g.top+j*g.step+(g.step-g.cell)*.5;
      line(g.left,y,w-g.left,y);
      if(g.step>g.cell+.01||j===g.rows-1)line(g.left,y+g.cell,w-g.left,y+g.cell);
      for(let i=0;i<=g.cols;i++)line(g.left+i*g.cell,y,g.left+i*g.cell,y+g.cell);
    }
  } else {
    ctx.strokeStyle='#8fadb885';
    for(let j=0;j<g.rows;j++){
      const y=g.top+(j+.86)*g.step;
      line(24,y,w-24,y);
    }
    ctx.strokeStyle='#cf8c7c94';ctx.lineWidth=1.15;
    line(54,0,54,h);
  }
}
function renderSheet(canvas,doc,s,index,{tint=false,transparent=false,scale=2,full=false}={}) {
  const g=doc.g;
  const layer=renderInk(doc,s,index,tint,Math.min(scale,Math.sqrt(12500000/(g.W*g.H))));
  if(g.photo&&!transparent) {
    const k=Math.min(1,Math.sqrt((full?18000000:4000000)/(s.image.width*s.image.height)),(full?6500:2600)/Math.max(s.image.width,s.image.height));
    canvas.width=Math.round(s.image.width*k);canvas.height=Math.round(s.image.height*k);
    PhotoPaper.render(canvas.getContext('2d'),s.image,layer,s.pic.quad,{opacity:.994});
  } else {
    canvas.width=layer.width;canvas.height=layer.height;
    const ctx=canvas.getContext('2d');
    if(!transparent){
      ctx.save();ctx.scale(scale,scale);background(ctx,g,s);ctx.restore();ctx.globalCompositeOperation='multiply';
    }
    ctx.drawImage(layer,0,0);
  }
  return canvas;
}
