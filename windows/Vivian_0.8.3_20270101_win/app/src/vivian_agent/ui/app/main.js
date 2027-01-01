/**
 * main.js：应用启动、导航、键盘优先快捷键、新建笔记对话框、全局刷新/四态。
 *
 * U5 键盘：Ctrl+K 命令面板、Ctrl+N 新聊天、Enter 发送/确认、Esc 关闭浮层。
 * 新建文件从左侧栏、文件菜单或 Ctrl+Shift+J 进入。
 * M10：应用内笔记画布已删除；主窗口 = 左侧笔记树 + 右侧 md 编辑/对话。
 */

import { initDiagramTabs, initDiagramPage } from "./diagram-tabs.js";
import { post, el, clear, toast, diagramKey } from "./api.js";
import { state, on, emit, loadWorkbench, noteById } from "./store.js";
import { initPalette, setCommands, openPalette } from "./palette.js";
import { startStatus } from "./status.js";
import { initNotes, selectNote } from "./notes.js";
import { initPanels, loadPanel, invalidate } from "./panels.js";
import { initFileTree, fileChoices } from "./filetree.js";

import { initRelations, subscribeActivity } from "./relations.js";

import { initFlowMap } from "./flow-map.js";
import {initStudio,studio,studioReady,kinds,newKey,editor} from "./studio.js";
import { initHive, openHive } from "./hive.js";
import { initSidebars } from "./sidebars.js";
import { initSections, syncSection } from "./sections.js";
import { initPlugins } from "./plugins.js";
import { initInteraction } from "./interaction.js";
import { initNoteMenu } from "./note-menu.js";
import {initDesktop} from "./desktop.js";

const TITLES = { notes: "笔记", flow: "流程图", hive: "蜂巢", versions: "版本", skills: "技能审批", evolution: "进化", plan: "计划", explore: "探索", interaction: "交互" };
const QUERY = new URLSearchParams(location.search);
const SHELL_MODE = QUERY.get("shell") === "1";
const EMBED_NOTE_ID = QUERY.get("embed") === "note" ? QUERY.get("id") || "" : "";
if (EMBED_NOTE_ID) document.body.classList.add("embed-note");
let pendingLayout = null, pendingPoint, creatingFile=false, pendingFolder;
document.addEventListener("contextmenu",e=>{if(!e.target.closest("textarea,input,[contenteditable]")&&!window.getSelection()?.toString())e.preventDefault();});
let reloadTimer = null;

function setView(view) {
  if(SHELL_MODE && !["notes","flow","interaction"].includes(view))view="flow";
  if (!Object.hasOwn(TITLES, view)) return;
  if (state.view === "flow" && view !== "flow") emit("flow-map-closed");
  state.view = view;
  emit("view-changed",view);
  if (!EMBED_NOTE_ID) syncSection(view);
  document.querySelectorAll("#rail button[data-view]").forEach((button) => button.classList.toggle("on", button.dataset.view === view));
  document.querySelectorAll(".view").forEach((section) => section.classList.toggle("on", section.id === "view-" + view));
  document.getElementById("view-title").textContent = TITLES[view] || view;
  document.getElementById("view-sub").textContent = {
    notes: "",
    versions: "M3 版本档案",
    skills: "M5 skill 审批",
    evolution: "M4 自进化候选",
    plan: "M4 依赖图（只读）",
  }[view] || "";
  if (view === "explore") {
    const frame = document.getElementById("radar-frame");
    if (!frame.hasAttribute("src")) frame.src = "/radar/";
  }
  if (view === "flow") {
    if(!state.diagramSuspended)emit("flow-map-opened");
    reloadWorkbench({ silent: true });
  }
  if (view === "hive") invalidate(view);
  loadPanel(view);
  // M8 deep link：地址栏 hash 可用于直接打开某个视图（截图/收藏/复现都方便）。
  // 但笔记浮窗（?embed=note）的 #notes/<id>/<tab> 是窗口定位信息：这里改写会把 /chat 冲掉，
  // 导致热键建的浮窗停"任务"页签而不是"对话"页签，所以 embed 模式一律不动 hash。
  if (EMBED_NOTE_ID) return;
  if (location.hash !== "#" + view) {
    try { history.replaceState(null, "", "#" + view); } catch (error) { location.hash = view; }
  }
}

