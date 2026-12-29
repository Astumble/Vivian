import { el, get, patch, post, toast } from "./api.js";
import { deleteNote, flushNote, selectNote } from "./notes.js";
import { emit, loadWorkbench, noteById, state } from "./store.js";

const DRAG_TYPE = "application/x-fusion-note";
let menu;
let menuAnchor;
let dropRow;
let dragging = "";

function closeMenu(restoreFocus = false) {
  if (menu.hidden) return;
  menu.hidden = true;
  if (restoreFocus && menuAnchor?.isConnected) menuAnchor.focus();
}

function showMenu(event, anchor, actions) {
  event.preventDefault();
  menuAnchor = anchor;
  menu.replaceChildren(...actions.map(([label, action, cls]) => {
    const button = el("button", cls, label);
    button.type = "button";
    button.setAttribute("role", "menuitem");
    button.onclick = () => { closeMenu(true); void action(); };
    return button;
  }));
  menu.hidden = false;
  const bounds = anchor.getBoundingClientRect();
  const x = event.clientX || bounds.left;
  const y = event.clientY || bounds.bottom;
  menu.style.left = Math.max(5, Math.min(x, innerWidth - menu.offsetWidth - 5)) + "px";
  menu.style.top = Math.max(5, Math.min(y, innerHeight - menu.offsetHeight - 5)) + "px";
  menu.firstElementChild.focus({ preventScroll: true });
}

async function updateNote(id, data, message) {
  const result = await patch("/api/notes/" + id, data);
  if (!result.ok) { toast(result.error, "error"); return false; }
  await loadWorkbench();
  if ("visibility" in data && state.selectedNoteId === id)
    document.getElementById("note-visibility").value = data.visibility;
  toast(message);
  return true;
}

async function duplicate(note) {
  if (!await flushNote(note.id)) return toast("请先保存当前草稿", "error");
  const result = await post("/api/notes/" + note.id + "/duplicate");
  if (!result.ok) return toast(result.error, "error");
  await loadWorkbench();
  selectNote(result.note.meta.id);
  toast("已复制为新笔记");
}

async function copyText(note) {
  if (!await flushNote(note.id)) return toast("请先保存当前草稿", "error");
  const result = await get("/api/notes/" + note.id);
  if (!result.ok) return toast(result.error, "error");
  const text = [result.note.tabs.task, result.note.tabs.context].filter(Boolean).join("\n\n");
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const field = el("textarea", null);
    field.value = text;
    field.style.cssText = "position:fixed;left:-1000px;top:0";
    const active = document.activeElement;
    document.body.append(field);
    field.select();
    const copied = document.execCommand("copy");
    field.remove();
    active?.focus();
    if (!copied) return toast("无法访问剪贴板", "error");
  }
  toast("笔记正文已复制");
}

function moveNote(id, path) {
  return updateNote(id, { folder: path }, path ? "已移到 " + path : "已移回工作区根");
}

function folderDialog(title, build) {
  const dialog = el("dialog", "project-folder-dialog");
  dialog.setAttribute("aria-label", title);
  const form = el("form");
  const status = el("div", "err");
  status.setAttribute("role", "status");
  const row = el("div", "row end");
  const cancel = el("button", "btn", "取消");
  cancel.type = "button";
  cancel.onclick = () => dialog.close();
  const confirm = el("button", "btn primary", title);
  confirm.type = "submit";
  row.append(cancel, confirm);
  const field = build(dialog, form, status, confirm);
  form.append(status, row);
  dialog.append(form);
  dialog.addEventListener("close", () => dialog.remove(), { once: true });
  document.body.append(dialog);
  dialog.showModal();
  field.focus();
}

function createFolder(parent) {
  folderDialog("新建项目文件夹", (dialog, form, status, confirm) => {
    const label = el("label", null, "文件夹名称");
    const input = el("input");
    input.required = true;
    input.maxLength = 120;
    label.append(input);
    form.append(el("strong", null, parent || "工作区根目录"), label);
    form.onsubmit = async event => {
      event.preventDefault();
      confirm.disabled = true;
      const result = await post("/api/files/folders", { parent, name: input.value });
      confirm.disabled = false;
      if (!result.ok) { status.textContent = result.error; return; }
      dialog.close();
      emit("folder-created", result.path);
      toast("已创建文件夹");
    };
    return input;
  });
}

