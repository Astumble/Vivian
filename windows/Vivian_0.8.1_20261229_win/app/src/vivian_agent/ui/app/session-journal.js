import {el,post} from "./api.js";
import {state,emit} from "./store.js";
import {drawTask} from "./runtime-chat.js";

const labels={workflow:"编排关联",start:"输入",context:"环境",model:"模型",modelEnd:"模型返回",ToolCallRequested:"工具申请",
  ToolResult:"工具结果",ApprovalRequested:"发起审批",Approval:"审批",AgentError:"错误",finish:"结束",
  arguments:"参数",output:"返回",error:"错误",file:"文件"};
const status={completed:"已完成",failed:"失败",cancelled:"已取消",allow:"人工允许",deny:"拒绝",expired:"已过期",
  auto:"自动放行",interrupted:"中断"};
const duration=n=>n<1000?n+" ms":n<60000?(n/1000).toFixed(1)+" 秒":Math.floor(n/60000)+" 分 "+Math.floor(n/1000%60)+" 秒";
const fmt=value=>typeof value==="string"?value:JSON.stringify(value,null,2);
const clock=n=>new Date(n).toLocaleTimeString("zh-CN",{hour12:false});
const isTool=e=>e.tool_call_id || e.type==="file";
const lane=e=>isTool(e)||e.type.startsWith("Approval")?2:["model","modelEnd"].includes(e.type)?1:0;
const calls=rows=>rows.filter(r=>r.type==="ToolCallRequested");
const id=e=>[e.at,e.type,e.run,e.tool_call_id].join("-");
function describe(e) {
  const decision=status[e.decision] || status[e.status] || (e.allowed===false?"未执行":e.ok===false?"失败":e.ok===true?"成功":"");
  return [e.agent,e.seat,e.operation,e.model,e.name,decision,e.external?"外部执行器":null,e.directory,e.prompt,e.error,e.code,e.workflow,
    e.summary,e.change?.path,e.latency!=null?duration(e.latency):null,fmt(e.arguments ?? e.output),e.step!=null?"步骤 "+e.step:null].filter(Boolean).join(" · ");
}
function fold(title,cls="") {
  const box=el("details",cls);
  box.append(el("summary","",title));
  return box;
}
function entry(e) {
  const box=fold("","event-row lane-"+lane(e));
  box.dataset.event=id(e);
  const head=box.firstChild;
  if(e.ok===false||e.error||e.allowed===false||["failed","deny","expired"].includes(e.status||e.decision))box.classList.add("failed");
  head.title=new Date(e.at).toLocaleString();
  head.append(el("time","",clock(e.at)),el("b","",labels[e.type]||e.type),el("span","",describe(e)));
  box.ontoggle=()=>{
    if(box.open && box.children.length===1)
      box.append(el("pre","",new Date(e.at).toLocaleString()+"\n"+fmt(e)));
  };
  return box;
}
function title(rows,active=false) {
  const begin=rows.find(e=>e.type==="start"), end=rows.findLast(e=>e.type==="finish");
  const count=calls(rows).length;
  return [end?status[end.status]||end.status:active?"执行中":begin?"未记录结束事件":"执行记录",
    begin && end?"用时 "+duration(Math.max(0,end.at-begin.at)):"",
    count?count+" 次工具申请":"",rows.some(e=>e.ok===false)?"有工具失败":""].filter(Boolean).join(" · ");
}
function timeline(rows,host) {
  const strip=el("div","time-strip");
  const start=rows[0].at, span=Math.max(1,rows.at(-1).at-start);
  const tracks=["输入","模型","工具"].map(label=>{
    const track=el("div","time-track");
    const bar=el("div","time-bars");
    track.append(el("span","",label),bar);
    strip.append(track);
    return bar;
  });
  rows.forEach((e,i)=>{
    const button=el("button","segment lane-"+lane(e));
    const next=rows[i+1];
    const elapsed=next && next.run===e.run && !["finish","ToolResult","modelEnd"].includes(e.type)?Math.max(0,next.at-e.at):0;
    button.style.left=99*(e.at-start)/span+"%";
    button.style.width=99*elapsed/span+"%";
    button.title=clock(e.at)+" · "+labels[e.type]+" "+(e.name||"")+" · 至下一事件 "+duration(elapsed);
    button.setAttribute("aria-label",button.title);
    button.onclick=()=>{
      const target=[...host.querySelectorAll(".event-row")].find(b=>b.dataset.event===id(e));
      if(target){target.open=true;target.scrollIntoView({block:"center"});}
    };
    tracks[lane(e)].append(button);
  });
  return strip;
}
function group(rows) {
  const runs=new Map();
  for(const e of rows){
    if(!runs.has(e.run))runs.set(e.run,[]);
    runs.get(e.run).push(e);
  }
  return runs;
}

