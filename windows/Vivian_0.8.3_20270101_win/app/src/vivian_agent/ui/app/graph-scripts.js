import { el, post, toast } from "./api.js";
import { loadWorkbench, noteById, zoneCapability } from "./store.js";
import { studio } from "./studio.js";

const $ = key => document.getElementById("graph-" + key);
const desktop = location.search.includes("shell=1");
export const localAgents = desktop ? [
  {id:"note-input",label:"读取任务与上下文"},
  {id:"note-report",label:"写入报告与笔记轨迹"},
  {id:"python-script",label:"运行 Python 文件"}
] : [];
export const python = agent => agent === "python-script";
export const required = agent => !["stub","note-input"].includes(agent);
export const granted = key => zoneCapability(noteById(key)?.zone_id) === "danger";

export function compatible(agent, key) {
  const kind = noteById(key)?.kind;
  if (python(agent)) return kind === "script";
  if (["note-input","note-report"].includes(agent)) return ["note","chat"].includes(kind);
  return true;
}

export function defaultStep(key) {
  const kind = noteById(key)?.kind;
  if (desktop && kind === "script") {
    const title=noteById(key).title;
    return {agent:"python-script",file:/^[^\\/]+\.py$/i.test(title)?title:"main.py"};
  }
  return {agent:kind === "hive" ? "hive-room" : "vivian"};
}

export function scriptIssue(step) {
  if (!step.file?.toLowerCase().endsWith(".py")) return "选择本节点的 Python 主脚本";
  if (step.parallel && (!step.parallel.toLowerCase().endsWith(".py") ||
      step.parallel.toLowerCase() === step.file.toLowerCase())) return "请选择不同的并行脚本";
  if (step.source && !/\.(csv|json)$/i.test(step.source)) return "数据文件须为 CSV 或 JSON";
  if (step.match && (step.match === step.next || ![1,2,3].includes(step.retries)))
    return "返工与通过须指向不同目标，最多返工 1 至 3 次";
  return "";
}

export function fillScripts(key, step, refresh) {
  const enabled = python(step.agent);
  $("scripts").hidden = !enabled;
  $("test").hidden = enabled;
  $("branch-label").textContent = enabled ? "校验失败时" : "则改走";
  $("retry-field").hidden = !enabled || !step.match;
  if (!enabled) return;
  for (const name of ["file","parallel","source"]) $(name).value = step[name] || "";
  $("retries").value = String(step.retries || 1);
  $("enable").hidden = granted(key);
  $("revoke").hidden = !granted(key);
  $("revoke").onclick = async () => {
    if (!confirm("将「" + noteById(key).title + "」移回默认工作区，撤销脚本执行权限？已有文件和记录会保留。")) return;
    const result = await post("/api/notes/" + key + "/assign", {zone_id:"zone-default",reason:"revoke-script"});
    if (!result.ok) return toast(result.error,"error");
    await loadWorkbench();
    refresh();
  };
  $("access").textContent = granted(key) ? "危险权限区 · 每次运行前需批准代码和输入" : "需开启独立执行权限区才能运行。";
  $("enable").onclick = async () => {
    if (!confirm("仅将「" + noteById(key).title + "」移入危险权限区？本机脚本可以读写文件和访问网络。每步仍需批准，仅运行可信代码。")) return;
    const r = await studio({action:"enable-script",node:key,confirm:true});
    if (!r.ok) return toast(r.error,"error");
    await loadWorkbench();
    refresh();
  };
  $("programs").replaceChildren();
  $("inputs").replaceChildren();
  studio({action:"files",node:key}).then(r => {
    if ($("node").value !== key || !r.ok) return;
    $("programs").replaceChildren(...r.files.filter(f=>/\.py$/i.test(f)).map(f=>new Option(f,f)));
    $("inputs").replaceChildren(...r.files.filter(f=>/\.(csv|json)$/i.test(f)).map(f=>new Option(f,f)));
    $("file").title = r.folder;
  });
}

export function updateScripts(row,agent) {
  const change = python(row.agent) !== python(agent);
  if (change) {
    $("condition").value = $("match").value = "";
    $("file").value = "main.py";
    $("parallel").value = $("source").value = "";
  }
  for (const k of ["file","parallel","source","retries"]) delete row[k];
  $("retry-field").hidden = !python(agent) || !$("match").value;
  if (python(agent)) {
    for (const k of ["file","parallel","source"]) if ($(k).value.trim()) row[k] = $(k).value.trim();
    if ($("match").value) row.retries = Number($("retries").value);
  }
  return change;
}

export function showFiles(live, bundle) {
  for (const file of [...bundle.files,bundle.source].filter(Boolean)) {
    const truncated = file === bundle.source && new TextEncoder().encode(file.text).length < file.size;
    live.append(el("b",null,file.name + (truncated ? " · 数据节选" : "")),
      el("small",null,file.size+" B · SHA-256 "+file.sha256),el("pre","graph-code",file.text));
  }
}

export function historyItem(row,index,name,run) {
  const node = el("div",null,(index+1) + "　" + name(row.note) + (row.matched ? " · 命中条件" : "") + " → " + name(row.target));
  if (row.artifact) {
    const isJson = row.artifact.path.endsWith(".json");
    const ref = el("button","graph-route",isJson ? "查看计算结果" : "查看报告文件");
    ref.title = row.artifact.path;
    const detail = el("div");
    ref.onclick = async () => {
      if (detail.childElementCount) return detail.replaceChildren();
      ref.disabled = true;
      try {
        const result = await studio({action:"read-result",run,index});
        if (!result.ok) return toast(result.error,"error");
        let text = result.content;
        if (isJson) text = JSON.stringify(JSON.parse(text),null,2);
        detail.replaceChildren(el("pre",null,text),el("small",null,result.path),el("small",null,"SHA-256 "+result.sha256));
      } finally { ref.disabled = false; }
    };
    node.append(ref,el("small",null,row.artifact.path),detail);
  }
  return node;
}