function pickFolder(note) {
  folderDialog("移动到此文件夹", (dialog, form, status, confirm) => {
    const location = el("strong");
    const choices = el("select");
    choices.setAttribute("aria-label", "浏览文件夹");
    const up = el("button", "btn", "上一级");
    up.type = "button";
    form.append(location, choices, up);
    let current = "";
    async function browse(path) {
      confirm.disabled = true;
      choices.disabled = true;
      up.disabled = true;
      const result = await get("/api/files?path=" + encodeURIComponent(path));
      if (!dialog.open) return;
      if (!result.ok) {
        status.textContent = result.error;
        if (path) return browse("");
        return;
      }
      current = result.path || "";
      status.textContent = "";
      location.textContent = current || "工作区根目录";
      const folders = result.entries.filter(entry => entry.type === "dir");
      choices.replaceChildren(new Option(folders.length ? "进入子文件夹…" : "没有子文件夹", ""),
                              ...folders.map(entry => new Option(entry.name, entry.path)));
      choices.disabled = !folders.length;
      up.disabled = !current;
      up.onclick = () => browse(result.parent || "");
      confirm.disabled = false;
    }
    choices.onchange = () => { if (choices.value) void browse(choices.value); };
    form.onsubmit = async event => {
      event.preventDefault();
      confirm.disabled = true;
      if (await moveNote(note.id, current)) dialog.close();
      confirm.disabled = false;
    };
    void browse(note.folder || "");
    return choices;
  });
}

export function initNoteMenu() {
  const tree = document.getElementById("tree-scroll");
  menu = el("div", "sidebar-menu");
  menu.setAttribute("role", "menu");
  menu.hidden = true;
  document.body.append(menu);
  document.getElementById("project-folder-new").onclick = () => createFolder("");
  tree.addEventListener("contextmenu", event => {
    const row = event.target.closest("[data-note-id]");
    const note = noteById(row?.dataset.noteId);
    const parent = event.target.closest("[data-folder]")?.dataset.folder ?? "";
    if (!note) return showMenu(event, tree, [["新建文件夹…", () => createFolder(parent)]]);
    if (["note","chat"].includes(note.kind) && state.view === "notes" && state.selectedNoteId !== note.id)
      selectNote(note.id);
    const anchor = tree.querySelector('[data-note-id="' + CSS.escape(note.id) + '"]') || tree;
    const actions = [["复制正文", () => copyText(note)],
      [note.pinned ? "取消置顶" : "置顶", () => updateNote(note.id,
        { visibility: note.pinned ? "normal" : "pinned" }, note.pinned ? "已取消置顶" : "已置顶")]];
    if (note.kind === "note") actions.unshift(["复制笔记", () => duplicate(note)]);
    else actions.splice(0,1);
    actions.unshift(["打开文件", () => emit("open-editor",note.id)]);
    if (note.kind !== "workspace") actions.push(["移动到文件夹…", () => pickFolder(note)]);
    actions.push(["新建文件夹…", () => createFolder(note.folder || "")],
                 ["删除文件…", () => deleteNote(note.id), "danger"]);
    showMenu(event, anchor, actions);
  });
  document.addEventListener("pointerdown", event => { if (!menu.contains(event.target)) closeMenu(); });
  window.addEventListener("resize", () => closeMenu());
  tree.addEventListener("scroll", () => closeMenu());
  menu.addEventListener("keydown", event => {
    if (event.key === "Escape") { event.stopPropagation(); closeMenu(true); return; }
    if (event.key === "Tab") { closeMenu(true); return; }
    if (!["ArrowUp", "ArrowDown"].includes(event.key)) return;
    event.preventDefault();
    const buttons = [...menu.children];
    const offset = event.key === "ArrowUp" ? -1 : 1;
    buttons[(buttons.indexOf(document.activeElement) + offset + buttons.length) % buttons.length].focus();
  });
  tree.addEventListener("dragstart", event => {
    const row = event.target.closest("[data-note-id][draggable=true]");
    if (!row) return;
    dragging = row.dataset.noteId;
    event.dataTransfer.setData(DRAG_TYPE, dragging);
    event.dataTransfer.effectAllowed = "move";
  });
  function clearDrop() {
    dropRow?.classList.remove("drop-target");
    dropRow = null;
  }
  tree.addEventListener("dragover", event => {
    const target = event.target.closest("[data-folder]");
    if (target !== dropRow) clearDrop();
    if (!target || !dragging || !event.dataTransfer.types.includes(DRAG_TYPE)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
    dropRow = target;
    dropRow.classList.add("drop-target");
  });
  tree.addEventListener("dragleave", event => {
    if (!dropRow?.contains(event.relatedTarget)) clearDrop();
  });
  tree.addEventListener("drop", event => {
    const target = event.target.closest("[data-folder]");
    clearDrop();
    if (!target || !dragging || event.dataTransfer.getData(DRAG_TYPE) !== dragging) return;
    event.preventDefault();
    void moveNote(dragging, target.dataset.folder);
    dragging = "";
  });
  document.addEventListener("dragend", () => { dragging = ""; clearDrop(); });
}
