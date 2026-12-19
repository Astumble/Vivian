"""独立 SQLite 项目中的真实 Qt 页面刷新、恢复和拒绝审批演练。"""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

PROBE = """
(async () => {
  const wait = async test => {
    for(let i=0; i<85; i++) {
      const result = test();
      if(result) return result;
      await new Promise(r => setTimeout(r, 70));
    }
    throw Error("runtime probe timeout");
  };
  const id = NOTE_ID;
  await wait(() => window.__VA && document.querySelector("#tree-list .tree-row"));
  window.__VA.openNote(id);
  await wait(() => document.querySelector("#editor-id").textContent === id);
  window.switchTab("chat");
  const deny = () => [...document.querySelectorAll("#chat-messages button")].find(b=>b.textContent==="拒绝");
  if (SECOND_LOAD) {
    const button = await wait(deny);
    if (!document.querySelector("#chat-send").disabled) throw Error("task not restored");
    button.click();
    await wait(() => document.querySelector("#chat-messages").textContent.includes("已拒绝统计"));
    await wait(() => !document.querySelector("#chat-send").disabled);
    document.title = "FUSION-RESUMED";
    return;
  }
  const select = document.querySelector("#chat-runner");
  select.value = "fake";
  select.dispatchEvent(new Event("change"));
  if(select.value !== "fake") throw Error("offline runner unavailable");
  document.querySelector("#chat-input").value = "offline";
  document.querySelector("#chat-send").click();
  (await wait(() => document.querySelector("#task-consent button.primary"))).click();
  await wait(deny);
  location.reload();
})()
"""


def desktop(out, note):
    from native_app import commercial, diagnostics
    from PySide6.QtCore import QTimer
    checks = []

    def probe(view, _path):
        script = PROBE.replace("NOTE_ID", json.dumps(note))

        def after_reload(ok):
            if ok:
                checks.append("reload")
                view.page().runJavaScript(script.replace("SECOND_LOAD", "true"))

        view.loadFinished.connect(after_reload)
        view.titleChanged.connect(lambda title: checks.append("restored") if title == "FUSION-RESUMED" else None)
        QTimer.singleShot(50, lambda: view.page().runJavaScript(script.replace("SECOND_LOAD", "false")))

    diagnostics.run_js_file = probe
    os.environ.update(M9_JS_AFTER_LOAD="runtime-probe", M9_AUTO_CLOSE_MS="18000")
    sys.argv = [sys.argv[0], "--workspace", str(out / "workspace"), "--host-port", "9", "--compat"]
    code = commercial.run()
    if code or checks != ["reload", "restored"]:
        raise RuntimeError(f"runtime probe failed: {code}, {checks}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    out = parser.parse_args().output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    os.environ.update(RAVEN_HOME=str(out / "raven"), FUSION_WORKSPACE=str(out / "workspace"))
    from vivian_agent.workbench.api import WorkbenchService
    from vivian_agent.infrastructure.migration import convert
    old = WorkbenchService(out / "legacy")
    note = old.create_note({"title": "恢复验证"})["note"]["meta"]["id"]
    old.turns.shutdown()
    convert(old.workspace, out / "workspace")
    desktop(out, note)
    path = out / "workspace/.fusion-workbench/turns.sqlite3"
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        rows = [json.loads(row[0]) for row in db.execute("SELECT snapshot FROM turns")]
    decisions = [r["decision"] for row in rows for r in row["calls"] if r["type"] == "Approval"]
    if len(rows) != 1 or rows[0]["status"] != "completed" or decisions != ["deny"]:
        raise RuntimeError("unexpected task replay or approval")
    result = dict(turns=len(rows), decisions=decisions, status=rows[0]["status"], restored=True)
    (out / "result.json").write_text(json.dumps(result), "utf8")
    print(result)


if __name__ == "__main__":
    main()
