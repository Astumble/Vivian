import {initMemory} from "./local-memory.js";
import {transcript} from "./transcript.js";
import {noteTabs} from "./note-tabs.js";
import {notePreview} from "./note-preview.js";
import {documentFind} from "./document-find.js";
import {initFilePreview,previewPath,hideFilePreview} from "./file-preview.js";
import {icon} from "./desktop-icons.js";
import {portrait} from "./portrait.js";
import {SessionJournal} from "./session-journal.js";
import {conversationView} from "./conversation.js";
import {showArea} from "./filetree.js";
import {runTask, resumeTask, taskProblem} from "./runtime-chat.js";
import {createEditorSave} from "./note-save.js";
import {toggleEdgeVisibility, startEdgeVisibilityPoll} from "./edge-visibility.js";
/**
 * notes.js：类 Obsidian 主界面 —— 左侧笔记树 + 右侧 md 编辑/对话。
 *
 * R3 落点：
 *   - 编辑正文写回同一份 md（PATCH /api/notes/<id> 里的 task）；
 *   - 自动读取外部改动，编辑冲突时由保存逻辑显示差异；
 *   - UI 不缓存事实：保存成功后重新拉取服务端返回的 note。
 */

import { get, patch, post, del, el, clear, toast, fmtTime } from "./api.js";
import { state, on, emit, noteById, zoneById } from "./store.js";
import { parseConversationLog } from "./chatlog.js";
import { initModelPicker, noteChanged, pendingModel } from "./models.js";
import { renderStatus } from "./status.js";

let journal=null;
function activityChanged() {
  if (!journal || journal.node!==current?.meta.id)return;
  if(["trace","approvals"].includes(activeTab))journal.panel(document.getElementById("activity-panel"),activeTab==="approvals");
  else if(activeTab==="chat")renderChat();
}
let current = null;
const metadataWrites=new Map();
const zoneWrites=new Map();
let activeTab = "task";
let dirty = false;

let diskTabs = {};
let chatMessages = [];
// 仅在本窗口等待回复期间，保留发送时的消息数组引用。切回时磁盘可能还没有这一轮。
const pendingChats=new Map();
let chatNoteId = null;
const noteVisible=()=>!document.hidden && (!state.diagramSuspended || !document.body.classList.contains("diagram-page")) && state.view==="notes" && !previewPath;
// M13 阶段 1：连线一键隐藏（真实状态在后端 ui-state.json；前端只做按钮与 2s 同步）


let conversation, messagesView, drafts, drawTabs, preview, loadGeneration=0;
const TABS = [
  ["chat", "对话"],
  ["trace","轨迹"],
  ["approvals","审批"],
  ["task", "任务"],
  ["summaries", "总结"],
];

