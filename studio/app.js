const icons={
  pen:'M12 20h9M4 16l-1 5 5-1L21 7l-4-4zM14 6l4 4',
  grid:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  chart:'M3 4v17h18M7 16v-4m5 4V8m5 8V4',
  down:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  chev:'M6 9l6 6 6-6',next:'M9 5l7 7-7 7',prev:'M15 5l-7 7 7 7',
  fx:'M3 20c6.5 3 5-8 7-14q1-4 5-2M5 10h8M14 13l6 7m0-7-6 7',
  help:'M22 12A10 10 0 1 1 2 12a10 10 0 1 1 20 0M9 9a3 3 0 1 1 4.5 2.6Q12 12 12 14m0 3v.1',
  undo:'M3 4v6h6 M4 9a8.5 8.5 0 1 1 0 7',
  plus:'M12 5v14M5 12h14',minus:'M5 12h14',
  tune:'M3 7h5m4 0h9M3 17h9m4 0h5M8 4h4v6H8zM12 14h4v6h-4z',
  save:'M4 3h13l4 4v14H4zM8 3v6h8V3M8 20v-7h9v7',
  folder:'M3 18V5h7l2 3h9v3M3 19h16l3-8H6z',
  lined:'M4 3h16v18H4zM8 8h8M8 12h8M8 16h8',
  gridpaper:'M3 3h18v18H3zM3 9h18M3 15h18M9 3v18M15 3v18',
  blank:'M5 3h10l4 4v14H5zM15 3v5h4',
  photo:'M3 4h18v16H3zM3 16l5-5 5 5 3-3 5 5M16 9a1.5 1.5 0 1 1-3 0 1.5 1.5 0 1 1 3 0',
  shuffle:'M3 6h2c6 0 7 12 13 12h3m-3-3 3 3-3 3M3 18h2q2 0 4-3m5-6q2-3 4-3h3m-3-3 3 3-3 3',
  export:'M8 3H4v18h16V11m-8 1 9-9M14 3h7v7',
  frame:'M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5M8 8h8v8H8z',
  eye:'M2 12Q12-4 22 12 12 28 2 12M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  expand:'M3 9V3h6m6 0h6v6m0 6v6h-6M9 21H3v-6',
  search:'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0M16 16l5 5',
  close:'M5 5l14 14M19 5 5 19'
};
const icon=(id,n=17)=>'<svg aria-hidden="true" width="'+n+'" height="'+n+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="'+icons[id]+'"/></svg>';
$$('[data-i]').forEach(el=>el.innerHTML=icon(el.dataset.i,el.dataset.i==='chev'?14:17));
const examples={
 square:'# 纸上的正方形\n## 一条对角线\n在纸上画一个正方形，每条边的长都是 $a$。\n连起两个相对的点，把它分成两个相同的三角形。\n\n## 算一算\n把对角线的长记作 $d$，由直角三角形的三边关系可得\n$$d^2=a^2+a^2$$\n所以 $d=\\sqrt{2}a$。如果把边长加倍，对角线也会加倍。',
 series:'# 从一加到十\n把第一项与最后一项相加，第二项与倒数第二项相加。\n$$1+10=2+9=3+8=11$$\n一共五组，每组都是十一。\n$$\\sum_{i=1}^{10}i=\\frac{10\\times11}{2}=55$$',
 letter:'# 一张便条\n我把书放在了窗边。书里有一张小地图，\n上面画了从家到公园的路。\n\n明天早上，我们一起去走走吧。',
 blank:''
};
const palette=[['#1d304c','蓝黑'],['#252628','墨黑'],['#284f99','深蓝'],['#16625b','松绿'],['#ae4539','朱红']];
const defaults=()=>({calibrated:{},ink:palette[0][0],size:37,leading:1.82,weight:2,jitter:55,seed:82,math:{...D.params,timesSize:1,cdotSize:1}});
// 合成纸为 A4，格宽 9 mm，行距 12.5 mm。
const preset=()=>({quad:[[15/210,22/297],[195/210,22/297],[195/210,281/297],[15/210,281/297]],
  rows:21,cols:20,kind:'grid',confidence:1,ink:'#1d304c'});
