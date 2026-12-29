import {initMemory, attachSources} from "./local-memory.js";
import {messageText} from "./session-text.js";
import {SessionJournal} from "./session-journal.js";
import {showArea,drawTree} from "./filetree.js";
import {appendPluginOffer} from "./plugins.js";
import {runTask, drawTask, resumeTask, taskProblem, configureDeepSeek} from "./runtime-chat.js";
import {createEditorSave} from "./note-save.js";
import {refreshEdgeVisibility, toggleEdgeVisibility, startEdgeVisibilityPoll} from "./edge-visibility.js";
/**
 * notes.js：类 Obsidian 主界面 —— 左侧笔记树 + 右侧 md 编辑/对话。
 *
 * R3 落点：
 *   - 编辑写回同一份 md（PATCH /api/notes/<id> 里的 task/context）；
 *   - 自动读取外部改动，编辑冲突时由保存逻辑显示差异；
 *   - UI 不缓存事实：保存成功后重新拉取服务端返回的 note。
 */

import { get, patch, post, del, el, clear, toast, fmtTime } from "./api.js";
import { state, on, emit, noteById, zoneById } from "./store.js";
import { parseConversationLog } from "./chatlog.js";
import { initModelPicker, noteChanged } from "./models.js";
import { renderStatus } from "./status.js";

let journal=null;
function activityChanged() {
  if (!journal || journal.node!==current?.meta.id)return;
  if(["trace","approvals"].includes(activeTab))journal.panel(document.getElementById("activity-panel"),activeTab==="approvals");
  else if(activeTab==="chat")renderChat();
}
let current = null;
let activeTab = "task";
let dirty = false;

let diskTabs = {};
let chatMessages = [];
let chatNoteId = null;
let previewPath = "";
// M13 阶段 1：连线一键隐藏（真实状态在后端 ui-state.json；前端只做按钮与 2s 同步）


// M10 B 决策：笔记窗口四页签 = 对话 / 任务 / 操作 / 上下文（三样 md 一个都不能少）。
const TABS = [
  ["chat", "对话"],
  ["trace","轨迹"],
  ["approvals","审批"],
  ["task", "任务"],
  ["log", "原始记录"],
  ["context", "上下文"],
];

export function initNotes() {
  window.switchTab = switchTab;
  setInterval(()=>{
    if(!journal||document.hidden||!current||journal.node!==current.meta.id)return;
    if(runningNotes.has(journal.node)||["trace","approvals"].includes(activeTab))journal.update();
  },1000);
  document.getElementById("tree-new").onclick = () => emit("new-note", {file:true});
  document.getElementById("btn-edge-visibility").onclick = toggleEdgeVisibility;
  if (!document.body.classList.contains("embed-note")) {
    refreshEdgeVisibility();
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
    if (title.value.trim() && title.value.trim() !== current.meta.title)
      await patchMeta({title:title.value.trim()});
    if (current?.meta.id === id && document.activeElement !== title) title.value = current.meta.title;
  };
  title.onkeydown = event => {
    if (event.isComposing || !current) return;
    if (event.key === "Escape") title.value = current.meta.title;
    if (event.key === "Escape" || event.key === "Enter") title.blur();
  };
  const settings = document.querySelector(".note-settings");
  document.addEventListener("pointerdown", event => {
    if (!settings.contains(event.target)) settings.open = false;
  });
  settings.addEventListener("click", event => { if (event.target.closest("button")) settings.open = false; });
  settings.onkeydown = event => { if (event.key === "Escape") settings.open = false; };
  document.getElementById("note-zone").addEventListener("change", (event) => {
    if (!current) return;
    post("/api/notes/" + current.meta.id + "/assign", { zone_id: event.target.value, reason: "editor-zone-select" })
      .then((data) => { if (!data.ok) return toast(data.error, "error"); toast("已显式改挂方框（已记账）"); emit("reload", {}); });
  });
  document.getElementById("note-visibility").addEventListener("change", (event) => patchMeta({ visibility: event.target.value }));
  // 每笔记模型选择器在 models.js：目录来自 GET /api/providers，写入走 POST /api/notes/<id>/model。
  initModelPicker();
  // A1：项目文件只读预览（filetree.js 点文件 → open-file 事件）。
  on("reload", () => { if (previewPath) showFilePreview(previewPath); });
  document.getElementById("file-preview-new-note").onclick = () => {
    if (!previewPath) return;
    const name = (previewPath.split("/").pop() || "未命名笔记").replace(/\.[^./]+$/, "");
    emit("new-note", { title: name });
  };
  on("open-file", (path) => { if (path) showFilePreview(path); });
  startDiskPoll();
  // P0-1/P0-B：下游角标与"收到上游输出"消息每 5s 跟一次（连线是桌面外壳改的，页面收不到事件）
  setInterval(() => {
    if (current && activeTab === "chat") {
      refreshDownstream();
      pollFlowMessages();
    }
  }, 5000);
  document.getElementById("chat-send").onclick = sendChat;
  bindComposer(document.getElementById("chat-input"), sendChat);
  document.getElementById("diff-close").onclick = () => document.getElementById("inline-diff").classList.remove("on");
  on("workbench", () => { renderTree(); if (state.selectedNoteId && !noteById(state.selectedNoteId)) showEmptyEditor(); });
  on("note-selected", (id) => { renderTree(); loadNote(id); });
  initMemory();
  const runner = document.getElementById("chat-runner");
  runner.onchange = () => { updateSending(); renderStatus(); renderChat(); };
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
    const start = el("button", "btn primary", "新建智能体对话");
    start.onclick = () => emit("new-note", {kind:"chat"});
    document.querySelector("#editor-empty .empty").replaceChildren(
      el("b", "", "Vivian"), el("div", "muted", "新建笔记开始对话，或从左侧继续已有笔记。"), start);
  } else {
    select.value = [...select.options].some(option => option.value === previous) ? previous : "vivian";
  }
  updateSending();
  renderStatus();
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
  select.disabled = Boolean(busy);
  document.getElementById("note-model").closest("label").hidden = select.value === "vivian" || selected?.transport === "chat-completions";
  document.getElementById("chat-input").disabled = offline;
  const send = document.getElementById("chat-send");
  send.disabled = Boolean(offline || busy);
  send.textContent = busy ? "执行中…" : "发送";
  document.getElementById("chat-hint").textContent = offline ? "宿主离线，请先启动宿主。"
    : select.value === "vivian" ? "DeepSeek 会收到消息、上下文和授权记忆，可能计费。工具调用单独审批。"
    : selected?.transport==="local-cli" ? "发送即调用本机 CLI，可能产生费用。外部客户端沿用本机工具权限。"
    : runtime ? "独立单回合，不自动流转。审批仅对当次调用有效。"
    : live ? "真实回合会发送任务、上下文和本条消息。"
    : select.value === "stub" ? "演练在本机完成，结果会保存到笔记。"
    : "使用「" + select.selectedOptions[0]?.textContent + "」处理这篇笔记。";
}

