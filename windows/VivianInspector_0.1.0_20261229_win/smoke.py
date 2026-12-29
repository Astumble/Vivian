"""Offscreen tests using the actual reviewed UI, temporary inputs and SQLite library."""
import os
import sys
from pathlib import Path
import tempfile

BASE = Path(__file__).resolve().parent
sys.path.insert(0,str(BASE))
os.environ.update(QT_QPA_PLATFORM='offscreen', QTWEBENGINE_CHROMIUM_FLAGS='--single-process --disable-gpu')
from desktop import main
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog

OUT = BASE/'proof'
OUT.mkdir(exist_ok=True)


def exercise(app,view):
    chain = []
    page = view.page()
    def step(name,condition,action='',shot=None):
        chain.append((name,condition,action,shot))

    if '--current' in sys.argv:
        if '--moves' in sys.argv:
            step('verified relocations', "!!data&&data.start===4&&data.end===5&&data.rows.filter(x=>x.fromPath).length===20&&!busy",
                 "document.querySelector('[data-group=产品]').click()")
            step('edited file in new location', "tab==='files'",
                 "$('query').value='app/desktop.py';paintRows();document.querySelector('#rows button').click()")
            step('moved file line diff', "$('path').textContent.includes('移动并修改')&&$('code').textContent.includes('-ROOT =')&&$('code').textContent.includes('+ROOT =')",
                 "$('detail').close();$('query').value='';go('summary')")
        step('current project ready',"!!data&&data.end===data.history[0].id&&sync.models&&!sync.drift.length&&!busy",
             """if ($('tryScope')) { $('tryScope').click() } else {
               go('models'); document.querySelector('[data-test=predict]').click(); $('scope').click()
             }""",'entry')
        step('empty prediction page',"tab==='models'&&M01.visible&&which==='predict'&&!M01.current&&!busy","M01.root.getElementById('launch').click()")
        step('predictions from overview',"!busy&&M01.current?.uid===results.predict?.uid&&M01.current?.seq===results.predict?.samples&&M01.drawn===4&&M01.root.getElementById('badge').textContent==='已完成'")
        step('overview final rendering', "M01.current.key==='predict'&&M01.drawn===4",'','entry-predict')
        end = len(chain)
    step('read paired snapshots',"!!document.querySelector('[data-group]')&&!!sync.models&&busy===''",'','home')
    step('product filter',"data.rows.length>100","document.querySelector('[data-group=产品]').click()")
    step('inspect changed text',"tab==='files'","$('query').value='memory.py';paintRows();document.querySelector('#rows button').click()")
    step('diff content',"$('code').textContent.includes('@@')","$('detail').close();go('models')")
    step('no preloaded results',"!run&&!results.stage&&!$('test').disabled","$('test').click()")
    step('fresh job','!!run?.pid')
    step('first real result','!!results.stage?.pid&&!busy',"window.first=results.stage.uid;window.firstOutput=results.stage.title;$('value').value='quiet';$('value').dispatchEvent(new Event('input'));$('test').click()")
    step('second distinct result',"!!results.stage?.pid&&!busy&&first!==results.stage.uid&&firstOutput!==results.stage.title")
    step('visible real result',"$('out').innerText.includes('本次实测完成')",'','live')
    step('open selected observer',"true","$('scope').click()")
    step('one request in both views',"M01.visible&&M01.current?.uid===results.stage.uid&&M01.current?.pid===results.stage.pid&&M01.current?.panels.length===4")
    step('observer shows measured hidden layer',"M01.current.panels[1][0].shape[0]===28&&M01.drawn===4",'','scope-stage')
    step('rerun from M01',"true","window.prevUid=results.stage.uid;M01.root.getElementById('launch').click()")
    step('same new job and no replay',"!busy&&M01.current?.uid===results.stage?.uid&&results.stage?.uid!==prevUid&&M01.current.seq===1")
    step('switch observer',"true","M01.close()")
    if '--all' in sys.argv:
        step('all models', "true","$('all').click()")
        step('all complete',"!busy&&Object.keys(results).length===10")
        step('every live job has real output',"Object.values(results).every(x=>x.uid&&x.pid&&x.ms>0)&&new Set(Object.values(results).map(x=>x.uid)).size===10&&results.tts.audio.length>1000&&results.tiny.curve.length===31",'','all')
        step('verify voice render',"true","document.querySelector('[data-test=tts]').click()")
        step('audio data available',"document.querySelector('audio')?.src.startsWith('data:audio/wav;base64,')",'','voice')
        for key in ('tiny','predict','memory','bge','cam','asr','whisper','tts','vad','stage'):
            step(key+' selected', 'true',f"M01.open('{key}')")
            step(key+' matches same result',
                f"M01.current?.key==='{key}'&&M01.current.uid===results.{key}.uid&&M01.drawn===4&&M01.current.seq===results.{key}.samples",
                '', 'scope-'+key)
        step('inspect BGE attention', 'true',"M01.open('bge');M01.seek(0)")
        step('frame selection', "M01.current?.seq===1&&M01.current.key==='bge'","M01.close()")
    step('switch version',"true","compare(2,1)")
    step('reset results',"data.end===1&&!busy&&sync.models&&!results.stage&&!M01.current","$('folder').click()")
    step('folder import',"data.end===3&&!busy&&data.start===2&&sync.models","$('sync').click()")
    step('repeat import',"data.end===4&&data.start===3&&!busy&&data.rows.length===0","go('summary')")
    step('live change detected',"sync.drift?.includes('app/main.py')","$('sync').click()")
    step('after sync',"data.end===5&&!busy&&data.rows.length===1&&data.rows[0].status==='修改'&&sync.drift?.length===0")
    step('zip import',"true","$('zip').click()")
    step('zip has no live access',"data.end===6&&!busy&&data.rows.length===0&&!!sync.error")
    if '--current' in sys.argv:
        del chain[end:]
    def advance(ok):
        if not ok:
            QTimer.singleShot(140, test)
            return
        name,_,js,shot = chain.pop(0)
        print('verified',name,flush=True)
        if name=='all complete':
            page.runJavaScript("JSON.stringify(Object.entries(results).map(([k,r])=>[k,r.error||r.samples,r.ms,r.curve?.length]))",lambda x:print(x,flush=True))
        if shot:
            view.grab().save(str(OUT/(shot+'.png')))
        if name=='repeat import':
            (fixture/'app/main.py').write_bytes(b'value = 2\n')
        if js:
            page.runJavaScript(js)
        if not chain:
            app.exit(0)
            return
        QTimer.singleShot(400,test)
    def test():
        if chain:
            page.runJavaScript('(()=>{try{return Boolean('+chain[0][1]+')}catch(e){return false}})()',advance)
    def timeout():
        if chain:
            print('FAILED',chain[0],flush=True)
            view.grab().save(str(OUT/'failure.png'))
            page.runJavaScript("document.body.innerText.slice(-600)+JSON.stringify(Object.entries(results).map(([k,r])=>[k,r.error]))",lambda x:print(x,flush=True))
            QTimer.singleShot(500,lambda:app.exit(1))
    QTimer.singleShot(1000,test)
    QTimer.singleShot(240000 if '--all' in sys.argv else 65000, timeout)