const s={...defaults(),batchChars:'',paper:'lined',text:examples.square,example:'square',page:0,tint:false,zoom:1,photoPreset:true,pic:preset(),image:null,handles:false,drawings:{},favorites:{}};
let doc,ready=false, timer, updateId=0, lastPaperInk, photoOriginal;
const escapeText=t=>String(t).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;').replaceAll("'",'&#39;');
function toast(msg) {
  $('toast').textContent=msg;$('toast').hidden=false;clearTimeout(timer);
  timer=setTimeout(()=>$('toast').hidden=true,3200);
}
function modal(title,html){
  $('dialtitle').textContent=title;$('dialbody').innerHTML=html;
  if(!$('dialog').open)$('dialog').showModal();
  $('dialog').scrollTop=0;
}
const dismiss=()=>$('dialog').close();
$('close').onclick=dismiss;
$('dialog').addEventListener('click',e=>{
  const b=$('dialog').getBoundingClientRect();
  if(e.target===$('dialog')&&(e.clientX<b.left||e.clientX>b.right||e.clientY<b.top||e.clientY>b.bottom))dismiss();
});
function file(blob,name) {
  const a=document.createElement('a'), u=URL.createObjectURL(blob);
  a.download=name;a.href=u;document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(u),65000);
}
function decode64(data) {
  const raw=atob(data), arr=new Uint8Array(raw.length);
  for(let i=0;i<raw.length;i++)arr[i]=raw.charCodeAt(i);
  return arr;
}
const toBlob=c=>new Promise((res,rej)=>c.toBlob(b=>b?res(b):rej(Error('浏览器无法编码当前图片')),'image/png'));
$('font').onclick=()=>fontExport();
function drawSliders(parent,settings,defs,change) {
  parent.replaceChildren();
  for(const [key,label,lo,hi,step,fmt] of defs) {
    const div=document.createElement('div');div.className='scale';
    div.innerHTML='<label for="set-'+key+'">'+label+'</label><input id="set-'+key+'" type="range" min="'+lo+'" max="'+hi+'" step="'+step+'"><output></output>';
    const input=div.querySelector('input'), out=div.querySelector('output');
    input.value=settings[key];
    const update=()=>{
      const value=+input.value;
      input.style.setProperty('--percent',100*(value-lo)/(hi-lo)+'%');
      out.textContent=fmt?fmt(value):value;
    };
    input.oninput=()=>{settings[key]=+input.value;update();change(key);};
    update();parent.append(div);
  }
}
const pc=x=>Math.round(x*100)+'%', pct=x=>x+'%', em=x=>x.toFixed(3);
const mainRanges=[
 ['size','字号',24,55,1,n=>n+' px'],['leading','行距',1.25,2.4,.01,n=>n.toFixed(2)],
 ['weight','加粗',0,32,1,n=>n===0?'原笔':n],['jitter','起伏',0,100,1,pct]
];
const mathRanges=[
 ['rule','分数线粗',.001,.15,.0001,em],['numGap','分子间隙',0,.4,.0001,em],
 ['denGap','分母间隙',0,.4,.001,em],['radicalGap','根号间隙',0,.4,.005,em],
 ['timesSize','乘号 ×',.5,2,.05,pc],['cdotSize','点乘 ⋅',.5,2,.05,pc],
 ['scriptScale','上下标尺寸',.4,.95,.001,pc],['operatorSpace','运算符间距',.3,2.5,.01,pc],
 ['space','空格宽度',.1,.95,.001,em]
];
function bindInk(){
  $('ink').value=s.ink;
  const pick=palette.findIndex(([c])=>c===s.ink);
  $('colors').innerHTML=palette.map(([c,name],i)=>'<button title="'+name+'" aria-label="'+name+'" aria-pressed="'+(pick===i)+'" style="background:'+c+';--col:'+c+'" class="'+(pick===i?'selected':'')+'"></button>').join('');
  $$('#colors button').forEach((el,i)=>el.onclick=()=>{s.ink=palette[i][0];bindInk();queue();});
  const custom=$('ink').parentElement;
  custom.classList.toggle('selected',pick<0);
  custom.style.backgroundColor=pick<0?s.ink:'';
  custom.style.color=pick<0?'white':'';
}
$('ink').oninput=e=>{s.ink=e.target.value;bindInk();queue();};
function sync() {
  $('txt').value=s.text;$('demo').value=s.example;
  bindInk();
  drawSliders($('scales'),s,mainRanges,()=>queue());
  $('set-leading').disabled=s.paper==='photo';
  $('set-leading').parentElement.hidden=s.paper==='photo';
  $$('[data-paper]').forEach(el=>{
    const on=s.paper===el.dataset.paper;el.classList.toggle('selected',on);el.setAttribute('aria-pressed',String(on));
  });
  $('photobar').hidden=s.paper!=='photo';
  $('rows').value=s.pic.rows;$('cols').value=s.pic.cols;
  document.querySelector('.desk').classList.toggle('photo',s.paper==='photo');
  syncHandles();
}
$('reset').onclick=()=>{
  Object.assign(s,defaults());
  if(s.paper==='photo')s.ink=s.pic.ink;
  sync();render();toast('已恢复默认笔迹参数，保留正文和选字。');
};
$('txt').oninput=e=>{s.text=e.target.value;s.example='custom';$('demo').value=s.example;s.page=0;queue();};
function setExample(name){
  if(!Object.hasOwn(examples,name))return;
  s.example=name;s.text=examples[name];s.page=0;sync();render();
  if(name==='blank')$('txt').focus();
}
$('demo').onchange=e=>{
  const name=e.target.value;
  if(s.example==='custom'&&s.text.trim()){
    $('demo').value=s.example;
    modal('替换当前文字','<p>所选示例会替换正在编辑的正文。可先保存草稿，保留文字和试写设置。</p><div class="dialfoot"><button class="outline" id="savefirst">保存草稿</button><button class="outline" id="no">取消</button><button class="solid" id="yes">替换正文</button></div>');
    $('savefirst').onclick=saveDraft;$('no').onclick=dismiss;$('yes').onclick=()=>{dismiss();setExample(name);};
  } else setExample(name);
};
function queue(delay=68){clearTimeout(updateId);updateId=setTimeout(()=>render(),delay);}
function fitPage(){
  if(!doc||$('edit').hidden)return;
  const st=$('stage'), paper=$('sheet'), pg=$('page'), cs=getComputedStyle(st);
  const aw=st.clientWidth-parseFloat(cs.paddingLeft)-parseFloat(cs.paddingRight);
  const ah=st.clientHeight-parseFloat(cs.paddingTop)-parseFloat(cs.paddingBottom);
  const k=Math.min(aw/pg.width,ah/pg.height)*s.zoom;
  if(!(k>0))return;
  paper.style.width=pg.width*k+'px';paper.style.height=pg.height*k+'px';
  $('fit').textContent=Math.round(100*s.zoom)+'%';
  $('less').disabled=s.zoom<=.6;$('more').disabled=s.zoom>=3;
  if(s.handles)guides();
}
function render(reflow=true){
  if(!ready)return;
  clearTimeout(updateId);
  if(reflow||!doc)doc=layoutDoc(s);
  s.page=clip(s.page,0,doc.pages.length-1);
  renderSheet($('page'),doc,s,s.page,{tint:s.tint});
  $('loading').hidden=true;
  $('counter').textContent=Array.from(s.text.replace(/\s/g,'')).length+' 字符';
  $('real').textContent=doc.real.length;$('gen').textContent=doc.gen.length;
  $('other').hidden=!doc.other.length;$('other').textContent='缺 '+doc.other.length;
  $('alert').textContent=doc.warnings.join(' ');$('alert').hidden=!doc.warnings.length;
  $('tint').classList.toggle('selected',s.tint);$('tint').setAttribute('aria-pressed',String(s.tint));
  $('pn').textContent=(s.page+1)+' / '+doc.pages.length;
  $('prev').disabled=s.page===0;$('next').disabled=s.page===doc.pages.length-1;
  fitPage();
}
new ResizeObserver(fitPage).observe($('stage'));
$('tint').onclick=()=>{s.tint=!s.tint;render();if(s.tint)toast('绿为原迹，棕为补写，红为系统回退。导出时恢复选定墨色。');};
$('shuffle').onclick=()=>{s.seed+=1+Math.floor(Math.random()*7);if(!s.jitter){s.jitter=42;sync();}render();};
$('prev').onclick=()=>{s.page--;render(false);};
$('next').onclick=()=>{s.page++;render(false);};
$('less').onclick=()=>{s.zoom=Math.max(.6,+(s.zoom-.2).toFixed(2));fitPage();};
$('more').onclick=()=>{s.zoom=Math.min(3,+(s.zoom+.2).toFixed(2));fitPage();};
$('fit').onclick=()=>{s.zoom=1;fitPage();};
$('full').onclick=async()=>{
  try{
    if(document.fullscreenElement)await document.exitFullscreen();
    else await document.querySelector('.desk').requestFullscreen();
  }catch{toast('浏览器不支持全屏，可使用缩放按钮。');}
};
function tab(name){
  if(!ready)return;
  for(const el of $$('[data-tab]')){
    const on=el.dataset.tab===name;
    el.classList.toggle('active',on);el.setAttribute('aria-pressed',String(on));$(el.dataset.tab).hidden=!on;
  }
  render();
  if(name==='lib')showBank();
  if(name==='report')showReport();
  if(window.innerWidth<=850)window.scrollTo(0,0);
}
$$('[data-tab]').forEach(el=>el.onclick=()=>tab(el.dataset.tab));
function formulaProof(canvas,tex,px,opts={}) {
  const ctx=canvas.getContext('2d');
  const b=InkMath.layout(tex,px,{...s.math,...opts,display:true});
  ctx.clearRect(0,0,canvas.width,canvas.height);
  const k=Math.min(1,(canvas.width-20)/Math.max(1,b.width),(canvas.height-20)/Math.max(1,b.ascent+b.descent));
  ctx.save();ctx.translate(canvas.width/2,canvas.height/2);ctx.scale(k,k);
  b.draw(ctx,-b.width/2,(b.ascent-b.descent)/2,s.ink);ctx.restore();
}
$('mathsettings').onclick=()=>{
  modal('公式与符号间距','<canvas id="demoMath" width="870" height="164"></canvas><p>长度以字号为单位。可调整分数线粗细、上下间隙和符号大小，也可手写校准。</p><div id="formRanges"></div><div class="dialfoot"><button class="outline" id="mathMeasure">手写校准</button><button class="outline" id="mreset">恢复默认</button><button class="solid" id="applied">完成</button></div>');
  const update=()=>{formulaProof($('demoMath'),'x^2=\\frac{a\\times b}{\\sqrt{c}}+m\\cdot n',69);queue();};
  function setup(){drawSliders($('formRanges'),s.math,mathRanges,update);update();}
  setup();$('mathMeasure').onclick=calibrateUI;$('mreset').onclick=()=>{s.calibrated={};s.math=defaults().math;setup();};$('applied').onclick=dismiss;
};
$('help').onclick=()=>modal('试写帮助','<h3>标题和正文</h3><p>行首用 <code># 标题</code> 居中，用 <code>## 小节</code> 左对齐。正文自动换行和分页，底部箭头可翻页。</p><h3>数学公式</h3><p>写 <code>$d=\\sqrt{2}a$</code> 生成行内公式。用 <code>$$\\frac{a}{b}$$</code> 单独居中。支持常用 LaTeX 写法，未知命令会提示。正文中的美元符号可写为 <code>\\$</code>。</p><h3>查字和补字</h3><p>点击底部原迹和补写数量可查看本篇用字。眼睛图标按来源着色。原稿字库可固定某种写法，直接手写一个汉字，或下载补字纸逐格书写后拍照导入。</p><h3>保存与隐私</h3><p>所有资源都在本机。关闭前请点保存草稿或按 Ctrl+S，手写补字和偏好随草稿保存。修改过字样或公式后，点“下载字体”可选修订版或初始版。墨色、行距等页面效果保留在草稿里。</p>');
const snippets=[
 ['分数','\\frac{a}{b}'],['根式','\\sqrt{x^2+y^2}'],['上下标','A_i^{2}'],['向量','\\vec F=m\\vec a'],
 ['求和','\\sum_{i=1}^n x_i'],['积分','\\int_0^1 x^2\\,dx'],['乘号与点乘','a\\times b+c\\cdot d'],['矩阵','\\begin{pmatrix}a&b\\\\c&d\\end{pmatrix}']
];
$('insert').onclick=()=>{
  const t=$('txt'),a=t.selectionStart,b=t.selectionEnd;
  modal('插入公式','<p>选择一个写法，在正文中替换变量。</p><div class="snippets">'+snippets.map(([name],i)=>'<button data-snippet="'+i+'"><canvas width="330" height="110"></canvas>'+name+'</button>').join('')+'</div><div class="dialfoot"><label><input type="checkbox" id="display"> 单独居中</label></div>');
  $$('[data-snippet]').forEach((el,i)=>{
    const tex=snippets[i][1];
    formulaProof(el.querySelector('canvas'),tex,49);
    el.onclick=()=>{
      const display=$('display').checked;
      const prefix=display?(a>0&&t.value[a-1]!=='\n'?'\n$$':'$$'):'$';
      const suffix=display?(t.value[b]==='\n'?'$$':'$$\n'):'$';
      dismiss();t.focus();t.setRangeText(prefix+tex+suffix,a,b,'end');
      t.oninput({target:t});
    };
  });
};