/* ---------- M13 阶段 1：连线一键隐藏 ---------- */
function showEmptyEditor() {
  current = null;
  hideFilePreview();
  document.getElementById("editor-empty").style.display = "flex";
  document.getElementById("editor-main").style.display = "none";
}

export function hideFilePreview() {
  previewPath = "";
  const pane = document.getElementById("file-preview");
  if (pane) pane.style.display = "none";
}

export async function showFilePreview(path) {
  /** 项目文件只读预览：内容来自 GET /api/files/content（服务端做越界/扩展名/大小校验）。 */
  const pane = document.getElementById("file-preview");
  if(current&&!document.getElementById("back-chat")){
    const back=el("button","btn","返回节点");
    back.id="back-chat";
    back.onclick=()=>{hideFilePreview();document.getElementById("editor-main").style.display="flex";emit("preview-closed");};
    pane.querySelector(".editor-head").prepend(back);
  }
  const body = document.getElementById("file-preview-body");
  if (!pane || !body) return;
  previewPath = path;
  document.getElementById("editor-empty").style.display = "none";
  document.getElementById("editor-main").style.display = "none";
  pane.style.display = "flex";
  document.getElementById("file-preview-path").textContent = path;
  document.getElementById("file-preview-meta").textContent = "读取中…";
  body.textContent = "";
  const data = await get("/api/files/content?path=" + encodeURIComponent(path));
  if (previewPath!==path)return;
  if (!data.ok) {
    document.getElementById("file-preview-meta").textContent = "读取失败";
    body.textContent = data.error || "未知错误";
    return;
  }
  document.getElementById("file-preview-meta").textContent = (data.bytes || 0) + " bytes · 只读" + (data.truncated ? " · 已截断（上限 512KB）" : "");
  body.textContent = data.text || "（空文件）";
}

export function renderTree() {
  drawTree();
}

export function selectNote(id) {
  if (dirty) saveNow(false);
  state.selectedNoteId = id;
  emit("note-selected", id);
}

