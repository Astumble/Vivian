"""Isolate the existing character model in a disposable local CPU process."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
TRAIN = Path(os.environ.get("VIVIAN_TINY_PYTHON") or ROOT / ".tiny/Scripts/python.exe")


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
                            raise RuntimeError("worker")
                        return json.loads(out)
                    except subprocess.TimeoutExpired:
                        payload = None
                raise TimeoutError()
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()


def main():
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    import tiny_train as tiny
    text = json.loads(sys.stdin.buffer.read(8192))
    tiny.torch.manual_seed(31)
    tiny.prepare(text)
    tiny.train_model()
    generated = tiny.generate(tiny.PROBE, .8)
    stats = tiny.stats[-1]
    print(json.dumps(dict(model="TinyGPT",steps=stats["step"],validationLoss=stats["val_loss"],
                          continuation=generated[len(tiny.PROBE):],saved=False),allow_nan=False))


if __name__=="__main__":
    main()
