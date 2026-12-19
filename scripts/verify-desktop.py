"""Exercise a disposable desktop workspace and keep evidence for the same run."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from desktop_samples import monitor

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from vivian_agent.workbench.api import WorkbenchService


def seed(root, count, edges):
    service = WorkbenchService(root, note_limit=500)
    ids = []
    titles = ["用户访谈整理", "产品简报", "待确认问题", "范围说明", "研究摘录"]
    for i in range(count):
        title = titles[i] if i < len(titles) else f"工作笔记 {i + 1}"
        ids.append(service.create_note({"title": title})["note"]["meta"]["id"])
    service.patch_note(ids[0], {"task": "整理本周访谈中的三个问题，并将结果传给产品简报。"})
    pairs = [(0, 1)] + [(a, b) for a in range(count) for b in range(count) if a < b and (a,b) != (0,1)]
    for n, (a, b) in enumerate(pairs[:edges]):
        result = service.create_edge({"from":ids[a], "to":ids[b], "mode":"auto" if n == 0 else "manual"})
        if not result["ok"]:
            raise RuntimeError(result)
    return service, ids


def verify_sqlite_restart(service, workspace, out, ids, expected_edges):
    from vivian_agent.infrastructure.recovery import HISTORY, restore
    service.turns.shutdown()
    snapshots = (service.root / HISTORY).glob("startup-*.zip")
    archive = max(snapshots, key=lambda path: path.stat().st_mtime_ns)
    restored = WorkbenchService(restore(archive, out / "restore-check"), note_limit=500)
    if not restored.flows.list_runs() or restored.notes.read(ids[1]) != service.notes.read(ids[1]):
        raise RuntimeError("desktop close checkpoint incomplete")
    restored.turns.shutdown()
    service = WorkbenchService(workspace, note_limit=500)
    if (service.root / "edges.json").exists() or len(service.edges.list()) != expected_edges:
        raise RuntimeError("unexpected SQLite workspace after restart")
    return service


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--exe", type=Path)
    parser.add_argument("--sqlite", action="store_true", help="Open an isolated migrated workbench")
    parser.add_argument("--windows", type=int, default=5)
    parser.add_argument("--notes", type=int, default=5)
    parser.add_argument("--edges", type=int, default=5)
    parser.add_argument("--seconds", type=int, default=18)
    parser.add_argument("--exercise", action="store_true")
    parser.add_argument("--compat", action="store_true")
    parser.add_argument("--flow-view", action="store_true")
    parser.add_argument("--foreground-sample", action="store_true")
    parser.add_argument("--demo-adapter", action="store_true", help="Exercise a trusted offline Python adapter from source")
    args = parser.parse_args()
    if args.demo_adapter and args.exe:
        parser.error("--demo-adapter requires the source entry point")
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    workspace = out / "workspace"
    service, ids = seed(out / "legacy" if args.sqlite else workspace, args.notes, args.edges)
    if args.sqlite:
        from vivian_agent.infrastructure.migration import convert
        service.turns.shutdown()
        convert(out / "legacy", workspace)
        service = WorkbenchService(workspace, note_limit=500)
    if args.foreground_sample:
        service.patch_note(ids[0], {"visibility": "pinned"})
    script = write_chat_probe(out, args, ids)
    env = prepare_environment(out, args, ids, script)
    argv, started = prepare_command(args, ids, script, out)
    process = subprocess.Popen(argv + ["--workspace", str(workspace), "--host-port", "9"], cwd=ROOT, env=env)
    try:
        monitor(process, out, ids[:args.windows], args.seconds, args.exercise)
    except BaseException:
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
        raise
    if args.sqlite:
        service = verify_sqlite_restart(service, workspace, out, ids, args.edges)
    runs = service.flows.list_runs()
    result = {"sqlite":args.sqlite, "exit":process.returncode, "elapsed_s":time.perf_counter()-started,
              "notes":args.notes,"edges":args.edges,"windows":args.windows,
              "captures":len(list(out.glob("note-*.png"))),"runs":len(runs),
              "runners":sorted({row["runner"] for row in runs}),
              "delivered":"上游 用户访谈整理 的输出" in service.notes.read(ids[1])["tabs"]["context"]}
    (out/"result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(result)
    expected_runner = "adapter-probe" if args.demo_adapter else "stub"
    if (process.returncode or not result["delivered"] or result["captures"] != args.windows
            or result["runners"] != [expected_runner]):
        raise SystemExit(1)



def write_chat_probe(out, args, ids):
    """设置隔离会话并显式开启下游。"""
    script = out / "exercise.js"
    script.write_text("""
