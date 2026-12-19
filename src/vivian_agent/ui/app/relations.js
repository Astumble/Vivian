import { get, post, el, toast, fmtTime } from "./api.js";
import { state, on, emit, noteById, loadWorkbench } from "./store.js";
import { renderStatus } from "./status.js";

const byId = id => document.getElementById(id);
const label = id => {
  const note = noteById(id);
  return note ? note.title + " · " + id.slice(-4) : id;
};
let generation = 0;
let historyTimer;
const statuses = { running: "执行中", ok: "已完成", denied: "权限拒绝", stopped: "已急停", interrupted: "会话中断",
  error: "失败", refused: "已拒绝", budget: "预算已用尽", max_hops: "达到跳数上限" };

function renderRelations() {
  const id = state.selectedNoteId;
  const list = byId("relation-list");
  list.replaceChildren();
  const edges = state.edges.filter(e => e.from === id || e.to === id);
  for (const edge of edges) {
    const upstream = edge.to === id;
    const other = upstream ? edge.from : edge.to;
    const row = el("button", "relation-row");
    row.append(el("small", "", (upstream ? "上游" : "下游") + " · " + (edge.mode === "auto" ? "自动" : "手动")),
               el("strong", "", label(other)));
    row.onclick = () => emit("open-editor", other);
    list.append(row);
  }
  if (!edges.length) list.append(el("p", "muted", id ? "这篇笔记还没有连接。" : "选择一篇笔记查看关系。"));
  const select = byId("relation-target");
  const previous = select.value;
  select.replaceChildren(new Option("选择下游笔记", ""));
  for (const note of state.notes.filter(n => n.id !== id)) select.add(new Option(label(note.id), note.id));
  select.value = previous;
  select.disabled = !id;
  byId("relation-connect").disabled = !id || !select.value;
}

async function refreshHistory() {
  const seq = ++generation;
  const id = state.selectedNoteId;
  const host = byId("execution-list");
  const result = await get("/api/flows" + (id ? "?to=" + encodeURIComponent(id) : ""));
  if (seq !== generation) return;
  const expanded = new Set([...host.querySelectorAll("details[open]")].map(card => card.dataset.run));
  host.replaceChildren();
  if (!result.ok) { host.append(el("p", "err", result.error)); return; }
  state.agentHistory = { id, runs: result.runs || [] };
  renderStatus();
  byId("flow-stop").textContent = result.state?.stopped ? "恢复流转" : "全局急停";
  byId("flow-stop").dataset.stopped = String(Boolean(result.state?.stopped));
  for (const run of result.runs || []) {
    const card = el("details", "execution");
    card.dataset.run = run.id;
    card.open = expanded.has(run.id);
    card.append(el("summary", "", (statuses[run.status] || run.status) + " · " + fmtTime(run.startedAt)));
    const runner = state.agents?.find(agent => agent.id === run.runner);
    card.append(el("p", "muted", (runner?.label || run.runner) + " · " + run.id));
    const budget = run.budget;
    if (budget?.limits) {
      card.append(el("p", "muted", "调用 " + (budget.used?.api_calls ?? 0) + " / " +
        budget.limits.max_api_calls + " · 时限 " + budget.limits.max_seconds + " 秒"));
    }
    for (const delivery of run.deliveries || []) {
      card.append(el("p", "", (delivery.title || delivery.from) + " → " + label(delivery.to) + " · 已写入 context.md"));
      if (delivery.from && noteById(delivery.from)) {
        const upstream = el("button", "btn mini", "查看来源笔记");
        upstream.onclick = () => emit("open-editor", delivery.from);
        card.append(upstream);
      }
    }
    for (const hop of run.hops || []) {
      if (hop.tools?.length) card.append(el("p", "muted", hop.tools.join(" → ")));
      card.append(el("pre", "", hop.error || hop.output));
    }
    if (run.stop_reason) card.append(el("p", "warn", run.stop_reason));
    host.append(card);
  }
  if (!host.children.length) host.append(el("p", "muted", "发送后可在这里查看执行记录。"));
}

export function initRelations() {
  byId("relation-target").onchange = () => { byId("relation-connect").disabled = !byId("relation-target").value; };
  byId("relation-connect").onclick = async () => {
    const body = { from: state.selectedNoteId, to: byId("relation-target").value, mode: "auto" };
    let result = await post("/api/edges", body);
    if (result.needs_cycle_confirm && confirm("此连接将形成自动流转环。确认创建？"))
      result = await post("/api/edges", { ...body, confirm_cycle: true });
    if (!result.ok) return toast(result.error, "error");
    await loadWorkbench();
    emit("activity", {});
  };
  byId("flow-stop").onclick = async () => {
    const result = await post("/api/flows/stop", { stopped: byId("flow-stop").dataset.stopped !== "true" });
    if (!result.ok) toast(result.error, "error");
    await refreshHistory();
  };
  on("workbench", renderRelations);
  on("note-selected", () => { renderRelations(); refreshHistory(); });
  on("activity", (update) => {
    const id = state.selectedNoteId;
    if (!update?.reset && update?.events && id && !update.events.some(row => row.note === id || row.notes?.includes(id))) return;
    if (historyTimer) return;
    historyTimer = setTimeout(() => { historyTimer = null; refreshHistory(); }, 90);
  });
  refreshHistory();
}

export function subscribeActivity(embed) {
  const bus = new BroadcastChannel("fusion-activity");
  bus.onmessage = e => emit("activity", e.data);
  if (embed) return;
  let after = -1;
  async function listen() {
    const update = await get("/api/activity?after=" + after);
    if (update.ok) {
      if (update.reset || update.seq !== after) {
        bus.postMessage(update);
        emit("activity", update);
      }
      after = update.seq;
    }
    setTimeout(listen, update.ok ? 0 : 3000);
  }
  listen();
}

