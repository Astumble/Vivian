"use strict";
const $=id=>document.getElementById(id);
const fieldMode=embeddedLab&&new URLSearchParams(location.search).has('field');
const scene=new VectorScene($('plot'),id=>choose(id));
let bridge, busy=true, follow=true, index=0, timer, toastTimer;
const historyFrames=[];
function msg(text){
  clearTimeout(toastTimer);$('toast').textContent=text;$('toast').hidden=false;
  toastTimer=setTimeout(()=>$('toast').hidden=true,3900);
}
function short(id){return id.length>10?id.slice(0,8):id}
function controls(){
  const active=!fieldMode&&!busy&&!!scene.frame;
  for(const id of ['add','linked']) $(id).disabled=fieldMode||busy;
  $('find').disabled=!active;
  for(const id of ['pos','neg','apply'])$(id).disabled=!active||scene.frame.hits.length<2;
  $('undo').disabled=!active||!scene.frame.undo;
  $('learnDetails').disabled=!active;
  $('signal').classList.toggle('busy',busy);
  if(fieldMode){
    $('back').disabled=!index;$('next').disabled=index>=historyFrames.length-1;
    $('play').disabled=historyFrames.length<2;
    $('latest').classList.toggle('live',follow);
    $('latest').textContent=follow?'现场最新帧':'回到现场';
    $('status').textContent=follow?'现场 · 只读':'现场 · 回看';
  }else if(!busy)$('status').textContent=scene.frame?'本轮实验':'等待写入';
  $('vectors').disabled=scene.layer==='raw'||!scene.frame;
  $('deltaLegend').hidden=scene.layer==='raw';
}
function send(action, data={}){
  if(fieldMode||busy)return;
  busy=true;controls();$('status').textContent='正在处理';
  if(!scene.frame)$('progress').textContent='正在计算本轮向量…';
  bridge.run(JSON.stringify({action,...data}));
}
function addFrame(value){
  const frame=JSON.parse(value);
  if(!fieldMode)historyFrames.length=0;
  historyFrames.push(frame);
  if(historyFrames.length>80){historyFrames.shift();index=Math.max(0,index-1)}
  $('loader').hidden=true;
  if(fieldMode)$('timeline').max=historyFrames.length-1;
  if(follow)show(historyFrames.length-1);
  else if(fieldMode){
    if(scene.frame!==historyFrames[index])show(index);
    else{
      $('timeline').value=index;
      controls();
    }
  }
}
function choose(id){
  scene.selected=id; const f=scene.frame,n=f.space?f.chats.flatMap(c=>c.items).find(n=>n.id===id):f.nodes.find(n=>n.id===id);
  const hit=f.hits.find(h=>h.id===id);
  if(!n)return;
  $('key').textContent=short(n.id);$('key').title=n.id;
  $('question').textContent=n.title;
  $('answer').textContent=n.answer;
  $('answer').title=hit?(fieldMode?'本次命中 · ':'本次送出片段 · ')+hit.summary:n.answer;
  $('numbers').replaceChildren();
  const detail=f.space?[['会话',n.owner],['节点版本',n.revision],['召回名次',n.rank||null]]:
    [['基础相似度',n.similarity],['个人相似度',n.cos],['个人位移',n.delta]];
  for(const [name,val] of detail){
    const el=document.createElement('div');el.className='number';
    const h=document.createElement('small'),v=document.createElement('strong');
    h.textContent=name;v.textContent=Number.isFinite(val)?val.toFixed(f.space?0:4):'—';
    if(name==='个人位移'&&val>0)v.style.color='var(--pink)';
    el.append(h,v);$('numbers').append(el);
  }
  $('coords').replaceChildren();
  n[scene.layer]?.forEach((a,i)=>{
    const s=document.createElement('span');s.textContent='XYZ'[i]+'  '+a.toFixed(4);$('coords').append(s);
  });
  for(const row of $('list').children)row.classList.toggle('active',row.dataset.id===id);
}
function show(i){
  if(!historyFrames.length)return;
  index=Math.max(0,Math.min(historyFrames.length-1,i));
  if(fieldMode)$('loader').hidden=true;
  const frame=historyFrames[index];
  if(fieldMode){
    document.querySelector('[data-layer=raw]').disabled=!frame.base;
    document.querySelector('[data-layer=pos]').disabled=!!frame.indexed;
    if(frame.indexed)scene.layer='raw';
    else if(!frame.base||scene.frame?.indexed)scene.layer='pos';
    for(const b of document.querySelectorAll('[data-layer]'))b.classList.toggle('on',b.dataset.layer===scene.layer);
    document.querySelector('.legend span:first-child').lastChild.nodeValue=frame.indexed?'整体向量':'当前查询';
    document.querySelector('.legend span:nth-child(2)').hidden=!!frame.indexed;
    document.querySelector('.legend span:nth-child(3)').lastChild.nodeValue=frame.indexed?'写入片段':'其余候选';
    document.querySelector('aside section:first-child h3').textContent=frame.indexed?'写入片段':'检索结果';
    document.querySelector('aside section:first-child .row small').textContent=frame.indexed?'整体余弦 · 原序':'综合分 ↓';
    $('paths').disabled=!!frame.indexed;
    $('focus').disabled=!!frame.indexed;
    $('topN').textContent=frame.hits.length+' / '+frame.total+' 条';
    $('modeText').textContent='以查询为原点 · 固定正交投影';
    $('note').textContent=frame.missing?'有 '+frame.missing+' 条命中没有配对坐标，未画连线。':'分数含关键词与相似度，可超过 1。只读查看，比较操作在独立实验中进行。';
  }
  if(frame.indexed){
    $('modeText').textContent='以整轮为原点 · 固定正交投影';
    $('note').textContent='本轮新写入 BGE 片段，不产生召回排名、个人位移或训练更新。耗时为整批编码时长。';
    $('topN').textContent=frame.nodes.length+' / '+frame.candidates+' 段';
    scene.focus=false;
  }
  scene.set(frame);
  $('count').textContent=frame.nodes.length;
  $('hitCount').textContent=frame.indexed?frame.candidates:frame.total??frame.hits.length;
  $('countLabel').textContent=frame.indexed?' 段写入':' 条召回';
  $('latency').textContent=frame.ms.toFixed(1);
  $('updates').textContent=frame.indexed?'本次未训练':'梯度更新 '+frame.updates+' 次';
  $('shownQuery').textContent=frame.query;$('shownQuery').title=frame.query;
  $('frame').textContent='#'+String(frame.seq).padStart(3,'0')+' · '+frame.kind;
  if(fieldMode)$('timeline').value=index;
  $('historyTitle').textContent=frame.query;
  $('eventInfo').textContent=frame.indexed?frame.time+'　·　写入 '+frame.candidates+' 段　·　基础空间 512 维':fieldMode?frame.time+'　·　候选 '+frame.nodes.length+' / '+frame.candidates+'　·　'+frame.nodes.filter(n=>n.delta>.00001).length+' 个投影位移':frame.time+'　·　'+frame.nodes.filter(n=>n.delta>.00001).length+' 个节点移动　·　'+frame.undo+' 次有效比较';
  if(fieldMode)$('query').value=frame.query;
  $('list').replaceChildren();$('pos').replaceChildren();$('neg').replaceChildren();
  const display=frame.indexed?frame.fragments:frame.hits;
  const max=Math.max(.0001,...display.map(h=>Math.abs(h.score||0)));
  for(const hit of display){
    const n=frame.nodes.find(n=>n.id===hit.id);
    const row=document.createElement('button');row.className='result';row.dataset.id=n.id;
    row.innerHTML='<span class="rank"></span><div class="truncate"><div class="truncate"></div><div class="track"><div></div></div></div><span class="score"></span>';
    row.querySelector('.rank').textContent=String(hit.rank).padStart(2,'0');
    row.querySelector('.truncate .truncate').textContent=n.title;
    row.querySelector('.track div').style.width=100*Math.abs(hit.score||0)/max+'%';
    row.querySelector('.score').textContent=hit.score==null?'—':hit.score.toFixed(fieldMode?4:3);
    row.title=hit.summary+'\n'+Object.entries(hit.routes).map(([k,x])=>({fragment:'片段',sparse:'关键词',whole:'整体',personal:'个人'}[k]||k)+' '+x.toFixed(4)).join('  ');
    row.onclick=()=>choose(n.id);$('list').append(row);
    for(const sel of ['pos','neg'])$(sel).add(new Option(hit.rank+' · '+n.title,n.id));
  }
  if(!display.length)$('list').textContent=fieldMode?'本轮未提供可对应的命中名次。':'没有召回结果，试试其他问法。';
  // Preserve the real ranked list. Prefer ordinary sources over generated comparison turns.
  const eligible=frame.hits.map((h,i)=>({i,anchor:frame.nodes.find(n=>n.id===h.id)?.comparison}))
    .sort((a,b)=>Number(!!a.anchor)-Number(!!b.anchor));
  $('pos').selectedIndex=eligible[1]?.i??0;$('neg').selectedIndex=eligible[0]?.i??0;
  if(!fieldMode)$('note').textContent=eligible.some(e=>e.anchor)
    ?'比较回合也参与排名。撤销只移除反馈，保留记录。'
    :'比较会新增一个回合。撤销仅移除该次反馈。';
  const strongest=frame.nodes.reduce((a,b)=>a.delta>b.delta?a:b);
  choose(strongest.delta>.00001?strongest.id:frame.hits[0]?.id||frame.nodes[0].id);controls();
}
function stopPlay(){clearInterval(timer);timer=null;if(fieldMode)$('play').textContent='▷'}
if(fieldMode){
  const replay=i=>{stopPlay();follow=false;show(i)};
  $('timeline').oninput=e=>replay(Number(e.target.value));
  $('back').onclick=()=>replay(index-1);$('next').onclick=()=>replay(index+1);
  $('play').onclick=()=>{
    if(timer){stopPlay();return}
    replay(index===historyFrames.length-1?0:index);$('play').textContent='Ⅱ';
    timer=setInterval(()=>{if(index===historyFrames.length-1)stopPlay();else show(index+1)},1400);
  };
}else{
  for(const id of ['timeline','back','next','play','latest'])$(id).remove();
}
$('search').onsubmit=e=>{e.preventDefault();send('search',{query:$('query').value})};
$('apply').onclick=()=>{
  if($('pos').value===$('neg').value)return msg('请选择两个不同的来源。');
  send('compare',{positive:$('pos').value,negative:$('neg').value});
};
$('undo').onclick=()=>send('undo');
$('home').onclick=()=>scene.home();$('focus').onclick=()=>scene.focusHits();
$('zoomIn').onclick=()=>scene.zoomBy(1.22);$('zoomOut').onclick=()=>scene.zoomBy(.82);
for(const b of document.querySelectorAll('[data-layer]'))b.onclick=()=>{
  scene.layer=b.dataset.layer;
  for(const other of document.querySelectorAll('[data-layer]'))other.classList.toggle('on',other===b);
  if(scene.frame){choose(scene.selected);controls()}
};
$('linked').onclick=()=>{if(!fieldMode&&!busy)bridge.openPanel()};
$('help').onclick=()=>$('info').showModal();
$('add').onclick=()=>{if(!fieldMode&&!busy)$('addDialog').showModal()};
for(const b of document.querySelectorAll('[data-close]'))b.onclick=()=>b.closest('dialog').close();
$('write').onsubmit=e=>{
  e.preventDefault();$('addDialog').close();
  send('add',{question:$('prompt').value,answer:$('reply').value})
};
controls();
new QWebChannel(qt.webChannelTransport, channel=>{
  if(fieldMode){
    initField(channel.objects.observations);
    return
  }
  bridge=channel.objects.lab;
  bridge.frame.connect(addFrame);
  bridge.panelBusy.connect(()=>{busy=true;controls();$('status').textContent='联动中'});
  bridge.status.connect(text=>{$('progress').textContent=text;$('status').textContent=text.split(' · ')[0]});
  bridge.done.connect(error=>{
    busy=false;
    if(error){$('progress').textContent=error;msg(error)}
    controls();
    if(!error&&!$('addDialog').open)$('write').reset();
  });
  busy=false;controls();
  initTraining(channel.objects.training);
  if(embeddedLab&&new URLSearchParams(location.search).has('liveVectors')){
    // The original vector controls still edit the isolated, in-memory experiment.
    const live=$('toVector'),manual=document.createElement('button');
    manual.id='toExperiment';manual.textContent='问答实验';
    manual.title='只看本轮手动输入的问答';
    const edit=live.onclick;
    manual.onclick=()=>{
      edit();live.classList.remove('active');manual.classList.add('active');
    };
    $('toTrain').addEventListener('click',()=>manual.classList.remove('active'));
    live.after(manual);
    live.title='返回工作台现场，查看当前会话的向量图';
    live.onclick=()=>bridge.openLiveVectors();
  }
  window.M01.connect(channel.objects.specialists);
});
