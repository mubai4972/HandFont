/* 仅对内置的 CFF1 / UPM=1000 个人字体生成副本。变体在原 GID 上替换，
   以维持 GSUB 与 MATH 引用的稳定。新写的汉字放在字形顺序末尾。 */
const fontEdit=(()=>{
  const encode=text=>new TextEncoder().encode(text);
  const be16=n=>[n>>>8&255,n&255],be32=n=>[n>>>24,n>>>16&255,n>>>8&255,n&255];
  const cat=parts=>{
    const result=new Uint8Array(parts.reduce((v,p)=>v+p.length,0));
    let offset=0;for(const item of parts){result.set(item,offset);offset+=item.length;}
    return result;
  };
  const view=bytes=>new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
  function checksum(bytes){
    let v=0;
    for(let i=0;i<bytes.length;i+=4){
      v=(v+((bytes[i]<<24)|(bytes[i+1]<<16)|(bytes[i+2]<<8)|bytes[i+3]))>>>0;
    }
    return v;
  }
  function tables(data){
    const result=new Map(),v=view(data);
    for(let i=0;i<v.getUint16(4);i++){
      const k=12+16*i,t=String.fromCharCode(...data.subarray(k,k+4));
      const offset=v.getUint32(k+8);
      result.set(t,data.slice(offset,offset+v.getUint32(k+12)));
    }
    return result;
  }
  function assemble(t){
    const tags=[...t.keys()].sort(),n=tags.length,p=Math.floor(Math.log2(n)),cap=16*(1<<p);
    const start=12+n*16;
    const bytes=new Uint8Array(start+tags.reduce((l,k)=>l+((t.get(k).length+3)&~3),0));
    bytes.set([...encode('OTTO'),...be16(n),...be16(cap),...be16(p),...be16(n*16-cap)]);
    let pos=start,head=0;
    for(let i=0;i<n;i++){
      const name=tags[i],part=t.get(name);
      if(name==='head'){head=pos;view(part).setUint32(8,0);}
      bytes.set([...encode(name),...be32(checksum(part)),...be32(pos),...be32(part.length)],12+16*i);
      bytes.set(part,pos);pos+=((part.length+3)&~3);
    }
    view(bytes).setUint32(head+8,(0xb1b0afba-checksum(bytes))>>>0);
    return bytes;
  }
  function readIndex(data,pos){
    const count=view(data).getUint16(pos);
    if(!count)return [[],pos+2];
    const n=data[pos+2],base=pos+3+(count+1)*n-1, items=[];
    let prev=0;
    for(let i=0;i<=count;i++){
      let offset=0;
      for(let j=0;j<n;j++)offset=offset*256+data[pos+3+i*n+j];
      if(i)items.push(data.subarray(base+prev,base+offset));
      prev=offset;
    }
    return [items,base+prev];
  }
  function index(items){
    if(!items.length)return new Uint8Array(2);
    const total=items.reduce((sum,item)=>sum+item.length,1),w=total<256?1:total<65536?2:total<16777216?3:4;
    const header=new Uint8Array(3+(items.length+1)*w);
    header.set([...be16(items.length),w]);
    let p=1;
    for(let i=0;i<=items.length;i++){
      header.set(be32(p).slice(4-w),3+i*w);
      if(items[i])p+=items[i].length;
    }
    return cat([header,...items]);
  }
  function int(n){
    n=Math.round(n);
    if(n>=-107&&n<=107)return [139+n];
    if(n>=108&&n<=1131)return [247+((n-108)>>8),(n-108)&255];
    if(n<=-108&&n>=-1131)return [251+((-108-n)>>8),(-108-n)&255];
    return [28,...be16(n)];
  }
  function outlinesToBytes(outline,advance){
    let x=0,y=0,left=1e6;
    const code=int(advance);
    for(const [op,points] of outline){
      if(!points.length)continue;
      for(const pt of points){
        const u=Math.round(pt[0]),v=Math.round(pt[1]);
        code.push(...int(u-x),...int(v-y));x=u;y=v;left=Math.min(left,x);
      }
      code.push(op==='moveTo'?21:op==='curveTo'?8:5);
    }
    code.push(14);
    return [Uint8Array.from(code),[advance,left===1e6?0:left]];
  }
  // 跟随二值笔画的有向边构造外环与内孔。先合并共线段，再简化至约 1.6 字体单位。
  function trace(lines){
    const n=640,canvas=off(n,n),ctx=canvas.getContext('2d',{willReadFrequently:true});
    ctx.scale(n,n);ctx.strokeStyle='#000';handStroke(ctx,lines);
    const a=ctx.getImageData(0,0,n,n).data;
    const dark=(x,y)=>x>=0&&y>=0&&x<n&&y<n&&a[4*(y*n+x)+3]>=128;
    const edges=new Map(),stride=n+1;
    function add(from,to){
      const prev=edges.get(from);
      if(prev)prev.push(to);else edges.set(from,[to]);
    }
    for(let y=0;y<n;y++)for(let x=0;x<n;x++)if(dark(x,y)){
      const k=y*stride+x;
      if(!dark(x,y-1))add(k+1,k);
      if(!dark(x-1,y))add(k,k+stride);
      if(!dark(x,y+1))add(k+stride,k+stride+1);
      if(!dark(x+1,y))add(k+stride+1,k+1);
    }
    const coord=i=>[i%stride*1000/n,880-Math.floor(i/stride)*1000/n];
    const result=[];
    while(edges.size) {
      const start=edges.keys().next().value,points=[coord(start)];
      let cur=start,prev=null;
      do{
        const choices=edges.get(cur);if(!choices)throw Error('有笔画未闭合');
        const end=choices.pop();if(!choices.length)edges.delete(cur);
        const step=end-cur;
        if(step===prev)points.pop();
        points.push(coord(end));cur=end;prev=step;
      }while(cur!==start);
      if(points.length<4)continue;
      const stack=[[0,points.length-1]], keep=new Set([0]);
      while(stack.length){
        const [lo,hi]=stack.pop(),[x0,y0]=points[lo],[x1,y1]=points[hi];
        const u=x1-x0,v=y1-y0,length=u*u+v*v;
        let worst=1.62*1.62,split=-1;
        for(let i=lo+1;i<hi;i++){
          const dx=points[i][0]-x0,dy=points[i][1]-y0;
          const z=length?clip((dx*u+dy*v)/length,0,1):0;
          const d=(dx-z*u)**2+(dy-z*v)**2;
          if(d>worst){worst=d;split=i;}
        }
        if(split>0){keep.add(split);stack.push([lo,split],[split,hi]);}
      }
      if(keep.size>=3)for(const i of [...keep].sort((a,b)=>a-b))result.push([i?'lineTo':'moveTo',[points[i]]]);
    }
    if(!result.length)throw Error('手写内容太小，请在补字格中重写。');
    const out=outlinesToBytes(result,1000);
    if(out[0].length>65000)throw Error('单字笔迹过密，请简化后重试。');
    return out;
  }
  function cmap(gids){
    const list=[...gids.entries()].sort((a,b)=>a[0]-b[0]),groups=[];
    for(const [cp,i] of list){
      const g=groups.at(-1);
      if(g&&cp===g[1]+1&&i===g[2]+cp-g[0])g[1]=cp;
      else groups.push([cp,cp,i]);
    }
    const short=groups.filter(g=>g[0]<65535);short.push([65535,65535,0]);
    const n=short.length, pow=Math.floor(Math.log2(n)),r=2*(1<<pow);
    const fmt4=new Uint8Array(16+8*n),v=view(fmt4);
    if(fmt4.length>65535)throw Error('字库超出本版的字符容量。');
    fmt4.set([0,4,...be16(fmt4.length),0,0,...be16(2*n),...be16(r),...be16(pow),...be16(2*n-r)]);
    for(let j=0;j<n;j++){
      const [l,h,i]=short[j];
      v.setUint16(14+2*j,h);v.setUint16(16+2*n+2*j,l);v.setUint16(16+4*n+2*j,i-l);
    }
    if(list.at(-1)[0]<65535)return cat([[0,0,0,2,0,0,0,3,...be32(20),0,3,0,1,...be32(20)],fmt4]);
    const fmt12=cat([[0,12,0,0,...be32(16+12*groups.length),...be32(0),...be32(groups.length)],
      ...groups.map(([l,h,i])=>[...be32(l),...be32(h),...be32(i)])]);
    return cat([[0,0,0,3,0,0,0,3,...be32(28),0,3,0,1,...be32(28),0,3,0,10,...be32(28+fmt4.length)],fmt4,fmt12]);
  }
  function names(original,fam,full,ps){
    const v=view(original),n=v.getUint16(2),pos=v.getUint16(4);
    const changed={1:fam,3:'HandFont:'+fam,4:full,5:'Version 0.301',6:ps};
    const head=original.slice(0,pos),h=view(head),strings=[];
    let offset=0;
    for(let j=0;j<n;j++){
      const k=6+12*j,id=v.getUint16(k+6),len=v.getUint16(k+8),at=v.getUint16(k+10);
      let bytes=original.subarray(pos+at,pos+at+len);
      if(changed[id]){
        bytes=v.getUint16(k)===1?encode(changed[id]):Uint8Array.from([...changed[id]].flatMap(c=>be16(c.charCodeAt(0))));
      }
      strings.push(bytes);h.setUint16(k+8,bytes.length);h.setUint16(k+10,offset);offset+=bytes.length;
    }
    return cat([head,...strings]);
  }
  function math(table,m){
    const v=view(table),base=v.getUint16(4);
    const offset=i=>base+(i<4?2*i:8+4*(i-4)),get=i=>v.getInt16(offset(i));
    const set=(i,value)=>v.setInt16(offset(i),Math.round(value));
    // 只改实际选中的设置和依赖它的常数。单独调空格不会改写分数取整或上下标缩放。
    const changed=k=>m[k]!==D.params[k];
    const r=changed('rule')?Math.round(1000*m.rule):get(38),ax=get(5),cap=get(7);
    const hn=Math.floor(r/2);
    if(changed('scriptScale')){set(0,m.scriptScale*100);set(1,m.scriptScale*74);}
    if(changed('rule')){
      for(const k of [38,44,47,51])set(k,r);
      for(const k of [26,43,46])set(k,3*r);
      set(27,7*r);set(15,4*r);set(45,r);set(48,r);
    }
    if(changed('numGap')||changed('rule')){
      const n=changed('numGap')?Math.round(m.numGap*1000):Math.floor(m.numGap*1000);
      set(32,ax+hn+Math.floor(.8*n));set(33,ax+hn+n);
      if(changed('numGap')){set(36,n*.5);set(37,n*.7);}
    }
    if(changed('denGap')||changed('rule')){
      const d=changed('denGap')?Math.round(m.denGap*1000):Math.floor(m.denGap*1000);
      set(34,cap-ax+hn+Math.floor(.8*d));set(35,cap-ax+hn+d);
      if(changed('denGap')){set(39,d*.5);set(40,d*.7);}
    }
    if(changed('radicalGap')){const gap=Math.round(m.radicalGap*1000);set(49,gap);set(50,gap*1.15);}
  }

  function build(s){
    const E=D.editing,t=tables(decode64(D.otf)),cff=t.get('CFF ');
    const u=view(t.get('head')),header=view(t.get('hhea')),ng=view(t.get('maxp')).getUint16(4);
    const gids=new Map([...D.supported].map((c,i)=>[c.codePointAt(0),E.gids[i]]));
    const gid=c=>gids.get(c.codePointAt(0)), ids=c=>[gid(c),...(E.alt[c]||[])];
    const oldMetrics=view(t.get('hmtx')),count=header.getUint16(34);
    const metrics=Array.from({length:ng},(_,i)=>[oldMetrics.getUint16(4*Math.min(i,count-1)),
      oldMetrics.getInt16(i<count?4*i+2:4*count+2*(i-count))]);
    const [chars]=readIndex(cff,E.charStrings);
    if(chars.length!==ng||u.getUint16(18)!==1000)throw Error('当前页面的字体资源版本不兼容。');
    const [,a]=readIndex(cff,cff[2]),[,b]=readIndex(cff,a),[strings]=readIndex(cff,b);
    const sids=E.sids.slice();
    const token=checksum(encode(JSON.stringify([s.drawings,s.favorites,s.math]))).toString(16).toUpperCase().padStart(8,'0');
    const fam='HandFontPreview'+token,ps=fam+'-Regular';
    strings[E.family-391]=encode(fam);
    function replace(id,pair) { [chars[id],metrics[id]]=pair; }
    for(const [ch,i] of Object.entries(s.favorites)){
      const all=ids(ch),target=all[i];if(target===undefined)continue;
      for(const id of all)replace(id,[chars[target],metrics[target]]);
    }
    for(const [ch,lines] of Object.entries(s.drawings)){
      let id=gid(ch);
      if(id===undefined){
        if(chars.length>=13500)throw Error('当前补字量超出本版字体上限。');
        const n=ch.codePointAt(0);
        const name=(n>0xffff?'u':'uni')+n.toString(16).toUpperCase().padStart(4,'0');
        id=chars.length;gids.set(n,id);sids.push(391+strings.length);strings.push(encode(name));
      }
      const pair=trace(lines);
      for(const j of ids(ch))replace(j,pair);
    }
    const m=s.math;
    for(const [ch,scale] of [['×',m.timesSize],['⋅',m.cdotSize]]){
      if(scale===1)continue;
      const chosen=s.favorites[ch];
      for(const i of ids(ch)){
        const original=Number.isInteger(chosen)?ids(ch)[chosen]:i;
        const old=metrics[i][0];
        const w=Math.round((old-96)*scale+96);
        const outline=E.outlines[original].map(([op,pts])=>[op,pts.map(([x,y])=>
          [w/2+(x-old/2)*scale,284+(y-284)*scale])]);
        replace(i,outlinesToBytes(outline,w));
      }
    }
    for(const c of [' ','\u00a0'])replace(gid(c),outlinesToBytes([],Math.round(1000*m.space)));
    if(Object.entries(m).some(([key,v])=>D.params[key]!==undefined&&v!==D.params[key]))math(t.get('MATH'),m);
    const hmtx=new Uint8Array(metrics.length*4);
    metrics.forEach(([w,l],i)=>hmtx.set([...be16(w),...be16(l)],4*i));
    header.setUint16(34,metrics.length);
    header.setInt16(12,Math.min(0,...metrics.map(pair=>pair[1])));
    t.set('hmtx',hmtx);
    view(t.get('maxp')).setUint16(4,chars.length);
    t.set('name',names(t.get('name'),fam,fam,ps));
    t.set('cmap',cmap(gids));
    const os=view(t.get('OS/2'));
    os.setUint16(66,Math.min(65535,Math.max(...gids.keys())));
    if([...gids.keys()].some(cp=>cp>65535))os.setUint32(46,os.getUint32(46)|(1<<25));
    u.setUint32(4,Math.round(.301*65536));u.setInt16(36,Math.min(0,u.getInt16(36)));
    const hdr=[1,0,4,4],nam=index([encode(ps)]),str=index(strings),sub=[0,0];
    const bbox=E.bbox.slice();bbox[0]=Math.min(0,bbox[0]);
    const charset=new Uint8Array(1+sids.length*2);
    sids.forEach((sid,i)=>charset.set(be16(sid),1+2*i));
    const programs=index(chars);
    const ptr=pos=>[29,...be32(pos)];
    const top=offset=>index([Uint8Array.from([
      ...int(E.family),2,...int(E.family),3,...int(388),4,...bbox.flatMap(int),5,
      ...ptr(offset),15,...int(0),...ptr(offset+charset.length+programs.length),18,
      ...ptr(offset+charset.length),17])]);
    const start=hdr.length+nam.length+top(0).length+str.length+sub.length;
    t.set('CFF ',cat([hdr,nam,top(start),str,sub,charset,programs]));
    return {bytes:assemble(t),fam};
  }
  return {build};
})();
function fontExport(){
  const n=Object.keys(s.drawings).length, k=Object.keys(s.favorites).length,
        changed=Object.keys(s.math).filter(key=>s.math[key]!==defaults().math[key]&&key!=='operatorSpace');
  const original=()=>{file(new Blob([decode64(D.otf)],{type:'font/otf'}),'HandFontPreview.otf');dismiss();toast('已导出 HandFontPreview.otf');};
  if(!n&&!k&&!changed.length){original();return;}
  modal('下载字体','<p>当前有 '+n+' 个手写补字、'+k+' 个固定写法、'+changed.length+' 项可写入字体的公式与空格设置。</p>'+
    '<button class="outline" data-kind="revision" id="revised">下载我的修订版<span>OTF</span></button>'+
    '<button class="outline" data-kind="original" id="original">下载初始版<span>HandFontPreview.otf</span></button>'+
    '<p>修订版使用独立字体名。固定写法将替换该字的其他变体。排版软件是否采用公式参数取决于它对 OpenType MATH 的支持。</p><p>墨色、加粗、字号、起伏、行距和运算符间距保存在草稿中。</p><p id="fontMsg"></p>');
  $('original').onclick=original;
  $('revised').onclick=async()=>{
    const msg=$('fontMsg'),btn=$('revised');btn.disabled=true;msg.textContent='正在本机生成并复查字体…';
    await new Promise(resolve=>setTimeout(resolve,20));
    try{
      const {bytes,fam}=fontEdit.build(s);
      const face=new FontFace(fam,bytes);
      await face.load();
      file(new Blob([bytes],{type:'font/otf'}),fam+'.otf');
      if(msg.isConnected)dismiss();
      toast('已导出修订版 '+fam+'.otf');
    }catch(e){msg.textContent='修订版未能生成，请保留草稿。'+e.message;btn.disabled=false;}
  };
}
