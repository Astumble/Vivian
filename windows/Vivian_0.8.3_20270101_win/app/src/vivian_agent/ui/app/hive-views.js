// 三个视图只消费同一个房间投影。切换视图不另发请求，也不绑定席位。
import {el} from "./api.js";
import {taskStage,TASK_STAGES} from "./task-list.js";
import {icon} from "./desktop-icons.js";

const modes={compact:"简洁节点",network:"依赖网络",room:"独立房间"};
const positions=new Map();
let current, active="room", main, extra, nav, shell, progress, fingerprint="";
const stage=task=>taskStage(task,progress);
const assignee=task=>current.seats[task.owner||task.offer?.seat||task.target]?.name||"待分配";

export function initViews(){
  main=document.querySelector(".hv-main");
  shell=document.getElementById("hive-dock");
  extra=el("section","hv-extra");
  nav=el("div","hv-modes");
  nav.setAttribute("role","group");
  nav.setAttribute("aria-label","房间视图");
  for(const [id,label] of Object.entries(modes)){
    const b=el("button","hv-tab",label);
    b.dataset.mode=id;
    b.onclick=()=>switchTo(id);
    nav.append(b);
  }
  shell.querySelector(".studio-top strong").after(nav);
  main.append(extra);
}

function remember(){
  if(!current)return;
  const graph=extra.querySelector(".hv-graph-scroll");
  positions.set(current.id+"/"+active,[main.scrollTop,graph?.scrollLeft||0,graph?.scrollTop||0]);
}
function restore(){
  const [y,xGraph=0,yGraph=0]=positions.get(current.id+"/"+active)||[0];
  main.scrollTop=y;
  extra.querySelector(".hv-graph-scroll")?.scrollTo(xGraph,yGraph);
}
function switchTo(id){
  if(!current||!modes[id]||id===active)return;
  remember();
  active=id;
  render();
  restore();
}

export function renderViews(source,reset=false){
  if(!nav)return;
  const {room}=source;
  progress=source;
  nav.hidden=!room;
  if(!room){
    remember();
    active="room";
    shell.dataset.mode=active;
    current=null;
    fingerprint="";
    extra.replaceChildren();
    extra.hidden=true;
    return;
  }
  const changed=current?.id!==room.id;
  if(changed||reset){
    remember();
    active="room";
  }
  current=room;
  render();
  if(changed||reset)restore();
}

function render(){
  shell.dataset.mode=active;
  for(const b of nav.children){
    b.setAttribute("aria-pressed",String(b.dataset.mode===active));
    b.classList.toggle("selected",b.dataset.mode===active);
  }
  extra.hidden=active==="room";
  if(extra.hidden){fingerprint="";return;}
  const tasks=Object.values(current.tasks);
  const key=JSON.stringify([active,current.id,current.seats,current.status,current.unread,current.summary,
    tasks.map(t=>[t.id,t.title,t.deps,stage(t),t.blocked,t.question,assignee(t)])]);
  if(key===fingerprint)return;
  fingerprint=key;
  const focus=document.activeElement?.closest(".hv-network-node")?.dataset.task;
  const same=extra.dataset.room===current.id;
  const update=same && extra.dataset.mode===active;
  if(update)remember();
  const expanded=same&&!!extra.querySelector(".hv-identifier[open]");
  extra.dataset.room=current.id;
  extra.dataset.mode=active;
  const info=el("div","hv-view-caption");
  const identity=el("details","hv-identifier");
  identity.append(el("summary",null,"房间编号"),el("small",null,current.id));
  identity.open=expanded;
  info.append(el("b",null,Object.keys(current.seats).length+" 位成员　·　"+(current.unread||0)+" 条未读"),identity);
  extra.replaceChildren(info);
  if(active==="compact")compact(tasks);
  else network(tasks);
  if(update)restore();
  if(same&&focus)[...extra.querySelectorAll(".hv-network-node")].find(b=>b.dataset.task===focus)?.focus({preventScroll:true});
}

function reveal(id){
  switchTo("room");
  document.getElementById("hv-board").click();
  document.getElementById("hv-tasks").dispatchEvent(new CustomEvent("reveal",{detail:id}));
  const card=document.getElementById("task-"+id);
  card?.scrollIntoView({block:"center"});
  card?.focus({preventScroll:true});
}

