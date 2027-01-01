/**
 * status.js：底部状态栏（DSH 三段形态）+ 顶部宿主状态。
 *
 * 三段（等宽小字、低对比灰）：
 *   1) 轮次 · 步数 · tok/s     —— 宿主 /health 的 turns_served / last_turn
 *   2) 累计 token · 缓存命中率 —— RAVEN_HOME/telemetry 的真实 usage-*.jsonl 汇总
 *   3) 上下文占比              —— 最后一行输入 token / 模型上下文窗口
 * 每个数字都有真实来源；取不到就显示 "—"，不写假数。
 */

import { get, fmtTokens } from "./api.js";
import { state, emit } from "./store.js";


function fmt(value, suffix = "") {
  return value == null ? "—" : value + suffix;
}

export function renderStatus() {
  const usage = state.usage || {};
  const run = document.getElementById("sb-run");
  const token = document.getElementById("sb-token");
  const ctx = document.getElementById("sb-ctx");
  if (!run || !token || !ctx) return;
  run.textContent = "轮次 " + fmt(usage.turns) + " · 步数 " + fmt(usage.steps) + " · tok/s " + fmt(usage.tok_per_s);
  token.textContent = "累计 token " + fmtTokens(usage.cumulative_tokens) + " · 缓存命中率 " + fmt(usage.cache_hit_rate, "%");
  ctx.textContent = "上下文占比 " + fmt(usage.context_ratio, "%") + (usage.context_window ? "（窗口 " + fmtTokens(usage.context_window) + "）" : "");
  const host = document.getElementById("host-state");
  if (host) {
    const runner = document.getElementById("chat-runner")?.value;
    const footer = document.getElementById("statusbar");
    footer.toggleAttribute("data-populated",usage.turns!=null || usage.cumulative_tokens!=null);
    footer.title = "宿主运行统计";
    if (runner === 'vivian') {
      const recent = state.agentHistory;
      const last = recent?.id === state.selectedNoteId && recent.runs.find(
        item => item.runner === runner && item.kind === "note" && item.start === recent.id);
      const hop = last?.hops?.[0];
      footer.toggleAttribute("data-populated",!!hop || last?.status==="running");
      footer.title = "本笔记所选智能体的最近执行记录";
      run.textContent = last?.status === "running" ? "执行中…" :
        hop ? "最近执行 · " + (hop.ok ? "已完成" : "失败") : "等待发送";
      token.textContent = "工具调用 " + fmt(hop?.tools?.length);
      ctx.textContent = "总耗时 " + fmt(hop?.elapsed_ms, " ms");
      host.textContent = "DeepSeek Harness";
      host.className = "state";
      return;
    }
    host.textContent = state.hostOnline ? "宿主在线" : "宿主离线";
    host.className = "state" + (state.hostOnline ? "" : " offline");
  }
}

function setOnline(online) {
  if (state.hostOnline !== online) {
    state.hostOnline = online;
    emit("host", online);
  }
}

export function startStatus(intervalMs = 5000, hostOnly = false) {
  const bus = new BroadcastChannel("fusion-host-status");
  let lastSample = null;
  let receivedAt = -Infinity;
  let pending = false;
  async function tick() {
    if (pending || (hostOnly && performance.now() - receivedAt < intervalMs * 2)) return;
    pending = true;
    try {
      const started = performance.now();
      const usage = hostOnly ? null : get("/api/usage");
      const health = await get("/api/health");
      const online = Boolean(health.ok && health.host?.ok);
      if (!hostOnly) {
        lastSample = { online };
        bus.postMessage(lastSample);
        emit("health-sampled", health);
      }
      if (!hostOnly || receivedAt < started) setOnline(online);
      const data = await usage;
      if (data?.ok) state.usage = data;
      if (!hostOnly) renderStatus();
    } finally {
      pending = false;
    }
  }
  bus.onmessage = ({ data }) => {
    if (hostOnly && typeof data?.online === "boolean") {
      receivedAt = performance.now();
      setOnline(data.online);
    } else if (!hostOnly && data === "request" && lastSample) {
      bus.postMessage(lastSample);
    }
  };
  if (hostOnly) {
    bus.postMessage("request");
    setTimeout(tick, 1500);
  } else {
    tick();
  }
  setInterval(tick, intervalMs);
}