export function initNotes() {
  drawTabs=noteTabs(TABS,switchTab);
  const finder=documentFind();
  preview=notePreview(finder);
  drafts=draftBuffer(document.getElementById("chat-input"));
  conversation=conversationView(()=>current?.meta.id,switchTab,()=>chatMessages.some(m=>m.role==="agent" && !m.failure));
  messagesView=transcript(conversation);
  window.switchTab = switchTab;
  setInterval(()=>{
    if(!journal||!noteVisible()||!current||journal.node!==current.meta.id)return;
    if(runningNotes.has(journal.node)||["trace","approvals"].includes(activeTab))journal.update();
  },1000);
  document.getElementById("tree-new").onclick = () => emit("new-note", {file:true});
  document.getElementById("btn-edge-visibility").onclick = toggleEdgeVisibility;
  if (!document.body.classList.contains("embed-note")) {
    startEdgeVisibilityPoll();
  }
  document.getElementById("editor-delete").onclick = () => deleteNote();
  document.getElementById("md-editor").addEventListener("input", onEdit);
  document.getElementById("md-editor").addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") { event.preventDefault(); saveNow(true); }
  });
  const title = document.getElementById("note-title");
  title.onchange = async () => {
    const id = current?.meta.id;
    if (!id) return;
    if (title.value.trim() && title.value.trim() !== (metadataWrites.get(id)?.title ?? current.meta.title))
      await patchMeta({title:title.value.trim()});
    if (current?.meta.id === id && !metadataWrites.has(id) && document.activeElement !== title) title.value = current.meta.title;
  };
  title.onkeydown = event => {
    if (event.isComposing || event.keyCode===229 || !current) return;
    if (event.key === "Escape") title.value = metadataWrites.get(current.meta.id)?.title ?? current.meta.title;
    if (event.key === "Escape" || event.key === "Enter") title.blur();
  };
  const settings = document.querySelector(".note-settings");
  document.getElementById("open-floating").prepend(icon("popout"));
  document.getElementById("editor-delete").prepend(icon("trash"));
  document.addEventListener("pointerdown", event => {
    if (!settings.contains(event.target)) settings.open = false;
  });
  settings.addEventListener("click", event => { if (event.target.closest("button")) settings.open = false; });
  settings.onkeydown = event => {
    if(event.key!=="Escape" || event.isComposing || !settings.open)return;
    event.stopPropagation();
    settings.open=false;
    settings.querySelector("summary").focus({preventScroll:true});
  };
  const zone=document.getElementById("note-zone");
  zone.setAttribute("aria-describedby","note-scope");
  zone.addEventListener("change", async()=>{
    const id=current?.meta.id;
    if(!id||zoneWrites.has(id)||state.selectedNoteId!==id)return;
    const target=zone.value;
    zone.disabled=true;
    const request=post("/api/notes/"+id+"/assign",{zone_id:target,reason:"editor-zone-select"});
    zoneWrites.set(id,request);
    try{
      const data=await request;
      if(data.ok)emit("reload",{silent:true});
      if(current?.meta.id!==id||state.selectedNoteId!==id)return;
      if(!data.ok)return toast(data.error||"权限区未更改","error");
      current={...current,meta:{...current.meta,zone_id:data.note?.zone_id||target}};
      toast("已更改当前文件的权限区。");
    }finally{
      zoneWrites.delete(id);
      if(current?.meta.id===id&&state.selectedNoteId===id){
        zone.value=current.meta.zone_id;
        zone.disabled=false;
      }
    }
  });
  document.getElementById("note-visibility").addEventListener("change", (event) => patchMeta({ visibility: event.target.value }));
  // 每笔记模型选择器在 models.js：目录来自 GET /api/providers，写入走 POST /api/notes/<id>/model。
  initModelPicker();
  initFilePreview(finder);
  startDiskPoll();
  // P0-1/P0-B：下游角标与"收到上游输出"消息每 5s 跟一次（连线是桌面外壳改的，页面收不到事件）
  setInterval(() => {
    if (noteVisible() && current && activeTab === "chat") {
      refreshDownstream();
      pollFlowMessages();
    }
  }, 5000);
  document.getElementById("chat-send").onclick = sendChat;
  document.getElementById("chat-send").append(icon("arrow"));
  document.getElementById("chat-input").addEventListener("input",syncSendButton);
  bindComposer(document.getElementById("chat-input"), sendChat);
  document.getElementById("diff-close").onclick=hideComparison;
  on("workbench", () => { if (state.selectedNoteId && !noteById(state.selectedNoteId)) showEmptyEditor(); });
  on("note-selected", loadNote);
  initMemory();
  const runner = document.getElementById("chat-runner");
  runner.onchange = () => { updateSending(); renderStatus(); renderChat(); refreshDownstream(); };
  on("host", updateSending);
  on("workbench", syncAgentOptions);
  on("activity", updateDeliveries);
  updateSending();
}

let agentSignature = "";
function syncAgentOptions() {
  if (!state.agents) return;
  const signature = JSON.stringify(state.agents);
  if (signature === agentSignature) return;
  const first = !agentSignature;
  agentSignature = signature;
  const select = document.getElementById("chat-runner");
  const previous = select.value;
  select.replaceChildren(...state.agents.filter(a=>a.id==="vivian" || a.transport==="local-cli" || a.transport==="chat-completions").map(agent => new Option(agent.label, agent.id)));
  if (first && state.agents.some(agent => agent.id === "vivian")) {
    select.value = "vivian";
    document.getElementById("chat-auto").checked = false;
    const actions=el("div","start-actions");
    for(const [key,kind,name] of [["files","note","新建笔记"],["notes","chat","新建对话"]]){
      const start=el("button",kind==="chat"?"btn primary":"btn");
      start.dataset.create=kind;
      start.append(icon(key),el("span","",name));
      start.onclick=()=>kind==="chat"?emit("new-chat"):emit("new-note",{file:true,kind});
      actions.append(start);
    }
    document.querySelector("#editor-empty .empty").replaceChildren(
      portrait("library"),el("b","","笔记与对话"),actions);
  } else {
    select.value = [...select.options].some(option => option.value === previous) ? previous : "vivian";
  }
  updateSending();
  renderStatus();
}

