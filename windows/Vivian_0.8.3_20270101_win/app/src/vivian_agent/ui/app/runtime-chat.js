import {el, toast} from "./api.js";
import {startTurn, turn, cancel, approve, eventURL, latestTurn} from "./api-v1.js";

import {icon,native} from "./desktop-icons.js";
import {emit} from "./store.js";

const problems = {
  DEEPSEEK_KEY_MISSING: "尚未设置 DeepSeek 密钥。请设置后再发送。",
  DEEPSEEK_KEY_FORMAT: "已保存的 DeepSeek 密钥格式异常。请重新粘贴完整密钥，本轮未发送。",
  DEEPSEEK_KEY_UNREADABLE: "当前 Windows 账户无法读取已保存的密钥。请重新设置，本轮未发送。",
  DEEPSEEK_AUTH: "DeepSeek 认证失败（401）。请重新验证密钥。",
  DEEPSEEK_BALANCE: "DeepSeek 返回余额不足（402）。请检查 API 账户余额。",
  DEEPSEEK_FORBIDDEN: "DeepSeek 拒绝访问（403）。请核对 API 权限。",
  DEEPSEEK_LIMIT: "DeepSeek 请求过于频繁（429）。请稍后重试。",
  DEEPSEEK_REQUEST: "DeepSeek 未接受此次请求。请检查模型和请求参数。",
  DEEPSEEK_SERVICE: "DeepSeek 服务暂时不可用，请稍后重试。",
  DEEPSEEK_CONNECTION: "连接 DeepSeek 失败。请检查网络连接。"
};

export function taskProblem(code) {
  return Object.hasOwn(problems,code) ? problems[code] : "本轮未完成。请在「轨迹」中查看执行记录。";
}

export function configureDeepSeek() {
  const query=new URLSearchParams(location.search);
  if ((!query.has("shell") && !query.has("embed")) || !native("deepseek-key")) {
    toast("请在程序目录运行 Configure-Keys.cmd。","warn");
  }
}

const sessions = new Map();
const terminal = new Set(["completed", "failed", "cancelled", "interrupted"]);
const status = {running:"执行中", waiting:"等待审批", cancelled:"已取消，已执行的操作仍会保留",
  failed:"任务失败", interrupted:"任务中断", completed:"已完成"};

function action(task,key,label,send){
  const button=el("button","btn",label);
  button.type="button";
  button.dataset.command=key;
  task.locks??=new Set();
  button.disabled=task.locks.has(key);
  function lock(value){
    if(value)task.locks.add(key);
    else task.locks.delete(key);
    for(const b of document.querySelectorAll(".runtime-task button[data-command]")){
      if(b.dataset.command===key)b.disabled=value;
    }
    if(task.row.pending?.tool_call_id===key)task.refresh?.();
  }
  button.onclick=async()=>{
    if(task.locks.has(key))return;
    lock(true);
    try{
      const reply=await send();
      if(reply.ok)return;
      toast(reply.error?.message || "操作失败，请检查连接","error");
    }catch{toast("请求未完成，请检查连接","error");}
    lock(false);
  };
  return button;
}

const surfaces=new WeakMap();

function makeSurface(task,host){
  const panel=el("div","chat-msg agent runtime-task");
  const head=el("div","runtime-head"),phase=el("b");
  head.append(el("span","",task.agent.label),phase);
  phase.setAttribute("role","status");
  panel.append(head);
  host.append(panel);
  const view={panel,task,head,phase};
  surfaces.set(host,view);
  return view;
}

