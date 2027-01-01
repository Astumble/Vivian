"""Run the project's offline speech worker in its own embedded Python 3.9 interpreter."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import secrets
import sys
import time
import wave

root, key, nonce, area = Path(sys.argv[1]), sys.argv[2], sys.argv[3], Path(sys.argv[4])
request = json.loads(sys.stdin.readline())
value = request['input'].strip()
out = sys.stdout
gsv = Path.cwd()
sys.path[:0] = [str(root/'qa/M01/vector_lab'),str(Path(__file__).resolve().parent)]
from probe_audio import audio_input
from scope_trace import Stream
import scope_voice


def send(**event):
    print('VTEST '+json.dumps(dict(event,pid=os.getpid()),ensure_ascii=False,allow_nan=False), file=out, flush=True)


def proof(*paths):
    h = hashlib.sha256()
    for path in paths:
        with open(path,'rb') as f:
            for part in iter(lambda:f.read(1024**2), b''):
                h.update(part)
    return h.hexdigest()


def execute(run):
    import numpy as np
    tts = key=='tts'
    if tts:
        if not 1<=len(value)<=60:
            raise ValueError('合成需要 1 至 60 字。')
        path = root/'reports/gsv_training/samples/fixture-01.wav'
        send(phase='正在加载 GPT-SoVITS v2，合成新波形')
        ref = dict(path=str(path),text='你好，这是一段离线测试语音。今天我们一起检查声音和画面。',lang='zh')
        wav = io.BytesIO()
        args = dict(op='tts',ref=ref,weights=None,text=value,path=wav,lang='zh',seed=secrets.randbelow(2**31))
    else:
        name,source,rate,pcm = audio_input(root,value,request.get('audio_b64'))
        duration = len(pcm)/rate
        send(phase='正在加载识别模型并转写'+name)
        args = dict(op='asr',lang='zh' if key=='asr' else None,path=source)
    start = time.perf_counter()
    adapter = {'asr':scope_voice.paraformer,'whisper':scope_voice.whisper,'tts':scope_voice.synthesize}[key]
    result = adapter(Stream(send,key,nonce),run,args)
    ms = round((time.perf_counter()-start)*1000,2)
    if tts:
        wav.seek(0)
        with wave.open(wav,'rb') as f:
            rate,n = f.getframerate(), f.getnframes()
            if n<rate*.1 or np.frombuffer(f.readframes(n), '<i2').std()<35:
                raise RuntimeError('合成结果无有效信号。')
        return dict(title='已生成本轮语音',ms=ms,model='GPT-SoVITS v2 · 基础权重',
                    stats={'时长':f'{n/rate:.2f} s','采样率':rate,'采样点':n},
                    fingerprint=hashlib.sha256(wav.getbuffer()).hexdigest(),audio=base64.b64encode(wav.getbuffer()).decode(),
                    note='使用本机基础权重和合成参考音。指纹对应本次生成的 WAV，仅在当前窗口暂存。')
    if result['model']!=('paraformer' if key=='asr' else 'whisper'):
        raise RuntimeError('指定识别模型未运行。已拒绝将备用模型的输出记作本次结果。')
    send(phase='已取得转写，核对本机模型文件')
    weights = (gsv/'tools/asr/models/speech_paraformer-large_asr_nat-zh-cn-16k-common-vocab8404-pytorch/model.pt'
               if key=='asr' else gsv/'models/faster-whisper-medium/model.bin')
    return dict(title=result['text'] or '模型没有识别出文字',ms=ms,model=result['model'],fingerprint=proof(weights),
                stats={'测试片段':name,'时长':f'{duration:.2f} s'},note='仅处理本轮选定音频。未使用麦克风或云端。')


try:
    send(phase='启动语音专用 Python 和本机 CPU 引擎')
    # Keep librosa/pooch cache inside the temporary job, even without a Windows user profile.
    import appdirs
    appdirs.user_cache_dir = lambda *a,**k: str(area/'cache')
    script = root/'app/native_app/interaction/model_worker.py'
    sys.stdin = io.StringIO('')
    sys.argv = [str(script),str(area)]
    worker = runpy.run_path(str(script),run_name='__main__')
    send(result=dict(execute(worker['run']), nonce=nonce, pid=os.getpid()))
except Exception as exc:
    send(error=type(exc).__name__+' · '+str(exc)[:220])
    raise SystemExit(1)
