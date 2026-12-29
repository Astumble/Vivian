"""Drive the real Qt WebEngine controls against a private loopback-only fixture."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "harness/python/sdk/tests"), str(ROOT / "harness/python/sdk/src")]

from test_commands_runtime import _Completion, _ModelServer  # noqa: E402

PROBE = """
(async () => {
  const wait = async condition => {
    for (let n=0;n<150;n++) {
      if(condition()) return;
      await new Promise(resolve => setTimeout(resolve,100));
    }
    throw Error('timeout: '+String(condition));
  };
  const one = s => document.querySelector(s);
  await wait(()=>one('.new-chat'));
  const visible=s=>!!one(s)?.getClientRects().length;
  if(visible('#graph-toggle') || visible('#top') && visible('.flow-header'))
    throw Error('redundant canvas header');
  one('.open-hive').click();
  await wait(()=>one('#hive-dock[open]'));
  if(one('#hv-demo,#hv-next,#hv-run') || one('#hive-dock').innerText.includes('演练'))
    throw Error('hive rehearsal');
  one('#dock-close').click();
  one('.new-chat').click();
  await wait(()=>one('#chat-input')?.getClientRects().length);
  if(visible('#view-title') || !visible('#note-title') ||
     ['#editor-save','#editor-refresh','#btn-new','#btn-refresh','#btn-edge-visibility'].some(visible))
    throw Error('redundant editor header');
  one('#note-title').value='旅程草稿';
  one('#note-title').dispatchEvent(new Event('change'));
  await wait(()=>one('.note-tree-row.sel')?.innerText.includes('旅程草稿'));
  if(one('#chat-runner').value !== 'vivian') throw Error('wrong default');
  one('#chat-input').value='项目测试';
  const input=one('#chat-input');
  const enter=options=>input.dispatchEvent(new KeyboardEvent('keydown',
    {key:'Enter',code:'Enter',bubbles:true,cancelable:true,...options}));
  if(!enter({shiftKey:true}) || !enter({isComposing:true})) throw Error('unexpected send');
  if(enter({})) throw Error('Enter ignored');
  await wait(()=>one('#task-consent[open]') || !input.value || one('.chat-msg.agent'));
  if(one('#task-consent[open]')) throw Error('extra send confirmation');
  await wait(()=>document.body.innerText.includes('首字延迟约两秒'));
  // Streaming text is visible before the turn and its index are committed.
  await wait(()=>one('.reply-actions'));
  await wait(()=>one('#search-memory')?.getClientRects().length);
  one('#search-memory').click();
  one('.local-memory input').value='等多久开始冒字';
  one('.local-memory .primary').click();
  await wait(()=>!one('.local-memory .primary').disabled);
  console.info("SEARCH_PANEL",one('.local-memory').innerText);
  await wait(()=>one('.local-memory article')?.innerText.includes('首字延迟约两秒'));
  if(!one('.local-memory').innerText.includes('512')) throw Error('no BGE');
  one('.local-memory button').click();
  await wait(()=>!one('.local-memory'));
  const sources=()=>[...document.querySelectorAll('.reply-actions button')].find(b=>b.textContent==='记忆来源');
  await wait(()=>sources()?.getClientRects().length);
  sources().click();
  await wait(()=>one('.local-memory p'));
  console.info("SOURCES_PANEL",one('.local-memory').innerText);
  await wait(()=>one('.local-memory')?.innerText.includes('个片段向量'));
  console.info('VIVIAN_QT_HARNESS_OK');
})().catch(error=>console.error('VIVIAN_QT_FAIL',String(error)));
"""


BAD_KEY_PROBE = PROBE.split("  await wait(()=>document.body.innerText.includes")[0] + """
  await wait(()=>one('.chat-msg.agent')?.innerText.includes('尚未设置 DeepSeek'));
  await wait(()=>one('.configure-deepseek')?.getClientRects().length);
  if(one('#chat-input').value !== '项目测试') throw Error('draft missing');
  console.info('VIVIAN_QT_HARNESS_OK');
})().catch(error=>console.error('VIVIAN_QT_FAIL',String(error)));
"""


def check(missing=False, workspace=False, alignment=False):
    replies = [] if missing or workspace or alignment else [_Completion("首字延迟约两秒。")]
    with TemporaryDirectory() as folder, _ModelServer(replies) as model:
        base = Path(folder)
        root = base / "workspace"
        root.mkdir()
        js = base / "verify.js"
        probe = BAD_KEY_PROBE if missing else PROBE
        if alignment:
            probe = (PROBE.split("  one('.open-hive').click();")[0]
                     + "  const capture=" + json.dumps("--capture" in sys.argv) + ";\n"
                     + (ROOT / "qa/flow_alignment_probe.js").read_text("utf8")
                     + PROBE[PROBE.index("  console.info('VIVIAN_QT_HARNESS_OK');"):])
        elif workspace:
            (root / "资料").mkdir()
            (root / "资料" / "参考.py").write_text("print(123)", encoding="utf8")
            probe = (PROBE.split("  one('.new-chat').click();")[0]
                     + "  const capture=" + json.dumps("--capture" in sys.argv) + ";\n"
                     + (ROOT / "qa/workspace_probe.js").read_text("utf8")
                     + PROBE[PROBE.index("  console.info('VIVIAN_QT_HARNESS_OK');"):])
        js.write_text(probe, encoding="utf8")
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("M9_", "FUSION_", "VIVIAN_", "DEEPSEEK_"))}
        env.update(VIVIAN_HOME=str(base / "data"), VIVIAN_BASE_URL=model.url, VIVIAN_FLOW_WINDOW="1",
                   VIVIAN_API_KEY="" if missing else "keyless-offline", M9_JS_AFTER_LOAD=str(js),
                   M9_AUTO_CLOSE_MS="18000" if missing or alignment else "33000",
                   QT_QPA_PLATFORM="offscreen", QTWEBENGINE_CHROMIUM_FLAGS="--no-proxy-server --disable-gpu --single-process")
        if "--capture" in sys.argv:
            output = ROOT / "reports/frontend"
            env.update(M9_CAPTURE_DIR=str(output / "alignment" if alignment else output),
                       M9_CAPTURE_TIMES="6000,11000" if alignment else "3600,7500,12000")
        process = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(ROOT / "app/desktop.py"),
                                  "--offline-test", "--workspace", str(root)], cwd=ROOT, env=env,
                                 timeout=65, capture_output=True)
        logs = root / ".m11-tmp" / "js-console-main.log"
        messages = logs.read_text("utf8", errors="replace") if logs.exists() else ""
        if process.returncode or "VIVIAN_QT_HARNESS_OK" not in messages or "[error]" in messages:
            print(process.stderr.decode("utf8", "replace")[-1000:], messages[-1200:], file=sys.stderr)
            raise RuntimeError(f"Qt smoke failed (exit {process.returncode})")
        if alignment:
            assert not model.captured()
            print(json.dumps(dict(gui="Qt WebEngine", requests=0, alignment=True)))
            return
        if workspace:
            assert not model.captured()
            assert json.loads((root / "Vivian.flow.json").read_text("utf8"))["format"] == "Vivian.flow/1"
            print(json.dumps(dict(gui="Qt WebEngine", requests=0, workspace=True)))
            return
        if missing:
            assert not model.captured()
            print(json.dumps(dict(gui="Qt WebEngine", requests=0, missing_key=True, draft=True)))
            return
        body, = model.captured()
        assert "项目测试" in json.dumps(body, ensure_ascii=False)
        print(json.dumps(dict(gui="Qt WebEngine", default="vivian", requests=1, status="passed",
                              model=body["model"], transport="loopback", search="BGE", sources=True)))


def check_launcher():
    """Open two distinct project markers through the Windows launcher, without sending a turn."""
    with TemporaryDirectory() as folder:
        base = Path(folder)
        for name in ("春日手稿", "冬日手稿"):
            root = base / name
            (root / ".fusion-workbench").mkdir(parents=True)
            marker = root / "Vivian.flow.json"
            marker.write_text(json.dumps(dict(format="Vivian.flow/1", title=name)), encoding="utf8")
            js = base / "verify.js"
            js.write_text("""
                const current=document.querySelector('#flow-name');
                const image=document.querySelector('.brand img');
                if(location.hash==='#flow' && current.textContent.startsWith(%s)
                  && document.querySelector('#flow-viewport').getClientRects().length
                  && image.complete && image.naturalWidth===1254)
                  console.info('VIVIAN_PROJECT_OK');
                """ % json.dumps(name), encoding="utf8")
            env = {k: v for k, v in os.environ.items()
                   if not k.startswith(("M9_", "FUSION_", "VIVIAN_", "DEEPSEEK_"))}
            env.update(VIVIAN_HOME=str(base / "data"), VIVIAN_LIBRARY=str(base),
                       M9_JS_AFTER_LOAD=str(js), M9_AUTO_CLOSE_MS="5500", QT_QPA_PLATFORM="offscreen",
                       QTWEBENGINE_CHROMIUM_FLAGS="--no-proxy-server --disable-gpu --single-process")
            subprocess.run([str(ROOT / "Vivian.exe"), str(marker)], cwd=ROOT, env=env,
                           timeout=35, check=True, capture_output=True)
            messages = (root / ".m11-tmp/js-console-main.log").read_text("utf8")
            assert "VIVIAN_PROJECT_OK" in messages and "[error]" not in messages, messages[-500:]
        print(json.dumps(dict(launcher="Vivian.exe", projects=2, artwork=True)))


if __name__ == "__main__":
    if "--launcher" in sys.argv:
        check_launcher()
    else:
        check("--missing" in sys.argv, "--workspace" in sys.argv, "--alignment" in sys.argv)
