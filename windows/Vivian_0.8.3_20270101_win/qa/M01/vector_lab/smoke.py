"""仅在显式请求离屏检查时生成本轮输入，不读写快照或保存画面。"""
from uuid import uuid4
from PySide6.QtCore import QTimer


def run_steps(view, app, errors: list, steps: list, finished=None) -> None:
    """Wait for actual Qt changes. Never print input, DOM contents or model output."""
    page = view.page()

    def fail():
        print("M01 FAIL", steps[0][0] if steps else "page", flush=True)
        app.exit(2)

    def poll():
        if errors:
            return fail()
        if not steps:
            if finished:
                finished()
            else:
                print("M01 PASS", flush=True)
                app.exit(0)
            return
        name, condition, action = steps[0]
        target = page
        if name.startswith("panel-"):
            if not hasattr(view, "panel_view"):
                return QTimer.singleShot(100, poll)
            target = view.panel_view.page()

        def advance(ok):
            if not ok:
                return QTimer.singleShot(100, poll)
            steps.pop(0)
            print("M01 OK", name, flush=True)
            target.runJavaScript(action)
            QTimer.singleShot(100, poll)

        target.runJavaScript("!!(" + condition + ")", advance)

    QTimer.singleShot(500, poll)
    QTimer.singleShot(100000, fail)


def vector_steps() -> list:
    tag = uuid4().hex[:6]

    def write(side):
        return ("$('add').click();$('prompt').value='编号" + tag + side +
                "';$('reply').value='" + side + tag + "';$('write').requestSubmit()")

    return [
        ("empty", "typeof labInspect!=='undefined'&&!busy&&!scene.frame&&!$('query').value", write("左")),
        ("first", "!busy&&scene.frame?.nodes.length===1", write("右")),
        ("second", "!busy&&scene.frame?.nodes.length===2", f"$('query').value='编号{tag}';$('find').click()"),
        ("query", "!busy&&scene.frame.kind==='检索'&&scene.frame.hits.length===2&&scene.drawn.length===2",
         "$('apply').click()"),
        ("compare", "!busy&&scene.frame.undo===1&&scene.frame.nodes.some(n=>n.delta>0)", "$('undo').click()"),
        ("undo", "!busy&&scene.frame.kind==='撤销'&&!scene.frame.undo&&!scene.frame.updates",
         "$('focus').click()"),
        ("focus", "scene.focus", "$('home').click();document.querySelector('[data-layer=raw]').click();$('zoomIn').click()"),
        ("camera", "!scene.focus&&scene.layer==='raw'&&scene.zoom>1", "$('home').click()"),
    ]


def exercise(view, app, errors: list) -> None:
    tag = uuid4().hex[:6]
    steps = vector_steps() + [
        ("help", "scene.zoom===1&&!$('play')&&!$('cycle')", "$('help').click()"),
        ("open", "$('info').open", "$('info').close();$('linked').click()"),
        ("panel-open", "!!document.querySelector('#search-memory')", "document.querySelector('#search-memory').click()"),
        ("panel-search", "!!document.querySelector('dialog input')",
         "document.querySelector('dialog input').value='编号';document.querySelector('dialog form').requestSubmit()"),
        ("linked", "!busy&&scene.frame.kind==='联动检索'", ""),
        ("panel-turn", "!!document.querySelector('dialog article')",
         "document.querySelector('dialog button').click();"
         f"document.querySelector('#ask').value='编号';document.querySelector('#reply').value='{tag}';"
         "document.querySelector('#submit').click()"),
        ("panel-sources", "!!document.querySelector('#turns article button')",
         "document.querySelector('#turns article button').click()"),
        ("panel-compare", "document.querySelectorAll('dialog article').length>=2",
         "document.querySelectorAll('input[name=positive]')[1].click();"
         "document.querySelector('input[name=negative]').click();document.querySelector('dialog button.primary').click()"),
        ("linked-feedback", "!busy&&scene.frame.kind==='联动反馈'&&scene.frame.undo===1", ""),
        ("panel-undo", "Array.from(document.querySelectorAll('dialog button')).some(n=>n.innerText.includes('撤销'))",
         "Array.from(document.querySelectorAll('dialog button')).find(n=>n.innerText.includes('撤销')).click()"),
        ("linked-undo", "!busy&&scene.frame.kind==='联动撤销'&&!scene.frame.undo", ""),
    ]
    run_steps(view, app, errors, steps)


def exercise_scope(view, app, errors: list) -> None:
    tag = uuid4().hex[:6]
    steps = [
        ("empty", "typeof labInspect!=='undefined'&&M01.visible&&!M01.current&&!labInspect.frames.length",
         "window.sp=id=>M01.root.getElementById(id);sp('choose').value='memory';"
         "sp('choose').dispatchEvent(new Event('change'))"),
        ("input", "sp('input').localName==='textarea'&&!sp('input').value&&sp('input').maxLength===400",
         f"sp('input').value='编号{tag}\\n编号{tag}左\\n编号{tag}右';"
         "sp('input').dispatchEvent(new Event('input'));sp('launch').click()"),
        ("calculation", "M01.current?.seq===2&&M01.drawn===4&&sp('badge').textContent==='已完成'",
         "sp('input').value='';sp('input').dispatchEvent(new Event('input'))"),
        ("invalidate", "!M01.current&&!M01.drawn", "sp('close').click()"),
        ("close", "!M01.visible&&!labInspect.frames.length", ""),
    ]
    run_steps(view, app, errors, steps)