// 提交审批会返回快照。只核对当前调用的决定，正文和事件游标仍由订阅推进。
// 回包丢失时只读一次，绝不自动再次提交。另一个窗口可能已经决定，或请求已过期。
const receipts=new Map([
  ["allow","已允许本次调用，等待工具返回"],["deny","已拒绝本次调用"],
  ["expired","审批已超时"],["cancelled","审批已取消"]
]);
async function submitDecision(task,call,decision){
  const {turn_id,note_id}=task.row,id=call.tool_call_id;
  const current=()=>sessions.get(note_id)===task && task.row.turn_id===turn_id &&
    task.row.pending?.tool_call_id===id && task.row.pending?.fingerprint===call.fingerprint;
  if(!current())return {ok:true};
  const sent=await approve(id,{turn_id,decision});
  if(!current())return {ok:true};
  const check=sent.offline||["REQUEST_CONFLICT","TURN_ALREADY_FINISHED"].includes(sent.error?.code);
  const reply=check?await turn(turn_id):sent;
  if(!current())return {ok:true};
  const snapshot=reply.ok&&reply.data;
  if(snapshot?.turn_id===turn_id && snapshot.note_id===note_id && snapshot.pending?.tool_call_id!==id){
    const record=snapshot.calls?.findLast(e=>e.type==="Approval" && e.tool_call_id===id &&
      (!call.fingerprint||call.fingerprint===e.fingerprint));
    if(receipts.has(record?.decision)){
      task.receipt=receipts.get(record.decision);
      task.row.pending=null;
      task.row.status="running";
      task.refresh();
      return {ok:true};
    }
  }
  return check || sent.ok ? {ok:false,error:{message:"尚未确认审批结果，请核对执行记录。"}} : sent;
}

function approvalCard(task,call){
  const request=el("section","approval-request"),buttons=el("div","approval-actions");
  request.setAttribute("aria-label","待审批的工具调用");
  const title=el("strong");
  title.append(icon("shield"),"确认工具调用",el("code","",call.name || "当前操作"));
  const detail=el("pre","",call.description);
  detail.tabIndex=0;
  detail.setAttribute("aria-label","工具用途与本次请求参数");
  request.append(title,detail);
  for(const [label,decision] of [["拒绝","deny"],["仅允许本次","allow"]]){
    const b=action(task,call.tool_call_id,label,()=>submitDecision(task,call,decision));
    b.dataset.decision=decision;
    buttons.append(b);
  }
  request.append(buttons);
  return request;
}

export function drawTask(host,noteId,approvalOnly=false){
  const task=sessions.get(noteId);
  let view=surfaces.get(host);
  if(view && (view.task!==task || view.panel.parentNode!==host || (approvalOnly && !task?.row.pending))){
    view.panel.remove();
    surfaces.delete(host);
    view=null;
  }
  if(!task || (approvalOnly && !task.row.pending))return;
  view??=makeSurface(task,host);
  const {row,agent}=task;
  const approval=task.locks?.has(row.pending?.tool_call_id)?"正在提交审批":"等待审批";
  const phase=task.retrying?"正在重新连接":row.pending?approval:task.receipt||status[row.status]||"正在启动";
  if(view.phase.textContent!==phase)view.phase.textContent=phase;
  if(agent.cancel && row.turn_id && !view.stop){
    view.stop=action(task,"stop-"+row.turn_id,"取消任务",()=>cancel(task.row.turn_id));
    view.stop.classList.add("runtime-cancel");
    view.head.append(view.stop);
  }
  if(!approvalOnly && row.text!==view.text){
    if(!view.answer && row.text){
      view.answer=el("pre","runtime-answer");
      view.head.after(view.answer);
    }
    if(view.answer){
      const prior=view.text || "";
      if(prior && row.text?.startsWith(prior))view.answer.firstChild.appendData(row.text.slice(prior.length));
      else view.answer.textContent=row.text || "";
    }
    view.text=row.text;
  }
  // 同一审批在文本增量和轨迹轮询期间保持节点、键盘焦点与重复点击锁。
  const call=row.pending;
  if(view.call?.tool_call_id!==call?.tool_call_id || view.call?.description!==call?.description || view.call?.name!==call?.name){
    view.request?.remove();
    view.call=call;
    view.request=call && approvalCard(task,call);
    if(view.request)view.panel.append(view.request);
  }
  return {run:row.turn_id,waiting:!!call};
}

