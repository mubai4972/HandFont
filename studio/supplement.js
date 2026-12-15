/* A4 手写补字纸。坐标原点在左上，模板每毫米 10 像素。
 * quad 的四点是黑色定位圆心，按纸面左上、右上、右下、左下排序，归一化到照片尺寸。
 */
(() => {
  'use strict';
  const W=2100, H=2970, SIDE=160;
  const centers=[[120,120],[1980,120],[1980,2850],[120,2850]];
  const strips=[[912,120],[228,2850]];
  const clamp=(x,a=0,b=1)=>Math.max(a,Math.min(b,x));
  const canvas=(w,h)=>{
    const c=document.createElement('canvas');
    c.width=w; c.height=h;
    return c;
  };
  const normalize=chars=>[...new Set(Array.from(String(chars??'')).filter(c=>/\p{Unified_Ideograph}/u.test(c)))].slice(0,80).join('');
  // 48 位内容指纹随文字和顺序变化。用于发现错页和错序，不作为安全签名。
  function batch(chars) {
    let a=0x811c9dc5,b=0x9e3779b9;
    for(const c of 'BJ-01/'+normalize(chars)){
      const code=c.codePointAt(0);
      a=Math.imul(a^code,0x01000193);
      b=Math.imul((b^code) + (a>>>13),0x85ebca6b);
    }
    const hex=n=>n.toString(16).padStart(4,'0').toUpperCase();
    return [a>>>16,a&65535,((b>>>16)^b)&65535].map(hex).join('-');
  }
  function bits(chars) {
    return [...batch(chars).replaceAll('-','')].flatMap(c=>[8,4,2,1].map(n=>!!(parseInt(c,16)&n)));
  }
  const slot=i=>({x:147+232*(i%8),y:389+241*Math.floor(i/8),size:182});

  function template(chars) {
    const text=Array.from(normalize(chars)), code=bits(chars);
    const sheet=canvas(W,H), ctx=sheet.getContext('2d');
    const sans='"Microsoft YaHei UI","PingFang SC","Noto Sans CJK SC",sans-serif';
    const dark='#243337', accent='#245654';
    function label(value,x,y,px,ink=dark,weight=400,align='left',family=sans) {
      ctx.fillStyle=ink;
      ctx.font=weight+' '+px+'px '+family;
      ctx.textAlign=align;ctx.textBaseline='middle';
      ctx.fillText(value,x,y);
    }
    function rule(y) {
      ctx.fillStyle='#ccd6d5'; ctx.fillRect(120,y,1860,2);
    }
    ctx.fillStyle='#ffffff';ctx.fillRect(0,0,W,H);
    for(const [x,y] of centers){
      for(const [r,color] of [[48,'#101010'],[32,'white'],[17,'#101010']]){
        ctx.beginPath();ctx.arc(x,y,r,0,Math.PI*2);ctx.fillStyle=color;ctx.fill();
      }
    }
    // 每个码位上下互补，按明暗差校验，适应暗角和光照变化。上下两份互为备份。
    ctx.fillStyle='#161616';
    for(const [x,y] of strips) code.forEach((on,i)=>ctx.fillRect(x+i*20,y+(on?-28:0),20,28));
    label('笔迹 · 手写补字纸',218,120,61,accent,650);
    label('请用黑色或蓝黑色笔，按上方提示一格一字，写在框内。跳过的字留空。',120,219,30,dark,500);
    label('拍照时将纸铺平，保留四个定位圆和两条黑白码。扫描时使用相同的字序。',120,268,27,'#5c6c6d');
    label('批次  '+batch(chars),1980,218,31,accent,600,'right');
    label('A4   /   8 × 10     ·     本页 '+text.length+' 字',1980,267,26,'#5c6c6d',500,'right');
    rule(310);
    for(let i=0;i<80;i++){
      const {x,y,size:z}=slot(i), ch=text[i];
      if(ch) {
        label(String(i+1).padStart(2,'0'),x+1,y-30,21,'#99a1a3',400,'left','Arial,sans-serif');
        label(ch,x+z/2,y-30,41,'#788689',500,'center');
      } else label('—',x+z/2,y-29,24,'#d2d6d6',400,'center');
      ctx.strokeStyle=ch?'#edaaa9':'#eadcdc';ctx.lineWidth=2.2;
      ctx.strokeRect(x,y,z,z);
      ctx.beginPath();
      ctx.moveTo(x+z/2,y);ctx.lineTo(x+z/2,y+z);
      ctx.moveTo(x,y+z/2);ctx.lineTo(x+z,y+z/2);
      ctx.setLineDash([9,8]);ctx.lineWidth=1.6;
      ctx.strokeStyle=ch?'#f6d0ce':'#f2eaea';ctx.stroke();ctx.setLineDash([]);
    }
    rule(2789);
    label('按提示字序扫描     /     '+batch(chars),1876,2850,27,'#5c6c6d',500,'right');
    return sheet;
  }

  function raster(image,limit) {
    const w=image.naturalWidth||image.width, h=image.naturalHeight||image.height;
    if(!(w>0 && h>0)) throw new Error('请先载入补字纸照片。');
    const scale=Math.min(1,limit/Math.max(w,h));
    const width=Math.max(1,Math.round(w*scale)),height=Math.max(1,Math.round(h*scale));
    const ctx=canvas(width,height).getContext('2d',{willReadFrequently:true});
    ctx.fillStyle='#fff';ctx.fillRect(0,0,width,height);
    ctx.imageSmoothingQuality='high';ctx.drawImage(image,0,0,width,height);
    const pixels=ctx.getImageData(0,0,width,height).data;
    const red=new Uint8Array(width*height);
    for(let i=0;i<red.length;i++) red[i]=pixels[4*i];
    return {width,height,red};
  }

  // 局部均值做阈值，在同一张阴影照片的亮侧和暗侧分别找圆环。
  function markers({width:w,height:h,red}) {
    const stride=w+1, integral=new Float64Array(stride*(h+1));
    for(let y=0;y<h;y++){
      let row=0;
      for(let x=0;x<w;x++){
        row+=red[y*w+x];
        integral[(y+1)*stride+x+1]=integral[y*stride+x+1]+row;
      }
    }
    const rad=Math.max(6,Math.round(Math.max(w,h)*.015));
    const mask=new Uint8Array(w*h);
    for(let y=0;y<h;y++){
      const top=Math.max(0,y-rad), bottom=Math.min(h,y+rad+1);
      for(let x=0;x<w;x++){
        const p=y*w+x;
        if(red[p]>172) continue;
        const left=Math.max(0,x-rad),right=Math.min(w,x+rad+1);
        const sum=integral[bottom*stride+right]-integral[bottom*stride+left]
                 -integral[top*stride+right]+integral[top*stride+left];
        mask[p]=red[p]+5 < .67*sum/((right-left)*(bottom-top));
      }
    }
    const maxSpan=Math.max(w,h)*.065, minSpan=Math.max(8,Math.max(w,h)*.009);
    const candidates=[],queue=new Int32Array(w*h);
    for(let i=0;i<mask.length;i++) {
      if(!mask[i]) continue;
      let l=w,t=h,r=0,b=0,n=1;
      queue[0]=i;mask[i]=0;
      for(let j=0;j<n;j++) {
        const p=queue[j],x=p%w,y=(p/w)|0;
        if(x<l)l=x;if(x>r)r=x;if(y<t)t=y;if(y>b)b=y;
        if(x>0 && mask[p-1]) {mask[p-1]=0;queue[n++]=p-1;}
        if(x+1<w && mask[p+1]) {mask[p+1]=0;queue[n++]=p+1;}
        if(y>0 && mask[p-w]) {mask[p-w]=0;queue[n++]=p-w;}
        if(y+1<h && mask[p+w]) {mask[p+w]=0;queue[n++]=p+w;}
      }
      const sx=r-l+1,sy=b-t+1,span=Math.sqrt(sx*sy);
      if(span<minSpan||span>maxSpan||sx/sy<.43||sy/sx<.43) continue;
      const density=n/(sx*sy);
      if(density<.22||density>.62)continue;
      const cx=(l+r)/2,cy=(t+b)/2;
      // 以环像素的协方差恢复投影椭圆，沿 24 条射线检查黑、白、黑三层。
      let xx=0,xy=0,yy=0;
      for(let j=0;j<n;j++){
        const x=queue[j]%w-cx,y=((queue[j]/w)|0)-cy;
        xx+=x*x;xy+=x*y;yy+=y*y;
      }
      const corr=clamp(xy/Math.sqrt(xx*yy),-.92,.92);
      let hits=0, contrast=0;
      for(let j=0;j<24;j++) {
        const angle=j*Math.PI/12, cos=Math.cos(angle);
        const dx=.5*sx*cos,dy=.5*sy*(corr*cos+Math.sqrt(1-corr*corr)*Math.sin(angle));
        const light=k=>red[Math.round(cy+dy*k)*w+Math.round(cx+dx*k)];
        const diff=light(.51)-Math.max(light(.16),light(.83));
        if(diff>26) hits++;
        contrast+=diff;
      }
      if(hits<17 || contrast<24*32) continue;
      candidates.push({p:[(cx+.5)/w,(cy+.5)/h],span,score:hits+contrast/600});
    }
    return candidates.sort((a,b)=>b.score-a.score).slice(0,10);
  }

  // 模板坐标投到照片。外部给出的四角和自动结果共用同一采样路径。
  function homography(quad,w,h) {
    const [a,b,c,d]=quad.map(([x,y])=>[x*w,y*h]);
    const X=b[0]-c[0],Y=b[1]-c[1],U=d[0]-c[0],V=d[1]-c[1];
    const dx=a[0]-b[0]+c[0]-d[0],dy=a[1]-b[1]+c[1]-d[1],det=X*V-Y*U;
    const g=(dx*V-dy*U)/det,k=(dy*X-dx*Y)/det;
    const x1=b[0]-a[0]+g*b[0], x2=d[0]-a[0]+k*d[0];
    const y1=b[1]-a[1]+g*b[1], y2=d[1]-a[1]+k*d[1];
    return (x,y)=>{
      const u=(x-120)/1860,v=(y-120)/2730,z=1+g*u+k*v;
      return [(a[0]+x1*u+x2*v)/z-.5,(a[1]+y1*u+y2*v)/z-.5];
    };
  }
  function convex(q) {
    return Array.isArray(q) && q.length===4 &&
      q.every(p=>Array.isArray(p) && p.length===2 && p.every(v=>Number.isFinite(v) && v>=0 && v<=1)) &&
      q.every(([x,y],i)=>{
        const b=q[(i+1)%4],c=q[(i+2)%4];
        return (b[0]-x)*(c[1]-y)-(b[1]-y)*(c[0]-x)>.025;
      });
  }
  function locate(src) {
    const found=markers(src);
    let score=0,best=null;
    for(let i=0;i<found.length;i++)for(let j=i+1;j<found.length;j++)
      for(let k=j+1;k<found.length;k++)for(let n=k+1;n<found.length;n++){
        const four=[found[i],found[j],found[k],found[n]];
        const sizes=four.map(m=>m.span);
        if(Math.max(...sizes)/Math.min(...sizes)>2.7)continue;
        const q=four.map(m=>m.p);
        const cx=q.reduce((s,p)=>s+p[0],0)/4,cy=q.reduce((s,p)=>s+p[1],0)/4;
        const angle=p=>Math.atan2(p[1]-cy,p[0]-cx);
        q.sort((a,b)=>angle(a)-angle(b));
        if(!convex(q))continue;
        const area=q.reduce((s,[x,y],i)=>s+x*q[(i+1)%4][1]-y*q[(i+1)%4][0],0)/2;
        if(area<.11)continue;
        const expected=Math.sqrt(area*src.width*src.height/(1860*2730))*96;
        const delta=Math.abs(Math.log(sizes.reduce((s,v)=>s+v,0)/(4*expected)));
        const value=four.reduce((s,m)=>s+m.score,0)*area/(1+delta);
        if(value>score) {best=q;score=value;}
      }
    return best;
  }


  function reader(src,quad) {
    const {red,width:w,height:h}=src;
    const project=homography(quad,w,h);
    return (u,v)=>{
      const [x,y]=project(u,v);
      if(x<0||y<0||x>=w-1||y>=h-1)return 255;
      const i=(x|0)+(y|0)*w,dx=x-(x|0),dy=y-(y|0);
      return (red[i]*(1-dx)+red[i+1]*dx)*(1-dy)+(red[i+w]*(1-dx)+red[i+w+1]*dx)*dy;
    };
  }

  // 同时检查黑白对比度和所有码位。错码时，即使是手动框选也不导入任何字。
  function verify(src,quad,code) {
    let best=null;
    for(let offset=0;offset<4;offset++) {
      const q=quad.slice(offset).concat(quad.slice(0,offset));
      const read=reader(src,q);
      const samples=strips.map(([x,y])=>{
        let best=null;
        for(const dy of [0,6,-6,12,-12])for(const dx of [0,4,-4,8,-8]){
          const contrast=code.map((_,i)=>{
            const u=x+i*20+10+dx, v=y+dy;
            return (read(u-2,v+14)+read(u+2,v+14)-read(u-2,v-14)-read(u+2,v-14))*.5;
          });
          const score=contrast.reduce((s,c)=>s+Math.abs(c),0);
          if(!best || score>best.score)best={score,contrast};
        }
        return best.contrast;
      });
      let readable=0, wrong=0, correct=0, mismatches=0;
      code.forEach((bit,i)=>{
        const [a,b]=samples.map(row=>row[i]*(bit?1:-1));
        if(Math.max(Math.abs(a),Math.abs(b))<26)return;
        readable++;
        if(Math.abs(a)>=26 && Math.abs(b)>=26 && a*b<0)mismatches++;
        if((Math.abs(a)>Math.abs(b)?a:b)>0)correct++;
        else wrong++;
      });
      const score=readable-mismatches*.5;
      if(!best || score>best.score || (score===best.score && correct>best.correct))
        best={q,score,correct,wrong,readable,mismatches};
    }
    best.verified=best.readable===code.length && best.wrong===0 && best.mismatches<=2;
    return best;
  }

  // 只取红通道，淡红辅助线在这里接近白纸。按格内局部纸色消除照明不均，
  // 保留深色笔迹的灰阶边缘，避免把浅灰印刷线和 JPEG 的噪点一起收进字库。
  function extract(read,index,char) {
    const alpha=canvas(SIDE,SIDE);
    const {x,y,size}=slot(index), n=SIDE, step=size/n;
    const shade=new Uint8Array(n*n),ink=new Uint8Array(n*n);
    for(let j=0;j<n;j++)for(let i=0;i<n;i++)
      shade[j*n+i]=read(x+(i+.5)*step,y+(j+.5)*step);
    for(let j=4;j<n-4;j++)for(let i=4;i<n-4;i++){
      const p=j*n+i;
      let bg=0;
      for(let v=Math.max(0,j-12);v<=Math.min(n-1,j+12);v+=6)
        for(let u=Math.max(0,i-12);u<=Math.min(n-1,i+12);u+=6)
          bg=Math.max(bg,shade[v*n+u]);
      const fraction=(bg-shade[p])/Math.max(bg,45);
      ink[p]=Math.round(255*clamp((fraction-.26)/.49));
    }

    // 以连通域去除灰尘。横向的“一”只要求长边足够，避免按高度误判为空格。
    const visited=new Uint8Array(n*n),queue=new Int32Array(n*n);
    const adjacent=[-n-1,-n,-n+1,-1,1,n-1,n,n+1];
    let left=n,right=0,top=n,bottom=0,count=0,opacity=0,peak=0;
    const dashes=[[],[]];
    for(let p=0;p<ink.length;p++){
      if(!ink[p] || visited[p]) continue;
      let end=1,strong=0,maximum=0,l=n,t=n,h=0,b=0;
      queue[0]=p;visited[p]=1;
      for(let j=0;j<end;j++){
        const pos=queue[j],u=pos%n,v=(pos/n)|0;
        l=Math.min(l,u);h=Math.max(h,u);t=Math.min(t,v);b=Math.max(b,v);
        if(ink[pos]>75)strong++;
        maximum=Math.max(maximum,ink[pos]);
        for(const d of adjacent){
          const other=pos+d;
          if(!ink[other]||visited[other])continue;
          queue[end++]=other;visited[other]=1;
        }
      }
      // 黑白复印有时会把浅色田字线转成纯黑。只移除中心线上独立的小段，
      // 连续横笔和带转折的笔画即使压到中心线也保留。
      if(end<9 || strong<5 || maximum<124){
        for(let j=0;j<end;j++) ink[queue[j]]=0;
        continue;
      }
      if (b-t<=5 && h-l<=12 && Math.abs(t+b-n+1)<=13)
        dashes[0].push(queue.slice(0,end));
      else if (h-l<=5 && b-t<=12 && Math.abs(l+h-n+1)<=13)
        dashes[1].push(queue.slice(0,end));
    }
    // 至少四个等向短划才视为印刷虚线，避免误删独立的点和短横。
    if(dashes[0].length+dashes[1].length>=4) for(const series of dashes)
      for(const dash of series) for(const pos of dash) ink[pos]=0;
    for(let pos=0;pos<ink.length;pos++){
      if(!ink[pos])continue;
      const u=pos%n,v=(pos/n)|0;
      left=Math.min(left,u);right=Math.max(right,u);
      top=Math.min(top,v);bottom=Math.max(bottom,v);
      peak=Math.max(peak,ink[pos]);
      count++;opacity+=ink[pos]/255;
    }
    const extent=Math.max(right-left+1,bottom-top+1);
    if(extent<24 || opacity<48 || count<64 || peak<145)
      return {char,alpha,empty:true,quality:0,warning:count?'墨迹过少，请核对原稿。':''};

    const ctx=alpha.getContext('2d'),data=ctx.createImageData(n,n);
    for(let p=0;p<ink.length;p++)data.data[p*4+3]=ink[p];
    ctx.putImageData(data,0,0);
    let warning='', quality=.98;
    if(Math.min(left,top,n-1-right,n-1-bottom)<=6) {
      warning='墨迹贴近格线，请检查有无缺笔。';quality=.48;
    } else if(opacity>n*n*.46) {
      warning='墨迹过密，请检查涂改或阴影。';quality=.3;
    } else if(extent<55 || opacity<115) {
      warning='字迹较小，请核对后再收录。';quality=.55;
    } else if(peak<215 || opacity/count<.42) {
      warning='笔迹偏淡，请检查细笔画。';quality=.62;
    }
    return {char,alpha,empty:false,quality,warning};
  }

  function scan(image,chars,quad) {
    const letters=Array.from(normalize(chars));
    const initial=centers.map(([x,y])=>[x/W,y/H]);
    const fail=(message,points=initial)=>({quad:points,confidence:0,verified:false,items:[],message});
    if(!letters.length) return fail('请先输入本页补写的汉字。');
    const points=quad || locate(raster(image,1360));
    if(!convex(points))return fail('请依次标出纸面左上、右上、右下、左下四个黑色圆心。');
    const source=raster(image,3380);
    const checked=verify(source,points,bits(chars));
    if(!checked.verified){
      if(checked.readable>=44 && checked.wrong>=1 && checked.mismatches<=3)
        return fail('补字纸编号不符。请检查批次和汉字顺序，应为 '+batch(chars)+'。',checked.q);
      return fail('未能读清批次码，请调整四个圆心，或重新拍摄整张纸。',checked.q);
    }
    const read=reader(source,checked.q);
    const items=letters.map((char,i)=>extract(read,i,char));
    const filled=items.filter(t=>!t.empty), flagged=filled.filter(t=>t.warning);
    const confidence=checked.mismatches ? .78 : quad ? .91 : .98;
    const message='已核对批次 '+batch(chars)+'，'+filled.length+' 格有笔迹，'+
      (items.length-filled.length)+' 格留空。'+(flagged.length?'请复核 '+flagged.length+' 格提示。':'');
    return {quad:checked.q,confidence,verified:true,items,message};
  }
  window.Supplement={template,scan,normalize,batch,slot};
})();