async function loadNote(id) {
  if (!id) { showEmptyEditor(); return; }
  hideFilePreview();
  document.getElementById("editor-empty").style.display = "none";
  document.getElementById("editor-main").style.display = "flex";
  const embedded = document.body.classList.contains("embed-note");
  const data = await get("/api/notes/" + id + (embedded ? "?view=editor" : ""));
  if (state.selectedNoteId !== id) return;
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
    deliveries = [];
    chatNoteId = current.meta.id;
    journal = state.projectPath ? new SessionJournal(id,activityChanged) : null;
    journal?.update();
    chatMessages = parseConversationLog(current.tabs.log || "");
    void reconnectNote(id);
  }
  document.getElementById("note-title").value = current.meta.title;
  document.getElementById("note-zone").value = current.meta.zone_id;
  document.getElementById("note-visibility").value = current.meta.hidden ? "hidden" : current.meta.pinned ? "pinned" : "normal";
  noteChanged(current);
  const zone = data.zone || {};
  const caps = document.getElementById("editor-caps");
  const area=current.meta.agent_area?"agent_workspaces/"+current.meta.agent_area:"agent_workspace";
  caps.textContent = (state.project || zone.name || "项目") + " · " + (current.meta.agent_area || "Agent 文件");
  caps.title = [state.projectPath,area].filter(Boolean).join("/")+" · 权限 "+(zone.capability || "readonly");
  caps.onclick=()=>showArea(current.meta,true);
  document.getElementById("note-title").title = "点击改名，回车完成，Esc 取消";
  activeTab = current.meta.kind === "chat" ? "chat" : "task";
  // 深链：#notes/<id>/<tab> 直接落到某个页签。
  const hashParts = (location.hash || "").replace(/^#/, "").split("/");
  if (hashParts[0] === "notes" && hashParts[1] === id && hashParts[2] && TABS.some(([key]) => key === hashParts[2])) activeTab = hashParts[2];
  diskTabs = { ...current.tabs };
  renderTabs();
  renderEditor();
  renderChat();
  if (activeTab === "chat") {
    refreshDownstream();
    pollFlowMessages();
  }
}

// M11 自检钩子：四页签可被探针/外壳稳定切换（不改功能语义）。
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
  const host = document.getElementById("editor-tabs");
  clear(host);
  TABS.forEach(([key, label]) => {
    if (!journal && ["trace","approvals"].includes(key))return;
    const button = el("button", "tab" + (activeTab === key ? " on" : ""), label);
    button.dataset.tab = key;
    button.onclick = () => switchTab(key);
    host.appendChild(button);
  });
}

function renderEditor() {
  const editor = document.getElementById("md-editor");
  const chat = document.getElementById("chat-panel");
  const isChat = activeTab === "chat";
  const activity = document.getElementById("activity-panel");
  const isActivity=journal && ["trace","approvals"].includes(activeTab);
  activity.hidden=!isActivity;
  document.getElementById("editor-main").dataset.tab=activeTab;
  editor.style.display = isChat || isActivity ? "none" : "block";
  chat.style.display = isChat ? "flex" : "none";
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
      if (input) setTimeout(() => input.focus(), 30);
    }
    return;
  }
  const key = draftKey(current.meta.id, activeTab);
  const draft = sessionStorage.getItem(key);
  editor.value = draft ?? current.tabs[activeTab] ?? "";
  dirty = draft !== null;
  if (dirty) setSaveState("已恢复未保存草稿");
  editor.readOnly = activeTab === "log";
  if (!editor.readOnly && !performance.getEntriesByName("fusion-first-editor").length)
    performance.mark("fusion-first-editor");
  editor.placeholder = activeTab === "log" ? "log.md 只追加：串行链路每跑一跳都会写到这里" : "写点东西，0.9 秒后自动保存到 md；Ctrl+S 立即保存";
  if (!dirty) setSaveState("上次更新 · " + fmtTime(current.meta.updatedAt));
}

const {draftKey, onEdit, setSaveState, saveNow} = createEditorSave({
  get current() { return current; }, set current(value) { current = value; },
  get dirty() { return dirty; }, set dirty(value) { dirty = value; },
  get diskTabs() { return diskTabs; }, set diskTabs(value) { diskTabs = value; },
  get activeTab() { return activeTab; }
});

async function patchMeta(body) {
  if (!current) return;
  const id=current.meta.id;
  const data = await patch("/api/notes/" + id, body);
  if (!data.ok) { toast("更新失败：" + (data.error || ""), "error"); return; }
  if(current?.meta.id===id)current = data.note;
  emit("reload", { silent: true });
}

export async function flushNote(id) {
  if (current?.meta.id !== id || !dirty) return true;
  await saveNow(false);
  return current?.meta.id !== id || !dirty;
}

export async function deleteNote(id = current?.meta.id) {
  const note = noteById(id) || (current?.meta.id === id ? current?.meta : null);
  if (!note) return;
  if (runningNotes.has(id)) return toast("请等待节点执行完成。", "warn");
  if (!confirm("永久删除节点「" + note.title + "」的正文、记录和连线？脚本文件和房间会保留。")) return;
  const data = await del("/api/notes/" + id);
  if (!data.ok) return toast("删除失败：" + (data.error || ""), "error");
  toast("已删除：" + note.title + "（清理 " + data.removed_edges + " 条连线）");
  if (state.selectedNoteId === id) {
    state.selectedNoteId = null;
    showEmptyEditor();
    emit("note-selected", null);
  }
  emit("reload", {});
}

