/* 补写纸按字序核验。候选不直接写进字库，先由用户勾选。 */
const typical=()=>unique('我你他她它们这那是在人说来去到想后可很还都也让给看做过下把会没将多好天里出用回心日月年写手笔迹纸文字数学物理计算测试公式因为所以如果还有需要时间今天明天努力谢谢自己希望记录生活'+D.han);
const missingFirst=()=>Supplement.normalize([...typical(),...D.han].filter(c=>!freal(c)&&!s.drawings[c]).join(''));
const personalList=()=>Supplement.normalize([...doc.gen,...doc.other].filter(c=>!s.drawings[c]).join(''));
function toMask(c) {
  const a=c.getContext('2d').getImageData(0,0,160,160).data;
  const bytes=new Uint8Array(25600);
  for(let i=0;i<bytes.length;i++)bytes[i]=a[i*4+3];
  return {mask:btoa(String.fromCharCode(...bytes))};
}
$('batch').onclick=()=>{
  if(!ready)return;
  render();
  let img=null,measured=null,q=null,letters='';
  modal('补字纸','<p>按提示一格一字。打印后用黑色或蓝黑色笔填写，拍照时保留四角圆心和上下的批次码。留空的格子会跳过。</p>'+
    '<div class="row filters" id="listButtons"><button id="recommended">推荐 80 字</button><button id="fromText">正文缺字</button><button id="manual">自选文字</button></div>'+
    '<textarea id="batchText" maxlength="500" aria-label="补写汉字" placeholder="输入或粘贴要补写的汉字"></textarea><p id="batchLabel"></p>'+
    '<div class="between"><button id="getSheet" class="outline">'+icon('down')+'下载 A4 补字纸</button><button class="solid" id="scanSheet">'+icon('photo')+'导入填好的照片</button></div>'+
    '<input id="scanInput" type="file" accept="image/jpeg,image/png,image/webp,image/avif" hidden>'+
    '<p id="batchNote">使用自选文字时请保存草稿，方便下次核对字序。</p><div id="batchResult"></div>');
  const area=$('batchText'),result=$('batchResult'),message=$('batchNote');
  function refresh(){
    letters=Supplement.normalize(area.value);
    const n=[...letters].length;
    s.batchChars=letters;
    $('batchLabel').textContent=n?(n+' 个不重复汉字 · 批次 '+Supplement.batch(letters)+(n===80?' · 取前 80 个':'')):'请先填写汉字。';
    $('getSheet').disabled=$('scanSheet').disabled=!n;
    measured=null;img=null;q=null;result.replaceChildren();
    message.textContent='自选字序可保存到草稿中。再次导入时，字序须与打印的补字纸一致。';
  }
  function choose(text){
    area.value=text;
    refresh();
  }
  $('recommended').onclick=()=>choose(Supplement.normalize([...typical(),...D.han].filter(c=>!freal(c)).join('')));
  $('fromText').onclick=()=>{
    choose(personalList());
    if(!letters)message.textContent='正文的汉字均有原迹。可改用推荐字表或自行选字。';
  };
  $('manual').onclick=()=>{choose('');area.focus();};
  area.oninput=refresh;
  choose(s.batchChars||missingFirst());
  $('getSheet').onclick=async()=>{
    area.value=letters;
    file(await toBlob(Supplement.template(letters)),'补字纸-'+Supplement.batch(letters)+'.png');
    message.textContent='已生成 2100 × 2970 图片，请按 A4 纵向适应页面打印。可保存草稿以保留本次字序。';
  };
  $('scanSheet').onclick=()=>$('scanInput').click();
  $('scanInput').onchange=async e=>{
    const f=e.target.files[0];e.target.value='';if(!f)return;
    if(!/^image\/(jpeg|webp|png|avif)$/.test(f.type)||f.size>40*1024**2){message.textContent='请选择 40 MB 内的 JPG、PNG、AVIF 或 WebP 照片。';return;}
    const url=URL.createObjectURL(f);
    try{
      message.textContent='正在本机定位格子…';
      const image=await loadImage(url);
      const k=Math.min(1,3500/Math.max(image.width,image.height));
      img=off(image.width*k,image.height*k);
      const c=img.getContext('2d');c.fillStyle='#fff';c.fillRect(0,0,img.width,img.height);c.drawImage(image,0,0,img.width,img.height);
      checkPage();
    }catch(err){message.textContent='无法读取这张补字纸。'+err.message;}
    finally{URL.revokeObjectURL(url);}
  };
  function checkPage(quad){
    const report=Supplement.scan(img,letters,quad);
    measured=report;message.textContent=report.message;
    q=report.quad.map(a=>a.slice());
    result.innerHTML='<div class="row"><button class="bare" id="align">'+icon('frame')+'手动对齐四角</button><button class="bare" id="retry">重新自动识别</button></div><div id="reviewSamples"></div>';
    $('retry').onclick=()=>checkPage();
    $('align').onclick=align;
    if(!measured.verified){align();return;}
    const valid=measured.items.filter(t=>!t.empty);
    if(!valid.length)return;
    const panel=$('reviewSamples');
    panel.innerHTML='<p>核对提示字和笔迹。已补写过的字及带提示的字需要手动勾选。</p><div class="review"></div><div class="dialfoot"><button class="bare" id="toggleNone">全部取消</button><button class="solid" id="adopt"></button></div>';
    const chosen=new Set();
    const syncCount=()=>{$('adopt').textContent='收录选中的 '+chosen.size+' 字';$('adopt').disabled=!chosen.size;};
    for(const item of valid){
      const label=document.createElement('label'),ck=document.createElement('input');
      ck.type='checkbox';ck.checked=!item.warning&&!s.drawings[item.char];
      const title=document.createElement('span');title.textContent=item.char+(item.warning?' · 复核':s.drawings[item.char]?' · 替换':'');
      if(item.warning)label.title=item.warning;
      label.classList.toggle('warn',!!item.warning);
      label.append(ck,title,item.alpha);
      ck.onchange=()=>{if(ck.checked)chosen.add(item);else chosen.delete(item);label.classList.toggle('selected',ck.checked);syncCount();};
      ck.onchange();panel.querySelector('.review').append(label);
    }
    $('toggleNone').onclick=()=>{$$('.review input').forEach(ch=>{ch.checked=false;ch.onchange();});};
    $('adopt').onclick=()=>{
      if(!measured.verified||!chosen.size)return;
      for(const item of chosen)s.drawings[item.char]=toMask(item.alpha);
      const chars=[...chosen].map(i=>i.char).join('');
      dismiss();$('query').value=chars;bankPage=0;current=Array.from(chars)[0];choice=0;
      render();showBank();toast('收录了 '+chosen.size+' 个字，记得保存草稿或下载修订版字体。');
    };
    $('adopt').scrollIntoView({block:'nearest'});
  }
  function align(){
    const panel=$('reviewSamples');
    panel.innerHTML='<p>把四个绿点拖到照片里的四个黑色圆心。批次不匹配时请核对文字顺序。</p><div id="alignFrame"></div><div class="dialfoot"><button class="solid" id="rescan">按圆心重新提取</button></div>';
    const frame=$('alignFrame');
    frame.style.width='min(100%, '+(innerHeight*.49*img.width/img.height)+'px)';
    frame.append(img);
    q.forEach((a,i)=>{
      const dot=document.createElement('button');dot.className='handle';dot.setAttribute('aria-label','补字纸圆心 '+(i+1));
      function draw(){dot.style.left=(100*q[i][0])+'%';dot.style.top=(100*q[i][1])+'%';}
      draw();frame.append(dot);
      dot.onpointerdown=e=>{e.preventDefault();dot.setPointerCapture(e.pointerId);};
      dot.onpointermove=e=>{
        if(!dot.hasPointerCapture(e.pointerId))return;
        const rect=frame.getBoundingClientRect();
        q[i]=[clip((e.clientX-rect.left)/rect.width,0,1),clip((e.clientY-rect.top)/rect.height,0,1)];draw();
      };
    });
    $('rescan').onclick=()=>checkPage(q);
    $('rescan').scrollIntoView({block:'nearest'});
  }
};