async function reloadWorkbench(options = {}) {
  const data = await loadWorkbench();
  if (!data.ok) {
    // 四态：离线/错误时笔记树要给出可重试提示，而不是空白。
    const box = document.getElementById("tree-list");
    if (box) {
      box.innerHTML = "";
      box.appendChild(stateBlockProxy(data));
    }
    return;
  }
  if (state.selectedNoteId && !noteById(state.selectedNoteId)) {
    state.selectedNoteId = null;
  }
  if (!options.silent) toast("已刷新（事实来自 md 与 API）", "info", 1800);
}

function stateBlockProxy(data) {
  const box = el("div", "empty" + (data.offline ? "" : " err"));
  box.appendChild(el("b", null, data.offline ? "服务离线" : "出错了"));
  box.appendChild(el("div", "muted", data.error || ""));
  const retry = el("button", "btn", "重试");
  retry.onclick = () => reloadWorkbench();
  box.appendChild(retry);
  return box;
}

function populateZoneSelect() {
  const zoneLabel=zone=>zone.name+" · "+({readonly:"只读",workspace:"工作区内读写",machine:"本机读写",danger:"逐次审批执行"}[zone.capability] || zone.capability);
  const editorZone = document.getElementById("note-zone");
  if (editorZone) {
    const current = editorZone.value;
    clear(editorZone);
    state.zones.forEach((zone) => {
      const option = el("option", null, zoneLabel(zone));
      option.value = zone.id;
      editorZone.appendChild(option);
    });
    if (current) editorZone.value = current;
  }
  const modalZone = document.getElementById("new-zone");
  if (modalZone) {
    const current = modalZone.value;
    clear(modalZone);
    state.zones.forEach((zone) => {
      const option = el("option", null, zoneLabel(zone));
      option.value = zone.id;
      modalZone.appendChild(option);
    });
    if (current && state.zones.some((zone) => zone.id === current)) modalZone.value = current;
  }
}

function openNewNote(options = {}) {
  const dialog=document.getElementById("modal");
  if(dialog.open || document.getElementById("new-ok").disabled)return;
  document.getElementById("new-error").textContent="";
  creatingFile=!!options.file || state.view==="notes";
  pendingFolder=options.folder;
  document.getElementById("new-heading").textContent=creatingFile?"新建文件":"新建节点";
  for(const option of document.getElementById("new-kind").options){
    option.hidden=creatingFile && !["chat","note","script"].includes(option.value);
    if(option.value==="script")option.textContent=creatingFile?"脚本文件":"脚本文件夹";
  }
  const hint=document.getElementById("new-hint");
  const kind=document.getElementById("new-kind");
  kind.onchange=()=>{
    document.getElementById("new-error").textContent="";
    if(pendingFolder!==undefined){
      document.getElementById("new-heading").textContent="新建"+(kind.value==="chat"?"会话":kinds[kind.value]);
    }
    const destination=pendingFolder===undefined?"":"保存到 "+(pendingFolder||"工作区根目录")+"。";
    if(creatingFile && kind.value==="script")
      hint.textContent=destination+"输入脚本文件名，例如 统计.py。保存不会执行脚本。";
    else hint.textContent=destination||(options.fromFile?"仅使用文件名，不复制原文件内容。":"保存在当前工作区。");
  };
  pendingLayout = options.layout || null;
  pendingPoint=options.point;
  document.getElementById("new-kind").value=options.kind || "note";
  kind.onchange();
  document.getElementById("new-title").value = options.title || "";
  populateZoneSelect();
  const area = document.getElementById("new-zone");
  if (state.zones.some(z=>z.id === area.value && z.capability === "danger")) area.value = "zone-default";
  dialog.showModal();
  dialog.classList.add("on");
  document.getElementById("new-title").select();
}