// 实拍稿纸。预览辅助线与原图、导出的字迹分层。
function syncHandles(){
  const on=s.handles&&s.paper==='photo';
  $('handles').hidden=!on;
  $('calibrate').classList.toggle('selected',on);
  $('calibrate').lastChild.nodeValue=on?'完成校准':'调四角';
  const low=s.pic.confidence<.5;
  $('pmsg').classList.toggle('warn',low);
  $('pmsg').textContent=on?'拖动圆点，框选空白书写区':low?'未可靠识别空位，请调四角并检查行列':s.photoPreset?'合成示例纸 · 20 列 × 21 行':'请核对空白区和墨色';
}
function guides(){
  if($('handles').hidden)return;
  const rect=$('page').getBoundingClientRect();
  const el=$('guide'),W=el.width=Math.round(rect.width*2),H=el.height=Math.round(rect.height*2);
  const ctx=el.getContext('2d'),{quad,cols,rows}=s.pic;
  function point(u,v){const [i,j]=PhotoPaper.project(quad,u,v);return [i*W,j*H];}
  ctx.beginPath();ctx.moveTo(...point(0,0));
  for(const a of [[1,0],[1,1],[0,1]])ctx.lineTo(...point(...a));
  ctx.closePath();ctx.fillStyle='#3399901c';ctx.fill();ctx.strokeStyle='#1ab69f';ctx.lineWidth=3.8;ctx.stroke();
  ctx.strokeStyle='#0aa293ad';ctx.setLineDash([6,5]);ctx.lineWidth=1.7;ctx.beginPath();
  for(let i=1;i<cols;i++){ctx.moveTo(...point(i/cols,0));ctx.lineTo(...point(i/cols,1));}
  for(let j=1;j<rows;j++){ctx.moveTo(...point(0,j/rows));ctx.lineTo(...point(1,j/rows));}
  ctx.stroke();
  $$('.handle').forEach((e,i)=>{e.style.left=quad[i][0]*100+'%';e.style.top=quad[i][1]*100+'%';});
}
for(let i=0;i<4;i++){
  const el=document.createElement('button');el.className='handle';
  el.setAttribute('aria-label',['左上角','右上角','右下角','左下角'][i]);
  $('handles').append(el);
  const move=(x,y)=>{
    const q=s.pic.quad.map(p=>[...p]);q[i]=[clip(x,0,1),clip(y,0,1)];
    if(PhotoPaper.valid(q)&&q.every((a,i)=>dist(a,q[(i+1)%4])>.014)){
      s.pic.quad=q;guides();queue(140);
    }
  };
  el.onpointerdown=e=>{e.preventDefault();el.setPointerCapture(e.pointerId);};
  el.onpointermove=e=>{
    if(!el.hasPointerCapture(e.pointerId))return;
    const box=$('page').getBoundingClientRect();
    move((e.clientX-box.left)/box.width,(e.clientY-box.top)/box.height);
  };
  el.onpointerup=el.onpointercancel=()=>render();
  el.onkeydown=e=>{
    const delta={ArrowUp:[0,-1],ArrowDown:[0,1],ArrowLeft:[-1,0],ArrowRight:[1,0]}[e.key];
    if(!delta)return;
    e.preventDefault();const d=e.shiftKey?.01:.001;
    move(s.pic.quad[i][0]+delta[0]*d,s.pic.quad[i][1]+delta[1]*d);
  };
}
$('calibrate').onclick=()=>{s.handles=!s.handles;syncHandles();guides();if(!s.handles)render();};
for(const key of ['rows','cols']){
  $(key).onchange=e=>{s.pic[key]=clip(Math.round(+e.target.value),+e.target.min,+e.target.max);e.target.value=s.pic[key];s.page=0;render();};
}
$$('[data-paper]').forEach(b=>b.onclick=()=>{
  if(!ready||s.paper===b.dataset.paper)return;
  if(b.dataset.paper==='photo'){lastPaperInk=s.ink;s.ink=s.pic.ink;}
  if(s.paper==='photo'){s.pic.ink=s.ink;s.ink=lastPaperInk||palette[0][0];}
  s.paper=b.dataset.paper;s.handles=false;s.zoom=1;s.page=0;sync();render();
});
function analyze(image){
  const pic=PhotoPaper.analyze(image);
  if(!PhotoPaper.valid(pic.quad))throw Error('无法定位可书写区域');
  pic.rows=clip(Math.round(pic.rows),1,65);pic.cols=clip(Math.round(pic.cols),2,80);
  s.pic=pic;s.ink=pic.ink;s.image=image;s.handles=true;s.page=0;s.zoom=1;
  sync();render();
}
$('autofit').onclick=()=>{try{analyze(s.image);}catch(err){toast(err.message);}};
$('samplepaper').onclick=()=>{s.pic=preset();s.image=photoOriginal;s.photoPreset=true;s.handles=false;s.ink=s.pic.ink;s.page=0;s.zoom=1;sync();render();};
$('pick').onclick=()=>$('image').click();
const loadImage=async url=>{const img=new Image();img.src=url;await img.decode();return img;};
$('image').onchange=async e=>{
  const f=e.target.files[0];e.target.value='';if(!f)return;
  if(!/^image\/(jpeg|webp|png|avif)$/.test(f.type)||f.size>40*1024**2){toast('请用 40 MB 内的 JPG、PNG、AVIF 或 WebP 图片。');return;}
  const url=URL.createObjectURL(f);
  try {
    const im=await loadImage(url);
    const k=Math.min(1,Math.sqrt(18000000/(im.width*im.height)),6500/Math.max(im.width,im.height));
    const layer=off(im.width*k,im.height*k);
    if(layer.width<120||layer.height<120)throw Error('图片过小，请换一张清晰的纸张照片。');
    const ctx=layer.getContext('2d');ctx.fillStyle='white';ctx.fillRect(0,0,layer.width,layer.height);
    ctx.drawImage(im,0,0,layer.width,layer.height);
    s.photoPreset=false;analyze(layer);
    if(k<1)toast('导入图片已按 1800 万像素和最长 6500 像素的上限缩放。');
  } catch(err){toast('导入失败，'+err.message);}finally{URL.revokeObjectURL(url);}
};
// 多页导出使用不压缩的 ZIP。PNG 本身已压缩，无需外部库。
async function pagesZip(renderOne,count) {
  const crcTable=Uint32Array.from({length:256},(_,i)=>{
    let x=i;for(let j=0;j<8;j++)x=(x>>>1)^((x&1)?0xedb88320:0);return x;
  });
  let offset=0,cd=0;const data=[],dir=[];
  function header(length,fields) {
    const buf=new Uint8Array(length),view=new DataView(buf.buffer);
    for(const [i,len,x] of fields)view['setUint'+len](i,x,true);
    return buf;
  }
  for(let i=0;i<count;i++){
    const bytes=new Uint8Array(await (await renderOne(i)).arrayBuffer());
    let c=0xffffffff;for(let j=0;j<bytes.length;j++)c=(c>>>8)^crcTable[(c^bytes[j])&255];c=(~c)>>>0;
    const name=new TextEncoder().encode('page-'+String(i+1).padStart(3,'0')+'.png'), n=bytes.length;
    const h=header(30,[[0,32,0x04034b50],[4,16,20],[12,16,33],[14,32,c],[18,32,n],[22,32,n],[26,16,name.length]]);
    const d=header(46,[[0,32,0x02014b50],[4,16,20],[42,32,offset]]);
    d.set(h.slice(4),6);
    data.push(h,name,bytes);dir.push(d,name);
    offset+=h.length+name.length+n;cd+=d.length+name.length;
    if(offset>550*1024**2)throw Error('导出内容超过 550 MB，请分段导出。');
  }
  return new Blob([...data,...dir,header(22,[[0,32,0x06054b50],[8,16,count],[10,16,count],[12,32,cd],[16,32,offset]])],{type:'application/zip'});
}
$('export').onclick=()=>{
  render();
  const n=doc.pages.length,p=s.paper==='photo';
  modal('导出图片','<p>第 '+(s.page+1)+' 页，共 '+n+' 页。导出使用当前墨色，不包含辅助线和来源标记。</p>'+
    '<button class="outline" data-kind="paper">当前页 · 含底纸<span>'+(p?s.image.width+' × '+s.image.height:'2240 × 1596')+' PNG</span></button>'+
    '<button class="outline" data-kind="alpha">当前页 · 透明笔迹<span>'+(p?'平面字层':'无底纸')+' PNG</span></button>'+
    (n>1?'<button class="outline" data-kind="zip">全部 '+n+' 页 · 含底纸<span>ZIP</span></button>':'')+
    (p&&n>1?'<p>多页将分别写入同一张底图的选区，每页单独保存。</p>':'')+'<p id="progress"></p>');
  $$('[data-kind]').forEach(el=>el.onclick=async()=>{
    const kind=el.dataset.kind;
    const pages=doc, index=s.page, copy={...s,pic:structuredClone(s.pic)};
    const progress=$('progress');
    $$('[data-kind]').forEach(b=>b.disabled=true);
    const one=async i=>{
      progress.textContent='正在导出第 '+(i+1)+' 页…';
      const out=renderSheet(off(1,1),pages,copy,i,{transparent:kind==='alpha',full:true});
      const blob=await toBlob(out);out.width=1;out.height=1;return blob;
    };
    try{
      if(kind==='zip')file(await pagesZip(one,n),'笔迹-'+n+'页.zip');
      else file(await one(index),'笔迹-'+(index+1)+(kind==='alpha'?'-透明':'')+'.png');
      if(progress.isConnected)dismiss();toast('图片已经生成。');
    }catch(e){progress.textContent=e.message;$$('[data-kind]').forEach(b=>b.disabled=false);}
  });
};

