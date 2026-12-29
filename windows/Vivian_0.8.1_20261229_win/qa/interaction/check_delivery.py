"""Verify documentation links, local audio references and the static acceptance page."""

import json
import os
from pathlib import Path
import re
import sys
import wave
from html.parser import HTMLParser

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "reports/interaction"
SKILL = ROOT / ".agents/skills/verify-vivian-interaction"
checks = []


def linked(root, path):
    if path.startswith("#"):
        return
    p = (root / path.split("#")[0]).resolve()
    assert p.is_relative_to(ROOT) and p.is_file(), str(p)
    checks.append(p.relative_to(ROOT).as_posix())
    if p.suffix == ".wav":
        with wave.open(str(p)) as sound:
            assert sound.getnframes() > 0 and sound.getsampwidth() == 2


class Page(HTMLParser):
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "audio":
            assert "autoplay" not in a and a.get("preload") == "none"
        for field in ("href", "src"):
            if field in a:
                linked(BASE, a[field])


for p in [*BASE.glob("*.md"), *SKILL.rglob("*.md")]:
    for m in re.finditer(r"\[[^\]]+\]\(([^)]+)\)", p.read_text(encoding="utf8")):
        linked(p.parent, m.group(1))

page = Page()
text = (BASE / "index.html").read_text(encoding="utf8")
page.feed(text)
assert "{{" not in text and text.count('class="check"') == 12 and text.count("<audio ") == 2
print("checked", len(checks), "links", flush=True)

if "--render" in sys.argv:
    from PySide6.QtWidgets import QApplication
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWebEngineCore import QWebEngineSettings
    from PySide6.QtCore import QTimer, QUrl

    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (
        "--disable-gpu --no-proxy-server --disable-background-timer-throttling --disable-renderer-backgrounding"
    )
    app = QApplication([])
    window = QWebEngineView()
    window.page().setAudioMuted(True)
    window.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
    window.resize(1180, 850)
    result = []

    def save_state(width, value):
        data = json.loads(value or "{}")
        result.append(data)
        if width == 1180:
            window.grab().scaledToWidth(1000).save(str(BASE / "overview.png"))
            window.resize(410, 800)
            QTimer.singleShot(650, lambda: check(410))
        else:
            app.quit()

    def check(width):
        window.page().runJavaScript(
            """JSON.stringify({width:innerWidth,overflow:document.body.scrollWidth-innerWidth,
          images:Array.from(document.images).filter(e=>e.complete&&e.naturalWidth>0).length,
          paused:[...document.querySelectorAll('audio')].every(a=>a.paused),
          sections:document.querySelectorAll('.check').length})""",
            lambda value: save_state(width, value),
        )

    window.loadFinished.connect(lambda ok: QTimer.singleShot(750, lambda: check(1180)) if ok else app.quit())
    window.load(QUrl.fromLocalFile(str(BASE / "index.html")))
    window.show()
    QTimer.singleShot(12000, app.quit)
    app.exec()
    print(result)
    assert len(result) == 2 and all(
        r["images"] == 5 and r["paused"] and r["sections"] == 12 and r["overflow"] <= 1 for r in result
    )
    window.close()
    (BASE / "delivery.json").write_text(
        json.dumps(dict(verified_links=len(checks), windows=result), indent=2), encoding="utf8"
    )
