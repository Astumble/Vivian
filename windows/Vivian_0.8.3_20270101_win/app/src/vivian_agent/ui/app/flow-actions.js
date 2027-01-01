import { el, post, del, toast } from "./api.js";
import { state, emit, noteById, loadWorkbench } from "./store.js";
import {kinds} from "./studio.js";
import { flushNote, runningNotes } from "./notes.js";

const actions = {
  open: ["打开节点", "Enter", "M5 19 19 5M6 5h13v13"],
  copy: ["复制笔记", "Ctrl+D", "M8 8h12v13H8zM15 5V3H3v13h2"],
  area: ["设置工作区", "", "M2 6V4h7l3 3h10v13H2zM2 10h20"],
  delete: ["删除节点", "Del", "M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7"],
  new: ["新建节点", "Ctrl+Shift+J", "M12 4v16M4 12h16"],
  fit: ["适应画布", "", "M9 3H3v6m12-6h6v6M3 15v6h6m6 0h6v-6"],
};

function actionButton(key, run, compact) {
  const [label, shortcut, path] = actions[key];
  const button = el("button", "flow-" + key);
  button.dataset.action = key;
  button.title = label + (shortcut ? "  " + shortcut : "");
  button.setAttribute("aria-label", label);
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  const line = document.createElementNS(svg.namespaceURI, "path");
  line.setAttribute("d", path);
  svg.append(line);
  button.append(svg);
  if (!compact || key === "area") button.append(label);
  if (!compact && shortcut) button.append(el("kbd", "", shortcut));
  button.onclick = () => run(key);
  return button;
}

export function dialog(title, ok, work) {
  const box = el("dialog", "flow-dialog");
  const content = el("div");
  const buttons = el("div", "row end");
  const cancel = el("button", "btn", "取消");
  const submit = el("button", "btn primary", ok);
  const error = el("p", "err");
  buttons.append(cancel, submit);
  box.append(el("h2", "", title), content, error, buttons);
  document.body.append(box);
  box.onclose = () => box.remove();
  cancel.onclick = () => box.close();
  box.oncancel = e => { if (submit.disabled) e.preventDefault(); };
  submit.onclick = async () => {
    submit.disabled = cancel.disabled = true;
    error.textContent = "";
    try {
      await work({ box, content, submit });
    } catch (e) {
      error.textContent = e.message;
    } finally {
      submit.disabled = cancel.disabled = false;
    }
  };
  box.showModal();
  return { box, content, submit };
}

function areaDialog(ids) {
  const selected = ids.map(noteById);
  const existing = [...new Set(selected.map(n => n.agent_area).filter(Boolean))];
  const name = el("input");
  name.placeholder = "输入新名称或选择已有工作区";
  name.setAttribute("aria-label", "工作区名称");
  name.setAttribute("list", "flow-names");
  name.maxLength = 60;
  name.value = existing.length === 1 ? existing[0] : "";
  const names = el("datalist");
  names.id = "flow-names";
  for (const value of new Set(state.notes.map(n => n.agent_area).filter(Boolean))) names.append(new Option(value, value));
  const check = el("input");
  check.type = "checkbox";
  let plan;
  const { content, submit } = dialog("设置工作区 · " + ids.length + " 篇笔记", "预览整合", async ({ box }) => {
    if (!plan) {
      const request = { ids, name: name.value.trim(), import_default: check.checked };
      name.disabled = check.disabled = true;
      const data = await post("/api/areas/preview", request);
      if (!data.ok) {
        name.disabled = check.disabled = false;
        throw Error(data.error);
      }
      plan = { ...request, token: data.token, confirm: true };
      box.querySelector("h2").textContent = existing.length ? "警告 · 将整合已有工作区" : "确认设置工作区";
      content.replaceChildren(el("p", "flow-destination", "agent_workspaces/" + data.name),
        el("p", "", "将保存 " + ids.length + " 篇笔记的任务、上下文和操作记录快照。此工作区的智能体可以读取这些内容。"),
        el("p", "", "整合后共 " + data.count + " 个文件，去除 " + data.duplicates + " 份重复内容，改名保留 " + data.renamed + " 个同名文件。"));
      if (existing.length) content.append(el("p", "warn", "来源为 " + existing.join("、") + "。独占的旧目录将移至本地备份，原笔记仍可分别编辑。"));
      if (data.imported_default) content.append(el("p", "", "将复制默认目录的文件，保留原件。"));
      if (data.shared.length) content.append(el("p", "warn", "其他笔记也在使用 " + data.shared.join("、") +
        "。共享来源将保留，若目标已共享，其他使用者也能看到整合结果。"));
      for (const [src, from, to] of data.changes) content.append(el("div", "mono", src + "/" + from + " → " + to));
      submit.textContent = "确认整合";
      return;
    }
    const result = await post("/api/areas/apply", plan);
    if (!result.ok) throw Error(result.error + " 请取消后重试。");
    box.close();
    await loadWorkbench();
    toast("已整合至 " + result.name + "，备份在 " + result.backup, "info", 8500);
  });
  content.append(el("p", "", selected.map(n => n.title).join("、")), name, names,
    el("p", "muted", "同一工作区的笔记共用项目文件目录。项目文件夹和权限范围保持不变。"));
  if (existing.length) content.append(el("p", "warn", "已设置工作区，将合并其中的文件。请先预览，再确认。"));
  if (selected.some(n => !n.agent_area)) {
    const label = el("label");
    label.append(check, " 同时导入共享的 agent_workspace 全部文件");
    content.append(label);
  }
  name.onkeydown = e => { if (e.key === "Enter" && !e.isComposing) submit.click(); };
  name.focus();
}