function closeNewNote(){
  const dialog=document.getElementById("modal");
  if(document.getElementById("new-ok").disabled)return;
  dialog.classList.remove("on");
  dialog.close();
}

async function createNote() {
  let title = document.getElementById("new-title").value.trim();
  const zoneId = document.getElementById("new-zone").value;
  const button = document.getElementById("new-ok");
  if(button.disabled||!document.getElementById("modal").open)return;
  const error=document.getElementById("new-error");
  error.textContent="";
  const kind=document.getElementById("new-kind").value;
  const fileMode=creatingFile;
  if(fileMode && kind==="script"){
    title ||= "main.py";
    if(!title.includes("."))title+=".py";
    if(!/^[\p{L}\p{N}_][\p{L}\p{N}_. -]*\.(py|js|ts|ps1|html|css|json|yaml|yml|toml|md|txt|csv)$/iu.test(title)
       || /^(con|prn|aux|nul|com[1-9]|lpt[1-9])\./i.test(title)
       || title.length>100){
      error.textContent="请输入有效的脚本文件名，例如 统计.py";
      document.getElementById("new-title").focus();
      return;
    }
  }
  const controls=document.querySelectorAll("#modal :is(button,input,select)");
  const busy=value=>{for(const control of controls)control.disabled=value;};
  busy(true);
  const folder=pendingFolder, point=pendingPoint;
  const data = await post("/api/notes", { kind, title: title || kinds[kind], folder, zone_id: zoneId, layout: pendingLayout });
  if (!data.ok) {
    busy(false);
    error.textContent="创建失败，"+(data.error || "请重试");
    document.getElementById("new-title").focus();
    return;
  }
  if(fileMode && kind==="script" && SHELL_MODE){
    const saved=await studio({action:"save",node:data.note.meta.id,file:title,content:"",rev:""});
    if(!saved.ok)toast("已建立脚本条目，源文件未写入。"+saved.error,"error",6500);
    emit("reload-files");
  }
  busy(false);
  closeNewNote();
  await reloadWorkbench({ silent: true });
  emit("place-node",{id:data.note.meta.id,point});
  if (fileMode || state.view==="notes") {
    emit("reveal-files");
    emit("open-editor",data.note.meta.id);
    if(folder!==undefined)emit("tree-created", data.note.meta);
  }
  else emit("select-node",data.note.meta.id);
}

function bindCommands() {
  if(EMBED_NOTE_ID){
    document.getElementById("palette-input").placeholder="查找当前笔记的标签页";
    setCommands(()=>Array.from(document.querySelectorAll("#editor-tabs .tab"),tab=>({
      label:tab.textContent,run:()=>tab.click()
    })),()=>[]);
    return;
  }
  setCommands(()=>[
    {label:"新聊天",icon:"chat",keys:"Ctrl+"+newKey().toUpperCase(),run:()=>emit("new-chat")},
    {label:"新建文件",icon:"plus",keys:"Ctrl+Shift+J",run:()=>openNewNote({file:true})},
    {label:"笔记与对话",icon:"notes",keys:"G N",run:()=>setView("notes")},
    {label:"流程图",icon:"flow",keys:"G F",run:()=>setView("flow")},
    ...(state.view==="flow"&&state.notes.length?[{label:"查找画布节点",icon:"search",keys:"Ctrl+G",run:()=>document.getElementById("flow-note").click()}]:[]),
    {label:"蜂巢协作",icon:"hive",run:()=>emit("open-hive")},
    ...(SHELL_MODE?[
      {label:"Live2D 交互",icon:"user",run:()=>setView("interaction")},
      {label:"设置",icon:"settings",keys:"Ctrl+,",run:()=>document.getElementById("settings").click()}
    ]:[])
  ],fileChoices);
}

