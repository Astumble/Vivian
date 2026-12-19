/**
 * store.js：前端唯一的内存状态 + 极简事件总线（只缓存"渲染用视图"，事实永远来自 API）。
 *
 * R3.3：这里不做第二真相 —— 状态只用于当前渲染，任何写操作后都重新从服务端取。
 */

import { get } from "./api.js";

export const state = {
  notes: [],
  edges: [],
  agents: null,
  zones: [],
  graph: null,
  limits: { notes: 30 },
  selectedNoteId: null,
  view: "notes",
  hostOnline: false,
  usage: null,
  flows: { runs: [], totals: { runs: 0, tokens: 0, usd: null }, state: { stopped: false } },
};

const listeners = new Map();

export function on(event, fn) {
  if (!listeners.has(event)) listeners.set(event, []);
  listeners.get(event).push(fn);
}

export function emit(event, payload) {
  (listeners.get(event) || []).forEach((fn) => {
    try { fn(payload); } catch (error) { console.error("listener failed", event, error); }
  });
}

export function noteById(id) {
  return state.notes.find((note) => note.id === id) || null;
}

export function zoneById(id) {
  return state.zones.find((zone) => zone.id === id) || null;
}

export function zoneCapability(id) {
  const zone = zoneById(id);
  return zone ? zone.capability : "readonly";
}

export async function loadWorkbench() {
  const data = await get("/api/notes");
  if (!data.ok) return data;
  state.notes = data.notes || [];
  state.zones = data.zones || [];
  state.edges = data.edges || [];
  state.agents = data.agents || null;
  state.limits = { notes: data.limit || 30 };
  emit("workbench", state);
  return data;
}

export async function loadFlows() {
  const data = await get("/api/flows");
  if (!data.ok) return data;
  state.flows = {
    runs: data.runs || [],
    totals: data.totals || state.flows.totals,
    state: data.state || { stopped: false },
    maxHops: data.max_hops || 8,
  };
  emit("flows", state.flows);
  return data;
}
