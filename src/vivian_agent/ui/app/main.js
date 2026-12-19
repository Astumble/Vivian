/**
 * main.js：应用启动、导航、键盘优先快捷键、新建笔记对话框、全局刷新/四态。
 *
 * U5 键盘：Ctrl+K 命令面板、Ctrl+N 新建、Enter 发送/确认、Esc 关闭浮层。
 * U7 可发现：新建笔记有多个可见入口（左上 + / 工具栏 + / Ctrl+N）。
 * M10：应用内笔记画布已删除；主窗口 = 左侧笔记树 + 右侧 md 编辑/对话。
 */

import { post, el, clear, toast } from "./api.js";
import { state, on, emit, loadWorkbench, noteById } from "./store.js";
import { initPalette, setCommands, openPalette, closePalette, isOpen } from "./palette.js";
import { startStatus } from "./status.js";
import { initNotes, renderTree, selectNote } from "./notes.js";
import { initPanels, loadPanel, invalidate } from "./panels.js";
import { initFileTree, refreshFileTree } from "./filetree.js";

import { initRelations, subscribeActivity } from "./relations.js";

import { initFlowMap } from "./flow-map.js";
import { initSidebars } from "./sidebars.js";
import { initSections, syncSection } from "./sections.js";
import { initProviders } from "./providers.js";
import { initPlugins } from "./plugins.js";
import { initInteraction } from "./interaction.js";
import { initNoteMenu } from "./note-menu.js";

const TITLES = { notes: "笔记", flow: "流程图", versions: "版本", skills: "技能审批", evolution: "进化", plan: "计划", explore: "探索", interaction: "交互" };
const QUERY = new URLSearchParams(location.search);
const SHELL_MODE = QUERY.get("shell") === "1";
const EMBED_NOTE_ID = QUERY.get("embed") === "note" ? QUERY.get("id") || "" : "";
if (EMBED_NOTE_ID) document.body.classList.add("embed-note");
let pendingLayout = null;
let reloadTimer = null;

function setView(view) {
  if (!Object.hasOwn(TITLES, view)) return;
  if (state.view === "flow" && view !== "flow") emit("flow-map-closed");
  state.view = view;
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
  if (view === "notes") renderTree();
  if (view === "explore") {
    const frame = document.getElementById("radar-frame");
    if (!frame.hasAttribute("src")) frame.src = "/radar/";
  }
  if (view === "flow") {
    emit("flow-map-opened");
    reloadWorkbench({ silent: true });
  }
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
  const editorZone = document.getElementById("note-zone");
  if (editorZone) {
    const current = editorZone.value;
    clear(editorZone);
    state.zones.forEach((zone) => {
      const option = el("option", null, zone.name + " · " + zone.capability);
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
      const option = el("option", null, zone.name + " · " + zone.capability);
      option.value = zone.id;
      modalZone.appendChild(option);
    });
    if (current && state.zones.some((zone) => zone.id === current)) modalZone.value = current;
  }
}

function openNewNote(options = {}) {
  pendingLayout = options.layout || null;
  document.getElementById("new-title").value = options.title || "";
  populateZoneSelect();
  document.getElementById("modal").classList.add("on");
  setTimeout(() => document.getElementById("new-title").focus(), 10);
}

async function createNote() {
  const title = document.getElementById("new-title").value.trim();
  const zoneId = document.getElementById("new-zone").value;
  const button = document.getElementById("new-ok");
  button.disabled = true;
  const data = await post("/api/notes", { title: title || "未命名笔记", zone_id: zoneId, layout: pendingLayout });
  button.disabled = false;
  if (!data.ok) return toast("创建失败：" + (data.error || ""), "error");
  document.getElementById("modal").classList.remove("on");
  state.selectedNoteId = data.note.meta.id;
  await reloadWorkbench({ silent: true });
  emit("note-selected", data.note.meta.id);
  toast("已创建笔记：" + data.note.meta.id + "（真实写入 .fusion-workbench/nodes/）");
  if (state.view === "notes") renderTree();
}

