"""使用当次生成的合成内容，验证离屏 CPU 训练与续写。"""
from uuid import uuid4
from .smoke import run_steps


def training_steps() -> list:
    corpus = uuid4().hex
    return [
        ("empty training", "typeof labInspect!=='undefined'&&!labInspect.current&&!$('prefix').value",
         "$('toTrain').click();$('trainStart').click()"),
        ("input", "$('corpusDialog').open&&!$('corpus').value",
         f"$('corpus').value='{corpus}';$('trainingForm').requestSubmit()"),
        ("trained", "labInspect.mode==='ready'&&labInspect.frames.length===1&&labInspect.current.step===120"
         f"&&labInspect.current.tokens.join('')==='{corpus}'&&$('stack').clientHeight>120",
         "$('layer').value='3';$('layer').dispatchEvent(new Event('change'));"
         "$('head').value='2';$('head').dispatchEvent(new Event('change'))"),
        ("heads", "labInspect.state.layer===3&&labInspect.state.head===2&&$('heads').children.length===4",
         "$('connect').click();$('probeText').children[12].click()"),
        ("links", "labInspect.state.links&&labInspect.state.token===12", "$('curves').click()"),
        ("curves", "!$('statsPage').hidden&&$('layerBars').children.length===6&&$('lossChart').clientHeight>120",
         f"$('layout').click();$('prefix').value='{corpus[:4]}';$('gen').requestSubmit()"),
        ("generation", "labInspect.mode==='ready'&&labInspect.current.text.length>4&&labInspect.frames.length===1",
         "$('toVector').click()"),
    ]


def exercise(view, app, errors: list) -> None:
    run_steps(view, app, errors, training_steps())
