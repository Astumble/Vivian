"use strict";
const $=id=>document.getElementById(id);
const scene=new VectorScene($('plot'),id=>choose(id));
let bridge, busy=true, follow=true, index=0, timer, cycle, toastTimer;
const historyFrames=[];
const questions=['请帮我介绍一下青松号的配置。','青松号的机身颜色是什么？','封面图片用什么格式？','周报怎么排版？','模型车底盘用了什么材料？','哪个频道能联系银杏号？','校园路线怎么介绍？'];
let cycleIndex=0;
function msg(text){
  clearTimeout(toastTimer);$('toast').textContent=text;$('toast').hidden=false;
  toastTimer=setTimeout(()=>$('toast').hidden=true,3900);
}
function short(id){return id.length>10?id.slice(0,8):id}
function controls(){
  const active=!busy&&follow&&historyFrames.length;
  for(const id of ['find','add','cycle','linked']) $(id).disabled=busy||!historyFrames.length;
  for(const id of ['pos','neg','apply'])$(id).disabled=!active||scene.frame.hits.length<2||!!cycle;
  $('undo').disabled=!active||!scene.frame.undo||!!cycle;
  $('back').disabled=!index;$('next').disabled=index>=historyFrames.length-1;
  $('play').disabled=historyFrames.length<2;
  $('latest').classList.toggle('live',follow);
  $('latest').textContent=follow?'●　实时':'返回实时';
  $('signal').classList.toggle('busy',busy);
  if(!busy)$('status').textContent=follow?'实时采集中':'回看历史帧';
  $('vectors').disabled=scene.layer==='raw';
  $('deltaLegend').hidden=scene.layer==='raw';
}
function send(action, data={}){
  if(busy)return;
  if(action!=='search'||!data.auto)stopCycle();
  stopPlay();follow=true;busy=true;controls();$('status').textContent='正在处理';
  bridge.run(JSON.stringify({action,...data}));
}
function addFrame(value){
  const frame=JSON.parse(value);
  historyFrames.push(frame);
  if(historyFrames.length>80){historyFrames.shift();index=Math.max(0,index-1)}
  $('loader').hidden=true;
  $('timeline').max=historyFrames.length-1;
  if(follow)show(historyFrames.length-1);
}
function choose(id){
  scene.selected=id; const f=scene.frame,n=f.nodes.find(n=>n.id===id);
  const hit=f.hits.find(h=>h.id===id);
  if(!n)return;
  $('key').textContent=short(n.id);$('key').title=n.id;
  $('question').textContent=n.title;
  $('answer').textContent=n.answer;
  $('answer').title=hit?'本次送出片段 · '+hit.summary:n.answer;
  $('numbers').replaceChildren();
  for(const [name,val] of [['基础相似度',n.similarity],['个人相似度',n.cos],['个人位移',n.delta]]){
    const el=document.createElement('div');el.className='number';
    const h=document.createElement('small'),v=document.createElement('strong');
    h.textContent=name;v.textContent=val.toFixed(4);
    if(name==='个人位移'&&val>0)v.style.color='var(--pink)';
    el.append(h,v);$('numbers').append(el);
  }
  $('coords').replaceChildren();
  n[scene.layer].forEach((a,i)=>{
    const s=document.createElement('span');s.textContent='XYZ'[i]+'  '+a.toFixed(4);$('coords').append(s);
  });
  for(const row of $('list').children)row.classList.toggle('active',row.dataset.id===id);
}
function show(i){
  if(!historyFrames.length)return;
  index=Math.max(0,Math.min(historyFrames.length-1,i));
  const frame=historyFrames[index];scene.set(frame);
  $('count').textContent=frame.nodes.length;$('hitCount').textContent=frame.hits.length;
  $('latency').textContent=frame.ms.toFixed(1);
  $('updates').textContent='梯度更新 '+frame.updates+' 次';
  $('shownQuery').textContent=frame.query;$('shownQuery').title=frame.query;
  $('frame').textContent='#'+String(frame.seq).padStart(3,'0')+' · '+frame.kind;
  $('timeline').value=index;$('historyTitle').textContent=frame.query;
  $('eventInfo').textContent=frame.time+'　·　'+frame.nodes.filter(n=>n.delta>.00001).length+' 个节点移动　·　'+frame.undo+' 次有效比较';
  if(follow&&document.activeElement!==$('query'))$('query').value=frame.query;
  $('list').replaceChildren();$('pos').replaceChildren();$('neg').replaceChildren();
  const max=Math.max(.0001,...frame.hits.map(h=>h.score||0));
  for(const hit of frame.hits){
    const n=frame.nodes.find(n=>n.id===hit.id);
    const row=document.createElement('button');row.className='result';row.dataset.id=n.id;
    row.innerHTML='<span class="rank"></span><div class="truncate"><div class="truncate"></div><div class="track"><div></div></div></div><span class="score"></span>';
    row.querySelector('.rank').textContent=String(hit.rank).padStart(2,'0');
    row.querySelector('.truncate .truncate').textContent=n.title;
    row.querySelector('.track div').style.width=100*(hit.score||0)/max+'%';
    row.querySelector('.score').textContent=hit.score==null?'—':hit.score.toFixed(3);
    row.title=hit.summary+'\n'+Object.entries(hit.routes).map(([k,x])=>({fragment:'片段',sparse:'关键词',whole:'整体',personal:'个人'}[k]||k)+' '+x.toFixed(4)).join('  ');
    row.onclick=()=>choose(n.id);$('list').append(row);
    for(const sel of ['pos','neg'])$(sel).add(new Option(hit.rank+' · '+n.title,n.id));
  }
  if(!frame.hits.length)$('list').textContent='没有召回结果，试试其他问法。';
  $('pos').selectedIndex=frame.hits.length>1?1:0;$('neg').selectedIndex=0;
  const strongest=frame.nodes.reduce((a,b)=>a.delta>b.delta?a:b);
  choose(strongest.delta>.00001?strongest.id:frame.hits[0]?.id||frame.nodes[0].id);controls();
}
function stopPlay(){clearInterval(timer);timer=null;$('play').textContent='▷'}
function stopCycle(){clearInterval(cycle);cycle=null;$('cycle').classList.remove('on');$('cycle').textContent='▷　轮播检索'}
function replay(i){stopCycle();stopPlay();follow=false;show(i)}
$('timeline').oninput=e=>replay(Number(e.target.value));
$('back').onclick=()=>replay(index-1);$('next').onclick=()=>replay(index+1);
$('latest').onclick=()=>{stopPlay(); follow=true; show(historyFrames.length-1)};
$('play').onclick=()=>{
  if(timer){stopPlay();return}
  replay(index===historyFrames.length-1?0:index);$('play').textContent='Ⅱ';
  timer=setInterval(()=>{if(index===historyFrames.length-1)stopPlay();else show(index+1)},1400);
};
$('cycle').onclick=()=>{
  if(cycle){stopCycle();controls();return}
  const step=()=>{if(!busy)send('search',{query:questions[++cycleIndex%questions.length],auto:true})};
  cycle=setInterval(step,4000);$('cycle').textContent='Ⅱ　停止轮播';$('cycle').classList.add('on');step();
};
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
$('linked').onclick=()=>{stopCycle();stopPlay();follow=true;show(historyFrames.length-1);bridge.openPanel()};
$('help').onclick=()=>$('info').showModal();
$('add').onclick=()=>{stopCycle();controls();$('addDialog').showModal()};
for(const b of document.querySelectorAll('[data-close]'))b.onclick=()=>b.closest('dialog').close();
$('write').onsubmit=e=>{
  e.preventDefault();$('addDialog').close();
  send('add',{question:$('prompt').value,answer:$('reply').value})
};
controls();
new QWebChannel(qt.webChannelTransport, channel=>{
  bridge=channel.objects.lab;
  bridge.frame.connect(addFrame);
  bridge.panelBusy.connect(()=>{busy=true;controls();$('status').textContent='联动中'});
  bridge.status.connect(text=>{$('progress').textContent=text;$('status').textContent=text.split(' · ')[0]});
  bridge.done.connect(error=>{
    busy=false;
    if(error){stopCycle();$('progress').textContent=error;msg(error)}
    controls();
    if(!historyFrames.length)$('status').textContent='加载失败';
  });
  initTraining(channel.objects.training,()=>bridge.run('{"action":"seed"}'));
  window.M01.connect(channel.objects.specialists);
});
