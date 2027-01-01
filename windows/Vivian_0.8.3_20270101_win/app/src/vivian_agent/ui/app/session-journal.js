import {el,post} from "./api.js";
import {state,emit} from "./store.js";
import {clock,duration,indexRun,eventKey,timeline,latencyOf} from "./event-timeline.js";
import {drawTask} from "./runtime-chat.js";

const labels={workflow:"编排关联",start:"输入",context:"环境",model:"模型",modelEnd:"模型返回",ToolCallRequested:"工具申请",
  ToolResult:"工具结果",ApprovalRequested:"发起审批",Approval:"审批",AgentError:"错误",finish:"结束",
  arguments:"参数",output:"返回",error:"错误",file:"文件"};
const status={completed:"已完成",failed:"失败",cancelled:"已取消",allow:"本次已允许",deny:"已拒绝",expired:"已过期",
  auto:"自动放行",interrupted:"中断"};
const fmt=value=>typeof value==="string"?value:JSON.stringify(value,null,2);
const isTool=e=>e.tool_call_id || e.type==="file";
const lane=e=>isTool(e)||e.type.startsWith("Approval")?2:["model","modelEnd"].includes(e.type)?1:0;
const calls=rows=>rows.filter(r=>r.type==="ToolCallRequested");
function outcome(e){
  return status[e.decision] || status[e.status] || (e.allowed===false?"未获授权":e.ok===false?"失败":e.ok===true?"成功":"");
}
function tone(e){
  if(["deny","expired","cancelled"].includes(e.decision) || e.allowed===false)return "blocked";
  if(e.error || e.ok===false || e.status==="failed" || e.type==="AgentError")return "failed";
  if(e.ok===true || e.decision==="allow" || e.status==="completed")return "success";
  return e.type==="ApprovalRequested"?"request":"";
}
function brief(value){
  if(Array.isArray(value))return value.length+" 项";
  if(value && typeof value==="object")return Object.keys(value).length+" 个字段";
  if(typeof value==="string")return value.length+" 个字符";
  return value==null?"":String(value);
}
function describe(e){
  const content=e.type==="arguments"?brief(e.arguments):e.type==="output"?brief(e.output):"";
  const location=e.type==="context" && e.directory?"工作目录已记录":"";
  return [e.agent,e.seat,e.operation,e.model,e.name,outcome(e),e.external?"外部执行器":"",location,e.prompt,
    e.error,e.code,e.summary,e.change?.path,latencyOf(e)!=null?duration(latencyOf(e)):"",content,e.step!=null?"步骤 "+e.step:null]
    .filter(Boolean).join(" · ").replace(/\s+/g," ").slice(0,230);
}
const filterText=new WeakMap();
function searchable(e){
  if(!filterText.has(e))filterText.set(e,[labels[e.type],describe(e),fmt(e)].join(" ").toLowerCase());
  return filterText.get(e);
}
function fold(title,cls="") {
  const box=el("details",cls);
  box.append(el("summary","",title));
  return box;
}
function entry(e) {
  const box=fold("","event-row lane-"+lane(e));
  box.dataset.event=eventKey(e);
  const head=box.firstChild;
  box.dataset.kind=e.type;
  box.dataset.tone=tone(e);
  if(box.dataset.tone==="failed")box.classList.add("failed");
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
  const outcomes=new Set(rows.filter(e=>e.type==="Approval").map(outcome));
  const rejected=outcomes.has("已拒绝")?"审批已拒绝":outcomes.has("已过期")?"审批已过期":
    rows.some(e=>e.allowed===false)?"未获授权":"";
  const failed=rows.some(e=>e.type==="ToolResult" && e.ok===false && e.allowed!==false);
  return [end?end.status==="completed"?"本轮已完成":status[end.status]||end.status:active?"执行中":begin?"未记录结束事件":"执行记录",
    begin && end?duration(Math.max(0,end.at-begin.at)):"",
    count?count+" 次工具申请":"",rejected,failed?"工具失败":""].filter(Boolean).join(" · ");
}
function group(rows) {
  const runs=new Map();
  for(const e of rows){
    if(!runs.has(e.run))runs.set(e.run,[]);
    runs.get(e.run).push(e);
  }
  return runs;
}

