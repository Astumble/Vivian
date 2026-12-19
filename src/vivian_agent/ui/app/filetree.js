/**
 * filetree.js：主窗口左侧「项目文件（只读）」树（M10 A1 决策）。
 *
 * 数据来源：GET /api/files?path=...（只列目录 + 文本类文件；服务端做越界/扩展名/大小校验）。
 * 交互：可切换工作区根（下拉）、搜索过滤、目录懒加载展开、点文件 → emit("open-file")。
 * 边界：本文件只读；任何写操作走 notes API，不碰项目文件。
 */

import { get, el, clear, stateBlock, toast } from "./api.js";
import { on, emit, state } from "./store.js";

let roots = [];
let rootPath = "";
let expanded = new Set();
let cache = new Map();
let selectedPath = "";
let renderedOnce = false;

export function initFileTree() {
  const select = document.getElementById("file-root");
  if (select) {
    select.addEventListener("change", () => {
      rootPath = select.value;
      expanded = new Set();
      cache = new Map();
      refreshFileTree();
    });
  }
  const search = document.getElementById("tree-search");
  if (search) search.addEventListener("input", () => renderFileTree());
  on("reload", () => refreshFileTree({ silent: true }));
  on("folder-created", async (path) => {
    const requestedRoot = rootPath;
    const parent = path.split("/").slice(0, -1).join("/");
    if (parent !== requestedRoot && expanded.has(parent)) {
      const result = await get("/api/files?path=" + encodeURIComponent(parent));
      if (result.ok && requestedRoot === rootPath) cache.set(parent, result);
    }
    if (requestedRoot === rootPath) refreshFileTree({ silent: true });
  });
  on("workbench", () => { if (renderedOnce) renderFileTree(); });
  // 选中笔记时清掉文件高亮：右侧从"只读预览"切回"笔记编辑/会话"。
  on("note-selected", () => { selectedPath = ""; renderFileTree(); });
  refreshFileTree();
}

export async function refreshFileTree(options = {}) {
  const host = document.getElementById("file-tree");
  if (!host) return;
  if (!renderedOnce) {
    host.appendChild(stateBlock("loading", "读取项目文件…"));
  }
  const data = await get("/api/files?path=" + encodeURIComponent(rootPath));
  renderedOnce = true;
  if (!data.ok) {
    clear(host);
    host.appendChild(stateBlock(data.offline ? "offline" : "error", data.error || "读取失败", { label: "重试", fn: () => refreshFileTree() }));
    return;
  }
  roots = data.roots || [];
  renderRootSelect();
  cache.set(rootPath, data);
  renderFileTree();
  if (!options.silent && !options.noToast) {
    // 首次/手动刷新不弹 toast，避免每次 reload 都刷屏。
  }
}

function renderRootSelect() {
  const select = document.getElementById("file-root");
  if (!select) return;
  const current = rootPath;
  clear(select);
  const rootOption = el("option", null, "（工作区根）");
  rootOption.value = "";
  select.appendChild(rootOption);
  roots.forEach((item) => {
    const option = el("option", null, item.name);
    option.value = item.path;
    select.appendChild(option);
  });
  select.value = current;
}

function entriesOf(path) {
  const data = cache.get(path);
  return data ? data.entries || [] : [];
}

function matchesQuery(entry, query) {
  return !query || entry.name.toLowerCase().includes(query);
}

function renderFileTree() {
  const host = document.getElementById("file-tree");
  if (!host) return;
  clear(host);
  const query = ((document.getElementById("tree-search") || {}).value || "").trim().toLowerCase();
  if (!cache.has(rootPath)) {
    host.appendChild(stateBlock("loading", "读取项目文件…"));
    return;
  }
  if (query) {
    renderSearchResult(host, query);
    return;
  }
  renderDirectory(host, rootPath, 0);
}

function renderSearchResult(host, query) {
  const rows = [];
  cache.forEach((data) => {
    (data.entries || []).forEach((entry) => {
      if (matchesQuery(entry, query)) rows.push(entry);
    });
  });
  if (!rows.length) {
    host.appendChild(stateBlock("empty", "没有匹配「" + query + "」的项目文件。换个关键词试试。"));
    return;
  }
  rows.sort((a, b) => (a.type === b.type ? a.path.localeCompare(b.path) : a.type === "dir" ? -1 : 1));
  rows.slice(0, 200).forEach((entry) => host.appendChild(buildRow(entry, 1)));
}

function renderDirectory(host, path, depth) {
  const entries = entriesOf(path);
  const linked = path ? state.notes.filter(note => note.kind !== "workspace" && note.folder === path) : [];
  if (!entries.length && !linked.length && depth === 0) {
    host.appendChild(stateBlock("empty", "这个目录里没有文本类文件。", { label: "回到工作区根", fn: () => { rootPath = ""; refreshFileTree(); } }));
    return;
  }
  linked.sort((a, b) => Number(b.pinned) - Number(a.pinned)).forEach(note => {
    const row = el("button", "tree-row note-tree-row" + (note.id === state.selectedNoteId ? " sel" : ""));
    row.dataset.noteId = note.id;
    row.draggable = true;
    row.style.paddingLeft = (10 + depth * 12) + "px";
    row.append(el("span", "tree-icon", "·"), el("span", "tree-title", note.title));
    row.onclick = () => emit("open-editor", note.id);
    host.append(row);
  });
  entries.forEach((entry) => {
    host.appendChild(buildRow(entry, depth));
    if (entry.type === "dir" && expanded.has(entry.path)) {
      renderDirectory(host, entry.path, depth + 1);
    }
  });
}

function buildRow(entry, depth) {
  const isDir = entry.type === "dir";
  const row = el("div", (isDir ? "tree-row dir-row" : "tree-row file-row") + (entry.path === selectedPath ? " sel" : ""));
  row.dataset.path = entry.path;
  if (isDir) row.dataset.folder = entry.path;
  row.tabIndex = 0;
  row.setAttribute("role", "button");
  row.style.paddingLeft = (10 + depth * 12) + "px";
  row.appendChild(el("span", "tree-icon", isDir ? (expanded.has(entry.path) ? "▾" : "▸") : "·"));
  row.appendChild(el("span", "tree-title", entry.name + (isDir ? "/" : "")));
  if (!isDir && entry.size != null) row.appendChild(el("span", "muted", formatSize(entry.size)));
  row.title = entry.path;
  row.onclick = () => (isDir ? toggleDirectory(entry) : openFile(entry));
  row.onkeydown = event => {
    if (event.key === "Enter" || event.key === " ") { event.preventDefault(); row.click(); }
  };
  return row;
}

function formatSize(size) {
  if (size == null) return "";
  if (size < 1024) return size + " B";
  if (size < 1024 * 1024) return (size / 1024).toFixed(1) + " KB";
  return (size / 1024 / 1024).toFixed(1) + " MB";
}

async function toggleDirectory(entry) {
  if (expanded.has(entry.path)) {
    expanded.delete(entry.path);
    renderFileTree();
    return;
  }
  expanded.add(entry.path);
  if (!cache.has(entry.path)) {
    const data = await get("/api/files?path=" + encodeURIComponent(entry.path));
    if (!data.ok) {
      expanded.delete(entry.path);
      toast(data.error || "目录读取失败", "error");
    } else {
      cache.set(entry.path, data);
    }
  }
  renderFileTree();
}

function openFile(entry) {
  selectedPath = entry.path;
  renderFileTree();
  emit("open-file", entry.path);
}

export function currentFileSelection() {
  return selectedPath;
}