export function flowActions({ selection, fit, copies }) {
  const tools = document.getElementById("flow-tools");
  const count = el("span");
  const open=actionButton("open",run,true);
  open.append("打开");
  tools.append(count,open,...["copy", "area", "delete"].map(key => actionButton(key, run, true)));
  tools.onkeydown=e=>{
    if(e.ctrlKey||e.altKey||e.metaKey||e.shiftKey)return;
    if(!["ArrowLeft","ArrowRight","Home","End"].includes(e.key))return;
    const buttons=[...tools.querySelectorAll("button:not([hidden]):enabled")];
    const i=buttons.indexOf(e.target);
    if(i===-1)return;
    e.preventDefault();
    const next=e.key==="Home"?0:e.key==="End"?buttons.length-1:
      (i+(e.key==="ArrowRight"?1:-1)+buttons.length)%buttons.length;
    buttons[next].focus({preventScroll:true});
  };
  let menu, busy = false, clicked;
  function close() { menu?.remove(); menu = null; }
  document.addEventListener("pointerdown", e => { if (!menu?.contains(e.target)) close(); }, true);
  window.addEventListener("blur", close);
  window.addEventListener("resize", close);

  function onlyNotes() {
    return [...selection].every(id => noteById(id)?.kind === "note");
  }
  function updateTools() {
    const hide = !onlyNotes();
    count.hidden=selection.size===1;
    open.hidden=!count.hidden;
    tools.setAttribute("aria-label","已选 "+selection.size+" 个节点");
    for (const b of tools.querySelectorAll(".flow-copy,.flow-area")) if(b.hidden!==hide)b.hidden=hide;
  }
  async function run(key) {
    const target = menu && clicked;
    close();
    if (busy || document.querySelector("dialog[open]")) return;
    if (key === "new") return emit("new-note", {});
    if (key === "fit") return fit();
    const ids = [...selection].filter(noteById);
    if (!ids.length) return;
    if (key === "open") return emit("open-editor", target || ids[0]);
    if (ids.some(id => runningNotes.has(id))) return toast("请等待所选节点执行完成。", "warn");
    if (key !== "delete" && !onlyNotes()) return toast("复制和设置工作区仅适用于普通笔记节点。", "warn");
    busy = true;
    try {
      for (const id of ids) if (!await flushNote(id)) return toast("请先保存笔记。", "warn");
      if (key === "area") return areaDialog(ids);
      if (key === "delete") {
        const { content } = dialog("删除 " + ids.length + " 个节点？", "确认删除", async ({ box }) => {
          for (const id of ids) {
            const result = await del("/api/notes/" + id);
            if (!result.ok) {
              await loadWorkbench();
              throw Error("已停止删除，请取消后核对。" + result.error);
            }
            if (state.selectedNoteId === id) emit("note-selected", null);
          }
          await loadWorkbench();
          if (!noteById(state.selectedNoteId)) state.selectedNoteId = null;
          box.close();
          toast("已删除 " + ids.length + " 个节点及关联连线。");
        });
        content.append(el("p", "", ids.map(id => noteById(id).title).join("、")),
          el("p", "warn", "节点正文、记录和关联连线将永久删除。脚本文件、协作房间和共享工作区保留。涉及这些节点的编排需要重新检查。"));
      } else if (key === "copy") {
        if (ids.length + state.notes.length > state.limits.notes) return toast("笔记数量将超过项目上限。", "warn");
        const pairs = [];
        for (const id of ids) {
          const result = await post("/api/notes/" + id + "/duplicate", {});
          if (!result.ok) { toast("已复制 " + pairs.length + " 篇，后续复制失败。" + result.error, "error"); break; }
          pairs.push([id, result.note.meta.id]);
        }
        await loadWorkbench();
        if (pairs.length) copies(pairs);
      }
    } finally { busy = false; }
  }

  function show(event, id, blank, point) {
    close();
    clicked = id;
    menu = el("div", "flow-menu");
    menu.setAttribute("role", "menu");
    if (!blank) menu.append(el("div", "flow-menu-title", selection.size > 1 ? "已选 " + selection.size + " 个节点" : noteById([...selection][0])?.title));
    if (blank) {
      for (const [kind,label] of Object.entries(kinds)) {
        const b=el("button","", "＋  " + label);
        b.setAttribute("role","menuitem");
        b.onclick=()=>{close();emit("new-note",{kind,point});};
        menu.append(b);
      }
    }
    for (const key of blank ? ["fit"] : !onlyNotes() ? ["open", "delete"] : ["open", "copy", "area", "delete"]) {
      const b = actionButton(key, run, false);
      b.setAttribute("role", "menuitem");
      menu.append(b);
    }
    menu.addEventListener("keydown", e => {
      if (e.key === "Tab") { close(); return; }
      if (!["ArrowUp", "ArrowDown"].includes(e.key)) return;
      e.preventDefault();
      const options = [...menu.querySelectorAll("button")];
      const i = options.indexOf(document.activeElement);
      options[(i + (e.key === "ArrowUp" ? -1 : 1) + options.length) % options.length].focus();
    });
    document.body.append(menu);
    menu.style.left = Math.max(6, Math.min(event.clientX, innerWidth - menu.offsetWidth - 6)) + "px";
    menu.style.top = Math.max(6, Math.min(event.clientY, innerHeight - menu.offsetHeight - 6)) + "px";
    menu.querySelector("button").focus({ preventScroll: true });
  }
  return { run, show, close, count, tools, updateTools, isOpen: () => !!menu };
}