function syncSendButton(){
  const input=document.getElementById("chat-input"),send=document.getElementById("chat-send");
  const disabled=input.disabled || send.getAttribute("aria-busy")==="true" || !input.value.trim();
  if(send.disabled!==disabled)send.disabled=disabled;
}

function updateSending() {
  const select = document.getElementById("chat-runner");
  const selected = state.agents?.find(a => a.id === select.value);
  const runtime = selected?.kind === "runtime";
  document.getElementById("chat-auto").disabled = runtime;
  document.querySelector(".auto-label").hidden = !!runtime;
  document.getElementById("chat-downstream").hidden = !!runtime;
  const live = select.value === "host";
  const busy = current && runningNotes.has(current.meta.id);
  const offline = live && !state.hostOnline;
  select.title=select.selectedOptions[0]?.textContent || "执行智能体";
  select.disabled = Boolean(busy);
  document.getElementById("note-model").closest("label").hidden = select.value === "vivian" || selected?.transport === "chat-completions";
  const input=document.getElementById("chat-input");
  input.disabled = offline;
  input.placeholder=offline ? "宿主离线" : busy ? "可继续写下一条消息" :
    select.value==="vivian" ? "发消息给 Vivian" : "输入消息";
  const send = document.getElementById("chat-send");
  send.setAttribute("aria-busy",String(!!busy));
  send.setAttribute("aria-label",busy ? "执行中" : "发送");
  syncSendButton();
  document.getElementById("chat-hint").textContent = offline ? "宿主离线，请先启动宿主。"
    : select.value === "vivian" ? "DeepSeek 可接收消息、上下文、授权记忆和按需读取的系统概况，可能计费。文件逐次审批。"
    : selected?.transport==="local-cli" ? "发送即调用本机 CLI，可能产生费用。外部客户端沿用本机工具权限。"
    : runtime ? "独立单回合，不自动流转。审批仅对当次调用有效。"
    : live ? "真实回合会发送任务、上下文和本条消息。"
    : select.value === "stub" ? "演练在本机完成，结果会保存到笔记。"
    : "使用「" + select.selectedOptions[0]?.textContent + "」处理这篇笔记。";
}

/* ---------- M13 阶段 1：连线一键隐藏 ---------- */
function showEmptyEditor() {
  document.querySelector(".note-settings").open=false;
  noteChanged(null);
  hideComparison();
  preview.select(null);
  ++loadGeneration;
  document.getElementById("editor-main").inert=false;
  drafts.select(null);
  current = journal = chatNoteId = null;
  chatMessages=[];
  dirty=false;
  conversation.reset();
  messagesView.reset();
  hideFilePreview();
  document.getElementById("editor-empty").style.display = "flex";
  document.getElementById("editor-main").style.display = "none";
}

export {hideFilePreview,showFilePreview} from "./file-preview.js";

let focusOrigin=null;
export function selectNote(id,focusEditor=false) {
  if (dirty) saveNow(false);
  state.selectedNoteId = id;
  focusOrigin=focusEditor?document.activeElement:null;
  emit("note-selected", id);
}