// 草稿只由用户显式下载。记忆当前编辑快照用于退出提醒，不写入浏览器存储。
let savedDraftMark='',savedPaper=null;
function draftMark(){
  return JSON.stringify([s.example==='custom'?s.text:null,s.math,s.favorites,s.drawings,s.calibrated,
    s.batchChars,s.photoPreset?null:s.pic,s.size,s.weight,s.jitter,s.leading]);
}
function markSaved(){
  savedDraftMark=draftMark();
  savedPaper=s.photoPreset?null:s.image;
}
function pendingDraft(){
  return ready&&((s.photoPreset?null:s.image)!==savedPaper||draftMark()!==savedDraftMark);
}
window.addEventListener('beforeunload',e=>{
  if(!pendingDraft())return;
  e.preventDefault();e.returnValue=true;
});
window.addEventListener('keydown',e=>{
  if(!(e.ctrlKey||e.metaKey)||e.altKey||e.shiftKey||e.key.toLowerCase()!=='s'||!ready)return;
  e.preventDefault();
  if(e.repeat)return;
  if($('inkpad')||$('calPad')||$('reviewSamples')){
    if($('dialog').open){toast('请先应用或收录本次手写，再保存草稿。');return;}
  }
  saveDraft();
});
function saveDraft(){
  const {image,...data}=s;
  const out={format:'HandFont-note-1',...data};
  if(!s.photoPreset)out.photo=image.toDataURL('image/jpeg',.95);
  file(new Blob([JSON.stringify(out)],{type:'application/json'}),'笔迹草稿.json');
  markSaved();
  toast(!s.photoPreset?'草稿内含导入的纸张照片，请妥善保存。':'已将草稿保存为本地 JSON 文件。');
}
$('save').onclick=saveDraft;
$('open').onclick=()=>$('draft').click();
const validColor=c=>typeof c==='string'&&/^#[a-fA-F0-9]{6}$/.test(c);
async function loadDraft(f) {
  if(f.size>55*1024**2)throw Error('草稿超过 55 MB');
  const d=JSON.parse(await f.text());
  const check=ok=>{if(!ok)throw Error('草稿损坏或版本不匹配');};
  check(d&&d.format==='HandFont-note-1'&&typeof d.text==='string'&&d.text.length<=18000&&validColor(d.ink));
  check(['photo','grid','plain','lined'].includes(d.paper));
  const safe=defaults();
  safe.batchChars=typeof d.batchChars==='string'?Supplement.normalize(d.batchChars):'';
  for(const [key,,lo,hi] of mainRanges){check(Number.isFinite(d[key]));safe[key]=clip(d[key],lo,hi);}
  for(const [key,,lo,hi] of mathRanges){check(Number.isFinite(d.math[key]));safe.math[key]=clip(d.math[key],lo,hi);}
  const pic=d.pic;
  check(pic&&['ruled','grid','blank'].includes(pic.kind)&&validColor(pic.ink)&&PhotoPaper.valid(pic.quad));
  check(pic.quad.every(p=>Array.isArray(p)&&p.length===2&&p.every(v=>v>=0&&v<=1))&&Number.isFinite(pic.confidence));
  check(Number.isInteger(pic.rows)&&pic.rows>=1&&pic.rows<=65&&Number.isInteger(pic.cols)&&pic.cols>=2&&pic.cols<=80);
  let image=photoOriginal;
  if(d.photo){
    check(typeof d.photo==='string'&&d.photo.startsWith('data:image/jpeg;base64,'));
    const img=await loadImage(d.photo);
    check(img.width*img.height<=18000000+15000&&Math.max(img.width,img.height)<=6500);
    image=off(img.width,img.height);image.getContext('2d').drawImage(img,0,0);
  }
  const drawings={},favorites={};
  for(const k of Object.keys(calItems)){
    const data=d.calibrated?.[k];
    if(!data)continue;
    safe.calibrated[k]={};
    for(const [param,,low,high] of mathRanges)if(Number.isFinite(data[param]))safe.calibrated[k][param]=clip(data[param],low,high);
  }
  let points=0;
  for(const [char,lines] of Object.entries(d.drawings||{})){
    if(lines?.mask){
      check(/^\p{Script=Han}$/u.test(char)&&typeof lines.mask==='string'&&lines.mask.length===34136);
      const alpha=atob(lines.mask);
      check(alpha.length===25600&&/[\x80-\xff]/.test(alpha));
      drawings[char]={mask:lines.mask};
      continue;
    }
    check(/^\p{Script=Han}$/u.test(char)&&Array.isArray(lines)&&lines.length&&lines.length<=160);
    for(const line of lines){
      check(Array.isArray(line)&&line.length&&line.every(p=>Array.isArray(p)&&p.length===2&&p.every(v=>Number.isFinite(v)&&v>=0&&v<=1)));
      points+=line.length;check(points<600000);
    }
    drawings[char]=lines;
  }
  for(const [ch,i] of Object.entries(d.favorites||{})){
    if(freal(ch)&&Number.isInteger(i)&&i>=0&&i<=(D.alt[ch]||'').length)favorites[ch]=i;
  }
  Object.assign(s,safe,{text:d.text,example:examples[d.example]===d.text?d.example:'custom',page:0,tint:false,zoom:1,
    paper:d.paper,ink:d.ink,seed:Number.isSafeInteger(d.seed)?d.seed:82,photoPreset:!d.photo,pic,image,drawings,favorites,handles:false});
  lastPaperInk=palette[0][0];sync();render();markSaved();
}
$('draft').onchange=async e=>{
  const f=e.target.files[0];e.target.value='';if(!f)return;
  try{await loadDraft(f);toast('已载入草稿。');}catch(err){toast('无法打开草稿，'+err.message);}
};
async function start(){
  try {
    const face=new FontFace('HandFontPreview',decode64(D.font));
    const [,img]=await Promise.all([face.load(),loadImage(D.paper)]);
    document.fonts.add(face);await document.fonts.ready;
    photoOriginal=s.image=img;D.font='';D.paper='';
    ready=true;
    sync();render();markSaved();
    document.documentElement.dataset.ready='1';
  }catch(err){$('loading').textContent='载入失败，请用新版 Chrome 或 Edge 打开。'+err.message;console.error(err);}
}