function compact(tasks){
  const card=el("div","hv-overview");
  const done=tasks.filter(t=>t.state==="done").length;
  const task=tasks.find(t=>t.state==="asking")||
    tasks.find(t=>t.state!=="done" && (t.blocked || ["failed","cancelled","unknown"].includes(stage(t))))||
    tasks.find(t=>t.state==="doing")||
    tasks.find(t=>t.state==="open" && t.deps.every(id=>current.tasks[id]?.state==="done"));
  if(current.summary)card.append(el("strong",null,"复核结果"),el("p",null,current.summary));
  else if(task){
    const kind=stage(task);
    const caption=task.blocked?"需人工改派":TASK_STAGES[kind]||"进度待核";
    const tag=el("strong",kind,caption+" · "+assignee(task));
    const jump=el("button","btn","在任务板查看");
    jump.append(icon("open"));
    jump.onclick=()=>reveal(task.id);
    card.append(tag,el("p",null,task.state==="asking"&&task.question||task.title),jump);
  }else{
    const hint=current.status==="review"?"等待复核":!tasks.length?"等待任务":done===tasks.length?"任务已处理":"等待前置任务";
    card.append(el("p",null,hint));
  }
  if(tasks.length){
    const bar=el("progress");
    bar.max=tasks.length;bar.value=done;
    bar.setAttribute("aria-label","已完成任务");
    bar.setAttribute("aria-valuetext",done+" / "+tasks.length);
    card.append(bar);
  }
  card.append(el("small",null,Object.values(current.seats).map(s=>s.name).join("　/　")));
  extra.append(card);
}

function network(tasks){
  const scroller=el("div","hv-graph-scroll");
  scroller.setAttribute("role","group");
  scroller.setAttribute("aria-label","任务依赖图");
  const graph=el("div","hv-network");
  const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
  graph.append(svg);
  const coords=new Map(), heights=[],columns=[];
  // JSON 键顺序不表示创建时间。只对当前投影中的可见任务做拓扑排序。
  const pending=new Map(), children=new Map(), queue=[];
  for(const t of tasks){
    const ids=t.deps.filter(id=>Object.hasOwn(current.tasks,id));
    pending.set(t.id,ids.length);
    if(!ids.length)queue.push(t);
    for(const id of ids){
      if(!children.has(id))children.set(id,[]);
      children.get(id).push(t);
    }
  }
  for(const t of queue){
    for(const child of children.get(t.id)||[]){
      const left=pending.get(child.id)-1;
      pending.set(child.id,left);
      if(!left)queue.push(child);
    }
  }
  if(queue.length!==tasks.length){
    extra.append(el("p","hv-summary","部分任务互相依赖，已单独列出。请在任务板核对前置任务。"));
    queue.push(...tasks.filter(t=>pending.get(t.id)));
  }
  for(const t of queue){
    const predecessors=t.deps.filter(id=>coords.has(id));
    const depth=Math.max(0,...predecessors.map(id=>coords.get(id).depth+1));
    const x=24+depth*256, y=24+(heights[depth]||0)*116;
    heights[depth]=(heights[depth]||0)+1;
    const status=stage(t);
    const node=el("button","hv-network-node "+status);
    node.dataset.task=t.id;
    coords.set(t.id,{x,y,depth,node});
    (columns[depth]??=[]).push(node);
    node.style.left=x+"px";node.style.top=y+"px";
    const caption=t.blocked?"需人工改派":TASK_STAGES[status]||"进度待核";
    node.append(el("small",null,caption+" · "+assignee(t)),el("b",null,t.title));
    node.title=t.title+"\n前置任务："+(t.deps.map(id=>current.tasks[id]?.title||"不可用").join("、")||"无");
    node.onclick=()=>reveal(t.id);
    node.onkeydown=event=>{
      if(event.altKey||event.ctrlKey||event.metaKey||event.shiftKey)return;
      const column=columns[depth],index=column.indexOf(node);
      const key=event.key;
      let target;
      if(key==="ArrowUp")target=column[index-1];
      else if(key==="ArrowDown")target=column[index+1];
      else if(key==="ArrowRight")target=coords.get(children.get(t.id)?.[0]?.id)?.node;
      else if(key==="ArrowLeft")target=coords.get(predecessors[0])?.node;
      else if(key==="Home")target=columns[0][0];
      else if(key==="End")target=columns.at(-1).at(-1);
      if(!target)return;
      event.preventDefault();
      event.stopPropagation();
      target.focus({preventScroll:true});
      target.scrollIntoView({block:"nearest",inline:"nearest",behavior:"instant"});
    };
    graph.append(node);
    for(const id of predecessors){
      const source=coords.get(id), a=source.x+192,b=source.y+42;
      const path=document.createElementNS(svg.namespaceURI,"path");
      path.setAttribute("d","M"+a+" "+b+" C"+(a+36)+" "+b+" "+(x-36)+" "+(y+42)+" "+x+" "+(y+42)+
        " m-7 -5 l7 5 -7 5");
      svg.append(path);
    }
  }
  graph.style.width=Math.max(1,heights.length)*256+"px";
  graph.style.height=Math.max(1,...heights)*116+24+"px";
  if(!tasks.length){
    extra.append(el("p","hv-summary","尚无任务，请在独立房间添加任务。"));
    return;
  }
  scroller.append(graph);
  extra.append(el("small",null,"左右键查看前置和后续任务，上下键切换同列任务。按回车在任务板查看。"),scroller);
}
