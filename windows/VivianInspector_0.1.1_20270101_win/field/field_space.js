"use strict";
// The base projection uses a fixed origin. A chat or pending turn has no invented position.
const VivianSpace=(()=>{
  const states=['等待输入或写入','输入待编码','当前输入已编码','正在检索','本次检索','备用检索 · 无查询坐标',
    '检索失败','还没有向量索引','当前索引暂不可读'];
  function build(row){
    const v=row.values,delivery=row.delivery||null;
    const chats=v.chats.map(([id,total])=>({id,total,active:id===v.active,items:[]}));
    chats.sort((a,b)=>Number(b.active)-Number(a.active));
    const byOwner=new Map(chats.map(c=>[c.id,c]));
    const nodes=[],hits=[];
    for(const [id,owner,previous,revision,rank,...xyz] of v.nodes){
      const chat=byOwner.get(owner);
      if(!chat)continue;
      const label='会话 '+owner+' · 节点 '+id;
      const raw=xyz.length===3&&xyz.every(Number.isFinite)?xyz:null;
      const part=rank&&delivery?.parts[rank-1];
      const answer='版本 '+revision+(previous?' · 前序节点 '+previous:'')+
        (raw?' · 整轮 BGE 512 维':' · 暂无当前版本编码')+(rank?' · 召回第 '+rank+' 名':'')+
        (part?' · 提交 '+part[0]+' 句 / '+part[1]+' 字':'');
      const n={part,id:'N'+id,title:label,owner,revision,answer,rank,raw,current:chat.active,
        previous:previous?'N'+previous:null,similarity:null,cos:null,delta:null};
      chat.items.push(n);
      if(!raw)continue;
      nodes.push(n);
      if(rank)hits.push({id:n.id,rank,summary:answer});
    }
    hits.sort((a,b)=>a.rank-b.rank);
    const target=v.point.length===3?v.point:null;
    const active=chats.find(c=>c.active);
    const kind=v.state===7&&nodes.length?'已编码 '+nodes.length+' 轮':states[v.state];
    const status=(active?'会话 '+active.id:'未选会话')+' · '+kind;
    const total=chats.reduce((sum,c)=>sum+c.total,0);
    return {space:true,field:true,delivery,seq:row.seq,epoch:v.epoch,active:v.active,ms:v.ms,status,chats,
      total,visible:v.nodes.length,nodes,hits,target:{raw:target},targetName:v.state===2?'输入':'查询',
      time:row.time,kind,base:true};
  }
  return {build};
})();
if(typeof module!=='undefined')module.exports=VivianSpace;

