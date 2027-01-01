// 仅对房间已授权的投影做本地筛选。前置任务、改派和复核仍走原服务。
import {el} from "./api.js";
import {inspectSession} from "./session-journal.js";

const $ = id => document.getElementById("hv-"+id);
export const TASK_STAGES = {open:"待认领",doing:"进行中",asking:"等待回答",done:"已完成",
  failed:"执行失败",cancelled:"执行中断",unknown:"进度待核",paused:"已暂停"};
const pageSize = 16;
const owner = t => t.owner || t.offer?.seat || t.target || "";
const lines = t => [t.detail,t.steps?.at(-1),t.question,t.answer,t.result,...(t.artifacts||[])].filter(Boolean);
let view, page = 0, expanded = new Set(), prior = "";

function options(field, choices) {
  const key = JSON.stringify(choices);
  if (field.dataset.key === key) return;
  const value = field.value;
  field.dataset.key = key;
  field.replaceChildren(...choices.map(([id,text]) => new Option(text,id)));
  field.value = choices.some(([id])=>id===value) ? value : "";
}

function reset() {
  $("query").value = $("filter-status").value = $("filter-owner").value = "";
  page = 0;
}

function matches(task) {
  const query = $("query").value.toLowerCase().trim();
  const state = $("filter-status").value, seat = $("filter-owner").value;
  if (state && stage(task) !== state || seat && (owner(task)||"-") !== seat) return false;
  return !query || [task.id,task.title,owner(task),view.stages[stage(task)],evidence(task),owner(task) && view.label(owner(task)),...lines(task)]
    .some(text=>String(text || "").toLowerCase().includes(query));
}

// 任务被领取只代表归属。看板、成员和网络都用相同的席位证据判断运行状态。
export function taskStage(task,{room,managed,calls,unavailable}) {
  if(task.state!=="doing")return task.state;
  if(room.status==="paused")return "paused";
  if(unavailable)return "unknown";
  const job=managed[task.owner], call=calls[task.id];
  if(job?.active && job.task===task.id)return "doing";
  if(call?.seat===task.owner && call.revision===task.rev){
    if(call.status==="failed")return "failed";
    if(call.status==="cancelled")return "cancelled";
  }
  return "unknown";
}
const stage=task=>taskStage(task,view);

function evidence(task) {
  const {managed,calls,room,unavailable}=view;
  if(task.state!=="doing")return "";
  if(room.status==="paused")return "房间已暂停，继续协作后需核对席位";
  if(unavailable)return "无法核实席位状态";
  const job=managed[task.owner], call=calls[task.id];
  if(job?.active && job.task===task.id)return "本机执行中 · "+job.key+" · 单次上限 300 秒";
  const prefix=task.claimed_at?"已领取，尚无结果":"已指派，尚无结果";
  if(call?.seat===task.owner && call.revision===task.rev){
    if(call.error)return prefix+" · "+call.error+"。请核对轨迹后决定是否重新接入或改派";
    if(!call.status && !job?.active)return prefix+" · 未记录结束事件，请核对外部进程";
  }
  if(job && !job.active)return prefix+" · 席位状态 · "+job.status;
  if(job?.active)return prefix+" · "+job.status;
  return prefix+" · 本窗口没有运行中的席位，外部进度未知";
}

function rowFor(task) {
  const {room,stages,allow,button,label,respond,assign} = view;
  const row = el("article","hv-card " + stage(task));
  row.id = "task-" + task.id;
  row.tabIndex = -1;
  const content = el("details");
  const deps = task.deps.map(id => room.tasks[id]).filter(t=>t && t.state !== "done");
  const hint = task.blocked ? "需人工改派" : deps.length ? "等待 " + deps.map(t=>t.title).join("、") :
    task.offer ? (task.offer.reminded ? "已提醒" : "已邀请") : "";
  const title = el("summary",null,task.title);
  title.title = task.title;
  content.append(title);
  const body = lines(task);
  for (const line of body.length ? body : ["暂无详情"]) content.append(el("div",null,line));
  content.append(el("div",null,"任务 "+task.id));
  if(task.owner){
    content.append(el("div",null,"本机席位目录 Agents/"+room.id+"/"+task.owner));
    const call=view.calls[task.id];
    if(call?.seat===task.owner && call.revision===task.rev)content.append(el("div",null,"调用 "+call.run));
  }
  content.open = expanded.has(task.id);
  content.ontoggle = () => {
    if (!content.isConnected) return;
    if (content.open) expanded.add(task.id);
    else expanded.delete(task.id);
  };
  const action = el("div","hv-bar");
  if(task.owner)action.append(button("轨迹",()=>inspectSession(room.id,true,task.id)));
  if (task.state === "asking") action.append(button("回答",()=>respond(task)));
  if (allow && task.state !== "done") action.append(button("改派",()=>assign(task)));
  const name = owner(task) ? label(owner(task)) : "待分配";
  const who = el("span","muted",name);
  who.title = name;
  row.append(el("small","hv-stage",stages[stage(task)]),content,who,action);
  if (hint) row.append(el("small","hv-hint",hint));
  const detail=evidence(task);
  if(detail)row.append(el("small","hv-hint",detail+(task.updated_at?" · 任务更新于 "+new Date(task.updated_at*1000).toLocaleString():"")));
  return row;
}

function paint(reveal) {
  const rows = view.tasks.filter(matches);
  if (reveal) page = Math.max(0,Math.floor(rows.findIndex(t=>t.id===reveal)/pageSize));
  const total = Math.max(1,Math.ceil(rows.length/pageSize));
  page = Math.min(page,total-1);
  $("page").textContent = rows.length + " 项 · " + (page+1) + "/" + total;
  $("prev").disabled = page === 0;
  $("more").disabled = page+1 >= total;
  $("prev").hidden = $("more").hidden = total === 1;
  const shown = rows.slice(page*pageSize,(page+1)*pageSize);
  $("tasks").replaceChildren(...shown.map(rowFor));
  if (!shown.length) $("tasks").append(el("p","muted",view.tasks.length ? "没有匹配的任务" : "暂无任务"));
}

function bind() {
  for (const name of ["query","filter-status","filter-owner"])
    $(name).oninput = () => { page = 0; paint(); };
  $("reset").onclick = () => { reset(); paint(); };
  $("prev").onclick = () => { if (page) { page--; paint(); } };
  $("more").onclick = () => { page++; paint(); };
  $("tasks").addEventListener("reveal",e => {
    reset();
    expanded.add(e.detail);
    paint(e.detail);
  });
}

export function renderTasks(data) {
  if (!view) bind();
  if (view?.room.id !== data.room.id) { reset(); expanded.clear(); }
  view = {...data,stages:TASK_STAGES};
  const {room,stages,tasks,allow} = view;
  const key = JSON.stringify([room.id,room.status,tasks,room.seats,allow,data.managed,data.calls,data.unavailable]);
  if (key === prior) return;
  prior = key;
  options($("filter-status"),[["","全部状态"],...Object.entries(stages).map(([id,text])=>
    [id,text+" · "+tasks.filter(t=>stage(t)===id).length])]);
  options($("filter-owner"),[["","全部成员"],["-","待分配"],...Object.entries(room.seats).map(([id,s])=>[id,s.name])]);
  paint();
}
