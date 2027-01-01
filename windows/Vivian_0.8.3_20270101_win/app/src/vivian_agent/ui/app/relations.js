import { get, post, el, toast, fmtTime } from "./api.js";
import { state, on, emit, noteById, loadWorkbench } from "./store.js";
import { renderStatus } from "./status.js";

const byId = id => document.getElementById(id);
function label(id) {
  const note=noteById(id);
  return note ? note.title + (repeated.has(note.title) ? " · "+id.slice(-4) : "") : id;
}
const repeated = new Set();
let connecting=false, stopping=false, relationKey="", shownNote, lastHistory;
let generation = 0;
let historyTimer;
const statuses = { running: "执行中", ok: "已完成", denied: "权限拒绝", stopped: "已急停", interrupted: "会话中断",
  error: "失败", refused: "已拒绝", budget: "预算已用尽", max_hops: "达到跳数上限" };

function availableTarget(){
  const select=byId("relation-target");
  return Boolean(state.selectedNoteId && !select.disabled && select.value && !connecting);
}
function renderRelations() {
  const id=state.selectedNoteId, edges=state.edges.filter(e=>e.from===id||e.to===id);
  const key=JSON.stringify([id,edges,state.notes.map(n=>[n.id,n.title])]);
  if(key===relationKey)return;
  relationKey=key;
  const names=new Set(), connected=new Set([id]);
  repeated.clear();
  for(const n of state.notes){
    if(names.has(n.title))repeated.add(n.title);
    names.add(n.title);
  }
  const list=byId("relation-list"), select=byId("relation-target");
  const previous=shownNote===id?select.value:"";
  if(shownNote!==id)byId("relation-pane").scrollTop=0;
  shownNote=id;
  list.replaceChildren();
  for(const edge of edges){
    const upstream=edge.to===id,other=upstream?edge.from:edge.to;
    const direction=edge.direction==="both"?"双向":upstream?"上游":"下游";
    connected.add(other);
    const row=el("button","relation-row");
    row.title=label(other);
    row.append(el("small","",direction+" · "+(edge.mode==="auto"?"自动":"手动")),
               el("strong","",label(other)));
    row.disabled=!noteById(other);
    row.onclick=()=>emit("open-editor",other);
    list.append(row);
  }
  if(!edges.length)list.append(el("p","muted",id?"这篇笔记还没有连接。":"选择一篇笔记查看关系。"));
  // 右栏用端点去重接口，画布可以另建多条边。
  const targets=state.notes.filter(n=>!connected.has(n.id));
  select.replaceChildren(new Option(id&&!targets.length?"暂无可连接的笔记":"选择下游笔记",""),
    ...targets.map(n=>new Option(n.title+(repeated.has(n.title)?" · "+n.id.slice(-4):""),n.id)));
  if(previous&&targets.some(n=>n.id===previous))select.value=previous;
  select.disabled=!id||!targets.length;
  byId("relation-connect").disabled=!availableTarget();
}

function fillRun(card,run){
  const runner = state.agents?.find(agent => agent.id === run.runner);
  card.append(el("p", "muted", (runner?.label || run.runner || "执行") + " · " + (run.id || "—")));
  const budget = run.budget;
  if (budget?.limits) {
    card.append(el("p", "muted", "调用 " + (budget.used?.api_calls ?? 0) + " / " +
      budget.limits.max_api_calls + " · 时限 " + budget.limits.max_seconds + " 秒"));
  }
  for (const delivery of run.deliveries || []) {
    card.append(el("p", "", (delivery.title || delivery.from) + " → " + label(delivery.to) + " · 已写入 context.md"));
    if (delivery.from && noteById(delivery.from)) {
      const upstream = el("button", "btn mini", "查看来源笔记");
      upstream.onclick = () => emit("open-editor", delivery.from);
      card.append(upstream);
    }
  }
  for (const hop of run.hops || []) {
    if (hop.tools?.length) card.append(el("p", "muted", hop.tools.join(" → ")));
    card.append(el("pre", "", hop.error || hop.output));
  }
  if (run.stop_reason) card.append(el("p", "warn", run.stop_reason));
}

