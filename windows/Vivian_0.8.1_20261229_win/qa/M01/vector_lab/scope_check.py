"""Offscreen smoke of the actual M01 tab. Uses live inference and real controls."""
from PySide6.QtCore import QTimer


def exercise(view, app, errors, output):
    output.mkdir(parents=True,exist_ok=True)
    page = view.page()
    actions = [
        ('opens empty', "M01.visible&&!M01.current&&!labInspect.frames.length&&$('choose').options.length===10",
         "$('choose').value='predict';$('choose').dispatchEvent(new Event('change'));$('launch').click()"),
        ('current classification', "M01.current?.seq===22&&M01.drawn===4&&$('badge').textContent==='已完成'",
         "window.first=M01.current.uid;M01.seek(0)"),
        ('training frame', "M01.current.seq===1&&M01.drawn===4&&M01.current.panels[2][0].name.includes('梯度')",
         "$('latest').click();$('input').value='不要说你好';$('input').dispatchEvent(new Event('input'));$('launch').click()"),
        ('policy change', "M01.current?.uid!==window.first&&$('answer').textContent.includes('拦截')&&M01.drawn===4",
         "$('close').click()"),
        ('old controls', "!M01.visible&&!labInspect.frames.length&&!!document.getElementById('toVector')",
         "document.getElementById('toSpecial').click()"),
        ('resume', "M01.visible&&M01.drawn===4&&M01.current?.seq===22","")
    ]

    def advance(ok):
        if not ok:
            QTimer.singleShot(120,poll)
            return
        name,_,action = actions.pop(0)
        print('M01 verified',name,flush=True)
        if name=='training frame':
            view.grab().save(str(output/'standalone.png'))
        if not actions:
            app.exit(int(bool(errors)))
            return
        page.runJavaScript("(()=>{const $=id=>M01.root.getElementById(id);"+action+"})()")
        QTimer.singleShot(450,poll)

    def poll():
        if actions:
            page.runJavaScript("(()=>{try{const $=id=>M01.root.getElementById(id);return !!("+
                               actions[0][1]+")}catch(e){return false}})()", advance)

    def timeout():
        print('M01 failed',actions[0][0],errors,flush=True)
        view.grab().save(str(output/'standalone-fail.png'))
        app.exit(1)
    QTimer.singleShot(1200,poll)
    QTimer.singleShot(45000,timeout)