(async () => {
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  const id = NOTE_ID;
  const probe = new BroadcastChannel("vivian-desktop-probe");
  let downstreamReady = !WAIT_TARGET;
  probe.onmessage = ({ data }) => { if (data === "downstream-ready") downstreamReady = true; };
  const embedded = new URLSearchParams(location.search).has("embed");
  for (let i=0;i<140 && !document.querySelector("#tree-list .tree-row");i++) {
    if (document.getElementById("editor-id").textContent === id) break;
    await sleep(100);
  }
  if (!embedded && document.getElementById("editor-id").textContent !== id) window.__VA.openNote(id);
  for (let i=0;i<140 && document.getElementById("editor-id").textContent !== id;i++) await sleep(100);
  const text = document.getElementById("editor-id").textContent;
  if (text !== id) throw Error("editor did not load");
  console.log("DESKTOP_PROBE editor_ms=" + performance.now());
  const editorMark = performance.getEntriesByName("fusion-first-editor")[0];
  if (editorMark) console.log("FIRST_EDITABLE_EPOCH_MS " + (performance.timeOrigin + editorMark.startTime));
  if (SEND_DELAY) await sleep(SEND_DELAY);
  for (let i=0;i<100 && !downstreamReady;i++) await sleep(100);
  probe.postMessage("send-ready");
  probe.close();
  if (!downstreamReady) throw Error("downstream note was not ready");
  window.switchTab("chat");
  document.getElementById("chat-input").value = "请生成本地演练摘要";
  const runner = document.getElementById("chat-runner");
  runner.value = RUNNER;
  runner.dispatchEvent(new Event("change"));
  document.getElementById("chat-auto").checked = true;
  if (runner.value !== RUNNER) throw Error("runner missing from the selector");
  if (RUNNER === "adapter-probe") window.confirm = () => true;
  const start = performance.now();
  document.getElementById("chat-send").click();
  requestAnimationFrame(() => {
    const sent = document.getElementById("chat-messages").textContent.includes("请生成本地演练摘要");
    if (sent) console.log("SEND_FEEDBACK_MS " + (performance.now()-start));
  });
})();
""".replace("NOTE_ID", json.dumps(ids[0])).replace("SEND_DELAY", "5000" if args.foreground_sample else "0")
       .replace("WAIT_TARGET", "true" if args.windows >= 2 else "false")
       .replace("RUNNER", '"adapter-probe"' if args.demo_adapter else '"stub"'),
    encoding="utf-8")
    return script


def prepare_environment(out, args, ids, script):
    """给测试程序注入探针目录。"""
    env = dict(os.environ, M11_PROBE_NOTE_IDS=",".join(ids[:args.windows]), M11_PROBE_STAGGER_MS="110",
               M9_AUTO_CLOSE_MS=str(args.seconds * 1000), M9_CAPTURE_TIMES=str((args.seconds-3)*1000),
               M9_CAPTURE_DIR=str(out), M9_JS_AFTER_LOAD=str(script), PYTHONUTF8="1")
    frame_script = out / "frame-sample.js"
    frame_script.write_text("""