function bindCommands() {
  const page = (id, keys) => TITLES[id] ? [{ label: "打开：" + TITLES[id], keys, run: () => setView(id) }] : [];
  setCommands([
    { label: "新建笔记", keys: "Ctrl+N", run: () => openNewNote({}) },
    { label: "打开：笔记", keys: "G N", run: () => setView("notes") },
    { label: "打开：流程图", keys: "G F", run: () => setView("flow") },
    { label: "打开：版本", keys: "G V", run: () => setView("versions") },
    { label: "打开：技能审批", keys: "G S", run: () => setView("skills") },
    ...page("evolution", "G E"), ...page("plan", "G P"), ...page("explore", "G X"),
    ...page("interaction"), ...page("plugins"),
    { label: "刷新当前视图", keys: "F5", run: () => { invalidate(state.view); if (state.view === "notes" || state.view === "flow") reloadWorkbench(); else loadPanel(state.view); } },
  ]);
}

function closeOverlays() {
  closePalette();
  document.getElementById("modal").classList.remove("on");
}

function bindKeyboard() {
  let prefixUntil = 0;
  const destinations = { n:"notes", v:"versions", s:"skills", e:"evolution", p:"plan", f:"flow", x:"explore" };
  document.addEventListener("keydown", (event) => {
    if (document.querySelector("dialog[open]")) return;
    const key = event.key.toLowerCase();
    if (!EMBED_NOTE_ID && !isOpen() && !document.getElementById("modal").classList.contains("on")
        && !event.isComposing && !event.ctrlKey && !event.altKey && !event.metaKey
        && !event.target.closest("input,select,textarea,[contenteditable]")) {
      if (key === "f5") {
        event.preventDefault();
        invalidate(state.view);
        if (["notes", "flow"].includes(state.view)) reloadWorkbench();
        else loadPanel(state.view);
        return;
      }
      const next = performance.now() < prefixUntil && destinations[key];
      prefixUntil = key === "g" ? performance.now()+1200 : 0;
      if (next) { event.preventDefault(); setView(next); return; }
    } else prefixUntil = 0;
    if ((event.ctrlKey || event.metaKey) && key === "k") { event.preventDefault(); isOpen() ? closePalette() : openPalette(); return; }
    if ((event.ctrlKey || event.metaKey) && key === "n") { event.preventDefault(); openNewNote({}); return; }
    if (event.key === "Escape") { closeOverlays(); return; }
    if (event.key === "Enter" && document.getElementById("modal").classList.contains("on") && document.activeElement.id === "new-title") { event.preventDefault(); createNote(); }
  });
  document.getElementById("new-ok").onclick = createNote;
  document.getElementById("new-cancel").onclick = () => document.getElementById("modal").classList.remove("on");
  document.getElementById("rail-views").onclick = event => {
    const button = event.target.closest("button[data-view]");
    if (button) setView(button.dataset.view);
  };
  document.getElementById("btn-command").onclick = openPalette;
  document.getElementById("btn-new").onclick = () => openNewNote({});
  document.getElementById("btn-refresh").onclick = () => { emit("reload", {}); refreshFileTree({ silent: true }); };
}

on("new-note", (options) => openNewNote(options || {}));
on("open-editor", (id) => {
  setView("notes");
  selectNote(id);
  setTimeout(() => { const input = document.getElementById("note-title"); if (input) input.focus(); }, 30);
});
on("reload", () => {
  if (reloadTimer) clearTimeout(reloadTimer);
  reloadTimer = setTimeout(() => reloadWorkbench({ silent: true }), 120);
});
on("workbench", populateZoneSelect);
// 桌面外壳（PySide6）用页面标题回传"当前选中的笔记"，外壳据此聚焦/打开独立窗口。
const floating = document.getElementById("open-floating");
floating.hidden = !SHELL_MODE;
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
  if (!EMBED_NOTE_ID) {
    initFlowMap();
    initRelations();
    sidebars = initSidebars();
    initNoteMenu();
  }
  subscribeActivity(Boolean(EMBED_NOTE_ID));
  initPalette();
  initNotes();
  if (!EMBED_NOTE_ID) {
    initFileTree();
    initPanels();
    const clearStage = initInteraction(SHELL_MODE);
    if (SHELL_MODE) {
      initProviders();
      plugins = initPlugins(TITLES, setView, clearStage);
    }
  }
  bindCommands();
  bindKeyboard();
  if (!EMBED_NOTE_ID) {
    on("health-sampled", checkStaleBuild);
  }
  startStatus(5000, Boolean(EMBED_NOTE_ID));
  if (!EMBED_NOTE_ID) {
    const [result, , manager] = await Promise.all([sidebars, reloadWorkbench({ silent: true }), plugins]);
    initSections(result, TITLES, setView, manager, bindCommands);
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
  if (!EMBED_NOTE_ID && !state.selectedNoteId && state.notes.length && state.view === "notes") selectNote(state.notes[0].id);
}

boot();
