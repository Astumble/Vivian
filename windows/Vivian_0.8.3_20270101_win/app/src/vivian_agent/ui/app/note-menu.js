import { el, get, patch, post, toast } from "./api.js";
import { deleteNote, flushNote, renameNote, selectNote } from "./notes.js";
import {releaseDiagrams} from "./diagram-tabs.js";
import { on, emit, loadWorkbench, noteById, state } from "./store.js";
import { studio, load as loadProjects } from "./studio.js";

const DRAG_TYPE = "application/x-fusion-note";
let menu;
let menuAnchor;
let dropRow;
let dragging = "";

function closeMenu(restoreFocus = false) {
  if (menu.hidden) return;
  menu.hidden = true;
  if (restoreFocus && menuAnchor?.isConnected) menuAnchor.focus({preventScroll:true});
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
  const text = result.note.tabs.task || "";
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
  if(field instanceof HTMLInputElement){
    field.select();
    if(field.dataset.stem)field.setSelectionRange(0,Number(field.dataset.stem));
  }
}

function canRename(row) {
  if (!row) return false;
  const {noteId,kind,path,projectFolder}=row.dataset;
  if(noteId)return true;
  if(kind==="project")return projectFolder!==undefined;
  return (kind==="dir"||kind==="file")&&!!path&&!/^Scripts(?:\/|$)/i.test(path);
}

function renameRow(row) {
  if(!canRename(row))return;
  const {kind,noteId,path,name,projectFolder}=row.dataset;
  const oldPath=kind==="project"?projectFolder:path;
  const subject={dir:"文件夹",file:"文件",project:"流程图",script:"脚本",chat:"会话",note:"笔记"}[kind]||"条目";
  folderDialog("重命名",(dialog,form,status,confirm)=>{
    const label=el("label",null,subject+"名称");
    const input=el("input");
    input.value=name;
    input.required=true;
    input.maxLength=noteId?200:kind==="project"?80:kind==="dir"?120:255;
    if(kind==="file"&&name.lastIndexOf(".")>0)input.dataset.stem=name.lastIndexOf(".");
    label.append(input);
    form.append(label);
    if(kind==="project")form.append(el("small","muted","仅更改流程图名称，项目目录和内容保持原位。"));
    if(kind==="file")form.append(el("small","muted","请保留文件扩展名。"));
    let busy=false;
    dialog.oncancel=e=>{if(busy)e.preventDefault()};
    input.oninput=()=>{status.textContent=""};
    form.onsubmit=async event=>{
      event.preventDefault();
      if(busy||event.isComposing)return;
      const title=input.value.trim();
      if(!title){status.textContent="请输入名称";input.focus();return}
      if(title===name){dialog.close();return}
      busy=true;
      const controls=[...form.elements];
      controls.forEach(x=>x.disabled=true);
      try{
        if(kind==="dir"){
          try{await releaseDiagrams(oldPath);}catch(error){status.textContent=error.message;return;}
        }
        const result=noteId?await renameNote(noteId,title):
          await post("/api/files/rename",{kind,path:oldPath,name:title});
        if(!result?.ok){status.textContent=result?.error||"无法改名，请刷新后重试";return}
        dialog.close();
        if(!noteId){
          if(kind==="project"){
            await loadProjects();
            emit("diagram-renamed",{path:oldPath,name:title});
          }
          else{
            emit("tree-renamed",{oldPath,path:result.path});
            if(kind==="dir")await loadWorkbench();
          }
        }
        toast("已重命名为 "+title);
      }finally{
        busy=false;
        controls.forEach(x=>x.disabled=false);
        if(dialog.open)input.focus();
      }
    };
    return input;
  });
}

function createFolder(parent, flow = false) {
  const kind = flow ? "流程图" : "文件夹";
  folderDialog("新建" + kind, (dialog, form, status, confirm) => {
    const label = el("label", null, kind + "名称");
    const input = el("input");
    input.required = true;
    input.maxLength = flow ? 80 : 120;
    label.append(input);
    form.append(el("strong", null, parent || "工作区根目录"), label);
    if (flow) form.append(el("small", "muted", "新图将作为标签在当前画布旁打开。"));
    form.onsubmit = async event => {
      event.preventDefault();
      if (confirm.disabled) return;
      confirm.disabled = true;
      const result = flow
        ? await studio({ action: "create-in-folder", parent, title: input.value })
        : await post("/api/files/folders", { parent, name: input.value });
      confirm.disabled = false;
      if (!result.ok) { status.textContent = result.error; return; }
      dialog.close();
      if(flow)emit("show-diagram",result);
      emit("tree-created", { kind:flow ? "project" : "dir", folder:parent, path:result.path });
      toast("已创建" + kind);
    };
    return input;
  });
}