// 宿主更新时只返回最新一页。复用已读部分前先核对偏移、完整重叠区以及内容。
// 文件缩短、重写或两次读取之间跳过整页时直接采用新页，不混合两个版本。
function appendedRows(previous,page){
  const {rows,known,before}=previous, fresh=page.rows;
  if(!rows.length||!fresh.length||page.size<=known||page.damaged||
    page.before<before||page.before>=known)return null;
  const start=page.before===before?0:Math.max(1,rows.length-fresh.length+1);
  const end=page.before===before?1:rows.length;
  for(let i=start;i<end;i++){
    if(rows[i].at!==fresh[0].at||rows[i].run!==fresh[0].run||rows[i].type!==fresh[0].type)continue;
    const n=rows.length-i;
    if(n<fresh.length&&JSON.stringify(rows.slice(i))===JSON.stringify(fresh.slice(0,n)))return fresh.slice(n);
  }
  return null;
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
    this.chartOpen=true;
    this.query="";
    this.approvalQuery="";
    this.known=-1;
    this.before=0;
    this.pagesRead=1;
    this.error="";
  }
  async update(older=false) {
    if(this.busy){
      if(older&&!this.loadingOlder)this.queuedOlder=true;
      // The last notification can arrive between a periodic read and its reply.
      // Coalesce it, since chat polling stops as soon as the turn completes.
      if(!older)this.queuedLatest=true;
      return;
    }
    if(older&&!this.before)return;
    this.busy=true;
    this.loadingOlder=older;
    const data=await post(this.room?"/desktop/seats":"/desktop/studio",{action:"activity",node:this.node,room:this.node,known:this.known,before:older?this.before:0});
    this.busy=false;
    this.loadingOlder=false;
    if(this.queuedOlder){
      this.queuedOlder=false;
      queueMicrotask(()=>this.update(true));
    }
    if(this.queuedLatest){
      this.queuedLatest=false;
      queueMicrotask(()=>this.update());
    }
    if(!data.ok){
      if(!this.error){this.error=data.error||"读取失败";this.changed();}
      return;
    }
    if(data.unchanged && !this.error)return;
    this.error=data.damaged?"有 "+data.damaged+" 条不完整记录，已跳过":"";
    if(!data.unchanged){
      if(older&&data.size<this.known){
        this.known=-1;
        return this.update();
      }
      const tail=older?null:appendedRows(this,data);
      if(older){
        this.pagesRead+=1;
        this.rows=[...data.rows,...this.rows];
        this.before=data.before;
      }else{
        // 无人翻页时限制会话缓存，避免长时间运行时无限累积。
        if(tail&&this.rows.length+tail.length<=300*(this.pagesRead+1)){
          this.rows=this.rows.concat(tail);
        }else{
          this.rows=data.rows;
          this.before=data.before;
          this.pagesRead=1;
        }
        this.known=data.size;
      }
      const previous=this.runs;
      this.runs=group(this.rows);
      for(const [key,run] of this.runs){
        const earlier=previous.get(key);
        if(earlier?.length===run.length&&run.every((event,i)=>event===earlier[i])){
          this.runs.set(key,earlier);
          continue;
        }
        indexRun(run);
        for(const event of run)filterText.delete(event);
        if(earlier?.length===run.length && JSON.stringify(earlier)===JSON.stringify(run))this.runs.set(key,earlier);
      }
    }
    this.changed();
  }
  panel(host,approvals){
    const filter=approvals?"approvalQuery":"query";
    // 增量更新只改变事件列表。保持搜索框的输入法候选、选择范围和审批按钮焦点。
    let view=this.view;
    if(!view || view.list.parentNode!==host || view.approvals!==approvals){
      const tools=el("div","trace-controls"),list=el("div","event-list");
      const pending=el("div","pending-approval"),input=el("input","trace-filter");
      input.type="search";
      input.placeholder=approvals?"搜索审批":"搜索工具、参数或结果";
      input.value=this[filter];
      input.setAttribute("aria-label",input.placeholder);
      if(approvals)tools.append(el("strong","","审批记录 · 最新在上"));
      else{
        for(const name of ["时长","轮次","调用","子调用"]){
          const button=el("button","trace-mode",name);
          button.dataset.mode=name;
          button.onclick=()=>{this.mode=name;this.panel(host,false);};
          tools.append(button);
        }
      }
      const more=el("button","trace-mode","更早记录");
      more.onclick=()=>this.update(true);
      tools.append(more,input);
      // 当前请求和按钮排在历史筛选之前，窄窗可以沿同一方向下翻到过往决定。
      host.replaceChildren(pending,tools,list);
      view=this.view={approvals,tools,pending,list,input,more};
      let frame=0;
      input.oninput=e=>{
        this[filter]=input.value;
        if(frame || e.isComposing)return;
        frame=requestAnimationFrame(()=>{
          frame=0;
          if(this.view===view && host.isConnected && host.contains(input))this.panel(host,approvals);
        });
      };
      input.oncompositionend=()=>{this[filter]=input.value;this.panel(host,approvals);};
    }
    const {tools,pending,list,input,more}=view;
    if(approvals)drawTask(pending,this.node,true);
    more.hidden=!this.before;
    const match=this[filter].trim().toLowerCase();
    if(view.rows===this.rows && view.match===match && view.error===this.error && view.mode===this.mode)return;
    const top=view.match===match && view.mode===this.mode?list.scrollTop:0;
    const extend=!approvals&&this.mode==="时长"&&view.mode===this.mode&&!match&&!view.match&&!this.error&&!view.error&&
      view.rows?.length&&this.rows.length>view.rows.length&&view.rows.every((event,i)=>this.rows[i]===event);
    const offset=view.rows?.length||0;
    Object.assign(view,{rows:this.rows,match,error:this.error,mode:this.mode});
    for(const btn of tools.querySelectorAll("[data-mode]"))btn.setAttribute("aria-pressed",String(btn.dataset.mode===this.mode));
    const markFocus=list.contains(document.activeElement)?document.activeElement.closest(".segment")?.dataset.event:null;
    if(extend){
      const chart=list.querySelector(".time-strip");
      if(chart){
        chart.replaceWith(timeline(this.rows,list,labels,this));
        list.append(...this.rows.slice(offset).map(entry));
        if(markFocus)[...list.querySelectorAll(".segment")].find(item=>item.dataset.event===markFocus)?.focus({preventScroll:true});
        list.scrollTop=top;
        return;
      }
    }
    const expanded=new Set([...list.querySelectorAll("details[open]")].map(x=>x.dataset.event));
    const focus=list.contains(document.activeElement)?document.activeElement.closest("details")?.dataset.event:null;
    const draw=()=>{
      let rows=this.rows.filter(e=>!match || searchable(e).includes(match));
      list.replaceChildren();
      if(this.error)list.append(el("p","failed",this.error));
      if(approvals)rows=rows.filter(e=>["ApprovalRequested","Approval"].includes(e.type)).reverse();
      if(!rows.length){
        if(this.room && match){
          const reset=el("button","btn","查看房间全部轨迹");
          reset.onclick=()=>{this[filter]=input.value="";this.panel(host,approvals);};
          list.append(el("div","trace-empty","当前页没有匹配记录。旧记录可能缺少任务编号，房间中的其他事件不一定属于本任务。"),reset);
          return;
        }
        list.append(el("div","trace-empty",match?"没有匹配记录":approvals?"本会话暂无审批记录":"暂无执行事件。可在「对话」查看聊天记录。"));
        return;
      }
      if(!approvals && this.mode==="时长")list.append(timeline(rows,list,labels,this));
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
      if(markFocus)[...list.querySelectorAll(".segment")].find(item=>item.dataset.event===markFocus)?.focus({preventScroll:true});
      for(const item of list.querySelectorAll("details")){
        if(expanded.has(item.dataset.event))item.open=true;
        if(focus && focus===item.dataset.event)item.firstChild.focus({preventScroll:true});
      }
    };
    draw();
    list.scrollTop=top;
  }
  summary(row,run,active=false) {
    const events=this.runs.get(run);
    if(!events)return;
    const detail=fold(title(events,active),"run-log");
    const names=[...new Set(calls(events).map(e=>e.name))].filter(Boolean);
    if(names.length)detail.firstChild.append(" · "+names.slice(0,3).join("、")+(names.length>3?"…":""));
    detail.dataset.event=run;
    const issues=events.map(tone);
    detail.dataset.tone=issues.includes("failed")?"failed":issues.includes("blocked")?"blocked":active?"active":"complete";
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
  footer(host,events=[],waiting=false){
    host.hidden=false;
    let summary=host.querySelector(".task-link");
    if(!summary){
      summary=el("button","task-link","查看轨迹");
      summary.onclick=()=>window.switchTab("trace");
      const approve=el("button","task-link approval-link","查看审批");
      approve.onclick=()=>window.switchTab("approvals");
      host.append(summary,el("span","task-usage"),approve);
    }
    const total=events.reduce((n,e)=>n+(Number(e.usage?.totalTokens||e.usage?.total_tokens)||0),0);
    const count=calls(events).length;
    const text=[count?count+" 次工具申请":"",total?total.toLocaleString()+" tokens":""].filter(Boolean).join(" · ");
    const detail=host.querySelector(".task-usage");
    if(detail.textContent!==text)detail.textContent=text;
    host.querySelector(".approval-link").hidden=!waiting;
  }
}