if (new URLSearchParams(location.search).get("id") === ID) {
  const samples = [];
  let previous = null;
  function tick(t) {
    if (previous !== null) samples.push(t - previous);
    previous = t;
    if (samples.length === 60) {
      console.log("FRAME_INTERVALS " + JSON.stringify(samples.splice(0)));
    }
    requestAnimationFrame(tick);
  }
  requestAnimationFrame(tick);
}
""".replace("=== ID", "=== " + json.dumps(ids[0])), encoding="utf-8")
    if args.foreground_sample:
        chat_probe = script.read_text(encoding="utf-8")
        with frame_script.open("a", encoding="utf-8") as file:
            file.write(f"\nif (new URLSearchParams(location.search).get('id') === {json.dumps(ids[0])}) {{\n{chat_probe}\n}}\n")
        script.write_text("", encoding="utf-8")
    append_observer(frame_script, ids)
    env["M9_NOTE_JS_AFTER_LOAD"] = str(frame_script)
    if args.flow_view:
        with script.open("a", encoding="utf-8") as file:
            file.write("""
setTimeout(() => {
  document.querySelector('button[data-view="flow"]').click();
  setTimeout(() => {
    const nodes = document.querySelectorAll("#flow-stage .flow-node");
    console.log("FLOW_MAP nodes=" + nodes.length);
  }, 200);
}, 8000);
""")
    return env


def append_observer(frame_script, ids):
    """记录下游变化到实际渲染的间隔。"""
    with frame_script.open("a", encoding="utf-8") as file:
        file.write("""
if (new URLSearchParams(location.search).get("id") === TARGET) {
  const starts = new Map();
  const probe = new BroadcastChannel("vivian-desktop-probe");
  const ready = setInterval(() => {
    if (window.switchTab && document.getElementById("editor-id").textContent === TARGET) {
      if (!document.querySelector('[data-tab="chat"].on')) window.switchTab("chat");
      probe.postMessage("downstream-ready");
    }
  }, 250);
  probe.onmessage = ({data}) => { if (data === "send-ready") { clearInterval(ready); probe.close(); } };
  function checkVisibility() {
    const body = document.getElementById("chat-messages")?.textContent || "";
    for (const [id, sent] of starts) if (body.includes(id) && body.includes("context.md")) {
      starts.delete(id);
      console.log("DOWNSTREAM_DOM_MS " + (Date.now() - sent));
      requestAnimationFrame(() => console.log("DOWNSTREAM_VISIBLE_MS " + (Date.now() - sent)));
    }
  }
  const activity = new BroadcastChannel("fusion-activity");
  activity.onmessage = event => {
    for (const row of event.data.events || [])
      if (row.kind === "context.saved" && row.note === TARGET) starts.set(row.run, row.published_ms);
    checkVisibility();
  };
  const observer = new MutationObserver(checkVisibility);
  observer.observe(document.body, { childList: true, subtree: true });
}
""".replace("TARGET", json.dumps(ids[1])))


def prepare_command(args, ids, script, out):
    """区分源码入口和免安装入口。"""
    argv = [str(args.exe.resolve())] if args.exe else [sys.executable, "-m", "native_app.commercial"]
    if args.demo_adapter:
        argv = [sys.executable, "-c", """
from native_app.commercial import run
class ProbeAdapter:
    label = "本地验证助手"
    def run_turn(self, request):
        return {"ok": True, "text": "来自本地验证助手的输出", "usage": {}}
raise SystemExit(run(adapters={"adapter-probe": ProbeAdapter()}))
"""]
    started = time.perf_counter()
    if args.exercise and args.seconds >= 120:
        with script.open("a", encoding="utf-8") as file:
            file.write("""
setInterval(async () => {
  const id = LAST_ID;
  window.__VA.openNote(id);
  for (let i=0;i<50 && document.getElementById("editor-id").textContent !== id;i++)
    await new Promise(r => setTimeout(r, 100));
  if(document.getElementById("editor-id").textContent !== id) return;
  window.switchTab("task");
  const editor = document.getElementById("md-editor");
  editor.value = "会话恢复验证 " + Date.now();
  editor.dispatchEvent(new Event("input"));
  document.getElementById("open-floating").click();
}, 15000);
""".replace("LAST_ID", json.dumps(ids[args.windows-1])))
    if args.compat:
        argv.append("--compat")
    (out / "launched-ms.txt").write_text(str(time.time_ns() // 1_000_000))
    return argv, started


if __name__ == "__main__":
    main()

