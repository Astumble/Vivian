/**
 * models.js：每笔记独立模型选择器（M9 阶段 3）。
 *
 * 契约：
 *   - 目录来自 GET /api/providers（只含 provider/model 与"有没有凭据"，**不含 apiKey**）；
 *   - 选择走 POST /api/notes/<id>/model（服务端校验后写 meta.json 并记 log.md）；
 *   - 空值 = 跟随全局默认模型；切换只影响这个笔记，下一条对话生效。
 *
 * 为什么单独成文件（CODE-STANDARD R1）：notes.js 已经有树/编辑器/对话三段逻辑，
 * 模型选择器自成一块，>=400 行就拆出来，两边都能一眼看完。
 */

import { get, post, el, clear, toast } from "./api.js";
import { state, emit } from "./store.js";

let catalog = null;
let currentNote = null;
const writes=new Map();
export const pendingModel=id=>writes.get(id);

export function initModelPicker() {
  const select = document.getElementById("note-model");
  if (!select) return;
  select.addEventListener("change", onModelChange);
  loadModels();
}

export function noteChanged(note) {
  currentNote = note;
  renderModelSelect();
}

async function loadModels() {
  const data = await get("/api/providers");
  catalog = data.ok ? data : null;
  renderModelSelect();
  if (!data.ok) {
    const select = document.getElementById("note-model");
    if (select) select.title = "模型目录不可用：" + (data.error || "未知原因");
  }
}

function defaultLabel() {
  if (catalog && catalog.default && catalog.default.provider && catalog.default.model) {
    return catalog.default.provider + "/" + catalog.default.model;
  }
  return "全局默认";
}

function renderModelSelect() {
  const select = document.getElementById("note-model");
  if (!select) return;
  select.disabled=writes.has(currentNote?.meta.id);
  clear(select);
  const follow = el("option", null, "跟随全局（" + defaultLabel() + "）");
  follow.value = "";
  select.appendChild(follow);
  if (catalog) {
    catalog.providers.forEach((provider) => {
      if (!provider.models.length) return;
      const group = document.createElement("optgroup");
      group.label = provider.slug + (provider.has_credential ? "" : "（无凭据）");
      provider.models.forEach((model) => {
        const option = el("option", null, model);
        option.value = provider.slug + "|" + model;
        option.disabled = !provider.has_credential;
        group.appendChild(option);
      });
      select.appendChild(group);
    });
  }
  const meta = currentNote && currentNote.meta ? currentNote.meta : null;
  const value = meta && meta.model ? (meta.provider || "") + "|" + meta.model : "";
  select.value = value;
  // 目录里没有当前选择（例如用户在 config.json 里删了模型）：如实显示，不悄悄改成"跟随全局"。
  if (meta && meta.model && select.value !== value) {
    const option = el("option", null, "当前：" + (meta.provider || "?") + "/" + meta.model + "（不在目录）");
    option.value = value;
    select.appendChild(option);
    select.value = value;
  }
  select.title = catalog
    ? "每笔记模型：空 = 跟随全局；切换后下一条对话生效（共 " + catalog.providers.length + " 个 provider）"
    : "模型目录不可用（GET /api/providers 失败）";
}

async function onModelChange() {
  const id=currentNote?.meta.id,select=document.getElementById("note-model");
  if(!id||writes.has(id)||state.selectedNoteId!==id)return;
  const [provider="",model=""]=select.value.split("|");
  select.disabled=true;
  const request=post("/api/notes/"+id+"/model",{provider,model});
  writes.set(id,request);
  try{
    const data=await request;
    if(data.ok)emit("reload",{silent:true});
    if(currentNote?.meta.id!==id||state.selectedNoteId!==id)return;
    if(!data.ok){
      toast((data.denied?"权限拒绝":"切换模型失败")+"，"+(data.error||"请重试"),"error",6500);
      return;
    }
    currentNote=data.note;
    const selection=data.selection||{};
    const label=selection.model?selection.provider+"/"+selection.model:"全局默认模型";
    toast("已切换至 "+label+"，下一条对话生效。","info",4000);
  }finally{
    writes.delete(id);
    if(currentNote?.meta.id===id&&state.selectedNoteId===id)renderModelSelect();
  }
}
