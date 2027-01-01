import { get, post, toast } from "./api.js";
import { emit, on, state } from "./store.js";
let edgeVisible = true;
let edgeVisibilityTimer = null;
export async function refreshEdgeVisibility() {
  /** 从 GET /api/ui/edge-visibility 同步按钮状态（2s 轮询；失败保持原状）。 */
  const data = await get("/api/ui/edge-visibility");
  if (!data || !data.ok) return;
  edgeVisible = Boolean(data.visible);
  updateEdgeButton();
}

function updateEdgeButton() {
  const button = document.getElementById("btn-edge-visibility");
  if (!button) return;
  emit("edge-visibility", edgeVisible);
  button.textContent = edgeVisible ? "隐藏连线" : "显示连线";
  button.title = edgeVisible
    ? "点击隐藏所有连线（状态持久化到 .fusion-workbench/ui-state.json）"
    : "点击显示所有连线（状态持久化到 .fusion-workbench/ui-state.json）";
}

export async function toggleEdgeVisibility() {
  /** 点击开关：POST 新状态；控制器会在 2s 内轮询到并 show/hide 所有线窗。 */
  const next = !edgeVisible;
  const data = await post("/api/ui/edge-visibility", { visible: next });
  if (!data || !data.ok) return toast("切换连线失败：" + ((data && data.error) || ""), "error");
  edgeVisible = Boolean(data.visible);
  updateEdgeButton();
  toast(edgeVisible ? "已显示连线" : "已隐藏连线（重启应用后仍保持）");
}

export function startEdgeVisibilityPoll() {
  if (edgeVisibilityTimer) return;
  function sync(){
    if(state.view==="flow" && !state.diagramSuspended && !document.hidden)refreshEdgeVisibility();
  }
  on("view-changed",sync);
  document.addEventListener("visibilitychange",sync);
  edgeVisibilityTimer = setInterval(sync, 2000);
}

