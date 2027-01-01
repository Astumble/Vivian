/**
 * api.js：最小 HTTP 客户端 + DOM/格式化小工具（零依赖、零 CDN）。
 *
 * 四态约定：api() 把网络错误包装成 {ok:false,error}，调用方统一渲染错误态，
 * 不允许出现"点一下就白屏"。
 */

import {resourceURL} from "./resource-paths.js";

// A document can only address the store its host opened. Never retry on the root.
export const diagramKey=new URLSearchParams(location.search).get("diagram");
export async function api(path, opts = {}) {
  const options = { headers: { "content-type": "application/json" }, ...opts };
  if(diagramKey!==null)options.headers={...options.headers,"X-Vivian-Diagram":diagramKey};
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

let dismissNotice;
export function toast(message, kind = "info", ms = 4200) {
  dismissNotice?.();
  const box = document.getElementById("toast");
  if (!box) return;
  // 模态框外的内容不可交互。让提示跟随当前对话框，关闭后放回主文档。
  const active=document.activeElement;
  const modal=active?.closest("dialog:modal") || [...document.querySelectorAll("dialog:modal")].at(-1);
  if(modal)modal.append(box);
  const dismiss=el("button","notice-close");
  dismiss.type="button";
  dismiss.setAttribute("aria-label","关闭提示");
  const body=el("span","notice-text",message);
  box.replaceChildren(body,dismiss);
  box.className="toast on "+(["error","ok","warn"].includes(kind)?kind:"info");
  box.setAttribute("aria-atomic","true");
  if(box.showPopover){
    box.popover="manual";
    box.showPopover();
  }
  if(body.scrollHeight>body.clientHeight+1)body.tabIndex=0;
  let timer,over=false;
  function schedule(){
    clearTimeout(timer);
    if(!over&&!box.contains(document.activeElement))timer=setTimeout(close,ms);
  }
  function close(){
    const restore=box.contains(document.activeElement);
    clearTimeout(timer);
    modal?.removeEventListener("close",close);
    box.onpointerenter=box.onpointerleave=box.onfocusin=box.onfocusout=null;
    if(box.isConnected && box.popover==="manual" && box.matches(":popover-open"))box.hidePopover();
    box.className="toast";
    box.replaceChildren();
    if(modal)document.body.append(box);
    dismissNotice=null;
    if(restore&&active?.isConnected)active.focus({preventScroll:true});
  }
  dismissNotice=close;
  dismiss.onclick=event=>{event.stopPropagation();close();};
  box.onpointerenter=()=>{over=true;schedule();};
  box.onpointerleave=()=>{over=false;schedule();};
  box.onfocusin=()=>clearTimeout(timer);
  box.onfocusout=event=>{if(!box.contains(event.relatedTarget)&&!over)timer=setTimeout(close,ms);};
  modal?.addEventListener("close",close);
  schedule();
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
