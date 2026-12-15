// 从字形查看对应样本，所选变体与手写补充可另存为修订版字体。
let filter='raw',bankPage=0,bankChars=[],current='',choice=0,atlasUrl;
function unique(text){return [...new Set(Array.from(text).filter(c=>!nomark(c)))];}
function primary(ch){return [ch,...(D.alt[ch]||'')];}
function srcLabel(c){return s.drawings[c]?.mask?'纸上补字':s.drawings[c]?'手写补字':freal(c)?'原稿字':covered.has(c)?'算法补写':'系统回退';}
function srcTile(c,small=false) {
  const a=document.createElement('button');a.className='tile';a.textContent=c;
  a.title=c+' · '+srcLabel(c);a.setAttribute('aria-label',a.title);
  if(!small) {
    const dot=document.createElement('span');dot.className='dot'+(s.drawings[c]||freal(c)?'':' o');a.append(dot);
    if(primary(c).length>1&&D.alt[c]){
      const count=document.createElement('small');count.textContent=primary(c).length;a.append(count);
    }
    if(s.drawings[c]){a.replaceChildren(strokePreview(s.drawings[c]));a.style.padding='4px';}
  }
  return a;
}
function strokePreview(lines){
  const canvas=off(240,240),ctx=canvas.getContext('2d');
  ctx.scale(240,240);ctx.strokeStyle='#233645';handStroke(ctx,lines);
  canvas.style.width='100%';canvas.style.display='block';return canvas;
}
function setFilter(value){
  filter=value;bankPage=0;$('query').value='';showBank(true);
}
function showBank(reset=false){
  const q=$('query').value.trim(), count=window.innerWidth<651?24:60;
  const raw=unique(Object.keys(s.drawings).join('')+D.han+Object.keys(D.samples).join('')).filter(c=>freal(c)||s.drawings[c]);
  $('libcount').textContent=D.count.unique+' 个原稿字符 · '+D.count.samples.toLocaleString()+' 个字样 · '+D.stats.alternate+' 个入字体的备选写法';
  if(q)bankChars=unique(q);
  else if(filter==='doc')bankChars=doc.chars;
  else if(filter==='auto')bankChars=unique(D.han+D.supported).filter(c=>!freal(c)&&!s.drawings[c]);
  else if(filter==='multi')bankChars=raw.filter(c=>D.alt[c]);
  else if(filter==='num')bankChars=raw.filter(c=>!/^\p{Script=Han}$/u.test(c));
  else bankChars=raw;
  $$('[data-filter]').forEach(el=>el.classList.toggle('selected',!q&&el.dataset.filter===filter));
  const n=Math.max(1,Math.ceil(bankChars.length/count));
  bankPage=clip(bankPage,0,n-1);
  let chars=bankChars.slice(bankPage*count,(bankPage+1)*count);
  if(reset||!chars.includes(current)){current=chars[0];choice=s.favorites[current]??0;}
  const matrix=$('matrix');matrix.replaceChildren();
  for(const c of chars){
    const a=srcTile(c);a.classList.toggle('selected',c===current);
    a.onclick=()=>{
      current=c;choice=s.favorites[c]??0;
      $$('#matrix .tile').forEach(b=>b.classList.toggle('selected',b===a));detail();
      if(innerWidth<=650)$('glyphDetail').scrollIntoView({behavior:'smooth',block:'nearest'});
    };
    matrix.append(a);
  }
  $('lb').disabled=bankPage<=0;$('lf').disabled=bankPage+1>=n;
  $('lpage').textContent=(bankPage+1)+' / '+n;
  $('found').textContent=(q?'搜索到 ':'共 ')+bankChars.length+' 个字符';
  detail();
}
$('query').oninput=()=>{bankPage=0;showBank(true);};
$('lb').onclick=()=>{bankPage--;showBank(true);};$('lf').onclick=()=>{bankPage++;showBank(true);};
$$('[data-filter]').forEach(el=>el.onclick=()=>setFilter(el.dataset.filter));
function openChar(ch){
  dismiss();$('query').value=ch;bankPage=0;current=ch;choice=s.favorites[ch]??0;tab('lib');
}
$('source').onclick=()=>{
  render();
  modal('这段文字的用字','<p>按全文字符去重。公式以排版后的字符统计，分数线、根号延长线等由排版器绘制。点击字符可查来源。</p><div id="origin"></div>');
  for(const [title,batch] of [['原迹及手写补字',doc.real],['算法补写及组合字',doc.gen],['本机字体回退',doc.other]]){
    if(!batch.length)continue;
    const h=document.createElement('h3');h.textContent=title+' · '+batch.length;
    const box=document.createElement('div');box.className='choices';
    for(const c of batch){const b=srcTile(c,true);b.onclick=()=>openChar(c);box.append(b);}
    $('origin').append(h,box);
  }
};
function setPiece(el,col){
  if(!atlasUrl)atlasUrl=URL.createObjectURL(new Blob([decode64(D.grid.split(',')[1])],{type:'image/jpeg'}));
  const x=col%D.columns/(D.columns-1),y=Math.floor(col/D.columns)/Math.max(1,D.rows-1);
  el.style.backgroundImage='url("'+atlasUrl+'")';
  el.style.backgroundSize=(D.columns*100)+'% '+(D.rows*100)+'%';
  el.style.backgroundPosition=(100*x)+'% '+(100*y)+'%';
}
function detail(){
  const card=$('glyphDetail'),c=current;
  if(!c){card.innerHTML='<p>暂无用字。可以在试写台写一段文字，或在这里搜索单字。</p>';return;}
  const byHand=s.drawings[c], sampled=freal(c), arr=D.samples[c]||[],forms=primary(c);
  choice=clip(choice,0,Math.max(0,forms.length-1));
  const item=arr[choice]||arr[0];
  const name=escapeText(c),glyph=escapeText(forms[choice]||c);
  const title='<div class="between"><h2>'+name+' <small style="font:12px Segoe UI;color:#6d7a7b">U+'+c.codePointAt(0).toString(16).toUpperCase()+'</small></h2><span class="badge '+((sampled||byHand)?'':'amber')+'">'+srcLabel(c)+'</span></div>';
  const panel='<div class="specimens">'+(item?'<div><div class="piece" id="rawPiece"></div>原稿切片</div>':'')+'<div><div class="zoomChar" id="shape">'+glyph+'</div>'+(byHand?'本页补字':sampled?'字体轮廓':covered.has(c)?'生成字形':'本机预览')+'</div></div>';
  card.innerHTML=title+panel;
  if(item) {
    const [,i,page]=item;
    setPiece($('rawPiece'),i);
    card.insertAdjacentHTML('beforeend','<p>样本组 '+page+'</p><div class="sub"><p>采集 '+arr.length+' 枚，入字体 '+forms.length+' 枚</p><button class="bare" id="allSamples">查看原样</button></div>');
    $('allSamples').onclick=()=>{
      modal('「'+c+'」的全部原样','<p>前 '+forms.length+' 枚已转成轮廓。其他切片留作参考。</p><div class="row" id="allpieces"></div>');
      for(const [j,k,pg] of arr){
        const box=document.createElement('div');box.innerHTML='<div class="piece"></div><p>样本组 '+pg+' · '+(j===0?'主字':j<forms.length?'写法 '+(j+1):'留存')+'</p>';
        setPiece(box.firstChild,k);$('allpieces').append(box);
      }
    };
    if(forms.length>1&&!byHand) {
      card.insertAdjacentHTML('beforeend','<h3>切换写法</h3><div class="choices" id="forms"></div><div class="sub"><button class="bare" id="free">自动轮换</button><button class="outline" id="lock"></button></div><p id="lockState" style="margin-top:9px"></p>');
      [...forms].forEach((f,j)=>{
        const b=document.createElement('button');b.className='tile'+(choice===j?' selected':'');b.textContent=f;
        b.title='第 '+(j+1)+' 种写法';b.onclick=()=>{choice=j;detail();};$('forms').append(b);
      });
      $('lock').textContent='固定写法 '+(choice+1);
      $('lockState').textContent=Object.hasOwn(s.favorites,c)?'正文已固定为第 '+(s.favorites[c]+1)+' 种写法。':'正文中同字会轮换写法。';
      $('free').onclick=()=>{delete s.favorites[c];choice=0;detail();};
      $('lock').onclick=()=>{s.favorites[c]=choice;detail();};
    }
  } else if(!byHand) {
    const explanation=!covered.has(c)?'字库中没有这个字符。预览会调用本机可用字体，仍可能显示为空框。':han.has(c)?'以汉字笔画中线为基础，按个人笔宽、倾斜和字面比例重新生成。':'由符号骨架、组合字或标点笔画生成。';
    card.insertAdjacentHTML('beforeend','<p>'+explanation+'</p>');
  }
  if(byHand) {
    $('shape').replaceChildren(strokePreview(byHand));
    card.insertAdjacentHTML('beforeend','<p>当前正文使用补字。保存草稿可带走这份笔迹。</p><button class="outline stretch" id="removeHand">恢复字体原样</button>');
    $('removeHand').onclick=()=>{delete s.drawings[c];showBank();};
  }
  if(/^\p{Script=Han}$/u.test(c)){
    card.insertAdjacentHTML('beforeend','<button class="outline stretch" id="redraw">'+(byHand?'重写':'手写')+'「'+name+'」</button>');
    $('redraw').onclick=()=>drawGlyph(c);
  }
  card.insertAdjacentHTML('beforeend','<button id="try" class="solid">放入试写台</button>');
  $('try').onclick=()=>{
    const t=$('txt');tab('edit');t.setRangeText(c,t.selectionStart,t.selectionEnd,'end');t.oninput({target:t});t.focus();
  };
}
$('hand').onclick=()=>drawGlyph('');
function drawGlyph(c) {
  modal('手写补字','<div class="row"><label for="single">输入一个汉字</label><input id="single" placeholder="字" autocomplete="off" maxlength="2"></div><p>用鼠标、触控笔或手指在格子里写。补字会应用于试写正文，也可下载为修订版字体。保存草稿可下次继续修改。</p><canvas id="inkpad" width="720" height="720" class="padbg"></canvas><p id="handmsg"></p><div class="dialfoot"><button class="bare" id="undo">撤回一笔</button><button class="outline" id="clear">清空</button><button class="solid" id="use">应用补字</button></div>');
  $('single').value=c;
  const pad=$('inkpad'),ctx=pad.getContext('2d');
  let lines=[],active=null;
  ctx.scale(720,720);ctx.strokeStyle=s.ink;
  const paint=()=>{ctx.clearRect(0,0,1,1);handStroke(ctx,lines);};
  const point=e=>{
    const r=pad.getBoundingClientRect();
    return [clip(+((e.clientX-r.left)/r.width).toFixed(4),.02,.98),clip(+((e.clientY-r.top)/r.height).toFixed(4),.02,.98)];
  };
  pad.onpointerdown=e=>{
    if(active!==null||lines.length>=160)return;
    active=e.pointerId;pad.setPointerCapture(active);lines.push([point(e)]);paint();
  };
  pad.onpointermove=e=>{
    if(e.pointerId!==active)return;
    const p=point(e);if(dist(p,lines.at(-1).at(-1))>.003){lines.at(-1).push(p);paint();}
  };
  pad.onpointerup=pad.onpointercancel=pad.onlostpointercapture=()=>{active=null;};
  $('undo').onclick=()=>{lines.pop();paint();};$('clear').onclick=()=>{lines=[];paint();};
  $('use').onclick=()=>{
    const ch=$('single').value.trim();
    if(!/^\p{Script=Han}$/u.test(ch)||!lines.length){$('handmsg').textContent='请输入一个汉字并写下笔迹。';return;}
    s.drawings[ch]=lines;openChar(ch);toast('已应用到当前正文，保存草稿可保留补字。');
  };
}