def report_test():
    from PySide6.QtCore import QUrl
    from PySide6.QtWidgets import QApplication
    from PySide6.QtWebEngineWidgets import QWebEngineView
    app = QApplication([])
    view = QWebEngineView()
    special = '--m01-report' in sys.argv
    def check(ok):
        if not ok:
            return app.exit(1)
        view.page().runJavaScript("""(()=>{
        document.querySelector('[data-group=产品]').click();
        document.querySelector('#rows button').click();
        return [document.getElementById('count').textContent,document.getElementById('detail').open,
          getComputedStyle(document.querySelector('[data-nav=models]')).display].join('/');
        })()""".replace('data-group=产品','data-group=测试工具' if special else 'data-group=产品'),done)
    def done(value):
        print('report',value)
        app.exit(0 if value==('15/true/none' if special else '107/true/none') else 1)
    view.loadFinished.connect(check)
    view.setUrl(QUrl.fromLocalFile(str(BASE/('M01-特化模型适配.html' if special else '0.8.0-工作版对比.html'))))
    view.show()
    QTimer.singleShot(18000,lambda:app.exit(1))
    return app.exec()


if __name__=='__main__':
    if '--report' in sys.argv or '--m01-report' in sys.argv:
        raise SystemExit(report_test())
    import zipfile
    with tempfile.TemporaryDirectory(dir=BASE/'data') as work:
        tmp = Path(work)
        db = tmp/'test.sqlite'
        moves = BASE / 'data/moves.json'
        if '--current' in sys.argv and moves.is_file():
            (tmp/'moves.json').write_bytes(moves.read_bytes())
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect((BASE/'data/history.sqlite').as_uri()+'?mode=ro',uri=True)) as orig, closing(sqlite3.connect(db)) as target:
            orig.backup(target)
            if '--current' not in sys.argv:
                target.execute('DELETE FROM history WHERE id>2')
            target.commit()
        fixture = tmp/'项目'
        (fixture/'app').mkdir(parents=True)
        (fixture/'app/main.py').write_bytes(b'value = 1\n')
        archive = tmp/'project.zip'
        with zipfile.ZipFile(archive,'w') as z:
            z.writestr('version/app/main.py',b'value = 2\n')
        QFileDialog.getExistingDirectory = lambda *args:str(fixture)
        QFileDialog.getOpenFileName = lambda *args:(str(archive),'')
        raise SystemExit(main(db,exercise))
