"""在真实 Qt WebEngine 页面中驱动公开控件，保留原始截图。"""
from PySide6.QtCore import QTimer


def exercise(view, app, errors, reports):
    page = view.page()
    capture = reports / "vector-lab.png"
    comparison = reports / "vector-adjustment.png"
    steps = [
        ("seed", "scene.drawn.length===56 && $('list').children.length===5 && !busy",
         "$('apply').click()", capture),
        ("compare", "scene.frame.undo===1 && scene.frame.nodes.some(n=>n.delta>0) && !busy",
         "$('undo').click()", comparison),
        ("undo", "scene.frame.kind==='撤销' && !scene.frame.undo && !busy",
         "$('query').value='手册封面用什么格式？'; $('find').click()", None),
        ("query", "scene.frame.kind==='检索' && scene.frame.query.includes('手册') && !busy "
         "&& scene.radius===scene.extents.pos && scene.frame.nodes.every(n=>n.delta===0)",
         "$('focus').click()", None),
        ("focus", "scene.focus", "$('focus').click();$('home').click();", None),
        ("camera", "!scene.focus",
         "const p=scene.drawn.find(([n])=>n.id!==scene.selected)[1];"
         "window.previousNode=scene.selected;scene.drag=[0,0,scene.yaw,scene.pitch];"
         "scene.el.onpointerup({clientX:0,clientY:0,offsetX:p[0],offsetY:p[1]});"
         "scene.drag=[0,0,scene.yaw,scene.pitch];scene.el.onpointermove({clientX:30,clientY:12});"
         "scene.el.onpointerup({clientX:30,clientY:12});", None),
        ("rotate", "scene.yaw!==-.8 && scene.pitch!==.32 && scene.selected!==window.previousNode",
         "document.querySelector('[data-layer=raw]').click(); $('zoomIn').click(); $('back').click()", None),
        ("replay", "!follow && scene.layer==='raw' && scene.zoom>1",
         "$('latest').click(); $('home').click(); $('add').click(); $('prompt').value='星环号颜色';"
         "$('reply').value='星环号的机身是灰色。'; $('write').requestSubmit()", None),
        ("insert", "scene.frame.nodes.length===58 && !busy && scene.frame.kind==='入库' && scene.zoom===1",
         "$('help').click()", None),
        ("help", "$('info').open", "$('info').close(); $('linked').click()", None),
        ("panel-open", "!!document.querySelector('#search-memory')", "document.querySelector('#search-memory').click()", None),
        ("panel-search", "!!document.querySelector('dialog input')",
         "document.querySelector('dialog input').value='周报怎么排版？';"
         "document.querySelector('dialog form').requestSubmit()", None),
        ("watch-search", "scene.frame.kind==='联动检索' && scene.frame.query.includes('周报')", "", None),
        ("panel-turn", "!!document.querySelector('dialog article')",
         "document.querySelector('dialog button').click();document.querySelector('#submit').click()", None),
        ("panel-sources", "!!document.querySelector('#turns article button')",
         "document.querySelector('#turns article button').click()", None),
        ("panel-feedback", "document.querySelectorAll('dialog article').length>=2",
         "document.querySelectorAll('input[name=positive]')[1].click();"
         "document.querySelector('input[name=negative]').click();document.querySelector('dialog button.primary').click()", None),
        ("watch-change", "scene.frame.kind==='联动反馈' && scene.frame.undo===1", "", None),
        ("panel-undo", "Array.from(document.querySelectorAll('dialog button')).some(n=>n.innerText.includes('撤销'))",
         "Array.from(document.querySelectorAll('dialog button')).find(n=>n.innerText.includes('撤销')).click()",
         reports / "vector-linked.png"),
        ("watch-undo", "scene.frame.kind==='联动撤销' && !scene.frame.undo", "", None),
    ]
    def fail():
        print("UI FAIL", steps[0][0] if steps else "end", errors, flush=True)
        app.exit(2)

    def poll():
        if errors:
            return fail()
        if not steps:
            print("UI PASS", capture.name, comparison.name, flush=True)
            app.exit(0)
            return
        target = page
        if steps[0][0].startswith("panel-"):
            if not hasattr(view, "panel_view"):
                return QTimer.singleShot(150, poll)
            target = view.panel_view.page()
        ready = ("typeof scene!=='undefined' && !!scene.frame && " if target is page else "") + steps[0][1]
        wait = 1050 if steps[0][3] else 130
        target.runJavaScript(ready, lambda ok: QTimer.singleShot(wait if ok else 120, act if ok else poll))

    def act():
        name, _, js, image = steps.pop(0)
        print("UI", name, flush=True)
        if image:
            reports.mkdir(exist_ok=True)
            window = view.panel_view if name.startswith("panel-") else view
            if not window.grab().save(str(image)):
                return fail()
        (view.panel_view.page() if name.startswith("panel-") else page).runJavaScript(js)
        QTimer.singleShot(200, poll)

    def loaded(ok):
        if ok:
            QTimer.singleShot(200, poll)
        else:
            fail()

    page.loadFinished.connect(loaded)
    QTimer.singleShot(45000, fail)