function showRuns(host,runs){
  const saved=new Map([...host.querySelectorAll("details[data-run]")].map(node=>[node.dataset.run,node]));
  const desired=[];
  for(const run of runs){
    const signature=JSON.stringify(run);
    let card=saved.get(run.id);
    if(card?.signature!==signature){
      const expanded=card?.open;
      card=el("details","execution");
      card.signature=signature;
      card.dataset.run=run.id;
      card.dataset.status=run.status;
      const summary=el("summary");
      summary.append(el("strong","",statuses[run.status]||run.status),el("time","",fmtTime(run.startedAt)));
      card.append(summary);
      card.ontoggle=()=>{
        if(card.open && card.children.length===1)fillRun(card,run);
      };
      if(expanded)card.open=true;
    }
    desired.push(card);
  }
  if(!runs.length)desired.push(el("p","muted","执行后可在这里查看记录。"));
  const keep=new Set(desired);
  for(const card of [...host.children])if(!keep.has(card))card.remove();
  desired.forEach((card,i)=>{
    if(host.children[i]!==card)host.insertBefore(card,host.children[i]||null);
  });
}

async function refreshHistory(){
  const seq=++generation,id=state.selectedNoteId;
  const host=byId("execution-list"), count=byId("execution-count"), stop=byId("flow-stop");
  if(lastHistory!==id){
    host.replaceChildren();
    lastHistory=id;
    count.textContent="";
  }
  const result=await get("/api/flows"+(id?"?to="+encodeURIComponent(id):""));
  if(seq!==generation||id!==state.selectedNoteId)return;
  if(!result.ok){
    count.textContent="";
    const retry=el("button","btn mini","重试");
    retry.onclick=refreshHistory;
    host.replaceChildren(el("p","err",result.error),retry);
    return;
  }
  const runs=result.runs||[];
  state.agentHistory={id,runs};
  renderStatus();
  const stopped=Boolean(result.state?.stopped);
  stop.textContent=stopped?"恢复流转":"全局急停";
  stop.title=stopped?"恢复工作区的流转":"暂停工作区的全部流转";
  stop.dataset.stopped=String(stopped);
  count.textContent=runs.length?String(runs.length):"";
  showRuns(host,runs);
}

export function initRelations(){
  const connect=byId("relation-connect"),stop=byId("flow-stop");
  byId("relation-target").onchange=()=>{connect.disabled=!availableTarget();};
  connect.onclick=async()=>{
    if(!availableTarget())return;
    const body={from:state.selectedNoteId,to:byId("relation-target").value,mode:"auto"};
    connecting=connect.disabled=true;
    try{
      let result=await post("/api/edges",body);
      if(result.needs_cycle_confirm){
        if(state.selectedNoteId!==body.from||!confirm("此连接将形成自动流转环。确认创建？"))return;
        result=await post("/api/edges",{...body,confirm_cycle:true});
      }
      if(!result.ok)return toast(result.error,"error");
      await loadWorkbench();
      emit("activity",{});
    }finally{
      connecting=false;
      connect.disabled=!availableTarget();
    }
  };
  stop.onclick=async()=>{
    if(stopping)return;
    stopping=stop.disabled=true;
    try{
      const result=await post("/api/flows/stop",{stopped:stop.dataset.stopped!=="true"});
      if(!result.ok)toast(result.error,"error");
      await refreshHistory();
    }finally{stopping=stop.disabled=false;}
  };
  on("workbench", renderRelations);
  on("note-selected", () => { renderRelations(); refreshHistory(); });
  on("activity", (update) => {
    const id = state.selectedNoteId;
    if (!update?.reset && update?.events && id && !update.events.some(row => row.note === id || row.notes?.includes(id))) return;
    if (historyTimer) return;
    historyTimer = setTimeout(() => { historyTimer = null; refreshHistory(); }, 90);
  });
  refreshHistory();
}

export function subscribeActivity(embed) {
  const bus = new BroadcastChannel("fusion-activity");
  bus.onmessage = e => emit("activity", e.data);
  if (embed) return;
  let after = -1;
  async function listen() {
    const update = await get("/api/activity?after=" + after);
    if (update.ok) {
      if (update.reset || update.seq !== after) {
        bus.postMessage(update);
        emit("activity", update);
      }
      after = update.seq;
    }
    setTimeout(listen, update.ok ? 0 : 3000);
  }
  listen();
}

