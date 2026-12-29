/**
 * api.js：最小 HTTP 客户端 + DOM/格式化小工具（零依赖、零 CDN）。
 *
 * 四态约定：api() 把网络错误包装成 {ok:false,error}，调用方统一渲染错误态，
 * 不允许出现"点一下就白屏"。
 */

import {resourceURL} from "./resource-paths.js";

export async function api(path, opts = {}) {
  const options = { headers: { "content-type": "application/json" }, ...opts };
  const target = resourceURL(options.method || "GET", path);
  let response;
  try {
    response = await fetch(target || path, options);
  } catch (error) {
    return { ok: false, error: "网络不可达：" + error.message, offline: true };
  }
  let data;
  try {
    data = await response.json();
  } catch (error) {
    return { ok: false, error: "非 JSON 响应（HTTP " + response.status + "）" };
  }
  // 只转换从旧调用点发出的请求。失败时绝不向原路径重发写操作。
  if (target) {
    if (response.ok && data?.ok === true && data.data) return { ...data.data, ok: true };
    const error = data?.error;
    return { ...error?.details, ok: false, code: error?.code,
      error: error?.message || (typeof error === "string" ? error : "请求失败（HTTP " + response.status + "）") };
  }
  if (!response.ok && data.ok !== false) data.ok = false;
  return data;
}

export const get = (path) => api(path);
export const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body || {}) });
export const patch = (path, body) => api(path, { method: "PATCH", body: JSON.stringify(body || {}) });
export const del = (path) => api(path, { method: "DELETE" });

export function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
}

export function clear(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
}

export function fmtTokens(value) {
  if (value == null) return "—";
  if (value >= 1000000) return (value / 1000000).toFixed(1) + "M";
  if (value >= 1000) return (value / 1000).toFixed(1) + "k";
  return String(value);
}

export function fmtUsd(value) {
  if (value == null) return "金额未知";
  if (value === 0) return "$0";
  return "$" + (value < 0.01 ? value.toFixed(5) : value.toFixed(4));
}

export function fmtTime(iso) {
  if (!iso) return "—";
  const date=new Date(iso);
  if(!Number.isNaN(date.getTime()) && /(?:Z|[+-]\d\d:\d\d)$/.test(iso)){
    const local=new Date(date.getTime()-date.getTimezoneOffset()*60000);
    return local.toISOString().replace("T"," ").slice(0,19);
  }
  return String(iso).replace("T"," ").slice(0,19);
}

let toastTimer = null;
export function toast(message, kind = "info", ms = 4200) {
  const box = document.getElementById("toast");
  if (!box) return;
  box.className = "toast on " + kind;
  box.textContent = message;
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { box.className = "toast"; }, ms);
}

export function stateBlock(kind, message, action) {
  const box = el("div", "empty" + (kind === "error" ? " err" : ""));
  const title = { loading: "加载中…", error: "出错了", offline: "服务离线", empty: "这里还是空的" }[kind] || "…";
  box.appendChild(el("b", null, title));
  box.appendChild(el("div", "muted", message));
  if (action) {
    const button = el("button", "btn", action.label);
    button.onclick = action.fn;
    box.appendChild(button);
  }
  return box;
}
