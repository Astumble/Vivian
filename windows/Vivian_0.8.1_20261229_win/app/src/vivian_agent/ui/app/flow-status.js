// Latest run of this note, preserving completed hops when a later one fails.
export function nodeOutcome(id, runs, active = false) {
  const run = runs.find(row => row.chain?.includes(id));
  if (active) return {status: "running", text: "执行中"};
  if (!run) return {status: "", text: "待执行"};
  const hops = run.hops || [];
  const index = run.chain.lastIndexOf(id);
  const hop = hops.findLast(item => item.note_id === id);
  if (hop) {
    if (!hop.ok) return {status: "error", text: "失败", reason: hop.error || run.stop_reason};
    return {status: "ok", text: "已完成"};
  }
  if (hops.some(item => !item.ok)) {
    return {status: "blocked", text: "上游失败 · 未执行", reason: run.stop_reason};
  }
  if (index > hops.length) {
    return run.status === "running" ? {status:"", text:"等待上游"}
      : {status:"blocked", text:"未执行", reason:run.stop_reason};
  }
  const text = {running:"执行中", ok:"已完成", stopped:"已停止", denied:"未授权", error:"失败"};
  return {status: run.status, text: text[run.status] || "已中断", reason: run.stop_reason};
}
