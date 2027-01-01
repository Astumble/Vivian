'use strict';
const $=id=>document.getElementById(id);
const escapeMap={'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'};
const esc=x=>String(x??'').replace(/[&<>"']/g,c=>escapeMap[c]);
const fmt=x=>Number(x).toLocaleString('en-US');
const size=x=>x==null?'—':x<1024?x+' B':x<1024**2?(x/1024).toFixed(1)+' KB':(x/1024**2).toFixed(2)+' MB';
const stat=!!window.snapshot, per=60;
let bridge,data,busy='',tab='summary',page=0,selected=-1,sync={},timer,run=null,results={},which='stage';
const states=['新增','修改','删除','移动'], colors=['#209b86','#5679ce','#da6978','#9374cb'];
const short=p=>p.split('/').pop();
const send=(action,fields={})=>bridge?.command(JSON.stringify({action,...fields}));
const sets=['产品','测试工具','文档','验收产物'];
const count=(items,s)=>items.filter(i=>i.status===s).length;
const groupItems=g=>data.rows.filter(i=>i.group===g);
function toast(t){$('toast').textContent=t;$('toast').hidden=false;clearTimeout(timer);timer=setTimeout(()=>$('toast').hidden=true,5800)}
let embedded=false,experiment=false;
function setEmbedded(open){
 if(stat||!bridge||open===embedded)return;
 embedded=open;
 send('embed',{open,source:$('labMode').value});
}
function updateLabMode(){
 const lab=$('labMode').value==='lab';
 $('backToLive').textContent=lab?'现场向量图':'现场摘要';
 $('backToLive').title=lab?'查看工作台当前会话的真实投影':'查看现场训练指标和检索摘要';
}
function showLiveVectors(){
 embedded=true;
 $('labMode').value='field';
 updateLabMode();
 send('embed',{open:true,source:'field',vectors:true});
}
function showExperiment(open){
 if(open&&!experiment)$('labMode').value='field';
 updateLabMode();
 experiment=open;
 $('experimentBar').hidden=!open;
 $('labSpace').classList.toggle('showLab',open);
 setEmbedded(open&&!workspace.overlay);
 if(!open&&tab==='labSpace')window.monitorUI?.drawLive();
}
const workspace=window.inspectorTabs=createInspectorWorkspace({
 offline:stat,
 onOverlay(open){setEmbedded(experiment&&!open)},
 onSwitch(next,prev){
  const id=next?.id||'none';
  tab=id;
  if(id==='labSpace'||experiment)showExperiment(id==='labSpace');
  const needsSnapshot=['summary','files','models'].includes(id);
  if(!stat)send('watch',{visible:needsSnapshot});
  $('content').hidden=!needsSnapshot||!data;
  $('loader').hidden=!needsSnapshot||!!data;
  if(id==='files'&&data)paintRows();
  if(id==='models'&&data)paintModel();
  if(id==='monitor'){
   if(window.monitorUI?.activate)window.monitorUI.activate(next,prev);
   else window.monitorUI?.draw();
  }else if(prev?.id==='monitor')window.monitorUI?.leave?.();
 }
});
function go(id){workspace.open(id)}
for(const op of ['zip','folder','export','sync','cancel'])$(op).onclick=()=>send(op);
$('lab').onclick=()=>go('labSpace');
$('launchExperiment').onclick=()=>showExperiment(true);
$('backToLive').onclick=()=>$('labMode').value==='lab'?showLiveVectors():showExperiment(false);
$('labMode').onchange=()=>{
 updateLabMode();
 if(embedded)send('embed',{open:true,source:$('labMode').value});
 else setEmbedded(experiment&&!workspace.overlay);
};
$('linkState').onclick=()=>{send('connect');go('monitor')};
function options(id,items,chosen){
 $(id).replaceChildren(...items.map(([k,v])=>new Option(v,k)));
 $(id).value=chosen;
}
function render(d){
 scope?.clear();
 window.singleView?.reset();
 window.monitorUI?.clearManual?.();
 data=d;sync={};results={};run=null;selected=-1;
 $('loader').hidden=true;$('content').hidden=!['summary','files','models'].includes(tab);$('drift').hidden=true;
 $('source').textContent='正在检查当前目录';
 $('sync').disabled=true;$('export').disabled=false;
 const names=d.unsaved?[[0,'当前源码 · 未建基准']]:d.history.map(h=>[h.id,`#${h.id}   ${h.name}  ·  ${h.stamp.slice(5)}`]);
 options('start',[[0,'空基准 · 查看全部'],...names],d.start);
 options('end',names,d.end);
 $('start').disabled=$('end').disabled=stat||!!d.unsaved;
 $('swap').disabled=stat||!d.start;
 $('start').title=d.oldSource||'';$('end').title=d.source||'';
 d.rows.forEach((r,idx)=>r.idx=idx);
 options('group',[['项目','项目文件'],['全部','所有类型'],...sets.map(g=>[g,`${g}  ${fmt(groupItems(g).length)}`])],'项目');
 options('status',[['','全部变化'],...states.map(s=>[s,s])],'');
 options('module',[['','全部模块'],...Array.from(new Set(data.rows.map(r=>r.module))).sort().map(m=>[m,m])],'');
 paintSummary();reset();
 if(stat||busy==='import'||busy==='sync')go('summary');
 else if(workspace.current?.id==='monitor')window.monitorUI?.draw();
 else if(workspace.current?.id==='labSpace')window.monitorUI?.drawLive();
 else if(workspace.current)go(workspace.current.id);
 else $('content').hidden=true;
}
function compare(s,e){if(!stat)send('compare',{start:+s,end:+e})}
$('start').onchange=$('end').onchange=()=>compare($('start').value,$('end').value);
$('swap').onclick=()=>compare(data.end,data.start);
const tasks=[
 ['记忆与偏好','记忆能不能找对资料','用同一个问题查记忆，再把第二条选为更相关，看排名和模型参数是否改变。','memory'],
 ['Live2D 动作','大肥鱼怎样选动作','切换打招呼、安静和安慰，比较同一套权重给出的动作概率。','stage'],
 ['回复预测','不该抢答时会不会抢答','分别输入“你好”和“不要说你好”，核对网络预测和最终放行的候选。','predict'],
 ['语音与训练','语音识别和合成','对同一条合成音做两次识别，或输入一句新话，试听刚生成的波形。','asr'],
 ['工作台界面','界面与工作流','在工作台检查笔记、侧栏和流程图的排列与操作。这一项需要手动体验。',''],
 ['桌面操作','桌面操作与授权','用独立演示的练习窗口检查预览和撤权。测试台不会操作你的桌面。','']
];
function paintSummary(){
 const rows=data.rows.filter(i=>i.group!=='验收产物'),product=groupItems('产品');
 const focus=product.length?'产品':'测试工具', grouped=groupItems(focus);
 const modules=[...new Set(grouped.map(i=>i.module))].map(m=>[m,grouped.filter(i=>i.module===m)]).sort((a,b)=>b[1].length-a[1].length);
 const toolChange=rows.some(i=>i.module==='M01 模型观察台');
 const total=rows.length, lines=k=>rows.reduce((a,r)=>a+(r[k]||0),0);
 const v=data.history.find(h=>h.id===data.end);
 let title=data.unsaved?'当前源码可直接测试，尚未建立文件基准':!data.start?'已建立首次快照':total?`本次有 ${fmt(total)} 个项目文件变动`:'项目文件没有变化';
 const badges=sets.map((g,i)=>{
   const items=groupItems(g),desc=states.map(s=>[s,count(items,s)]).filter(a=>a[1]).map(([s,n])=>s+' '+fmt(n)).join(' · ');
   return `<button class="tile panel ${g===focus?'main':''}" data-group="${g}"><strong>${['产品文件','测试与工具','说明文档','验收产物 · 另列'][i]}</strong><em>↗</em><b>${fmt(items.length)}</b><small>${desc||'没有变化'}</small></button>`;
 }).join('');
 const bars=modules.map(([m,items])=>{
   const parts=states.map((s,i)=>`<i style="width:${100*count(items,s)/modules[0][1].length}%;background:${colors[i]}"></i>`).join('');
   return `<button class="bar" data-module="${esc(m)}"><span>${esc(m)}</span><div class="track">${parts}</div><b>${items.length}</b></button>`;
 }).join('');
 const cards=tasks.filter(([m])=>modules.find(x=>x[0]===m)).map(([m,t,p,key])=>
  `<div class="task"><h3>${t}</h3><p>${p}</p>${!stat&&key?`<button data-model="${key}">去实测 →</button>`:`<button data-module="${m}">查文件 →</button>`}</div>`).join('');
 $('summary').innerHTML=`
  <div class="title"><div><h1>${title}</h1><p>${data.start?`新增 ${count(rows,'新增')}　修改 ${count(rows,'修改')}　删除 ${count(rows,'删除')}　移动 ${count(rows,'移动')}`:(data.unsaved?'同步后仅保留相邻版本的文件对比资料。':'下次导入会以上一次快照为基准。')}　·　可比文本 <b class="ok">+${fmt(lines('plus'))}</b>　<b class="err">−${fmt(lines('minus'))}</b> 行</p></div>
  <button id="browse">查看项目文件 →</button></div>
  <div class="tiles">${badges}</div>
  <div class="cols">
   <article class="panel"><div class="line"><h2>${focus}改动分布</h2><div class="legend">${states.map((s,i)=>`<span style="--c:${colors[i]}">${s}</span>`).join('')}</div></div>
    <div class="bars">${bars||'<p class="empty">本次无产品和工具改动</p>'}</div>
    <div class="aux">按文件路径归类 · 点模块查看具体改动</div>
   </article>
   <article class="panel"><div class="line"><h2>怎么体验这些改动</h2><small>建议检查</small></div>
    ${toolChange?`<div class="task"><h3>M01 特化模型观察台</h3><p>从回复预测开始，输入“你好”和“不要说你好”分别实测，再拖动时间轴对照训练梯度、隐藏状态和候选拦截。</p>${stat?'<button data-group="测试工具">查看改动 →</button>':'<button id="tryScope">打开 M01 →</button>'}</div>`:''}
    ${cards||(!toolChange?'<p class="empty">没有匹配的体验建议，可查看文件清单。</p>':'')}
   </article>
  </div>
  <details class="panel scope"><summary>扫描范围与判断依据　·　新版记录 ${fmt(v.total)} 份文件　·　两版相同 ${fmt(data.same)} 份（含验收产物）</summary>
  <p>以相对路径和 SHA-256 校验文件内容。迁移清单中的原路径、新路径和两份内容指纹全部吻合时，移动后有编辑的文件也能追踪。其余移动按同类唯一的相同内容识别。运行数据和报告目录不进入相邻版本库。</p>
  <p>未显示行数的文件可能是二进制、大文件、敏感文件或验收产物。普通文本仅在桌面测试台内提供逐行查看。版本对比不能判定作者、会话或功能是否通过。</p>
  <p>本次跳过的目录或文件　${Object.entries(data.skipped).map(([k,n])=>esc(k)+' × '+n).join('、')||'无'}</p></details>`;
 $('browse').onclick=()=>filter('项目');
 if($('tryScope'))$('tryScope').onclick=()=>{which='predict';go('models');scope.open(which)};
 document.querySelectorAll('[data-group]').forEach(b=>b.onclick=()=>filter(b.dataset.group));
 document.querySelectorAll('[data-module]').forEach(b=>b.onclick=()=>filter(focus,b.dataset.module));
 document.querySelectorAll('[data-model]').forEach(b=>b.onclick=()=>{which=b.dataset.model;go('models')});
}
function reset(){
 $('query').value='';$('group').value='项目';$('module').value=$('status').value='';page=0;$('rows').scrollTop=0;
}
function filter(group,module=''){reset();$('group').value=group;$('module').value=module;go('files')}
$('reset').onclick=()=>{reset();paintRows()};
for(const id of ['group','status','module','query'])$(id).oninput=()=>{
 if(id==='group')$('module').value='';
 page=0;$('rows').scrollTop=0;paintRows();
};
$('prev').onclick=()=>{page--;$('rows').scrollTop=0;paintRows()};
$('next').onclick=()=>{page++;$('rows').scrollTop=0;paintRows()};
function paintRows(){
 const q=$('query').value.trim().toLowerCase(),g=$('group').value,m=$('module').value,s=$('status').value;
 const items=data.rows.filter(r=>(g==='全部'||g==='项目'&&r.group!=='验收产物'||r.group===g)&&(!m||m===r.module)&&(!s||s===r.status)&&(!q||[r.path,r.fromPath].join(' ').toLowerCase().includes(q)));
 $('count').textContent=fmt(items.length);
 $('filetip').textContent=stat?'点击一行查看文件指纹与大小。逐行差异仅在桌面测试台内查看。':'点击一行查看旧版和新版的逐行差异。验收产物、二进制和受限文件仅展示大小与指纹。';
 $('rows').innerHTML=items.slice(page*per,(page+1)*per).map(r=>`<button class="row" data-index="${r.idx}">
  <div><span class="pill p${r.status}">${r.status}</span></div>
  <div><span class="fn">${esc(short(r.path))}</span><span class="dir">${esc(r.path.slice(0,-short(r.path).length)||'根目录')}</span>${r.fromPath?`<span class="dir">原路径 ${esc(r.fromPath)}${r.oldHash===r.newHash?'':' · 内容有修改'}</span>`:''}</div>
  <div class="soft">${esc(r.module)}</div>
  <div>${r.plus===null?'—':`<span class="ok">+${fmt(r.plus)}</span>　<span class="err">−${fmt(r.minus)}</span>`}</div>
  <div>${size(r.newSize)}</div></button>`).join('')||'<div class="empty">没有符合当前条件的文件。</div>';
 $('range').textContent=`共 ${fmt(items.length)} 份文件`;
 $('prev').disabled=!page;$('next').disabled=(page+1)*per>=items.length;
 $('page').textContent=`${page+1} / ${Math.max(1,Math.ceil(items.length/per))}`;
}
$('rows').onclick=e=>{
 const button=e.target.closest('[data-index]');if(!button)return;
 selected=+button.dataset.index;const r=data.rows[selected];
 const unchangedMove=r.fromPath&&r.oldHash===r.newHash;
 $('path').textContent=(r.fromPath&&!unchangedMove?'移动并修改':r.status)+' · '+r.path;
 $('hash').innerHTML=(r.fromPath?'原路径 '+esc(r.fromPath)+'<br>':'')+['old','new'].map((k,i)=>
  `${i?'新版':'旧版'}　${size(r[k+'Size'])}　<code>${r[k+'Hash']||'无文件'}</code>`).join('<br>');
 $('code').textContent=stat?'离线清单不含文件正文。':unchangedMove?'内容相同，仅位置或名称变化。':r.plus==null?'仅比较文件指纹和大小。':'正在读取逐行差异…';
 if(!stat&&!unchangedMove&&r.plus!=null)send('detail',{index:selected});
 $('detail').showModal();
};
$('close').onclick=()=>$('detail').close();
function showDiff(m){
 if(selected!==m.index)return;
 $('code').innerHTML=m.text.split('\n').map(l=>`<span class="${({'+':'plus','-':'minus','@':'at'})[l[0]]||''}">${esc(l)||' '}</span>`).join('');
 $('code').scrollTop=0;
}

const scope=window.M01;
const {specs,clips,sceneNames}=scope||{specs:{}};
const values=Object.fromEntries(Object.keys(specs).map(k=>[k,'']));
function editInput(k,v){
 values[k]=v;
 delete results[k];scope?.clear(k);window.monitorUI?.clearManual?.(k);paintList();
}
scope?.bind({
 select:k=>{which=k;paintModel()},
 value:k=>values[k],
 changed:(k,v)=>{
  if(k!==which||!$('value')){editInput(k,v);return}
  $('value').value=v;
  $('value').dispatchEvent(new Event('input'));
 },
 start:(k,v)=>{which=k;values[k]=v;startTests([k])},
 blocked:k=>sync.error||(!sync.models?'正在核对模型文件':sync.models[k].missing.length?'缺少 '+sync.models[k].missing.join('、'):''),
 cancel:()=>send('cancel')
});
$('scope').onclick=()=>scope?.open(run?.key||which);
const inputName=(k,v)=>window.singleView.label(k,v);
if(!stat)window.singleView?.wire({
 specs,clips,sceneNames,values,send,toast,live:()=>go('monitor'),
 edit:editInput,refresh:paintModel,start:startTests,
 clear:()=>{
  if(busy||run)return;
  scope.clear();results={};send('clear_audio');window.monitorUI?.clearManual?.();window.singleView.reset();paintModel();
 }
});
function syncState(msg){
 const previous=sync;
 sync=msg;
 $('sync').disabled=!!msg.error||!!busy;
 $('source').innerHTML=msg.error?'本机目录不可用':`<strong class="${msg.drift.length?'warn':'ok'}">● ${msg.drift.length?msg.drift.length+' 处待同步':'产品文件已核对'}</strong><br>检查于 ${msg.at}`;
 $('source').title=msg.error||'每 2 秒检查产品文件、M01 代码和测试音。';
 $('drift').hidden=!msg.error&&!msg.drift.length;
 $('drift').innerHTML=msg.error?esc(msg.error):msg.drift.length?`<details><summary>本机目录与所选快照有 ${msg.drift.length} 处差异。测试使用当前磁盘文件，点击“同步为新版”保存变化。</summary>${msg.drift.map(esc).join('<br>')}</details>`:'';
 const changed=previous.revision!==msg.revision||JSON.stringify(previous.models)!==JSON.stringify(msg.models)||previous.error!==msg.error;
 if(changed){
  for(const [k,r] of Object.entries(results)){
   const current=msg.models?.[k];
   const sampleChanged=Object.hasOwn(r,'sampleToken') &&
     r.sampleToken!==(current?.sampleTokens?.[String(r.input).trim()]??null);
   if(r.revision&&(r.revision!==msg.revision||r.token!==current?.token||sampleChanged)){
    results[k]={error:sampleChanged?'本次使用的合成音已变化，请重新测试。':'文件或权重已变化，请重新测试。'};
    scope?.fail(k,results[k].error);
    window.monitorUI?.clearManual(k);
    if(k===which&&!run&&tab!=='models'){
     window.singleView.detach();
     $('out').replaceChildren();
    }
   }
  }
  if(tab==='models'&&data)paintModel();
  scope?.redraw();
 }
}
function paintList(){
 $('list').innerHTML=Object.entries(specs).map(([k,[name,model]])=>{
  const missing=sync.models?.[k]?.missing.length;
  const [cls,state]=run?.key===k?['ok','运行中']:missing?['warn','缺文件']:results[k]?.error?['err','需检查']:results[k]?['ok','已实测']:['soft','未测试'];
  return `<button class="${k===which?'active':''}" data-test="${k}"><span><b>${name}</b><small>${model}</small></span><em class="${cls}">${state}</em></button>`;
 }).join('');
}
$('list').onclick=e=>{const b=e.target.closest('[data-test]');if(b&&!busy){which=b.dataset.test;paintModel()}};
function paintModel(){
 const k=run?.key||which;
 which=k;
 const [name,model,,desc]=specs[k], info=sync.models?.[k];
 $('liveRoot').textContent=data.source?data.source.split(/[\\/]/).filter(Boolean).at(-1):'';
 $('liveRoot').title=data.source||'';
 $('lab').disabled=false;
 $('all').disabled=!!sync.error||!!busy||!info;
 paintList();
 $('svClear').disabled=!!busy||!!run;
 const weight=['stage','predict'].includes(k)?`<button class="quiet" id="choose">选择权重目录</button>${sync.weights?.[k]?'<button class="quiet" id="restore">恢复默认</button>':''}`:'';
 $('config').innerHTML=`<div class="line"><h2>${name} <small>${model}</small></h2><small class="${info?.missing.length?'err':'ok'}">${!info?'等待同步':info.missing.length?'缺少文件':'文件就绪 · 按需加载'}</small></div>
  <p>${esc(window.singleView.hints[k]||desc)}</p><div class="line input"><span id="value"></span>
  <button id="test" class="primary">▶　开始测试</button></div>
  <div class="meta">${esc(info?.missing.length?'缺少 '+info.missing.join('、'):sync.error||sync.weights?.[k]||(k==='predict'?'临时训练':info?.source))}　${weight}</div>
  <details class="meta"><summary>本机独立进程 · 查看版本与模型文件状态</summary>本机版本 <code>${esc(sync.revision||'—')}</code>　模型文件状态 <code>${esc(info?.token||'—')}</code></details>`;
 window.singleView.input(k,!!busy);
 $('value').oninput=e=>{editInput(k,e.target.value);paintResult()};
 $('value').onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing&&(e.target.localName!=='textarea'||e.ctrlKey)){e.preventDefault();$('test').click()}};
 $('test').onclick=()=>startTests([which]);
 $('test').disabled=!!busy||!!sync.error||!info||!!info.missing.length;
 for(const id of ['value','choose','restore'])if($(id))$(id).disabled=!!busy;
 if($('choose'))$('choose').onclick=()=>send('weight',{key:k});
 if($('restore'))$('restore').onclick=()=>send('weight',{key:k,reset:true});
 paintResult();
}
function startTests(keys){
 if(busy||run)return;
 const tasks=keys.map(k=>[k,values[k].trim()]);
 for(const [k,v] of tasks){
  const reason=window.singleView.problem(k,v);
  if(reason){toast(specs[k][0]+' · '+reason);return}
 }
 send('test',{tasks,use_audio:tasks.some(([k,v])=>window.singleView.usesAudio(k,v))});
}
$('all').onclick=()=>window.singleView.batch();
function curve(line,second=[]){
 const max=Math.max(.01,...line,...second);
 const points=arr=>arr.map((x,i)=>`${i*640/Math.max(arr.length-1,1)},${130-x*119/max}`).join(' ');
 return `<svg class="chart" viewBox="0 0 640 140" preserveAspectRatio="none"><path d="M0 45H640M0 90H640" stroke="#d9e4e9"/><polyline points="${points(line)}" fill="none" stroke="#0b8b77" stroke-width="2"/><polyline points="${points(second)}" fill="none" stroke="#5c6fd1" stroke-width="2"/></svg>`;
}
function nodes(rows){
 const max=Math.max(.01,...rows.flatMap(n=>[Math.abs(n.pos[0]),Math.abs(n.pos[1])]));
 return `<svg class="chart" viewBox="0 0 600 170">${rows.map(n=>`<circle cx="${300+n.pos[0]*260/max}" cy="${85+n.pos[1]*75/max}" r="${n.delta>.001?5:3}" fill="${n.delta>.001?'#bd5c85':'#147c79'}"><title>${esc(n.title)} · 位移 ${esc(n.delta)}</title></circle>`).join('')}</svg>`;
}
function paintResult(){
 const k=which,r=results[k],el=$('out'),sv=window.singleView;
 if(run){
  if(!el.querySelector('.sv-run')||el.dataset.request!==String(run.order)){
   el.dataset.request=String(run.order);
   el.innerHTML='<div class="line"><strong class="ok">运行中 '+run.order+' / '+run.n+'　'+esc(specs[run.key][0])+'</strong>'+
    '<button id="stop">停止测试</button></div><div class="sv-run"><h2 id="svPhase"></h2>'+
    '<div class="meta"><span id="seconds"></span> · <span id="svPid"></span></div>'+
    '<progress aria-label="正在计算"></progress></div><div id="singlePanels"></div>'+
    '<details><summary>本次输入与请求</summary><p>'+esc(inputName(run.key,values[run.key]))+
    '</p><div class="meta" id="svUid"></div></details>';
   $('stop').onclick=()=>{send('cancel');$('stop').disabled=true};
  }
  $('svPhase').textContent=run.invalid||run.phase;
  $('svUid').textContent='请求 '+(run.uid||'…');
  $('svPid').textContent='进程 '+(run.pid||'…');
  if(!run.frames.length)$('singlePanels').textContent=run.invalid||'等待本轮进程返回首帧';
  sv.show(run.frames);
  return;
 }
 if(!r||r.error){
  sv?.detach();
  if(r?.error){el.innerHTML='<h2 class="err">未取得本轮有效结果</h2><p>'+esc(r.error)+'</p>';return}
  el.innerHTML='<div class="empty"><h2>等待本轮测试</h2><p>启动后显示该进程的四组采样。推理任务只显示实际可用的内部数据。</p>'+
   '<p>每轮在内存中查看，不读取历史。工作台联动请进入“现场监测”。</p><br>'+
   '<button id="viewScope">打开 '+esc(specs[k][0])+' 观察台 →</button></div>';
  $('viewScope').onclick=()=>scope.open(k);return;
 }
 const bars=(r.bars||[]).map(([name,v])=>'<div class="bar"><span>'+esc(name)+'</span><div class="track"><i style="width:'+
  Math.min(100,Math.abs(v)*100)+'%;background:'+(v<0?'#c65869':'#209b86')+'"></i></div><b>'+
  (['bge','memory'].includes(k)?v.toFixed(4):(v*100).toFixed(2)+'%')+'</b></div>').join('');
 el.innerHTML='<div class="line"><strong class="ok">● 本次实测完成 · 进程 '+esc(r.pid)+'</strong>'+
  '<button id="viewScope">M01 · 查看本次 '+esc(r.samples)+' 帧内部计算 →</button></div>'+
  '<h2>'+esc(r.title)+'</h2><div id="singlePanels"></div>'+
  '<div class="stats">'+Object.entries(r.stats||{}).map(([key,v])=>'<div><small>'+esc(key)+'</small><b>'+esc(v)+'</b></div>').join('')+'</div>'+
  (r.audio?'<audio controls preload="none" src="data:audio/wav;base64,'+esc(r.audio)+'"></audio>':'')+
  '<p>'+esc(r.note)+'</p><details><summary>输入、输出与本次来源</summary><p>输入　'+esc(inputName(k,r.input))+'</p>'+
  (r.nodes?nodes(r.nodes):'')+(r.curve?curve(r.curve,r.validation):'')+bars+
  '<div class="meta">模型 '+esc(r.model)+'　计算段 '+esc(r.ms)+' ms　含启动共 '+(r.total/1000).toFixed(2)+' s</div>'+
  '<div class="meta">'+esc(r.stamp)+'　请求 <code>'+esc(r.uid)+'</code>　项目 <code>'+esc(r.revision)+
  '</code><br>指纹 SHA-256　<code>'+esc(r.fingerprint)+'</code></div></details>';
 sv.show(r.frames);
 $('viewScope').onclick=()=>scope.open(k);
}
setInterval(()=>{if(run&&$('seconds'))$('seconds').textContent='已运行 '+((Date.now()-run.start)/1000).toFixed(1)+' 秒 · 本机 CPU'},200);
function setBusy(action){
 busy=action;
 for(const id of ['zip','folder','export','sync','swap','start','end'])$(id).disabled=!!busy||(['start','end'].includes(id)&&data?.unsaved)||id==='swap'&&!data?.start||id==='sync'&&(!data||!!sync.error)||id==='export'&&!data;
 $('mask').hidden=!busy||busy==='test';
 $('busyLabel').textContent=action==='import'?'正在读取项目文件':action==='export'?'正在生成报告':'正在读取版本';
 $('busyPath').textContent='';$('progress').removeAttribute('value');$('cancel').hidden=action!=='import';
 if(tab==='models'&&data)paintModel();
}
function receive(raw){
 const m=JSON.parse(raw);
 const report=()=>{if(!stat)window.monitorUI?.manual(m)};
 switch(m.kind){
  case 'openVectors':
   if(embedded&&experiment&&$('labMode').value==='lab')showLiveVectors();
   break;
  case 'openSpecialists':
   if(embedded&&experiment&&$('labMode').value==='field'){
    $('labMode').value='lab';
    updateLabMode();
    send('embed',{open:true,source:'lab',specialists:true});
   }
   break;
  case 'busy': setBusy(m.action);break;
  case 'progress':
   if(m.n){$('progress').max=m.n;$('progress').value=m.i}
   $('busyPath').textContent=(m.n?fmt(m.i)+' / '+fmt(m.n):'核对目录')+'　'+m.path;break;
  case 'done':run=null;setBusy('');break;
  case 'audio':window.singleView.audio(m,which);break;
  case 'notice':case 'error':
   if(m.kind==='error'&&m.action==='embed'){
    embedded=false;
    $('labNotice').textContent=m.text;
   }
   toast(m.text);break;
  case 'empty':$('loader').textContent='导入第一份项目作为基准。之后每次只需导入新版。';break;
  case 'data':render(m.data);break;
  case 'sync':syncState(m);break;
  case 'detail':showDiff(m);break;
  case 'begin':
   if(!Object.hasOwn(specs,m.key))break;
   if(m.order===1){results={};window.singleView.detach();for(const key of Object.keys(specs))scope.clear(key)}
   report();
   which=m.key;delete results[which];
   scope.begin(m.key,values[m.key]);
   run={...m,start:Date.now(),phase:'正在核对当前目录',losses:[],vals:[],frames:[]};
   paintModel();break;
  case 'event':
   if(!run||m.key!==run.key)break;
   window.singleView.record(run,m);
   if(run.invalid){
    scope.fail(run.key,run.invalid);window.monitorUI?.clearManual(run.key);
   }else{scope.event(m.key,m);report()}
   paintResult();break;
  case 'result':
   if(!run||run.key!==m.data?.key)break;
   results[run.key]=window.singleView.finish(run,m.data);
   if(results[run.key].error){
    scope.fail(run.key,results[run.key].error);window.monitorUI?.clearManual(run.key);
   }else{scope.finish(run.key,m.data);report()}
   run=null;paintList();paintResult();break;
  case 'failed':
   if(!run||run.key!==m.key)break;
   scope.fail(m.key,m.reason);results[m.key]={error:m.reason};report();
   run=null;paintList();paintResult();break;
 }
}
if(stat){
 document.body.classList.add('static');render(window.snapshot);
}else if(!window.qt?.webChannelTransport){
 go('monitor');
 window.monitorUI.take({clients:[],error:'桌面桥未连接，请从 Vivian测试台.exe 打开'});
 $('labNotice').textContent='请从 Vivian测试台.exe 打开模型训练和 Vivian 向量。';
 for(const id of ['folder','zip','export'])$(id).disabled=true;
}else{
 new QWebChannel(qt.webChannelTransport,channel=>{
  bridge=channel.objects.inspector;bridge.message.connect(receive);
  bridge.pulse.connect(m=>window.monitorUI.take(JSON.parse(m)));
  send('connect');go('monitor');send('load');
 });
}
