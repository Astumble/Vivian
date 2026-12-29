"""离屏点击真实训练控件并核对引擎给出的数值。"""
from PySide6.QtCore import QTimer
from .training_bridge import TRAINING_ROOT


def exercise(view, app, errors, reports, training):
    page=view.page()
    reports.mkdir(exist_ok=True)
    steps=[
        ("sample","labInspect.current?.step===120 && labInspect.frames.length===5 && !$('training').hidden && $('stack').clientHeight>120 && $('hiddenMap').clientHeight>120 && $('stack').width>300 && $('lens').scrollHeight<=$('lens').clientHeight+1",
         "$('layer').value='3';$('layer').dispatchEvent(new Event('change'));$('head').value='2';$('head').dispatchEvent(new Event('change'))","model-dashboard"),
        ("layer/head","labInspect.state.layer===3 && labInspect.state.head===2 && $('heads').children.length===4",
         "$('connect').click();$('probeText').children[12].click()",None),
        ("heads","labInspect.state.links && labInspect.state.token===12","$('curves').click()","model-connections"),
        ("curves","!$('statsPage').hidden && $('layerBars').children.length===6 && $('lossChart').clientHeight>120","$('prior').click()","model-metrics"),
        ("seek","labInspect.current.step===90","$('layout').click();$('connect').click();"
         "window.rotations=[];window.renderStack=viz.stack;window.priorYaw=null;"
         "viz.stack=(...a)=>{renderStack(...a);const next=a[2].yaw;"
         "if(labInspect.mode==='running' && next!==priorYaw){rotations.push(performance.now());priorYaw=next}};"
         "$('spin').click();$('trainStart').click()",None),
        ("training","labInspect.mode==='running' && labInspect.current?.step>0 && labInspect.current.step<120 && $('sourceInfo').textContent.includes('CPU')",
         "","model-training"),
        ("trained","labInspect.mode==='ready' && labInspect.frames.length===31 && labInspect.current.step===120",
         "$('spin').click();viz.stack=renderStack;$('gen').requestSubmit()",None),
        ("generate","labInspect.mode==='ready' && labInspect.current.text.length>9","$('toVector').click()",None),
        ("vector","scene.drawn.length===56 && !busy","$('apply').click()",None),
        ("feedback","scene.frame.learning.length>0 && !busy","$('learnDetails').click()",None),
        ("personal","$('learning').open && $('learnData').querySelectorAll('tr').length>1","", "model-personal"),
    ]
    archive = TRAINING_ROOT / "out-lab-demo/attention_history.jsonl"
    if archive.is_file():
        steps.extend([
            ("archive","labInspect.mode==='watch' && labInspect.current?.step===2000 && "
             "labInspect.current.lens.length===4 && labInspect.current.metrics.length>0 && "
             "!labInspect.current.hidden.length && $('hiddenNote').textContent.includes('未提供')",
             "$('trainStart').click()", "model-archive"),
            ("detach","labInspect.mode==='stopped' && labInspect.current.step===2000", "", None),
            ("metrics-only","labInspect.mode==='watch' && labInspect.current?.step===2000 && "
             "!labInspect.current.attention.length && labInspect.state.stats && $('layout').disabled && "
             "$('layerBars').children.length===4", "$('demo').click()", None),
            ("return","labInspect.mode==='demo' && labInspect.current?.step===120 && "
             "!labInspect.state.stats && !$('layout').disabled && $('stack').clientHeight>120", "", None),
        ])
    def fail():
        print("TRAIN UI FAIL", steps[0][0] if steps else "-", errors, flush=True)
        page.runJavaScript("document.body.innerText.slice(0,360)",lambda x:(print(x,flush=True),app.exit(2)))
    def poll():
        if errors:
            return fail()
        if not steps:
            print("TRAIN UI PASS",flush=True);app.exit(0);return
        expr="typeof labInspect!=='undefined' && "+steps[0][1]
        wait=1400 if steps[0][0]=='personal' else 450
        page.runJavaScript(expr,lambda ok: QTimer.singleShot(wait if ok else 150,act if ok else poll))
    def act():
        name,_,js,capture=steps.pop(0)
        print("TEST",name,flush=True)
        if capture:
            if not view.grab().save(str(reports/(capture+'.png'))):
                return fail()
        if name=="trained":
            page.runJavaScript("JSON.stringify({frames:rotations.length,ms:Math.round(rotations.at(-1)-rotations[0]),"
                               "fps:Math.round((rotations.length-1)*10000/(rotations.at(-1)-rotations[0]))/10})",
                               lambda result:print("DURING TRAINING",result,flush=True))
        if name=="personal" and steps:
            page.runJavaScript("$('learning').close();$('toTrain').click()",lambda _:training.open_trace(archive))
        elif name=="detach":
            training.open_trace(archive.with_name("metrics.jsonl"))
        else:
            page.runJavaScript(js)
        QTimer.singleShot(150,poll)
    QTimer.singleShot(650,poll)
    QTimer.singleShot(110000,fail)