async function loadNote(id) {
  const origin=focusOrigin;
  focusOrigin=null;
  if(current?.meta.id!==id)document.querySelector(".note-settings").open=false;
  if (!id) { showEmptyEditor(); return; }
  const generation=++loadGeneration;
  hideComparison();
  drafts.select(id);
  const main=document.getElementById("editor-main");
  main.inert=true;
  hideFilePreview();
  document.getElementById("editor-empty").style.display = "none";
  document.getElementById("editor-main").style.display = "flex";
  const embedded = document.body.classList.contains("embed-note");
  const pending=[pendingSave(id),metadataWrites.get(id)?.done,pendingModel(id),zoneWrites.get(id)].filter(Boolean);
  if(pending.length)await Promise.all(pending);
  if (state.selectedNoteId !== id || generation!==loadGeneration) return;
  const data = await get("/api/notes/" + id + (embedded ? "?view=editor" : ""));
  if (state.selectedNoteId !== id || generation!==loadGeneration) return;
  main.inert=false;
  if (!data.ok) { toast(data.error || "读取失败", "error"); showEmptyEditor(); return; }
  if (embedded) {
    state.notes = [data.note.meta];
    state.zones = data.zones || (data.zone ? [data.zone] : []);
    state.agents = data.agents || null;
    emit("workbench", state);
  }
  dirty = false;
  current = data.note;
  updateSending();
  if (chatNoteId !== current.meta.id) {
    conversation.reset();
    messagesView.reset();
    deliveries = [];
    chatNoteId = current.meta.id;
    journal = state.projectPath ? new SessionJournal(id,activityChanged) : null;
    journal?.update();
    chatMessages = pendingChats.get(id) ?? parseConversationLog(current.tabs.log || "");
    void reconnectNote(id);
  }
  document.getElementById("note-title").value = current.meta.title;
  document.getElementById("note-zone").value = current.meta.zone_id;
  document.getElementById("note-zone").disabled = false;
  document.getElementById("note-visibility").value = current.meta.hidden ? "hidden" : current.meta.pinned ? "pinned" : "normal";
  noteChanged(current);
  const caps = document.getElementById("editor-caps");
  caps.hidden=embedded||!state.projectPath;
  caps.replaceChildren(icon("folder"),el("span","","定位工作目录"));
  caps.title="在工作区显示当前文件的工作目录";
  caps.onclick=()=>showArea(current.meta,true);
  document.getElementById("note-title").title = "点击改名，回车完成，Esc 取消";
  activeTab = current.meta.kind === "chat" ? "chat" : "task";
  // 深链：#notes/<id>/<tab> 直接落到某个页签。
  const hashParts = (location.hash || "").replace(/^#/, "").split("/");
  if (hashParts[0] === "notes" && hashParts[1] === id && hashParts[2] && TABS.some(([key]) => key === hashParts[2])) activeTab = hashParts[2];
  diskTabs = { ...current.tabs };
  renderTabs();
  renderEditor();
  // 读取完成时只接管仍停在入口的焦点，不能在固定延时后打断搜索、改名和快速切换。
  if(origin && (document.activeElement===origin || document.activeElement===document.body) &&
      !previewPath && !document.querySelector("dialog[open]")){
    const field=activeTab==="chat"?"chat-input":activeTab==="task"?"md-editor":null;
    if(field)document.getElementById(field).focus({preventScroll:true});
  }
  if (activeTab === "chat") {
    refreshDownstream();
    pollFlowMessages();
  }
}

// 保留浮窗与桌面使用的页签切换入口。
export function switchTab(key) {
  if (!TABS.some(([name]) => name === key) || !current) return false;
  if (dirty) saveNow(false);
  activeTab = key;
  if (key === "chat") {
    refreshDownstream();
    pollFlowMessages();
  }
  renderTabs();
  renderEditor();
  return true;
}

function renderTabs() {
  drawTabs(activeTab,!!journal);
}

function renderEditor() {
  const editor = document.getElementById("md-editor");
  const chat = document.getElementById("chat-panel");
  const isChat = activeTab === "chat";
  if(activeTab!=="task"){hideComparison();preview.select(null);}
  const summaries = activeTab === "summaries";
  if(!isChat)conversation.closeFind();
  conversation.showSummaries(summaries);
  const activity = document.getElementById("activity-panel");
  const isActivity=journal && ["trace","approvals"].includes(activeTab);
  if(!isActivity)activity.querySelector(".pending-approval")?.replaceChildren();
  activity.hidden=!isActivity;
  document.getElementById("editor-main").dataset.tab=activeTab;
  editor.style.display = isChat || isActivity || summaries ? "none" : "block";
  chat.style.display = isChat ? "flex" : "none";
  if(summaries)return;
  if(isActivity) {
    journal.panel(activity,activeTab==="approvals");
    journal.update();
    return;
  }
  if (isChat) {
    renderChat();
    // 桌面外壳的笔记浮窗（?embed=note）：切到对话页签就把光标放进输入框（热键建笔记 = 直接说话）。
    if (document.body.classList.contains("embed-note")) {
      const input = document.getElementById("chat-input");
      if (input) setTimeout(() => {
        if(activeTab==="chat" && !document.querySelector("#history-rail:focus-within,#chat-find:focus-within,#editor-tabs:focus-within"))input.focus();
      },30);
    }
    return;
  }
  const draft=readDraft(current.meta.id);
  const text=draft?.text ?? current.tabs[activeTab] ?? "";
  if(editor.value!==text)editor.value=text;
  preview.select(current.meta.id);
  dirty = draft !== null;
  if(dirty){setSaveState(draft.temporary?"草稿仅在当前窗口中，请及时保存":"已恢复未保存草稿");compare(current.meta.id);}
  if (!performance.getEntriesByName("fusion-first-editor").length)
    performance.mark("fusion-first-editor");
  editor.placeholder = "写下任务或笔记，内容会自动保存…";
  if (!dirty) setSaveState("上次更新 · " + fmtTime(current.meta.updatedAt));
}

const {readDraft,forgetDraft,onEdit,setSaveState,saveNow,compare,hideComparison,pendingSave}=createEditorSave({
  get current() { return current; }, set current(value) { current = value; },
  get dirty() { return dirty; }, set dirty(value) { dirty = value; },
  get diskTabs() { return diskTabs; }, set diskTabs(value) { diskTabs = value; },
  get activeTab() { return activeTab; }
});

// 同一文件的改名/显隐写入按输入顺序排队。回执只合并所修改的字段，避免覆盖同时保存的正文。
export function renameNote(id,title) {
  return patchMeta({title},id);
}

function patchMeta(body,id=current?.meta.id) {
  if (!id) return;
  const previous=metadataWrites.get(id);
  const job={title:body.title??previous?.title};
  metadataWrites.set(id,job);
  job.done=(async()=>{
    if(previous)await previous.done;
    const data=await patch("/api/notes/"+id,body);
    if(!data.ok){
      toast("更新失败："+(data.error||"请重试"),"error");
      return data;
    }
    const {title,pinned,hidden}=data.note.meta;
    const fields=body.title!==undefined?{title}:{pinned,hidden};
    if(current?.meta.id===id)current={...current,meta:{...current.meta,...fields}};
    const stored=noteById(id);
    if(stored)Object.assign(stored,fields);
    emit("note-meta-updated",id);
    return data;
  })().finally(()=>{
    if(metadataWrites.get(id)!==job)return;
    metadataWrites.delete(id);
    if(current?.meta.id===id){
      const title=document.getElementById("note-title");
      if(document.activeElement!==title)title.value=current.meta.title;
      const meta=current.meta;
      document.getElementById("note-visibility").value=meta.hidden?"hidden":meta.pinned?"pinned":"normal";
    }
    emit("reload",{silent:true});
  });
  return job.done;
}

export async function flushNote(id) {
  if(!id)return true;
  return saveNow(false,id);
}

export async function deleteNote(id = current?.meta.id, confirmed = false) {
  const note = noteById(id) || (current?.meta.id === id ? current?.meta : null);
  if (!note) return;
  if (runningNotes.has(id)) return toast("请等待节点执行完成。", "warn");
  if (confirmed!==true && !confirm("永久删除节点「" + note.title + "」的正文、记录和连线？脚本文件和房间会保留。")) return;
  const data = await del("/api/notes/" + id);
  if (!data.ok) return toast("删除失败：" + (data.error || ""), "error");
  drafts.forget(id);
  forgetDraft(id);
  toast("已删除：" + note.title + "（清理 " + data.removed_edges + " 条连线）");
  if (state.selectedNoteId === id) {
    state.selectedNoteId = null;
    showEmptyEditor();
    emit("note-selected", null);
  }
  emit("reload", {});
  return true;
}

/* ---------- 行内 diff（Codex 式：外部改 md 后刷新可见） ---------- */
/* ---------- 对话（右编辑/对话；前端不再弹隐私确认，后端 needs_confirm 仍保留给 API 直调） ---------- */
function renderChat() {
  if(activeTab!=="chat" || !chatNoteId)return;
  messagesView.draw(chatNoteId,chatMessages,deliveries,journal,runningNotes.has(chatNoteId));
}

/* ---------- 单一数据源：md 被别处改了就刷新（R3.2/3.5） ---------- */
let pollTimer = null;

/* ---------- P0-1：下游角标（auto 才有自动流转） ---------- */
let downstreamSeq = 0;
async function refreshDownstream() {
  /** 只读取当前笔记的出边及其目标标题。 */
  const badge = document.getElementById("chat-downstream");
  if(badge.hidden || !noteVisible())return;
  if (!badge) return;
  const noteId = current && current.meta.id;
  if (!noteId) { badge.textContent = ""; badge.className = "downstream muted"; return; }
  const seq = ++downstreamSeq;
  const data = await get("/api/notes/" + noteId + "/outgoing");
  if (seq !== downstreamSeq || current?.meta.id !== noteId) return;
  const outgoing = data.edges || [];
  const autos = outgoing.filter((edge) => edge.mode === "auto");
  badge.disabled = true;
  badge.onclick = null;
  if (!data.ok) {
    badge.textContent = "暂时无法读取下游";
    badge.className = "downstream muted";
    badge.title = data.error || "";
    return;
  }
  if (autos.length === 1) {
    badge.textContent = "下游：" + autos[0].target_title + " · 自动";
    badge.className = "downstream badge-auto";
    badge.title = "自动流转已接通：这条对话结束后会把输出写进下游的 context.md";
  } else if (autos.length > 1) {
    badge.textContent = "下游：" + autos.length + " 条 auto（分叉会被拒）";
    badge.className = "downstream badge-warn";
    badge.title = "只支持串行：先删到只剩一条 auto 出边";
  } else if (outgoing.length === 1) {
    // P0-D：手动线可一键开启自动流转（点角标 = PATCH mode:auto）。
    const target = outgoing[0].target_title;
    badge.textContent = "点击开启自动流转：把输出传给 " + target;
    badge.className = "downstream badge-action";
    badge.title = "点一下把这条线改成 auto；之后对话结束会自动把输出写进它的 context.md";
    badge.disabled = false;
    badge.onclick = () => upgradeEdgeToAuto(outgoing[0], target);
  } else if (outgoing.length === 0) {
    badge.textContent = "连接一个下游笔记即可开启流转";
    badge.className = "downstream badge-muted";
    badge.title = "在项目流程图中连接下游笔记";
  } else {
    badge.textContent = "下游：" + outgoing.length + " 条手动线（选一条开启）";
    badge.className = "downstream badge-muted";
    badge.title = "只支持串行：先删到只剩一条，再点角标开启自动流转";
  }
}

async function upgradeEdgeToAuto(edge, title) {
  /** P0-D：点一下角标把唯一的手动出边改成 auto。 */
  const data = await patch("/api/edges/" + encodeURIComponent(edge.id), { mode: "auto" });
  if (data && data.ok) {
    toast("已把该线设为自动流转：" + title, "ok");
    refreshDownstream();
  } else {
    toast("开启自动流转失败：" + ((data && data.error) || "未知错误"), "error");
  }
}

async function resolveDownstreamTitle(noteId) {
  /** auto.downstream 缺失时反查 edges（旧 service 会漏字段；禁止显示"未知下游"）。 */
  const data = await get("/api/notes/" + noteId + "/outgoing");
  return data.edges?.find(row => row.mode === "auto")?.target_title || "下游";
}

/* ---------- P0-B：B 的对话页看到"收到上游输出"（flows?to=&since=） ---------- */
let deliveries = [];
let deliveryRevision = 0;

function deliveryMessage(row) {
  return { key: row.run + ":" + row.index, role: "system",
    text: "收到 " + (row.title || row.from) + " 的输出，已写入 context.md。", meta: row.run };
}

function updateDeliveries(update) {
  if (update?.reset) { pollFlowMessages(); return; }
  if (!current || activeTab !== "chat") return;
  let changed = false;
  for (const event of update?.events || []) {
    if (event.kind !== "context.saved" || event.note !== current.meta.id || !event.delivery) continue;
    const message = deliveryMessage({ ...event.delivery, run: event.run });
    if (deliveries.some(row => row.key === message.key)) continue;
    deliveries.push(message);
    changed = true;
  }
  if (changed) { deliveryRevision++; renderChat(); }
}

async function pollFlowMessages() {
  if (!current || activeTab !== "chat" || !noteVisible()) return;
  const id = current.meta.id;
  const revision = ++deliveryRevision;
  const data = await get("/api/flows/deliveries?to=" + encodeURIComponent(id));
  if (!data.ok || revision !== deliveryRevision || current?.meta.id !== id || activeTab !== "chat") return;
  const next = (data.deliveries || []).map(deliveryMessage);
  if (next.length === deliveries.length && next.every((row, i) =>
    row.key === deliveries[i].key && row.text === deliveries[i].text)) return;
  deliveries = next;
  renderChat();
}

function startDiskPoll() {
  if (pollTimer) return;
  // 隐藏时暂停非必需的轮询。回到编辑器时补读，不能用迟到的响应覆盖更新后的内容。
  let reading=false,lastRead=0;
  async function sync(){
    if (!noteVisible() || !current || dirty || reading || runningNotes.has(current.meta.id) || metadataWrites.has(current.meta.id)) return;
    const before=current;
    reading=true;
    const data = await get("/api/notes/" + before.meta.id);
    reading=false;
    if (!data.ok || dirty || before!==current || metadataWrites.has(before.meta.id) || runningNotes.has(before.meta.id) || current.meta.id !== data.note.meta.id) return;
    lastRead=performance.now();
    if (data.note.meta.updatedAt===current.meta.updatedAt && data.note.meta.title===current.meta.title &&
        data.note.tabs.task===diskTabs.task && data.note.tabs.log===diskTabs.log)return;
    current = data.note;
    const title = document.getElementById("note-title");
    if (document.activeElement !== title) title.value = current.meta.title;
    journal?.update();
    diskTabs = { ...current.tabs };
    if (chatNoteId === current.meta.id) {
      chatMessages = parseConversationLog(current.tabs.log || "");
      renderChat();
    }
    if (activeTab !== "chat") renderEditor();
  }
  function resume(){
    if(!noteVisible() || !current || performance.now()-lastRead<1500)return;
    sync();
    if(activeTab==="chat"){
      refreshDownstream();
      pollFlowMessages();
    }else if(["trace","approvals"].includes(activeTab))journal?.update();
  }
  on("view-changed",()=>queueMicrotask(resume));
  on("preview-closed",resume);
  document.addEventListener("visibilitychange",resume);
  pollTimer=setInterval(sync,4000);
}

import {bindComposer, setDraft, draftBuffer} from "./composer.js";

async function sendChat() {
  const input = document.getElementById("chat-input");
  const text = input.value.trim();
  if (!text) return;
  if (!current) return toast("先在左侧选一个笔记：对话会绑定到该笔记并写回 log.md", "error");
  await runChat(text);
}

function runnerValue() {
  const select = document.getElementById("chat-runner");
  return select?.value || "vivian";
}

export const runningNotes = new Set();

export function refreshVoiceTurn(id){if(current?.meta.id===id)return reconnectNote(id);}

async function reconnectNote(id) {
  const result = await resumeTask(id, state.agents, runningNotes, () => {
    if (current?.meta.id === id) { updateSending(); renderChat(); }
  });
  if (!result || current?.meta.id !== id || runningNotes.has(id)) return;
  if (result.status === "failed" && result.agent === "vivian") {
    chatMessages.push({role:"agent", failure:result.error_code, text:"失败：" + taskProblem(result.error_code)});
  } else if (result.status === "completed") {
    const fresh = await get("/api/notes/" + id);
    if (current?.meta.id !== id || runningNotes.has(id)) return;
    if (fresh.ok) chatMessages = parseConversationLog(fresh.note.tabs.log || "");
    else chatMessages.push({role:"agent", text:result.text});
  } else {
    const reason = result.status === "cancelled" ? "已取消，已执行的操作仍会保留" : "任务中断或失败，请检查记录";
    chatMessages.push({role:"system", text:[result.text, reason].filter(Boolean).join("\n")});
  }
  renderChat();
}

async function runChat(text) {
  if (!current || state.selectedNoteId !== current.meta.id) return;
  const noteId = current.meta.id;
  const runner = runnerValue();
  if (runningNotes.has(noteId) || (runner === "host" && !state.hostOnline)) return;
  const agent = state.agents?.find(choice => choice.id === runner);
  const followAuto = document.getElementById("chat-auto").checked;
  if(document.querySelector("dialog[open]"))return;
  if (!agent) return toast("对话引擎尚未就绪", "error");
  runningNotes.add(noteId);
  emit("agent-running");
  updateSending();
  setDraft(document.getElementById("chat-input"), "");
  // 失败的提问仍可在本窗口预览，但不占用日志里总结和工具引用的轮次。
  const question={role:"user",text,unsaved:true};
  chatMessages.push(question);
  // runTask 注册任务后会在第一次 await 前同步回调，问题和运行状态一起画。
  const runtime=agent.kind==="runtime";
  if(!runtime)renderChat();
  pendingChats.set(noteId,chatMessages);
  let data;
  try {
    data = runtime
      ? await runTask(agent, noteId, text, (id,liveOnly) => {
          if(chatNoteId!==id)return;
          if(activeTab==="approvals")activityChanged();
          if(activeTab==="chat"&&(!liveOnly||!messagesView.updateTask(id,journal)))renderChat();
        })
      : await post("/api/notes/" + noteId + "/run", {
          request_id: crypto.randomUUID(),
          prompt: text,
          confirm: true,
          runner,
          follow_auto: followAuto,
        });
  } finally {
    pendingChats.delete(noteId);
    question.unsaved=!data?.ok;
    if(question.unsaved)drafts.recover(noteId,text);
    runningNotes.delete(noteId);
    emit("agent-running");
    updateSending();
  }
  if (current?.meta.id !== noteId) return;
  if(activeTab==="approvals")activityChanged();
  journal?.update();
  emit("reload-files");
  if (!data.ok) { chatMessages.push({ role: "agent", failure:data.code, run:data.run?.id, text: "失败：" + (data.error || "未知") }); renderChat(); return; }
  const turn = data.turn || {};
  const usage = turn.usage || {};
  const modelTag = data.model ? data.provider + "/" + data.model : "默认模型";
  const metaText = [data.model ? modelTag : agent?.label || "Vivian", usage.total_tokens ? usage.total_tokens + " tokens" : "", data.memory ? "记忆 " + data.memory.engine + " · " + (data.memory.presented?.length ?? 0) + " 条" + (data.memory.fallback ? " · 已回退" : "") : ""].filter(Boolean).join(" · ");
  chatMessages.push({ role: "agent", text: turn.text || "（空输出）", run:data.run?.id, meta: metaText });
  if (data.auto) {
    // 成功/失败都要说清楚原因（P0-1：不许静默）；auto.downstream 由后端给出下游标题。
    const auto = data.auto;
    const hops = ((auto.run && auto.run.hops) || []).length;
    const target = auto.downstream ? auto.downstream.title : await resolveDownstreamTitle(noteId);
    if (current?.meta.id !== noteId) return;
    chatMessages.push({
      role: "system",
      text: auto.ran && auto.run?.status === "ok"
        ? "已自动流转下游：" + target + " · " + hops + " 跳" + (auto.upgraded ? "（已把手动线设为自动流转）" : "") + ((auto.run.deliveries || []).length ? "（context.md 已记录输出）" : "")
        : "未自动流转：" + (auto.error || auto.run?.stop_reason || "未知原因"),
      meta: "",
    });
  }
  renderChat();
  refreshDownstream();
  // 重新从磁盘取 note：对话已经由服务端追加到 log.md（B2 所有对话保留在主界面）
  const fresh = await get("/api/notes/" + noteId);
  if (fresh.ok && current?.meta.id === noteId && !dirty) {
    current = fresh.note;
    diskTabs = { ...fresh.note.tabs };
    renderEditor();
  }
  emit("reload", { silent: true });
}
