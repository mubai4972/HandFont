/* 在浏览器中用笔迹的几何关系测量参数。由使用者确认后写入草稿。 */
const calItems={
  root:['根号','√x','画一个勾和横线，在横线下另写 x，留出习惯的空隙。','\\sqrt{x}'],
  frac:['分数','a / b','上方写 a，下方写 b，在两者之间单独画一条横线。','\\frac{a}{b}'],
  times:['乘号','a × b','在同一行写 a、交叉的乘号和 b，三部分留出间隔。','a\\times b'],
  dot:['点乘','a · b','在 a 与 b 中间轻点一下，或依照习惯稍稍描粗。','a\\cdot b'],
  space:['空格','ab cd','四个字母分开写，b 和 c 之间留出通常的词间空格。','\\text{ab cd}']
};
function calibrateUI(){
  modal('手写校准','<div class="row filters" id="calKeys"></div><div class="between" id="calTip"><b></b><p></p></div><canvas id="calPad" width="1360" height="640" aria-label="手写数学短式"></canvas><div class="between" id="penTools"><div class="row"><button class="bare" id="calUndo">撤回一笔</button><button class="bare" id="calClear">清空</button></div><div class="row"><label for="penSize">笔宽</label><input type="range" min="0.65" max="2.0" step=".05" value="1" id="penSize"></div></div><div id="measureRes"><p>按示例书写，用鼠标、触控笔或手指均可。测量后可预览差异。</p></div><div class="dialfoot"><button class="outline" id="calBack">返回微调</button><button class="outline" id="measure">测量</button><button class="solid" id="calApply" disabled>采用此结果</button></div>');
  let mode='root',lines=[],pending=null,active=null,weight=1;
  const pad=$('calPad'),ctx=pad.getContext('2d'),res=$('measureRes');
  function update(){
    pending=null;$('calApply').disabled=true;
    res.innerHTML='<p>辅助线仅供定位。测量数值以字号为单位，乘号和点乘用相对大小表示。</p>';
    ctx.setTransform(400,0,0,400,0,0);ctx.clearRect(0,0,3.4,1.6);
    ctx.save();
    ctx.strokeStyle='#acbfb6';ctx.lineWidth=.006;ctx.setLineDash([.023,.022]);
    const h=(y,l=.21,r=3.19)=>{ctx.beginPath();ctx.moveTo(l,y);ctx.lineTo(r,y);ctx.stroke();};
    if(mode==='frac'){h(.72,1.10,2.30);}
    else{h(1.12);ctx.strokeStyle='#d3d9ce';h(.65);}
    ctx.restore();
    ctx.strokeStyle=s.ink;ctx.lineWidth=.036*weight;ctx.lineCap='round';ctx.lineJoin='round';
    for(const stroke of lines){
      const [x,y]=stroke[0];
      ctx.beginPath();ctx.moveTo(x,y);
      if(stroke.length===1)ctx.lineTo(x+.0001,y);
      for(const p of stroke.slice(1))ctx.lineTo(...p);
      ctx.stroke();
    }
  }
  function selectCal(k){
    mode=k;lines=[];active=null;
    $('calTip').firstChild.textContent=calItems[k][1];
    $('calTip').lastChild.textContent=calItems[k][2];
    $$('[data-cal]').forEach(el=>el.classList.toggle('selected',el.dataset.cal===mode));
    update();
  }
  for(const [key,item] of Object.entries(calItems)){
    const b=document.createElement('button');b.textContent=item[0];b.dataset.cal=key;
    b.onclick=()=>selectCal(key);$('calKeys').append(b);
  }
  $('calBack').onclick=()=>$('mathsettings').click();
  $('calUndo').onclick=()=>{lines.pop();update();};
  $('calClear').onclick=()=>{lines=[];update();};
  $('penSize').oninput=e=>{weight=+e.target.value;update();};
  const locate=e=>{
    const b=pad.getBoundingClientRect();
    return [clip(3.4*(e.clientX-b.left)/b.width,.025,3.375),clip(1.6*(e.clientY-b.top)/b.height,.025,1.575)];
  };
  pad.onpointerdown=e=>{
    if(active!==null||lines.length>=60)return;
    pad.setPointerCapture(e.pointerId);active=e.pointerId;lines.push([locate(e)]);update();
  };
  pad.onpointermove=e=>{
    if(e.pointerId!==active)return;
    const stroke=lines.at(-1);
    for(const it of (e.getCoalescedEvents?.()||[e])){
      const v=locate(it);if(stroke.length<2000&&dist(stroke.at(-1),v)>.003)stroke.push(v);
    }
    update();
  };
  pad.onpointerup=pad.onpointercancel=pad.onlostpointercapture=()=>{active=null;};
  $('measure').onclick=()=>{
    const r=InkCal.measure(mode,lines,weight);
    res.innerHTML='<p>'+escapeText(r.message)+'</p>';
    pending=r.ok?r.values:null;
    $('calApply').disabled=!r.ok;
    if(!r.ok)return;
    const fields=Object.entries(pending).map(([key,v])=>{
      const [key1,label,low,high,step,format]=mathRanges.find(item=>item[0]===key);
      return label+'　'+format(s.math[key])+' → '+format(v);
    });
    res.innerHTML+='<div class="measCompare"><div>当前<canvas width="360" height="146"></canvas></div><div>实测<canvas width="360" height="146"></canvas></div></div><p>'+fields.join('　')+'</p>';
    $$('.measCompare canvas').forEach((can,i)=>formulaProof(can,calItems[mode][3],74,i?pending:{}));
  };
  $('calApply').onclick=()=>{
    if(!pending)return;
    Object.assign(s.math,pending);
    s.calibrated[mode]={...pending};
    render();
    $('calApply').disabled=true;res.innerHTML='<p>已应用到当前试写。可切换另一项继续测量，或返回微调。保存草稿后可重复使用。</p>';
  };
  selectCal('root');
}