export async function runTask(agent, noteId, prompt, render) {
  const request = {agent:agent.id, note_id:noteId, prompt, confirm:true, idempotency_key:crypto.randomUUID()};
  const task = {agent, row:{text:""}};
  sessions.set(noteId, task);
  const refresh = () => render(noteId,true);
  render(noteId,false);
  try {
    let reply = await startTurn(request);
    // 首次响应丢失时仅尝试找回任务，不重新发送提示词。
    if (reply.offline) {
      const found = await latestTurn({note_id: noteId, idempotency_key: request.idempotency_key});
      const saved = found.ok && found.data.turn;
      if (saved && saved.agent === agent.id && saved.note_id === noteId) reply = {ok:true, data:saved};
    }
    if (!reply.ok) return {ok:false, error:reply.error?.message || reply.error};
    task.row = reply.data;
    await watch(task, refresh);
    const {row} = task;
    if (row.status === "failed" && agent.id === "vivian") {
      return {ok:false, code:row.error_code, error:taskProblem(row.error_code)};
    }
    const result = row.status === "completed" ? row.text : [row.text,status[row.status]].filter(Boolean).join("\n");
    return {ok:true, run:{id:row.turn_id}, memory:row.memory, model:agent.label, provider:"任务", turn:{text:result}};
  } finally {
    sessions.delete(noteId);
  }
}

const checking = new Set();
const notified = new Set();

export async function resumeTask(noteId, agents, running, refresh) {
  if (running.has(noteId) || checking.has(noteId) || sessions.has(noteId)) return;
  checking.add(noteId);
  try {
    const reply = await latestTurn({note_id: noteId});
    const row = reply.ok && reply.data.turn;
    if (!row || row.note_id !== noteId || running.has(noteId) || sessions.has(noteId)) return;
    if (terminal.has(row.status)) {
      if (row.status === "interrupted" && !notified.has(row.turn_id)) {
        notified.add(row.turn_id);
        toast("上次任务已中断，旧审批已失效。请先核对已执行的操作。", "warn");
      }
      return;
    }
    const agent = agents?.find(a => a.id === row.agent) || {label: row.agent, cancel: false};
    const task = {row, agent};
    sessions.set(noteId, task);
    running.add(noteId);
    try {
      await watch(task, refresh);
      return task.row;
    } finally {
      sessions.delete(noteId);
      running.delete(noteId);
      refresh();
    }
  } finally {
    checking.delete(noteId);
  }
}

function watch(task, refresh) {
  task.refresh=refresh;
  return new Promise(resolve => {
    let delay = 2000;
    let frame=0;
    function flush(){
      cancelAnimationFrame(frame);
      frame=0;
      refresh();
    }
    function retry() {
      task.retrying = true;
      flush();
      setTimeout(async () => {
        const response = await turn(task.row.turn_id);
        if (!response.ok) {
          if (response.error?.code === "NOT_FOUND") {
            task.row.status = "interrupted";
            return resolve();
          }
          return retry();
        }
        task.row = response.data;
        task.receipt=null;
        connect();
      }, delay);
      delay = Math.min(30000, delay * 2);
    }
    function connect() {
      const row = task.row;
      if (terminal.has(row.status)) return resolve();
      const source = new EventSource(eventURL(row.cursor));
      const reconnect = () => {
        source.onmessage = source.onerror = null;
        source.close();
        retry();
      };
      source.onopen = () => {
        const resumed=task.retrying;
        task.retrying = false; delay = 2000;
        if(resumed)refresh();
      };
      source.onerror = reconnect;
      source.onmessage = ({data}) => {
        let event;
        try { event = JSON.parse(data); } catch { return reconnect(); }
        if (event.turn_id !== row.turn_id || event.seq <= row.seq) return;
        if (event.seq !== row.seq + 1) return reconnect();
        row.seq = event.seq;
        row.status = "running";
        if (event.type === "AgentError") row.error_code = event.data.code;
        if (event.type === "TextDelta") row.text += event.data.text;
        if (event.type === "ApprovalRequested") {
          task.receipt=null;
          row.pending = event.data;
          row.status = "waiting";
        }
        if (event.type === "ToolResult") {
          task.receipt=null;
          row.pending = null;
          if(event.data.ok && event.data.name==="conversation" && event.data.conversation)
            emit("conversation-command",{node:row.note_id,command:event.data.conversation});
        }
        if (event.type === "TurnFinished") {
          cancelAnimationFrame(frame);
          source.onmessage = source.onerror = null;
          source.close();
          row.pending = null;
          row.status = event.data.reason;
          return resolve();
        }
        if(event.type==="ApprovalRequested"||event.type==="ToolResult")flush();
        else if(!frame)frame=requestAnimationFrame(flush);
      };
      flush();
    }
    connect();
  });
}