/* ---------- 行内 diff（Codex 式：外部改 md 后刷新可见） ---------- */
/* ---------- 对话（右编辑/对话；前端不再弹隐私确认，后端 needs_confirm 仍保留给 API 直调） ---------- */
function renderChat() {
  const host = document.getElementById("chat-messages");
  if (!host) return;
  const top=host.scrollTop;
  const follow=host.scrollHeight-top-host.clientHeight<70 || host.dataset.node!==chatNoteId;
  host.dataset.node=chatNoteId;
  const expanded=new Set([...host.querySelectorAll("details[open]")].map(e=>e.dataset.event));
  const task=document.getElementById("task-summary");
  task.hidden=true;
  journal?.footer(task,runningNotes.has(chatNoteId));
  clear(host);
  if (!chatMessages.length && !deliveries.length && !runningNotes.has(chatNoteId)) {
    const welcome=el("div","chat-welcome");
    const image=el("img");
    image.src="/vivian.png";
    image.alt="";
    welcome.append(image,el("b",null,"今天想聊点什么？"));
    host.append(welcome);
    return;
  }
  [...chatMessages, ...deliveries].forEach((message) => {
    const row = el("div", "chat-msg " + message.role);
    if(message.run)journal?.summary(row,message.run);
    row.appendChild(messageText(message));
    if(message.role==="agent"){
      journal?.files(row,message.run);
      appendPluginOffer(row,message.text);
      const actions=el("div","reply-actions");
      const copy=el("button","","复制");
      copy.onclick=async()=>{
        try{await navigator.clipboard.writeText(message.text);copy.textContent="已复制";}
        catch{toast("请选中文本复制","warn");}
      };
      actions.append(copy,el("span","",message.meta || "Vivian"));
      if (message.failure?.startsWith("DEEPSEEK_KEY_") || message.failure==="DEEPSEEK_AUTH") {
        const setup = el("button","configure-deepseek","设置 DeepSeek 密钥");
        setup.type = "button";
        setup.onclick = configureDeepSeek;
        actions.append(setup);
      }
      attachSources(actions, chatNoteId, message.run);
      row.append(actions);
    }
    host.appendChild(row);
  });
  drawTask(host, chatNoteId);
  if(journal && runningNotes.has(chatNoteId)){
    const latest=[...journal.runs.keys()].at(-1);
    if(latest && !journal.runs.get(latest).some(e=>e.type==="finish"))journal.summary(host,latest,true);
  }
  for(const box of host.querySelectorAll("details"))if(box.dataset.event&&expanded.has(box.dataset.event))box.open=true;
  host.scrollTop=follow?host.scrollHeight:top;
}

/* ---------- 单一数据源：md 被别处改了就刷新（R3.2/3.5） ---------- */
let pollTimer = null;

/* ---------- P0-1：下游角标（auto 才有自动流转） ---------- */
let downstreamSeq = 0;
async function refreshDownstream() {
  /** 只读取当前笔记的出边及其目标标题。 */
  const badge = document.getElementById("chat-downstream");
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
    badge.title = "右键桌面笔记的连接点 →「连线（自动流转）」";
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
  if (!current || activeTab !== "chat") return;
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
  // 主窗口与桌面窗口共享同一份 md：任一处改盘后，另一处最多 4 秒刷新可见。
  // 正在编辑（dirty）时跳过，避免把未保存内容覆盖掉。
  pollTimer = setInterval(async () => {
    if (!current || dirty || runningNotes.has(current.meta.id)) return;
    const data = await get("/api/notes/" + current.meta.id);
    if (!data.ok || dirty || current?.meta.id !== data.note.meta.id) return;
    if (data.note.meta.updatedAt === current.meta.updatedAt) return;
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
  }, 4000);
}

import {bindComposer, setDraft} from "./composer.js";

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
  chatMessages.push({ role: "user", text });
  renderChat();
  const data = agent?.kind === "runtime"
    ? await runTask(agent, noteId, text, id => { if (chatNoteId === id) {renderChat();if(activeTab==="approvals")activityChanged();} })
    : await post("/api/notes/" + noteId + "/run", {
    request_id: crypto.randomUUID(),
    prompt: text,
    confirm: true,
    runner,
    follow_auto: followAuto,
  });
  runningNotes.delete(noteId);
  emit("agent-running");
  updateSending();
  if (current?.meta.id !== noteId) return;
  if(activeTab==="approvals")activityChanged();
  journal?.update();
  emit("reload-files");
  if (!data.ok) { const draft = document.getElementById("chat-input"); if (!draft.value) setDraft(draft, text); chatMessages.push({ role: "agent", failure:data.code, run:data.run?.id, text: "失败：" + (data.error || "未知") }); renderChat(); return; }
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