export function inspectSession(key,room=false,query="") {
  const d=el("dialog","journal-dialog"),header=el("div","studio-top");
  const area=el("div","journal-area"),close=el("button","btn","关闭");
  header.append(el("strong","",room?"席位执行轨迹":"节点执行记录"),close);
  d.append(header,area);
  document.body.append(d);
  d.showModal();
  let approvals=false;
  const journal=new SessionJournal(key,()=>{if(d.open)journal.panel(area,approvals);},room);
  journal.query=query;
  if(!room){
    const toggle=el("button","btn","查看审批");
    toggle.onclick=()=>{
      approvals=!approvals;
      toggle.textContent=approvals?"查看轨迹":"查看审批";
      journal.panel(area,approvals);
    };
    header.insertBefore(toggle,close);
  }
  close.onclick=()=>d.close();
  const timer=setInterval(()=>journal.update(),1500);
  d.onclose=()=>{clearInterval(timer);d.remove();};
  journal.update();
}

export class SessionJournal {
  constructor(node,changed,room=false) {
    this.room=room;
    this.node=node;
    this.changed=changed;
    this.rows=[];
    this.runs=new Map();
    this.mode="时长";
    this.query="";
    this.known=-1;
    this.before=0;
    this.error="";
  }
  async update(older=false) {
    if(this.busy)return;
    this.busy=true;
    const data=await post(this.room?"/desktop/seats":"/desktop/studio",{action:"activity",node:this.node,room:this.node,known:this.known,before:older?this.before:0});
    this.busy=false;
    if(!data.ok){
      if(!this.error){this.error=data.error||"读取失败";this.changed();}
      return;
    }
    if(data.unchanged && !this.error)return;
    this.error=data.damaged?"有 "+data.damaged+" 条不完整记录，已跳过":"";
    if(!data.unchanged){
      this.rows=older?[...data.rows,...this.rows]:data.rows;
      this.known=older?this.known:data.size;
      this.before=data.before;
      this.runs=group(this.rows);
      for(const run of this.runs.values()){
        const starts=new Map();
        for(const event of run){
          const key=event.tool_call_id || "model";
          if(["model","ToolCallRequested"].includes(event.type))starts.set(key,event.at);
          if(["modelEnd","ToolResult"].includes(event.type)&&starts.has(key))event.latency=Math.max(0,event.at-starts.get(key));
        }
      }
    }
    this.changed();
  }
  panel(host,approvals){
    const saved=host.querySelector(".event-list");
    const top=saved?.scrollTop || 0;
    const expanded=new Set([...host.querySelectorAll("details[open]")].map(x=>x.dataset.event));
    const tools=el("div","trace-controls"),list=el("div","event-list");
    const pending=el("div","pending-approval");
    const input=el("input","trace-filter");
    const focused=document.activeElement?.classList.contains("trace-filter");
    const cursor=document.activeElement?.selectionStart;
    input.type="search";input.placeholder=approvals?"搜索审批":"搜索工具、参数或结果";input.value=this.query;
    input.setAttribute("aria-label",input.placeholder);
    if(approvals){
      tools.append(el("strong","","审批记录 · 最新在上"));
      drawTask(pending,this.node,true);
    } else {
      for(const name of ["时长","轮次","调用","子调用"]){
        const button=el("button","trace-mode",name);
        button.setAttribute("aria-pressed",String(this.mode===name));
        button.onclick=()=>{this.mode=name;this.panel(host,false);};
        tools.append(button);
      }
    }
    if(this.before){
      const more=el("button","trace-mode","更早记录");
      more.onclick=()=>this.update(true);
      tools.append(more);
    }
    tools.append(input);
    host.replaceChildren(tools,pending,list);
    const draw=()=>{
      const match=this.query.trim().toLowerCase();
      let rows=this.rows.filter(e=>!match || (labels[e.type]+fmt(e)).toLowerCase().includes(match));
      list.replaceChildren();
      if(this.error)list.append(el("p","failed",this.error));
      if(approvals)rows=rows.filter(e=>["ApprovalRequested","Approval"].includes(e.type)).reverse();
      if(!rows.length){
        if(this.room && match){
          const reset=el("button","btn","查看房间全部轨迹");
          reset.onclick=()=>{this.query=input.value="";draw();};
          list.append(el("div","trace-empty","当前页没有匹配记录。旧记录可能缺少任务编号，房间中的其他事件不一定属于本任务。"),reset);
          return;
        }
        list.append(el("div","trace-empty",match?"没有匹配记录":approvals?"本会话暂无审批记录":"暂无执行事件。旧对话可在「原始记录」查看。"));
        return;
      }
      if(!approvals && this.mode==="时长")list.append(timeline(rows,list));
      if(!approvals && this.mode==="轮次"){
        for(const [key,events] of group(rows)){
          const box=fold(clock(events[0].at)+" · "+title(events)+" · "+(events[0].prompt||key),"event-group");
          box.dataset.event=key;box.append(...events.map(entry));list.append(box);
        }
      }else if(!approvals && ["调用","子调用"].includes(this.mode)){
        const byCall=new Map();
        for(const e of rows){
          if(!e.tool_call_id)continue;
          const key=e.run+"/"+e.tool_call_id;
          if(!byCall.has(key))byCall.set(key,[]);
          byCall.get(key).push(e);
        }
        for(const [key,events] of byCall){
          const first=events[0],last=events.at(-1);
          const box=fold(clock(first.at)+" · "+(first.name||first.tool_call_id)+" · "+duration(last.at-first.at)+" · "+describe(last).slice(0,100),"event-group");
          box.dataset.event=key;
          box.open=this.mode==="子调用";
          box.append(...events.map(entry));list.append(box);
        }
        if(!byCall.size)list.append(el("div","trace-empty","没有匹配的工具调用"));
      }else list.append(...rows.map(entry));
      for(const item of list.querySelectorAll("details"))if(expanded.has(item.dataset.event))item.open=true;
    };
    input.oninput=()=>{this.query=input.value;draw();};
    draw();
    list.scrollTop=top;
    if(focused){input.focus();input.setSelectionRange(cursor,cursor);}
  }
  summary(row,run,active=false) {
    const events=this.runs.get(run);
    if(!events)return;
    const detail=fold(title(events,active),"run-log");
    const names=[...new Set(calls(events).map(e=>e.name))].filter(Boolean);
    if(names.length)detail.firstChild.append(" · "+names.slice(0,3).join("、")+(names.length>3?"…":""));
    detail.dataset.event=run;
    const body=el("div","run-events");
    detail.ontoggle=()=>{if(detail.open&&!body.childElementCount)body.append(...events.map(entry));};
    detail.append(body);
    row.append(detail);
  }
  files(row,run) {
    const events=this.runs.get(run)||[];
    const files=new Map();
    for(const e of events){
      const c=e.change;
      if(!c?.path)continue;
      const item=files.get(c.path)||{added:0,removed:0};
      item.added+=c.added;item.removed+=c.removed;
      files.set(c.path,item);
    }
    if(!files.size)return;
    const total=[...files.values()].reduce((sum,c)=>[sum[0]+c.added,sum[1]+c.removed],[0,0]);
    const box=fold("已编辑 "+files.size+" 个文件","file-summary");
    if(total.every(Number.isFinite))box.firstChild.append(el("b","plus","  +"+total[0]),el("b","minus","  −"+total[1]));
    box.dataset.event="files-"+run;
    const cards=el("div","output-cards");
    const directory=events.find(e=>e.type==="context")?.directory;
    const root=state.projectPath?.replaceAll("\\","/")+"/";
    const base=directory?.replaceAll("\\","/");
    for(const [path,c] of files){
      const line=el("div","changed-file");
      line.append(el("span","",path));
      const relative=String(path).replaceAll("\\","/");
      if(base?.startsWith(root) && !relative.split("/").some(part=>!part||part.startsWith(".")||part.includes(":"))){
        const card=el("button","output-card");
        const file=relative.split("/").pop();
        card.append(el("b","",file),el("small","",base.slice(root.length)+"/"+relative));
        card.title="查看当前文件 · "+relative;
        card.onclick=()=>emit("open-file",base.slice(root.length)+"/"+relative);
        cards.append(card);
      }
      if(directory)line.title=directory+"/"+path;
      if(Number.isFinite(c.added))line.append(el("b","plus","+"+c.added),el("b","minus","−"+c.removed));
      box.append(line);
    }
    row.append(box);
    if(cards.children.length)row.append(cards);
  }
  footer(host,active) {
    const events=[...this.runs.values()].at(-1)||[];
    host.replaceChildren();
    host.hidden=!events.length && !active;
    if(host.hidden)return;
    const tools=calls(events),ok=events.filter(e=>e.type==="ToolResult"&&e.ok).length;
    const summary=el("button","task-link",active&&events.at(-1)?.type==="finish"?"正在启动…":events.length?title(events,active)+(tools.length?" · "+ok+" 次成功":""):"正在启动…");
    summary.onclick=()=>window.switchTab("trace");
    host.append(summary);
    const usage=events.filter(e=>e.usage?.totalTokens || e.usage?.total_tokens);
    const total=usage.reduce((n,e)=>n+Number(e.usage.totalTokens||e.usage.total_tokens),0);
    if(total)host.append(el("span","","用量 "+total.toLocaleString()+" tok"));
    if(events.some(e=>e.type==="ApprovalRequested"&&e.tool_call_id&&!events.some(a=>a.tool_call_id===e.tool_call_id&&a.type==="Approval"))&&active){
      const approve=el("button","task-link","查看审批");
      approve.onclick=()=>window.switchTab("approvals");
      host.append(approve);
    }
  }
}