function deleteRow(row) {
  const {noteId,kind,name,projectFolder}=row.dataset;
  const external=kind==="project"&&projectFolder===undefined;
  const path=external?row.dataset.path.slice(0,-"\\Vivian.flow.json".length):
    kind==="project"?projectFolder:row.dataset.path;
  const root=kind==="project"&&path==="";
  const reason=external?"只从侧边栏移除，外部文件保持原样。通过打开项目文件可以重新添加。":noteId?"将永久删除正文、记录和连线，脚本文件和房间保留。此操作无法撤销。":
    root?"只移除工作区流程图入口。笔记、会话和其他图保留，可从工作区回收站还原入口。":
    kind==="dir"?"文件夹、子文件和流程图将移到工作区回收站。笔记和会话移回工作区根目录。":
    "移到工作区回收站，可还原到原位置。";
  folderDialog(external?"从侧边栏移除":noteId?"永久删除":root?"移除入口":"移到回收站",(dialog,form,status,confirm)=>{
    confirm.className="btn danger";
    form.append(el("strong",null,(external?"移除「":"删除「")+name+"」？"),el("p",null,reason));
    const cancel=confirm.previousElementSibling;
    dialog.oncancel=e=>{if(confirm.disabled)e.preventDefault();};
    form.onsubmit=async e=>{
      e.preventDefault();
      if(confirm.disabled)return;
      confirm.disabled=cancel.disabled=true;
      try{
        if(external){
          const result=await studio({action:"unlink-external",path,confirm:true});
          if(!result.ok){status.textContent=result.error;return;}
          await loadProjects();
          toast("已从侧边栏移除，外部文件保留。");
        }else if(noteId){
          if(!await deleteNote(noteId,true)){status.textContent="未能删除，请检查节点是否正在执行。";return;}
        }else{
          if(kind==="dir"||kind==="project")await releaseDiagrams(path);
          const result=await studio({action:"trash",kind,path,confirm:true});
          if(!result.ok){status.textContent=result.error;return;}
          if(path)emit("tree-deleted",path);
          await Promise.all([loadProjects(),loadWorkbench()]);
          toast("已移到工作区回收站，可点击工作区旁的回收站还原。");
        }
        dialog.close();
      }catch(error){status.textContent=error.message;}
      finally{confirm.disabled=cancel.disabled=false;}
    };
    return cancel;
  });
}

async function openTrash(){
  const result=await studio({action:"trash-list"});
  if(!result.ok)return toast(result.error,"error");
  folderDialog("工作区回收站",(dialog,form,status,confirm)=>{
    confirm.hidden=true;
    const cancel=confirm.previousElementSibling;
    cancel.textContent="关闭";
    const list=el("div","trash-list");
    form.append(el("strong",null,"工作区回收站"),list);
    form.onsubmit=e=>e.preventDefault();
    if(!result.items.length)list.append(el("p","muted","回收站是空的"));
    let busy=false;
    for(const item of result.items){
      const row=el("div","trash-entry");
      const undo=el("button","btn","还原");
      undo.type="button";
      const label=el("div",null,item.name);
      label.append(el("div","muted",item.path||"工作区流程图入口"));
      row.append(label,undo);
      list.append(row);
      undo.onclick=async()=>{
        if(busy)return;
        busy=undo.disabled=true;
        try{
          const restored=await studio({action:"restore",ticket:item.ticket});
          if(!restored.ok){status.textContent=restored.error;return;}
          await Promise.all([loadProjects(),loadWorkbench()]);
          dialog.close();
          toast("已还原 "+item.name);
        }finally{busy=undo.disabled=false;}
      };
    }
    return cancel;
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
  on("open-trash",openTrash);
  menu = el("div", "sidebar-menu");
  menu.setAttribute("role", "menu");
  menu.hidden = true;
  document.body.append(menu);
  document.getElementById("project-folder-new").onclick = () => createFolder("");
  function openMenu(event) {
    const row = event.target.closest(".tree-row, [data-folder]");
    const note = noteById(row?.dataset.noteId);
    const parent = row?.dataset.folder ?? row?.dataset.parent ?? "";
    const create = [
      ["新建文件夹…", () => createFolder(parent)],
      ["新建会话…", () => emit("new-note", { file:true, kind:"chat", folder:parent })],
      ["新建笔记…", () => emit("new-note", { file:true, kind:"note", folder:parent })],
      ["新建流程图…", () => createFolder(parent, true)]
    ];
    if (!note) {
      if(canRename(row))create.unshift(["重命名…",()=>renameRow(row)]);
      if (["file","project"].includes(row?.dataset.kind))
        create.unshift([row.dataset.kind==="project" ? "打开流程图" : "打开文件", () => row.click()]);
      if(canRename(row))create.push(["删除"+({file:"文件",dir:"文件夹",project:"流程图"}[row.dataset.kind]||"")+"…",()=>deleteRow(row),"danger"]);
      else if(row?.dataset.kind==="project")create.push(["从侧边栏移除…",()=>deleteRow(row),"danger"]);
      return showMenu(event, row || tree, create);
    }
    const actions = [["打开文件", () => emit("open-editor",note.id)],["重命名…",()=>renameRow(row)]];
    if (note.kind === "note") actions.push(["复制笔记", () => duplicate(note)], ["复制正文", () => copyText(note)]);
    actions.push([note.pinned ? "取消置顶" : "置顶", () => updateNote(note.id,
      { visibility: note.pinned ? "normal" : "pinned" }, note.pinned ? "已取消置顶" : "已置顶")]);
    if (note.kind !== "workspace") actions.push(["移动到文件夹…", () => pickFolder({...note,folder:parent})]);
    actions.push(...create, ["删除文件…", () => deleteRow(row), "danger"]);
    showMenu(event, row, actions);
  }
  tree.addEventListener("contextmenu", openMenu);
  tree.addEventListener("keydown",event=>{
    if(!["F2","Delete"].includes(event.key)||event.isComposing||event.altKey||event.ctrlKey||event.metaKey)return;
    const row=event.target.closest(".tree-row");
    if(!canRename(row))return;
    event.preventDefault();
    event.stopPropagation();
    if(event.key==="Delete")deleteRow(row);else renameRow(row);
  });
  tree.addEventListener("click", event => {
    if (event.target.closest('[data-kind="empty"]')) openMenu(event);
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
