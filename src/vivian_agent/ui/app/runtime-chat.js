import {el, toast} from "./api.js";
import {startTurn, turn, cancel, approve, eventURL, latestTurn} from "./api-v1.js";

const sessions = new Map();
const terminal = new Set(["completed", "failed", "cancelled", "interrupted"]);
const status = {running:"执行中", waiting:"等待审批", cancelled:"已取消，已执行的操作仍会保留",
  failed:"任务失败", interrupted:"任务中断", completed:"已完成"};

export function confirmTask(agent, note) {
  const dialog = el("dialog", "minimal-consent");
  dialog.id = "task-consent";
  dialog.setAttribute("aria-label", "确认执行单回合");
  const stream = agent.transport === "chat-completions";
  const actions = el("div", "row end");
  const back = el("button", "btn", "取消");
  const send = el("button", "btn primary", "确认发送");
  actions.append(back, send);
  dialog.append(el("h2", "", agent.label), el("p", "", "仅执行「" + note.title + "」本轮，不自动流转。"),
    el("p", "", stream ? "将笔记编号、标题、任务、上下文和本次消息发送至上方模型服务，可能产生费用。"
      : "离线模式在本机运行。模型模式会发送任务、上下文、消息及工具结果，可能产生费用。"),
    el("p", "", stream ? "本次不使用工具。取消会断开连接，服务商仍可能继续处理或计费。"
      : "本地工具范围 · " + (note.agent_area ? "agent_workspaces/" + note.agent_area : "agent_workspace")),
    actions);
  document.body.append(dialog);
  return new Promise(resolve => {
    back.onclick = () => dialog.close("cancel");
    send.onclick = () => dialog.close("send");
    dialog.onclose = () => { dialog.remove(); resolve(dialog.returnValue === "send"); };
    dialog.showModal();
    back.focus();
  });
}

function action(label, send) {
  const button = el("button", "btn", label);
  button.type = "button";
  button.onclick = async () => {
    button.disabled = true;
    const reply = await send();
    if (!reply.ok) {
      toast(reply.error?.message || "操作失败，请检查连接", "error");
      button.disabled = false;
    }
  };
  return button;
}

export function drawTask(host, noteId) {
  const task = sessions.get(noteId);
  if (!task) return;
  const {row, agent} = task;
  const panel = el("div", "chat-msg agent");
  panel.append(el("div", "muted", agent.label + " · " + (task.retrying ? "重新连接中…" : status[row.status] || "启动中")));
  panel.append(el("pre", null, row.text));
  const call = row.pending;
  if (call) {
    panel.append(el("pre", null, call.description));
    for (const [label, decision] of [["仅允许本次","allow"],["拒绝","deny"]]) {
      panel.append(action(label, () => approve(call.tool_call_id, {turn_id: row.turn_id, decision})));
    }
  }
  if (agent.cancel && row.turn_id) panel.append(action("取消任务", () => cancel(row.turn_id)));
  host.append(panel);
}

export async function runTask(agent, noteId, prompt, render) {
  const request = {agent:agent.id, note_id:noteId, prompt, confirm:true, idempotency_key:crypto.randomUUID()};
  const task = {agent, row:{text:""}};
  sessions.set(noteId, task);
  const refresh = () => render(noteId);
  refresh();
  try {
    let reply = await startTurn(request);
    // 首次响应丢失时仅尝试找回任务，不重新发送提示词。
    if (reply.offline) {
      const found = await latestTurn({note_id: noteId, idempotency_key: request.idempotency_key});
      const saved = found.ok && found.data.turn;
      if (saved && saved.agent === agent.id && saved.note_id === noteId) reply = {ok:true, data:saved};
    }
    if (!reply.ok) return {ok:false, error:reply.error?.message || reply.error};
    task.row = reply.data;
    await watch(task, refresh);
    const {row} = task;
    const result = row.status === "completed" ? row.text : [row.text,status[row.status]].filter(Boolean).join("\n");
    return {ok:true, model:agent.label, provider:"任务", turn:{text:result}};
  } finally {
    sessions.delete(noteId);
  }
}

const checking = new Set();
const notified = new Set();

export async function resumeTask(noteId, agents, running, refresh) {
  if (running.has(noteId) || checking.has(noteId) || sessions.has(noteId)) return;
  checking.add(noteId);
  try {
    const reply = await latestTurn({note_id: noteId});
    const row = reply.ok && reply.data.turn;
    if (!row || row.note_id !== noteId || running.has(noteId) || sessions.has(noteId)) return;
    if (terminal.has(row.status)) {
      if (row.status === "interrupted" && !notified.has(row.turn_id)) {
        notified.add(row.turn_id);
        toast("上次任务已中断，旧审批已失效。请先核对已执行的操作。", "warn");
      }
      return;
    }
    const agent = agents?.find(a => a.id === row.agent) || {label: row.agent, cancel: false};
    const task = {row, agent};
    sessions.set(noteId, task);
    running.add(noteId);
    try {
      await watch(task, refresh);
      return task.row;
    } finally {
      sessions.delete(noteId);
      running.delete(noteId);
      refresh();
    }
  } finally {
    checking.delete(noteId);
  }
}

function watch(task, refresh) {
  return new Promise(resolve => {
    let delay = 2000;
    function retry() {
      task.retrying = true;
      refresh();
      setTimeout(async () => {
        const response = await turn(task.row.turn_id);
        if (!response.ok) {
          if (response.error?.code === "NOT_FOUND") {
            task.row.status = "interrupted";
            return resolve();
          }
          return retry();
        }
        task.row = response.data;
        connect();
      }, delay);
      delay = Math.min(30000, delay * 2);
    }
    function connect() {
      const row = task.row;
      if (terminal.has(row.status)) return resolve();
      const source = new EventSource(eventURL(row.cursor));
      const reconnect = () => {
        source.onmessage = source.onerror = null;
        source.close();
        retry();
      };
      source.onopen = () => { task.retrying = false; delay = 2000; refresh(); };
      source.onerror = reconnect;
      source.onmessage = ({data}) => {
        let event;
        try { event = JSON.parse(data); } catch { return reconnect(); }
        if (event.turn_id !== row.turn_id || event.seq <= row.seq) return;
        if (event.seq !== row.seq + 1) return reconnect();
        row.seq = event.seq;
        row.status = "running";
        if (event.type === "TextDelta") row.text += event.data.text;
        if (event.type === "ApprovalRequested") {
          row.pending = event.data;
          row.status = "waiting";
        }
        if (event.type === "ToolResult") row.pending = null;
        if (event.type === "TurnFinished") {
          source.onmessage = source.onerror = null;
          source.close();
          row.pending = null;
          row.status = event.data.reason;
          return resolve();
        }
        refresh();
      };
      refresh();
    }
    connect();
  });
}
