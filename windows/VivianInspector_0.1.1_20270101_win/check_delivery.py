"""离线验证生产桌面发送消息后，跨进程出现检索与输出事件。"""
from pathlib import Path
import json
import os
import sys
import tempfile
from threading import Thread

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
from runtime import ROOT
from stream import PIPE, Receiver
from PySide6.QtCore import QCoreApplication, QTimer


def run_desktop() -> None:
    os.environ["INSPECTOR_CHECK_ID"]=str(os.getpid())
    sys.path.insert(0, str(ROOT))
    from qa import desktop_probe
    desktop_probe.check()


def check() -> None:
    app=QCoreApplication([])
    receiver=Receiver(f"{PIPE}-check-{os.getpid()}")
    rows=[]
    errors=[]
    receiver.batch.connect(lambda raw:(rows.extend(json.loads(raw)["rows"]),print("clients",json.loads(raw)["clients"],flush=True)))
    receiver.start()
    assert not receiver.error,receiver.error

    def exercise():
        try:
            run_desktop()
        except Exception as exc:
            errors.append(str(exc))

    worker=Thread(target=exercise)
    worker.start()
    timer=QTimer()
    timer.timeout.connect(lambda:None if worker.is_alive() else app.quit())
    timer.start(250)
    app.exec()
    worker.join()
    receiver.close()
    print("desktop events",[(r["channel"],r["phase"],r["pid"]) for r in rows],flush=True)
    assert not errors,errors
    assert any(r["channel"]=="agent" and r["phase"]=="completed" and r["values"]["output"] for r in rows)
    assert any(r["channel"]=="bge" and r["values"]["dimension"]==512 for r in rows)
    assert any(r["channel"]=="search" and r["values"].get("hits") for r in rows)
    assert any(r["channel"]=="memory" and r["values"].get("scores") for r in rows)
    assert len({r["run"] for r in rows})==1 and rows[0]["pid"]!=os.getpid()
    print("Desktop transfer PASS", rows[0]["run"],flush=True)


if __name__=="__main__":
    with tempfile.TemporaryDirectory(dir=BASE/"data") as d:
        for key in ("TMP","TEMP","APPDATA","LOCALAPPDATA"):
            os.environ[key]=d
        tempfile.tempdir=d
        check()
