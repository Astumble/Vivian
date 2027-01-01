/* Single model tests only. Draw the exact four payloads emitted by the child.
   Coordinates and labels come from the current frame. Never replay a sample. */
(()=>{
'use strict';
const el=id=>document.getElementById(id);
const number=n=>Number(n.toPrecision(4)).toString();
const ink='#314861',blue='#126fb5',red='#b34a19',grid='#dfe8ef';
const clamp=(x,max)=>Math.min(max,Math.max(0,x));
const finiteRow=v=>Array.isArray(v)&&v.length&&v.every(Number.isFinite);
const xy=v=>finiteRow(v)&&v.length>=2;

function draw(canvas,d){
 const w=canvas.clientWidth,h=canvas.clientHeight,r=Math.min(window.devicePixelRatio||1,2);
 canvas.width=Math.round(w*r);canvas.height=Math.round(h*r);
 if(w<80||h<40||!d?.values?.length)return;
 const c=canvas.getContext('2d'),a=d.values,labels=d.labels||[],n=a.length;
 c.scale(r,r);
 c.font='11px "Segoe UI","Microsoft YaHei UI",sans-serif';
 function text(s,x,y,align='left',width=w,color=ink){
  c.fillStyle=color;c.textAlign=align;c.fillText(String(s),x,y,width);
 }
 function line(x,y,X,Y,color=grid){
  c.strokeStyle=color;c.beginPath();c.moveTo(x,y);c.lineTo(X,Y);c.stroke();
 }
 function dot(x,y,color=blue){
  c.fillStyle=color;c.beginPath();c.arc(x,y,2.7,0,Math.PI*2);c.fill();
 }
 if(d.kind==='heat'){
  const m=a[0]?.length;
  if(!m||!a.every(row=>finiteRow(row)&&row.length===m)||d.ri?.length!==n||d.ci?.length!==m)return;
  const left=labels.length?38:31,dx=(w-left-7)/m,dy=(h-23)/n;
  const peak=Math.max(...a.map(row=>Math.max(...row.map(Math.abs))));
  const colLabels=labels.length===d.shape.at(-1);
  for(let j=0;j<n;j++){
   const y=3+j*dy;
   if(!(j%Math.ceil(15/dy)))text(labels[d.ri[j]]??d.ri[j],left-4,y+dy/2+4,'right',left-6);
   for(let i=0;i<m;i++){
    const v=a[j][i],x=left+i*dx,weight=peak?Math.sqrt(Math.abs(v)/peak):0;
    c.fillStyle='#f1f6fa';c.fillRect(x,y,dx,dy);
    c.fillStyle=v<0?red:blue;c.globalAlpha=weight;
    c.fillRect(x,y,Math.max(dx-.4,1),Math.max(dy-.4,1));c.globalAlpha=1;
    if(dx>39&&dy>15)text(number(v),x+dx/2,y+dy/2+4,'center',dx-4,weight>.65?'#fff':ink);
   }
  }
  for(let i=0;i<m;i+=Math.ceil(27/dx)){
   text(colLabels?labels[d.ci[i]]:d.ci[i],left+(i+.5)*dx,h-4,'center',26);
  }
  return (x,y)=>{
   const j=Math.floor((y-3)/dy),i=Math.floor((x-left)/dx);
   if(i<0||i>=m||j<0||j>=n)return '';
   return '行 '+d.ri[j]+' '+(labels[d.ri[j]]??'')+' · 列 '+d.ci[i]+' '+(colLabels?labels[d.ci[i]]:'')+' = '+a[j][i];
  };
 }
 if(d.kind==='points'){
  if(!a.every(xy)||d.previous&&(!d.previous.every(xy)||d.previous.length!==n))return;
  const both=a.concat(d.previous||[]);
  const factor=k=>Math.max(...both.map(row=>Math.abs(row[k])))||1;
  const sx=(w/2-18)/factor(0),sy=(h/2-14)/factor(1);
  const project=p=>[w/2+p[0]*sx,h/2-p[1]*sy];
  const points=a.map(project);
  line(w/2,0,w/2,h);line(0,h/2,w,h/2);
  points.forEach(([x,y],i)=>{
   if(d.previous){
    const prev=project(d.previous[i]);line(...prev,x,y,red);dot(...prev,'#bbcedb');
   }else if(i)line(...points[i-1],x,y,'#8fb7d4');
   dot(x,y,i===n-1?red:blue);
   if(n<16)text(labels[i]??i,x+4,y-3,'left',36);
  });
  return (x,y)=>{
   const dist=points.map(([u,v])=>Math.hypot(u-x,v-y)),i=dist.indexOf(Math.min(...dist));
   return dist[i]<18?(labels[i]??i)+' · '+a[i].join(', '):'';
  };
 }
 if(!finiteRow(a))return;
 if(d.kind==='bars'){
  const lo=Math.min(0,...a),span=Math.max(0,...a)-lo;
  const left=Math.min(130,w*.34),dy=h/n,X=v=>left+(w-left-60)*(v-lo)/(span||1);
  for(let i=0;i<n;i++){
   const y=dy*(i+.5),v=a[i];
   c.fillStyle='#eaf1f7';c.fillRect(left,y-dy*.21,w-left-60,dy*.42);
   c.fillStyle=v<0?red:blue;c.fillRect(Math.min(X(0),X(v)),y-dy*.21,Math.abs(X(v)-X(0)),dy*.42);
   if(i%Math.ceil(13/dy)===0){
    text(labels[i]??i,2,y+4,'left',left-6);text(number(v),w-2,y+4,'right',54);
   }
  }
  return (x,y)=>{const i=clamp(Math.floor(y/dy),n-1);return (labels[i]??i)+' = '+a[i]};
 }
 if(d.kind!=='curve')return;
 const left=54,bottom=h-21,hi=Math.max(...a),lo=Math.min(...a);
 const X=i=>left+i*(w-left-10)/Math.max(1,n-1);
 const Y=v=>hi===lo?h/2:bottom-(v-lo)*(bottom-11)/(hi-lo);
 const count=hi===lo?1:4;
 for(let j=0;j<count;j++){
  const v=lo+j*(hi-lo)/Math.max(1,count-1),y=Y(v);
  line(left,y,w-8,y);text(number(v),left-6,y+4,'right',left-8);
 }
 const ticks=Math.min(n,Math.max(2,Math.floor((w-left)/52)));
 for(let i=0;i<ticks;i++){
  const j=Math.round((n-1)*i/Math.max(1,ticks-1));
  text(labels[j]??j,X(j),h-4,j===n-1?'right':'center',46);
 }
 c.strokeStyle=d.name.includes('梯度')?red:blue;
 c.lineWidth=1.5;c.beginPath();
 a.forEach((v,i)=>c.lineTo(X(i),Y(v)));c.stroke();
 if(n<32)a.forEach((v,i)=>dot(X(i),Y(v),c.strokeStyle));
 dot(X(n-1),Y(a[n-1]),red);
 return x=>{
  const i=clamp(Math.round((x-left)*(n-1)/(w-left-10)),n-1);return (labels[i]??i)+' = '+a[i];
 };
}

// A single visible timeline. References point to the current run, never a file.
let active=null,paintQueued=false;
const observer=new ResizeObserver(schedule);
function detach(){
 observer.disconnect();
 active=null;
}
function schedule(){
 if(paintQueued||!active)return;
 paintQueued=true;
 requestAnimationFrame(()=>{paintQueued=false;if(active?.box.isConnected)paint()});
}
function selectFrame(i,follow=false){
 active.follow=follow;
 active.index=clamp(i,active.frames.length-1);
 schedule();
 updateLabels();
}
function updateLabels(){
 const {frames,index,follow}=active,f=frames[index];
 el('svSeek').max=frames.length-1;el('svSeek').value=index;
 el('svSeek').disabled=frames.length<2;
 el('svPrev').disabled=!index;el('svNext').disabled=index===frames.length-1;
 el('svLatest').setAttribute('aria-pressed',String(follow));
 el('svCounter').textContent=(index+1)+' / '+frames.length+' 帧';
 el('svCaption').textContent=(follow?'':'已停在第 '+(index+1)+' 帧 · ')+f.title+' · +'+f.ms+' ms';
 el('svMetrics').textContent=Object.entries(f.metrics||{}).map(([k,v])=>k+' '+v).join('　');
}
function zoom(i){
 const {tiles,box}=active;
 const expand=!tiles[i].classList.contains('sv-big');
 tiles.forEach((t,j)=>{
  t.classList.toggle('sv-big',expand&&i===j);
  t.hidden=expand&&j!==i;
  const btn=t.querySelector('button');
  btn.textContent=expand?'还原':'⤢';
  btn.title=(expand?'还原':'放大')+'第 '+(j+1)+' 图';
  btn.setAttribute('aria-label',btn.title);
 });
 box.querySelector('.sv-grid').classList.toggle('sv-wide',expand);
 schedule();
}
function paint(){
 const f=active.frames[active.index];
 active.tiles.forEach((t,i)=>{
  if(t.hidden)return;
  const group=f.panels[i],picker=t.querySelector('select'),canvas=t.querySelector('canvas');
  const names=group.map(d=>d.name),key=JSON.stringify(names);
  if(picker.dataset.menu!==key){
   const last=picker.selectedOptions[0]?.text;
   picker.replaceChildren(...names.map((name,j)=>new Option(name,j)));
   picker.selectedIndex=Math.max(0,names.indexOf(last));picker.dataset.menu=key;
   picker.disabled=group.length<=1;
  }
  const d=group[picker.selectedIndex];
  const note=t.querySelector('small');
  const hit=draw(canvas,d);
  t.toggleAttribute('data-empty',!hit);
  const sampled=d?.kind==='heat'&&(d.ri.length<d.shape[0]||d.ci.length<d.shape.at(-1));
  const dims=d?.shape?.join(' × ');
  const hint=hit?[dims,sampled?'等距抽样':'',d.note||'悬停查看数值'].filter(Boolean).join(' · '):'本帧未上报可绘制的数据';
  const label=d?.name||'无数据';
  picker.title=label;canvas.setAttribute('aria-label',label+' '+hint);
  note.textContent=hint;note.title=hint;
  canvas.onpointermove=e=>{
   const readout=hit?.(e.offsetX,e.offsetY)||hint;
   note.textContent=readout;note.title=readout;
  };
  canvas.onpointerleave=()=>{note.textContent=hint;note.title=hint};
 });
}
function mount(frames){
 const box=document.createElement('div');box.className='sv-board';
 box.innerHTML='<div class="sv-controls"><button id="svPrev" aria-label="上一帧">‹</button>'+
   '<input id="svSeek" type="range" min="0" aria-label="选择本轮采样帧">'+
   '<button id="svNext" aria-label="下一帧">›</button><span id="svCounter"></span>'+
   '<button id="svLatest">跟随最新</button></div><div class="sv-status"><strong id="svCaption"></strong>'+
   '<span id="svMetrics"></span></div><div class="sv-grid">'+
   Array.from({length:4},(_,i)=>'<section class="sv-tile">'+
    '<div><b>0'+(i+1)+'</b><select aria-label="第 '+(i+1)+' 图观测量"></select>'+
    '<button class="sv-zoom" title="放大第 '+(i+1)+' 图" aria-label="放大第 '+(i+1)+' 图">⤢</button></div>'+
    '<canvas></canvas><small></small></section>').join('')+'</div>';
 const tiles=[...box.querySelectorAll('.sv-tile')];
 active={box,tiles,frames,follow:true,index:frames.length-1};
 tiles.forEach((t,i)=>{
  t.querySelector('button').onclick=()=>zoom(i);
  t.querySelector('canvas').ondblclick=()=>zoom(i);
  t.querySelector('select').onchange=schedule;
  observer.observe(t.querySelector('canvas'));
 });
 box.querySelector('#svPrev').onclick=()=>selectFrame(active.index-1);
 box.querySelector('#svNext').onclick=()=>selectFrame(active.index+1);
 box.querySelector('#svSeek').oninput=e=>selectFrame(+e.target.value);
 box.querySelector('#svLatest').onclick=()=>selectFrame(Infinity,true);
}
document.addEventListener('keydown',e=>{
 if(e.key!=='Escape'||!active?.box.offsetWidth||document.querySelector('dialog[open]')||window.M01?.visible)return;
 const i=active.tiles.findIndex(t=>t.classList.contains('sv-big'));
 if(i>=0)zoom(i);
});
function show(frames){
 if(!frames?.length){detach();return}
 if(active?.frames!==frames){detach();mount(frames)}
 const slot=el('singlePanels');
 if(active.box.parentNode!==slot)slot.replaceChildren(active.box);
 selectFrame(active.follow?Infinity:active.index,active.follow);
}
function record(run,e){
 if(!run||e.key!==run.key||run.invalid)return;
 const f=e.scope;
 if(e.uid&&run.uid&&e.uid!==run.uid||e.pid&&run.pid&&e.pid!==run.pid||
    f&&(!run.uid||f.uid!==run.uid||f.pid!==(e.pid||run.pid)||f.key!==run.key||
    f.seq!==run.frames.length+1||!Array.isArray(f.panels)||f.panels.length!==4||
    !f.panels.every(Array.isArray)||!f.panels.some(group=>group.length))){
  run.invalid='本轮请求、进程、帧号或图组不匹配，已停止展示。';
  run.frames=[];return;
 }
 for(const k of ['phase','uid','pid'])if(e[k]!=null)run[k]=e[k];
 if(f){
  const metrics={...f.metrics};
  if(Number.isFinite(e.grad)&&!Object.keys(metrics).some(k=>k.includes('梯度')))metrics['梯度']=e.grad;
  run.frames.push({...f,metrics});
 }
 if(Number.isFinite(e.loss)&&e.step!==run.last){
  run.losses.push(e.loss);if(Number.isFinite(e.val))run.vals.push(e.val);run.last=e.step;
 }
}
function finish(run,result){
 if(run.invalid||!run.frames.length||result.uid!==run.uid||result.pid!==run.pid||
    result.samples!==run.frames.length)return {error:run.invalid||'本轮结果与采样不一致，未作为实测。'};
 result.frames=run.frames;
 if(run.losses.length)Object.assign(result,{curve:run.losses,validation:run.vals});
 return result;
}
const audioKeys=['cam','vad','asr','whisper'],wav='本次选定 WAV';
const candidateHint='首行查询，另起行输入 2～32 条不同候选。仅写一行时按逗号、句号等拆分。';
const hints={
 stage:'输入语句或选择场景，计算分类概率和动作计划。单测不会驱动桌面角色。',
 predict:'使用内置分类短句在本轮训练，再对输入语句分类。选择已有权重时仅推理。',
 bge:candidateHint+' 同次推理按层展示采样。',
 memory:candidateHint+' 本轮临时建库，用第二条候选做上调反馈。',
 cam:'比较所选音频和合成参考音 01 的音色。',
 vad:'逐段计算所选音频的语音概率，查看隐藏状态和记忆状态。',
 asr:'用本机 Paraformer 转写所选音频。若切换到备用模型，本轮报错。',
 whisper:'用本机 Whisper 转写所选音频。只展示运行库实际提供的内部数据。',
 tts:'用本机基础权重和合成参考音生成新语音。点击播放才会发声。',
 tiny:'输入 3～400 字作为本轮训练语料。尾段留作验证，末 32 字内作为续写上下文。'
};
let hooks,hasAudio=false;
const isAudio=k=>audioKeys.includes(k);
function label(k,v){
 if(k==='stage')return Object.hasOwn(hooks.sceneNames,v)?'场景 · '+hooks.sceneNames[v]:'语句 · '+v;
 if(isAudio(k))return v===wav?wav:'合成音 0'+v;
 return v;
}
function field(k){
 const rows=['bge','memory','tiny'].includes(k);
 const control=document.createElement(isAudio(k)?'select':rows?'textarea':'input');
 control.setAttribute('aria-label',hooks.specs[k][0]+'测试输入');
 control.autocomplete='off';control.spellcheck=false;
 if(isAudio(k)){
  control.add(new Option('请选择本轮音频',''));
  if(hasAudio)control.add(new Option(wav,wav));
  hooks.clips.forEach((clip,i)=>control.add(new Option('合成音 0'+(i+1)+' · '+clip,i+1)));
 }else{
  control.maxLength=k==='tts'?60:400;
  if(rows)control.rows=k==='tiny'?2:3;
  control.placeholder=rows?(k==='tiny'?'本次训练与续写的短文':'查询\n候选一\n候选二'):'输入本次测试语句';
  if(k==='stage')control.placeholder='输入语句，或在右侧选择场景';
 }
 control.value=hooks.values[k]||'';
 return control;
}
function scenePicker(input){
 const scene=document.createElement('select');
 scene.setAttribute('aria-label','选择预设场景或输入语句');
 scene.add(new Option('自填语句',''));
 for(const [value,name] of Object.entries(hooks.sceneNames))scene.add(new Option(name,value));
 const sync=()=>{scene.value=Object.hasOwn(hooks.sceneNames,input.value)?input.value:''};
 scene.className='sv-scene';input.addEventListener('input',sync);sync();
 scene.onchange=()=>{input.value=scene.value;input.dispatchEvent(new Event('input'));input.focus()};
 return scene;
}
function problem(k,v){
 if(!v)return '请先选择或填写本次测试输入';
 if(isAudio(k)&&v===wav&&!hasAudio)return '请重新选择本次 WAV';
 if(k==='tiny'&&([...v].length<3||new Set(v).size<2))return '至少输入 3 字，包含两种不同字符';
 if(k==='bge'||k==='memory'){
  const [query,...lines]=v.split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
  const n=new Set(lines.length?lines:query.split(/[，,。；;！？!?]+/).map(x=>x.trim()).filter(Boolean)).size;
  if(n<2||n>32)return '请在查询下另起行填写 2～32 条不同候选';
 }
 return '';
}
function wire(config){
 hooks=config;
 const add=(id,name,click)=>{
  const b=document.createElement('button');b.id=id;b.textContent=name;b.onclick=click;
  el('all').before(b);
 };
 add('svWork','工作台现场',hooks.live);
 add('svClear','清空本轮',hooks.clear);
}
function input(k,busy){
 const old=el('value'),control=field(k);
 control.id='value';control.disabled=busy;old.replaceWith(control);
 if(k==='stage'){
  const scene=scenePicker(control);scene.disabled=busy;control.after(scene);
 }
 if(isAudio(k)){
  const note=document.createElement('div');note.className='sv-audio';
  note.innerHTML='<div>仅在内存中供音色、语音活动和两项识别复用，换版本或清除即失效。'+
    'WAV · 16 位 PCM · 单/双声道 · 8～48 kHz · 0.45～10 秒 · ≤ 2 MiB</div>'+
    '<button id="svPick">'+(hasAudio?'改选 WAV':'选择 WAV')+'</button>'+
    (hasAudio?'<button id="svClearAudio">清除 WAV</button>':'');
  control.parentNode.after(note);
  for(const b of note.querySelectorAll('button'))b.disabled=busy;
  el('svPick').onclick=()=>hooks.send('pick_audio');
  if(hasAudio)el('svClearAudio').onclick=()=>audio({ok:false,message:'已清除 WAV'},k);
 }
 return control;
}
function audio(msg,k){
 hasAudio=!!msg.ok;
 if(!hasAudio)hooks.send('clear_audio');
 for(const item of audioKeys)if(hooks.values[item]===wav)hooks.edit(item,'');
 if(hasAudio&&isAudio(k))hooks.edit(k,wav);
 hooks.refresh();hooks.toast(msg.message);
}
function batch(){
 const dlg=document.createElement('dialog');dlg.id='svBatch';dlg.setAttribute('aria-label','依次测试全部');
 dlg.innerHTML='<div class="line"><strong>依次测试全部 · 本轮输入</strong><button>关闭 ×</button></div>'+
  '<p>按下面的顺序逐项启动独立进程。'+(hasAudio?'可在四项音频测试中选择本次 WAV。':'需要自选 WAV 时，先在单项音频页选取。')+'</p>';
 dlg.querySelector('button').onclick=()=>dlg.close();
 dlg.onclose=()=>dlg.remove();
 const fields={};
 for(const [k,[name]] of Object.entries(hooks.specs)){
  const row=document.createElement('div');row.className='sv-pair';
  const title=document.createElement('b');title.textContent=name;
  const control=field(k);control.dataset.svKey=k;fields[k]=control;
  const note=document.createElement('small');note.textContent=hints[k];
  row.append(title,control);
  if(k==='stage')row.append(scenePicker(control));
  row.append(note);dlg.append(row);
 }
 const foot=document.createElement('div');foot.className='sv-batch-footer';
 foot.innerHTML='<span class="err" role="status"></span><button class="primary">开始逐项测试</button>';
 foot.querySelector('button').onclick=()=>{
  for(const [k,control] of Object.entries(fields)){
   const reason=problem(k,control.value.trim());
   if(reason){foot.querySelector('span').textContent=hooks.specs[k][0]+' · '+reason;control.focus();return}
  }
  for(const [k,control] of Object.entries(fields))hooks.edit(k,control.value.trim());
  dlg.close();hooks.refresh();hooks.start(Object.keys(fields));
 };
 dlg.append(foot);document.body.append(dlg);dlg.showModal();
}
function reset(){
 detach();hasAudio=false;el('svBatch')?.close();
 if(!hooks)return;
 for(const k of Object.keys(hooks.values))hooks.values[k]='';
 el('out').replaceChildren();el('config').replaceChildren();el('list').replaceChildren();
}
window.singleView={detach,show,record,finish,reset,wire,label,input,batch,audio,problem,hints,
 usesAudio:(k,v)=>isAudio(k)&&v===wav};
})();