function showLiveSpace(row){
  const f=VivianSpace.build(row),previous=scene.frame;
  const same=previous?.space&&previous.epoch===f.epoch;
  const selected=same?scene.selected:null;
  const scroll=same?$('list').scrollTop:0;
  const target=!!f.target.raw;
  stopPlay();follow=true;index=0;historyFrames.length=0;
  $('timeline').max=0;$('timeline').disabled=true;
  $('query').value=f.status;
  $('frame').textContent='实时 · '+f.chats.length+' 个会话';
  $('historyTitle').textContent=f.kind;
  $('eventInfo').textContent=VivianField.stamp(f.time)+' · 已显示 '+f.visible+' / '+f.total+' 轮 · '+
    f.nodes.length+' 个已编码 · '+(f.visible-f.nodes.length)+' 个待编码';
  const active=f.chats.find(c=>c.active),encoded=active?.items.filter(n=>n.raw).length;
  $('spaceOwner').hidden=false;
  $('spaceOwner').textContent=active?'会话 '+active.id+' · '+
    (!active.total?'待编码':encoded+' / '+active.total+' 轮已定位'):'共 '+f.chats.length+' 个会话';
  $('nodeCountLabel').textContent='个整轮向量';
  $('count').textContent=f.nodes.length;
  $('hitCount').textContent=f.hits.length;
  $('countLabel').textContent=' 条关联召回';
  $('latency').textContent=Number.isFinite(f.ms)?f.ms.toFixed(1):'—';
  const d=f.delivery;
  const stats=d?[Number.isInteger(d.roots)?'树根 '+d.roots:null,
    Number.isInteger(d.routed)?'分支命中 '+d.routed:null,
    Number.isInteger(d.candidates)?'初选 '+d.candidates:null].filter(Boolean).join(' · '):'';
  const receipt=d?'提交 '+d.parts.length+' 条 / '+d.parts.reduce((n,p)=>n+p[0],0)+' 句':'';
  $('updates').textContent=d?'已提交':'只读同步';
  if(d){
    $('hitCount').textContent=d.parts.length;
    $('countLabel').textContent=' 条已提交';
  }
  $('modeText').textContent='BGE 512 维 · 固定正交投影';
  $('note').textContent=d?[(stats||'无分支统计'),receipt,'原文见工作台「记忆来源」'].join(' · '):
    (f.hits.length?'仅有召回记录，尚无提交确认。':'同会话前后轮用细线连接。仅真实编码可定位。');
  $('shownQuery').textContent=$('shownQuery').title=f.status;
  $('topN').textContent=f.visible+' / '+f.total+' 轮';
  document.querySelector('aside section:first-child h3').textContent='会话节点';
  document.querySelector('aside section:first-child .row small').textContent='当前会话优先';
  const legend=document.querySelectorAll('.legend span');
  legend[0].hidden=!target;legend[0].lastChild.nodeValue=f.targetName;
  legend[1].hidden=false;legend[1].lastChild.nodeValue=d?'提交来源':'召回节点';
  legend[2].lastChild.nodeValue='整轮向量';
  scene.layer='raw';
  scene.focus=!!(same&&target&&scene.focus);
  for(const b of document.querySelectorAll('[data-layer]')){
    b.disabled=b.dataset.layer!=='raw';b.classList.toggle('on',!b.disabled)
  }
  $('paths').disabled=false;$('focus').disabled=!target;
  $('loader').hidden=!!(f.nodes.length||target);
  if(!$('loader').hidden)$('progress').textContent=row.values.state===8?f.kind:
    !f.chats.length?'请在工作台新建会话':f.status+' · 暂无可定位的向量';
  scene.set(f);
  const list=$('list');
  list.classList.add('liveSpace');
  list.replaceChildren();
  for(const chat of f.chats){
    const head=document.createElement('div');head.className='spaceGroup';
    const visible=chat.items.length;
    head.textContent=(chat.active?'当前 · ':'')+'会话 '+chat.id+'　'+
      (chat.total?(visible<chat.total?visible+' / ':'')+chat.total+' 轮':'暂无可见轮次 · 待编码');
    head.classList.toggle('current',chat.active);list.append(head);
    for(const n of chat.items){
      const item=document.createElement('button');
      if(n.part)item.style.gridTemplateColumns='28px minmax(0,1fr) max-content';
      item.className='result';item.dataset.id=n.id;item.title=n.title+' · '+n.answer;
      for(const [cls,text] of [['rank',n.rank?'#'+n.rank:'·'],['truncate','节点 '+n.id.slice(1)+' · v'+n.revision],
          ['score',n.part?'提交 '+n.part[0]+' 句':n.raw?'已编码':'待编码']]){
        const span=document.createElement('span');span.className=cls;span.textContent=text;item.append(span)
      }
      item.onclick=()=>choose(n.id);list.append(item)
    }
  }
  if(!f.chats.length)list.textContent=row.values.state===8?f.kind:'暂无可见会话';
  list.scrollTop=scroll;
  const all=f.chats.flatMap(c=>c.items);
  const chosen=all.find(n=>n.id===selected)||all.find(n=>n.id===f.hits[0]?.id)||all.find(n=>n.current);
  scene.selected=null;
  if(chosen)choose(chosen.id);
  else{
    $('key').textContent=$('key').title='';
    $('question').textContent=f.active?'当前会话 '+f.active:'当前未选会话';
    $('answer').textContent=$('answer').title=f.active?'没有已显示的轮次。':'可在工作台切换会话，或点击任一节点。';
    $('numbers').replaceChildren();$('coords').replaceChildren()
  }
  controls();
}
