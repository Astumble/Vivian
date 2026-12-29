"""Open the local review in the project's Qt runtime. No network; the page stays muted."""

import json
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify import AREA
from PySide6.QtCore import QEvent, QSize, Qt, QUrl
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication


def check(timing=False):
    run = Path(tempfile.mkdtemp(prefix="review-", dir=AREA))
    app = QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)
    profile = QWebEngineProfile(app)
    view = QWebEngineView()
    view.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    page = QWebEnginePage(profile, view)
    page.setAudioMuted(True)
    page.settings().setAttribute(
        QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False
    )
    view.setPage(page)
    state = []
    page.loadFinished.connect(lambda ok: state.append(ok))

    def wait(condition, timeout=10):
        limit = time.monotonic() + timeout
        while time.monotonic() < limit:
            app.processEvents()
            if condition():
                return
            time.sleep(0.01)
        raise TimeoutError("Qt 页面检查超时")

    def js(program):
        reply = []
        page.runJavaScript(program, 0, reply.append)
        wait(lambda: len(reply) > 0)
        return reply[0]

    def output(label):
        wait(lambda: js("document.readyState") == "complete")
        start = time.monotonic()
        wait(lambda: time.monotonic() - start > 0.4)
        result = json.loads(
            js("""JSON.stringify({
            width:document.documentElement.clientWidth, total:document.documentElement.scrollWidth,
            audio:document.querySelectorAll('audio').length,
            links:[...document.links].every(l=>l.protocol==='file:'),
            loaded:[...document.querySelectorAll('audio')].filter(a=>a.readyState>0&&a.duration>0).length,
            autoplay:[...document.querySelectorAll('audio')].some(a=>a.autoplay)
        })""")
        )
        assert result["width"] == result["total"] and result["audio"] == 12 and result["links"], (
            result
        )
        assert not result["autoplay"] and result["loaded"] == 12, result
        assert view.grab().save(str(run / (label + ".png")))
        return result

    def chart(label):
        start = time.monotonic()
        wait(lambda: time.monotonic() - start > 0.5)
        verified = js("""JSON.stringify((()=>{
          const tabs=[...document.querySelectorAll("#tabs button")];
          const sel=id=>document.getElementById(id);
          let traces=0,names=[],fault=false,ok=true;
          const check=()=>document.querySelectorAll("#chart path").length===2
            &&document.querySelectorAll("#chart circle").length>11
            &&sel("trace").href.startsWith("file:")&&sel("readout").textContent.length>0;
          for(const button of tabs) {
            button.click();
            names.push(button.textContent);
            if(button.textContent==="修复前")
              fault=sel("readout").textContent.includes("332")&&sel("note").textContent.includes("112");
            const range=sel("range");
            for(let j=0;j<=Number(range.max);j++){
              range.value=j;range.dispatchEvent(new Event("input"));
              ok=ok&&check()&&sel("case").selectedIndex===j;
              traces++;
            }
            sel("prev").click();ok=ok&&Number(range.value)===Number(range.max)-1;
            sel("next").click();ok=ok&&Number(range.value)===Number(range.max);
            sel("case").selectedIndex=0;sel("case").dispatchEvent(new Event("change"));
            ok=ok&&Number(range.value)===0&&[...document.links].every(l=>l.protocol==="file:");
            sel("worst").click();ok=ok&&check();
          }
          tabs[0].click();window.scrollTo(0,0);
          return {names,traces,ok,fault,width:document.documentElement.clientWidth,
            total:document.documentElement.scrollWidth,silent:!document.querySelector("audio,video")};
        })())""")
        result = json.loads(verified)
        assert len(result["names"]) >= 3 and result["traces"] >= 104, result
        assert result["ok"] and result["fault"] and result["silent"], result
        assert result["total"] <= result["width"] + 1, result
        start = time.monotonic()
        wait(lambda: time.monotonic() - start > 0.5)
        assert (
            view.grab()
            .scaledToWidth(920 if label == "wide" else 405)
            .save(str(run / (label + ".png")))
        )
        return result

    try:
        view.resize(QSize(1130, 860))
        view.show()
        view.load(QUrl.fromLocalFile(str(AREA / ("同步复验.html" if timing else "验收试听.html"))))
        wait(lambda: bool(state))
        assert state[-1]
        if not timing:
            js(
                """document.querySelectorAll('audio').forEach(a=>{a.muted=true;a.preload='metadata';a.load()});true"""
            )
            wait(
                lambda: js(
                    "[...document.querySelectorAll('audio')].every(a=>a.readyState>0&&Number.isFinite(a.duration))"
                )
            )
        inspect = chart if timing else output
        report = dict(wide=inspect("wide"))
        view.resize(QSize(405, 780))
        report["narrow"] = inspect("narrow")
        assert report["narrow"]["width"] < 500
        report["muted"] = page.isAudioMuted()
        (run / "validation.json").write_text(json.dumps(report, indent=2), encoding="utf8")
        print(run.name, report)
    finally:
        view.close()
        view.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        profile.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


if __name__ == "__main__":
    check("--timing" in sys.argv)
