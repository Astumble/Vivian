"""Isolate the existing M01 character model in a disposable local CPU process."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT.parents[2] if ROOT.parent.name=="current_test_version" else ROOT.parents[1]
TRAIN = BASE/"Simulation_Training_LLM_of_CPU/.venv/Scripts/python.exe"


def experiment(port, text):
    with tempfile.TemporaryDirectory(prefix="vivian-tiny-") as tmp:
        env = {k:v for k,v in os.environ.items() if k.upper() in
               ("SYSTEMROOT","WINDIR","SYSTEMDRIVE","PROGRAMFILES","NUMBER_OF_PROCESSORS","COMSPEC")}
        env.update(TEMP=tmp,TMP=tmp,USERPROFILE=tmp,HOME=tmp,LOCALAPPDATA=tmp,APPDATA=tmp,
                   OMP_NUM_THREADS="2",MKL_NUM_THREADS="2",CUDA_VISIBLE_DEVICES="",
                   HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",
                   PATH=os.pathsep.join([str(TRAIN.parent),str(Path(env["SYSTEMROOT"])/"System32")]))
        with subprocess.Popen([str(TRAIN),"-I","-B","-X","utf8",str(Path(__file__).resolve())],
                              creationflags=subprocess.CREATE_NO_WINDOW,cwd=tmp,env=env,
                              stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as child:
            try:
                payload = json.dumps(text).encode()
                deadline = time.monotonic()+90
                while time.monotonic()<deadline:
                    port.check()
                    try:
                        out,_ = child.communicate(payload,timeout=.25)
                        if child.returncode:
                            raise RuntimeError("M01 worker")
                        return json.loads(out)
                    except subprocess.TimeoutExpired:
                        payload = None
                raise TimeoutError()
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()


def main():
    sys.path.insert(0,str(ROOT/"qa/M01/vector_lab"))
    import tiny_train as tiny
    text = json.loads(sys.stdin.buffer.read(8192))
    tiny.torch.manual_seed(31)
    tiny.prepare(text)
    class Last:
        generated = ""
        def capture(self,*args,**kwargs):
            self.generated = kwargs.get("text","")
    last = Last()
    tiny.train_model(last,True)
    tiny.generate(last,tiny.PROBE,.8)
    stats = tiny.stats[-1]
    print(json.dumps(dict(model="M01 TinyGPT",steps=stats["step"],validationLoss=stats["val_loss"],
                          continuation=last.generated[len(tiny.PROBE):],saved=False),allow_nan=False))


if __name__=="__main__":
    main()
