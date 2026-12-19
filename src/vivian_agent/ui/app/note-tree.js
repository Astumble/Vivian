import {el, clear, stateBlock, fmtTime} from "./api.js";
import {state, emit, zoneById} from "./store.js";
export function drawTree(selectNote) {
  if (document.body.classList.contains("embed-note")) return;
  const host = document.getElementById("tree-list");
  if (!host) return;
  clear(host);
  const query = (document.getElementById("tree-search").value || "").trim().toLowerCase();
  const notes = state.notes.filter((note) => !query || note.title.toLowerCase().includes(query) || note.id.includes(query));
  const titleCounts = new Map();
  state.notes.forEach((note) => titleCounts.set(note.title, (titleCounts.get(note.title) || 0) + 1));
  if (!state.notes.length) {
    host.appendChild(stateBlock("empty", "还没有笔记。点上方「+ 新建」或按 Ctrl+N，会真实落成 .fusion-workbench/nodes/<id>/task.md。", { label: "新建第一篇笔记", fn: () => emit("new-note", {}) }));
    return;
  }
  if (!notes.length) { host.appendChild(stateBlock("empty", "没有匹配「" + query + "」的笔记。清空搜索试试。")); return; }
  const groups = new Map();
  notes.forEach((note) => {
    const key = note.folder ? "folder:" + note.folder : "zone:" + (note.zone_id || "(无方框)");
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(note);
  });
  groups.forEach((items, key) => {
    const folder = key.startsWith("folder:") ? items[0].folder : "";
    const zone = folder ? null : zoneById(key.slice(5));
    const head = el("div", "tree-group");
    if (folder) {
      head.dataset.folder = folder;
      head.title = folder;
      head.appendChild(el("span", "tree-title", "▸ " + folder));
    } else {
      head.appendChild(el("span", "dot cap-" + (zone ? zone.capability : "readonly")));
      head.appendChild(el("span", null, zone ? zone.name : "方框缺失（readonly）"));
    }
    head.appendChild(el("span", "muted", " " + items.length));
    host.appendChild(head);
    items.sort((a, b) => Number(b.pinned) - Number(a.pinned)).forEach((note) => {
      const row = el("button", "tree-row note-tree-row" + (note.id === state.selectedNoteId ? " sel" : ""));
      row.type = "button";
      row.dataset.noteId = note.id;
      row.draggable = note.kind !== "workspace";
      const treeTitle = (titleCounts.get(note.title) || 0) > 1 ? note.title + " · " + note.id.slice(-4) : note.title;
      row.appendChild(el("span", "tree-title", treeTitle));
      if (note.pinned) row.appendChild(el("span", "badge", "钉"));
      if (note.hidden) row.appendChild(el("span", "badge", "隐"));
      row.title = note.id + " · 更新于 " + fmtTime(note.updatedAt);
      row.onclick = () => selectNote(note.id);
      host.appendChild(row);
    });
  });
}