function bindKeyboard() {
  let prefixUntil = 0;
  const destinations = {n:"notes",f:"flow"};
  document.addEventListener("keydown", (event) => {
    if (event.defaultPrevented || event.isComposing || event.keyCode===229 || document.querySelector("dialog[open]")) return;
    const key = event.key.toLowerCase();
    if (!EMBED_NOTE_ID && !event.ctrlKey && !event.altKey && !event.metaKey
        && !event.target.closest("input,select,textarea,[contenteditable]")) {
      if (key === "f5") {
        event.preventDefault();
        invalidate(state.view);
        if (["notes", "flow"].includes(state.view)) emit("reload", {});
        else loadPanel(state.view);
        return;
      }
      const next = performance.now() < prefixUntil && destinations[key];
      prefixUntil = key === "g" ? performance.now()+1200 : 0;
      if (next) { event.preventDefault(); setView(next); return; }
    } else prefixUntil = 0;
    if ((event.ctrlKey || event.metaKey) && key === "k") { event.preventDefault(); if(!event.repeat)openPalette(); return; }
    if ((event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey && key === newKey()) {
      event.preventDefault();
      if(!event.repeat) SHELL_MODE && !EMBED_NOTE_ID ? emit("new-chat") : openNewNote({});
      return;
    }
  });
  const dialog=document.getElementById("modal");
  dialog.oncancel=event=>{event.preventDefault();closeNewNote();};
  dialog.onkeydown=event=>{
    if(event.isComposing||event.keyCode===229)return;
    if(event.key==="Escape")closeNewNote();
    else if(event.key==="Enter" && event.target.id==="new-title"){if(!event.repeat)createNote();}
    else return;
    event.preventDefault();
    event.stopPropagation();
  };
  document.getElementById("new-ok").onclick = createNote;
  document.getElementById("new-cancel").onclick = closeNewNote;
  document.getElementById("rail-views").onclick = event => {
    const button = event.target.closest("button[data-view]");
    if (button) setView(button.dataset.view);
  };
}

on("new-note", (options) => openNewNote(options || {}));
let creatingChat=false;
on("new-chat",async()=>{
  if(creatingChat)return;
  creatingChat=true;
  try{
    const result=await post("/api/notes",{kind:"chat",title:"新对话",zone_id:"zone-default"});
    if(!result.ok)return toast(result.error||"创建对话失败","error");
    await reloadWorkbench({silent:true});
    emit("reveal-files");
    emit("open-editor",result.note.meta.id);
  }finally{creatingChat=false;}
});
on("open-hive",()=>{setView("flow");openHive(null);});
on("open-project",()=>setView("flow"));
on("open-file", () => setView("notes"));
on("open-editor", (id) => {
  const node=noteById(id);
  if(node?.kind==="script") return editor(node);
  if(["hive","tasks","discussion"].includes(node?.kind)){
    setView("flow"); return openHive(node);
  }
  setView("notes");
  selectNote(id,true);
});
on("reload", () => {
  if (reloadTimer) clearTimeout(reloadTimer);
  reloadTimer = setTimeout(() => reloadWorkbench({ silent: true }), 120);
});
on("workbench", populateZoneSelect);
// 桌面外壳（PySide6）用页面标题回传"当前选中的笔记"，外壳据此聚焦/打开独立窗口。
const floating = document.getElementById("open-floating");
floating.hidden = !SHELL_MODE || !!EMBED_NOTE_ID;
floating.onclick = () => {
  if (!state.selectedNoteId) return;
  document.title = "VivianAgent 工作台";
  setTimeout(() => { document.title = "VA:" + state.selectedNoteId; }, 0);
};
// 桌面外壳（PySide6）与页面的最小桥：外壳只被允许调这三个动作，不开别的口子。
window.__VA = {
  refresh: () => emit("reload", {}),
  openNote: (id) => { setView("notes"); selectNote(id); },
  toast: (message, kind, ms) => toast(message, kind || "info", ms || 4200),
};

/* ---------- P0-C：旧进程红条（loaded vs disk 的代码指纹） ---------- */
let staleDismissed = "";

function checkStaleBuild(data) {
  const banner = document.getElementById("stale-banner");
  if (!banner) return;
  if (!data || !data.ok || !data.code_mtime || !data.loaded_code_mtime || data.code_mtime <= data.loaded_code_mtime) {
    banner.classList.add("hidden");
    return;
  }
  if (staleDismissed === data.code_mtime) return;
  document.getElementById("stale-text").textContent =
    "后台服务在跑旧代码：loaded=" + data.loaded_code_mtime + " / disk=" + data.code_mtime +
    "（build " + (data.build || "?") + "）。改过的 .py/.js 要重启后才生效。";
  banner.classList.remove("hidden");
  document.getElementById("stale-dismiss").onclick = () => {
    staleDismissed = data.code_mtime;
    banner.classList.add("hidden");
  };
}

async function boot() {
  let sidebars, plugins;
  const diagram=diagramKey!==null;
  if(diagram)document.body.classList.add("diagram-page","single-sidebar");
  if (!EMBED_NOTE_ID) {
    initFlowMap();
    initHive();
    if(SHELL_MODE) await initStudio();
    initRelations();
    if(!diagram){
      sidebars = initSidebars(SHELL_MODE);
      initNoteMenu();
      if(SHELL_MODE)initDiagramTabs(studio);
    }
  }
  if (EMBED_NOTE_ID) await initStudio();
  if(!diagram)subscribeActivity(Boolean(EMBED_NOTE_ID));
  initPalette();
  initNotes();
  if (!EMBED_NOTE_ID && !diagram) {
    initFileTree();
    initPanels();
    const clearStage = initInteraction(SHELL_MODE);
    if (SHELL_MODE) {
      plugins = initPlugins(TITLES, setView, clearStage);
    }
  }
  document.getElementById("flow-hive").onclick=()=>openHive(null);
  bindCommands();
  bindKeyboard();
  if (!EMBED_NOTE_ID) {
    on("health-sampled", checkStaleBuild);
  }
  if(!SHELL_MODE)startStatus(5000, Boolean(EMBED_NOTE_ID));
  if (!EMBED_NOTE_ID) {
    const [result, , manager] = await Promise.all([sidebars, reloadWorkbench({ silent: true }), plugins]);
    // Keep the section data for rollback. The studio has a fixed navigation rail.
    document.querySelectorAll("#rail-views [data-view]").forEach(b=>b.hidden=!["notes","flow"].includes(b.dataset.view)
      && !(SHELL_MODE && b.dataset.view==="interaction" && TITLES.interaction));
    if(diagram)initDiagramPage(setView);
    else if(SHELL_MODE)await initDesktop(setView,bindCommands);
  }
  const hash = (location.hash || "").replace(/^#/, "");
  const parts = hash.split("/");
  const initialView = EMBED_NOTE_ID ? "notes" : (Object.hasOwn(TITLES, parts[0]) ? parts[0] : "notes");
  setView(initialView);
  if (EMBED_NOTE_ID) selectNote(EMBED_NOTE_ID);
  else if (parts[0] === "notes" && parts[1]) selectNote(parts[1]);
  window.addEventListener("hashchange", () => {
    const next = (location.hash || "").replace(/^#/, "").split("/")[0];
    if (!EMBED_NOTE_ID && Object.hasOwn(TITLES, next) && next !== state.view) setView(next);
  });
  if (!EMBED_NOTE_ID) {
    window.addEventListener("focus", () => {
      if (state.view === "flow") emit("reload", {});
    });
  }
  if (!EMBED_NOTE_ID && !state.selectedNoteId && state.notes.length && state.view === "notes") {
    const first = state.notes.find(n => ["note","chat"].includes(n.kind));
    if (first) selectNote(first.id);
    else setView("flow");
  }
  if (SHELL_MODE && !EMBED_NOTE_ID && state.view !== "flow") studioReady();
}

boot();
