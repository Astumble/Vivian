import {el, toast} from "./api.js";
import {startTurn, turn, cancel, approve, eventURL, latestTurn} from "./api-v1.js";

import {native} from "./desktop-icons.js";

const problems = {
  DEEPSEEK_KEY_MISSING: "尚未设置 DeepSeek 密钥。请设置后再发送。",
  DEEPSEEK_KEY_FORMAT: "已保存的 DeepSeek 密钥格式异常。请重新粘贴完整密钥，本轮未发送。",
  DEEPSEEK_KEY_UNREADABLE: "当前 Windows 账户无法读取已保存的密钥。请重新设置，本轮未发送。",
  DEEPSEEK_AUTH: "DeepSeek 认证失败（401）。请重新验证密钥。",
  DEEPSEEK_BALANCE: "DeepSeek 返回余额不足（402）。请检查 API 账户余额。",
  DEEPSEEK_FORBIDDEN: "DeepSeek 拒绝访问（403）。请核对 API 权限。",
  DEEPSEEK_LIMIT: "DeepSeek 请求过于频繁（429）。请稍后重试。",
  DEEPSEEK_REQUEST: "DeepSeek 未接受此次请求。请检查模型和请求参数。",
  DEEPSEEK_SERVICE: "DeepSeek 服务暂时不可用，请稍后重试。",
  DEEPSEEK_CONNECTION: "连接 DeepSeek 失败。请检查网络连接。"
};

export function taskProblem(code) {
  return Object.hasOwn(problems,code) ? problems[code] : "本轮未完成。请在「轨迹」中查看执行记录。";
}

export function configureDeepSeek() {
  const query=new URLSearchParams(location.search);
  if ((!query.has("shell") && !query.has("embed")) || !native("deepseek-key")) {
    toast("请在程序目录运行 Configure-Keys.cmd。","warn");
  }
}

const sessions = new Map();
const terminal = new Set(["completed", "failed", "cancelled", "interrupted"]);
const status = {running:"执行中", waiting:"等待审批", cancelled:"已取消，已执行的操作仍会保留",
  failed:"任务失败", interrupted:"任务中断", completed:"已完成"};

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

export function drawTask(host, noteId, approvalOnly=false) {
  const task = sessions.get(noteId);
  if (!task || (approvalOnly && !task.row.pending)) return;
  const {row, agent} = task;
  const panel = el("div", "chat-msg agent");
  panel.append(el("div", "muted", agent.label + " · " + (task.retrying ? "重新连接中…" : status[row.status] || "启动中")));
  if (!approvalOnly) panel.append(el("pre", null, row.text));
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
    if (row.status === "failed" && agent.id === "vivian") {
      return {ok:false, code:row.error_code, error:taskProblem(row.error_code)};
    }
    const result = row.status === "completed" ? row.text : [row.text,status[row.status]].filter(Boolean).join("\n");
    return {ok:true, run:{id:row.turn_id}, memory:row.memory, model:agent.label, provider:"任务", turn:{text:result}};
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
        if (event.type === "AgentError") row.error_code = event.data.code;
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
