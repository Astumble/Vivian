// 三个视图只消费同一个房间投影。切换视图不读取消息、不推进演练、不绑定席位。
import {el} from "./api.js";

const stages={open:"待认领",doing:"进行中",asking:"等待回答",done:"已完成"};
const modes={compact:"简洁节点",network:"依赖网络",room:"独立房间"};
const positions=new Map();
let current, active="room", main, extra, nav, shell;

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
  if(current)positions.set(current.id+"/"+active,[main.scrollLeft,main.scrollTop]);
}
function restore(){
  const [x,y]=positions.get(current.id+"/"+active)||[0,0];
  main.scrollLeft=x;
  main.scrollTop=y;
}
function switchTo(id){
  if(!current||!modes[id]||id===active)return;
  remember();
  active=id;
  render();
  restore();
}

export function renderViews(room,reset=false){
  if(!nav)return;
  nav.hidden=!room;
  if(!room){
    remember();
    active="room";
    shell.dataset.mode=active;
    current=null;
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
  if(extra.hidden)return;
  const tasks=Object.values(current.tasks);
  const info=el("div","hv-view-caption");
  info.append(el("b",null,Object.keys(current.seats).length+" 位成员　·　"+current.unread+" 条未读"),
    el("small",null,"房间 "+current.id));
  extra.replaceChildren(info);
  if(active==="compact"){
    const card=el("div","hv-overview");
    card.append(el("strong",null,current.goal),el("p",null,current.summary||
      tasks.find(t=>t.state==="asking")?.question||tasks.find(t=>t.state!=="done")?.title||"等待任务"));
    const progress=el("progress");
    progress.max=Math.max(1,tasks.length);
    progress.value=tasks.filter(t=>t.state==="done").length;
    card.append(progress,el("small",null,Object.values(current.seats).map(s=>s.name).join("　/　")));
    extra.append(card);
  }else network(tasks);
}

function network(tasks){
  const graph=el("div","hv-network");
  const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
  graph.append(svg);
  const coords=new Map(), heights=[];
  // 任务只能依赖更早的任务。逐层排布，无需在轮询中运行力模拟。
  for(const t of tasks){
    const depth=Math.max(0,...t.deps.map(id=>coords.get(id).depth+1));
    const x=24+depth*256, y=24+(heights[depth]||0)*116;
    heights[depth]=(heights[depth]||0)+1;
    coords.set(t.id,{x,y,depth});
    const node=el("button","hv-network-node "+t.state);
    node.style.left=x+"px";node.style.top=y+"px";
    const seat=current.seats[t.owner||t.offer?.seat||t.target]?.name||"待分配";
    node.append(el("small",null,stages[t.state]+" · "+seat),el("b",null,t.title));
    node.title=t.title+"\n前置任务："+(t.deps.map(id=>current.tasks[id].title).join("、")||"无");
    node.onclick=()=>{
      switchTo("room");
      document.getElementById("hv-board").click();
      document.getElementById("hv-tasks").dispatchEvent(new CustomEvent("reveal",{detail:t.id}));
      const card=document.getElementById("task-"+t.id);
      card?.scrollIntoView({block:"center"});
      card?.focus({preventScroll:true});
    };
    graph.append(node);
    for(const id of t.deps){
      const source=coords.get(id), a=source.x+192,b=source.y+42;
      const path=document.createElementNS(svg.namespaceURI,"path");
      path.setAttribute("d","M"+a+" "+b+" C"+(a+36)+" "+b+" "+(x-36)+" "+(y+42)+" "+x+" "+(y+42)+
        " m-7 -5 l7 5 -7 5");
      svg.append(path);
    }
  }
  graph.style.width=Math.max(1,heights.length)*256+"px";
  graph.style.height=Math.max(1,...heights)*116+24+"px";
  if(!tasks.length)graph.append(el("p","muted","尚无任务，请在独立房间添加任务。"));
  extra.append(el("small",null,"从左向右查看依赖。点击任务可定位到看板。"),graph);
}
