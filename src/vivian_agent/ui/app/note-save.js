import {get, patch, toast, fmtTime} from "./api.js";
import {emit} from "./store.js";
import {showDiff} from "./note-diff.js";
export function createEditorSave(ctx) {
let saveTimer = null;
function draftKey(id, tab) { return "draft/" + id + "/" + tab; }

function onEdit() {
  const key = draftKey(ctx.current.meta.id, ctx.activeTab);
  if (sessionStorage.getItem(key) === null) sessionStorage.setItem(key + "/base", ctx.diskTabs[ctx.activeTab] || "");
  sessionStorage.setItem(key, document.getElementById("md-editor").value);
  ctx.dirty = true;
  setSaveState("未保存…");
  if (saveTimer) clearTimeout(saveTimer);
  saveTimer = setTimeout(() => saveNow(false), 900);
}

function setSaveState(text, kind = "") {
  const node = document.getElementById("editor-status");
  node.textContent = text;
  node.className = "muted " + kind;
}

async function saveNow(showToast) {
  if (!ctx.current || !ctx.dirty || ctx.activeTab === "chat" || ctx.activeTab === "log") return;
  if (saveTimer) { clearTimeout(saveTimer); saveTimer = null; }
  const id = ctx.current.meta.id, tab = ctx.activeTab, key = draftKey(id, tab);
  const body = { base_text: sessionStorage.getItem(key + "/base") ?? ctx.diskTabs[tab] };
  body[ctx.activeTab] = document.getElementById("md-editor").value;
  const data = await patch("/api/notes/" + ctx.current.meta.id, body);
  if (!data.ok && data.conflict && ctx.current?.meta.id === id && ctx.activeTab === tab) {
    const latest = await get("/api/notes/" + id);
    if (latest.ok && ctx.current?.meta.id === id && ctx.activeTab === tab) {
      showDiff([[tab, body[tab], latest.note.tabs[tab]]]);
      if (confirm("磁盘内容已变化。将当前草稿覆盖到此版本？取消会保留草稿。")) {
        sessionStorage.setItem(key + "/base", latest.note.tabs[tab]);
        return saveNow(true);
      }
    }
  }
  if (!data.ok) {
    if (data.denied) { setSaveState("服务端拒绝写入", "err"); toast("权限拒绝：" + data.error, "error", 6500); }
    else { setSaveState("保存失败：" + data.error, "err"); toast(data.error || "保存失败", "error"); }
    return;
  }
  if (sessionStorage.getItem(key) === body[tab]) {
    sessionStorage.removeItem(key);
    sessionStorage.removeItem(key + "/base");
  } else {
    sessionStorage.setItem(key + "/base", body[tab]);
  }
  if (ctx.current?.meta.id !== id || ctx.activeTab !== tab) return;
  ctx.dirty = sessionStorage.getItem(key) !== null;
  ctx.current = data.note;
  ctx.diskTabs = { ...ctx.current.tabs };
  setSaveState("已写回 " + ctx.current.meta.id + "/" + (ctx.activeTab === "task" ? "task.md" : "context.md") + " · " + fmtTime(ctx.current.meta.updatedAt), "ok");
  if (showToast) toast("已保存到 md");
  emit("reload", { silent: true });
}

  return {draftKey, onEdit, setSaveState, saveNow};
}
