"""Offscreen smoke of the actual M01 tab. Uses live inference and real controls."""
from PySide6.QtCore import QTimer


def exercise(view, app, errors, output):
    page = view.page()
    actions = [
        ('opens empty', "M01.visible&&!M01.current&&!labInspect.frames.length&&$('choose').options.length===10&&!$('input').value",
         "$('choose').value='predict';$('choose').dispatchEvent(new Event('change'))"),
        ('no preset or replay', "!$('input').value&&$('seek').hidden&&$('latest').hidden",
         "$('input').value='你好';$('input').dispatchEvent(new Event('input'));$('launch').click()"),
        ('current classification', "M01.current?.seq>1&&M01.drawn===4&&$('badge').textContent==='已完成'&&$('answer').textContent.includes('你好')",
         "window.first=M01.current.uid;$('input').value='不要说你好';$('input').dispatchEvent(new Event('input'))"),
        ('changing input clears result', "!M01.current&&$('badge').textContent==='待测试'","$('launch').click()"),
        ('policy change', "M01.current?.uid!==window.first&&$('answer').textContent.includes('拦截')&&M01.drawn===4&&$('badge').textContent==='已完成'",
         "$('choose').value='tiny';$('choose').dispatchEvent(new Event('change'))"),
        ('changing model clears result',"!M01.current&&!$('input').value","$('close').click()"),
        ('old controls', "!M01.visible&&!labInspect.frames.length&&!!document.getElementById('toVector')",
         "document.getElementById('toSpecial').click()"),
        ('no replay on return', "M01.visible&&!M01.current&&!$('input').value","")
    ]

    def advance(ok):
        if not ok:
            QTimer.singleShot(120,poll)
            return
        name,_,action = actions.pop(0)
        print('M01 verified',name,flush=True)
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
        app.exit(1)
    QTimer.singleShot(1200,poll)
    QTimer.singleShot(45000,timeout)