function showReport(){
  const box=$('training');
  const counts=[[D.count.samples,'有效字样'],[D.count.unique,'采集字符'],[D.stats.generated,'算法生成字形'],[D.codepoints,'字体覆盖字符']];
  box.innerHTML='<div class="pagehead"><div><div class="kicker">HANDFONT STUDIO</div><h1>构建记录</h1><p>'+
    (D.synthetic?'合成演示 · 字样由程序生成':'本地工程 · 字样来自所选工程')+'</p></div><button class="outline" id="reportlib">打开原稿字库 '+icon('next')+'</button></div>'+
    '<div class="stats">'+counts.map(([n,t])=>'<div class="panel"><strong>'+n.toLocaleString()+'</strong><p>'+t+'</p></div>').join('')+'</div>'+
    '<div class="panel"><h2>字形来源</h2><p>字体共有 '+D.glyphs.toLocaleString()+' 个字形，含 '+D.stats.alternate+' 个备选写法。可在字库中切换写法，或在试写台下方查看正文中哪些字使用了系统字体。</p>'+
    '<p>字库按采集文件分组，仅展示单字墨迹。示例底纸由程序绘制。</p></div>'+
    '<div class="panel"><h2>公式与纸张</h2><p>公式参数取自构建时的工程设置。你可以在试写台调整分数、根号和上下标的间距。</p>'+
    '<p>导入纸张照片后，请检查四角和行列数。纸张弯曲或格线过浅时，可以手动框选书写区。</p></div>'+
    '<div class="panel"><h2>本地保存</h2><p>这个页面内嵌字体和单字切片。用自己的笔迹构建时，请把网页和草稿保存在私人目录。草稿也可能含有导入的照片。</p></div>';
  $('reportlib').onclick=()=>tab('lib');
}
start();
