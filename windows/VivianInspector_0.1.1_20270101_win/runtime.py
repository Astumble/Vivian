"""Model jobs never use the snapshot database. A fresh child handles every invocation."""
import hashlib
import json
import os
import queue
import subprocess
import tempfile
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent / 'Vivian_0.8.3_20270101_win'
PYTHON = ROOT / '.venv/Scripts/python.exe'
TRAIN = ROOT.parent.parent / 'Simulation_Training_LLM_of_CPU/.venv/Scripts/python.exe'
GSV = Path('D:/Tools/GPT-SoVITS')


def resources(root, weights=None):
    weights = weights or {}
    app = root / 'app/native_app'
    stage = app / 'live2d'
    brain = Path(weights.get('stage',stage/'seed'))
    keys = [brain/'active.json']
    if keys[0].is_file():
        try:
            name = json.loads(keys[0].read_text('utf-8-sig'))['id']
            if not name.isascii() or not name.replace('-','').replace('_','').isalnum():
                raise ValueError()
            keys.append(brain/(name+'.json'))
        except Exception:
            keys.append(brain/'无效权重索引')
    pred = app / 'interaction/predict.py'
    need = [pred]
    if 'predict' in weights:
        location = Path(weights['predict'])
        need.append(location/'network.json')
        try:
            name = json.loads(need[-1].read_text('utf-8-sig'))['id']
            if not name.isascii() or not name.isalnum():
                raise ValueError()
            need.append(location/(name+'.npz'))
        except Exception:
            need.append(location/'无效权重索引')
    lab = root/'qa/M01/vector_lab'
    mem = root/'app/src/vivian_agent/application/memory_v7'
    bge = [mem/'semantic.py', root/'models/bge-small-zh-v1.5/tokenizer.json',
           root/'models/bge-small-zh-v1.5/model.onnx']
    sample = root/'reports/gsv_training/samples/fixture-01.wav'
    if (stage/'choreography.py').is_file() or (stage/'generator.py').is_file():
        keys[:0] = [stage/'choreography.py',stage/'generator.py',stage/'seed/continuous-v1.json',
                    app/'interaction/affect_model.py',*bge]
    tools = app/'gsv_training'
    speech = [app/'interaction/models.py', app/'interaction/model_worker.py',
              GSV/'runtime/python.exe', BASE/'voice.py', BASE/'probe_audio.py']
    v2 = GSV/'GPT_SoVITS/pretrained_models/gsv-v2final-pretrained'
    return {
        'stage': [stage/'policy.py',stage/'profile.py',stage/'learning.py', *keys],
        'predict': need,
        'bge': bge,
        'memory': [*bge, lab/'lab.py', mem/'projection/__init__.py', lab/'monitor.py'],
        'tiny': [TRAIN, lab/'trace_hook.py', lab/'tiny_train.py'],
        'cam': [tools/'timbre.py', BASE/'probe_audio.py', sample,
                root/'models/cam-plus/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx'],
        'vad': [tools/'voicing.py',BASE/'probe_audio.py',GSV/'runtime/Lib/site-packages/faster_whisper/assets/silero_vad.onnx'],
        'asr': [*speech, GSV/'tools/asr/models/speech_paraformer-large_asr_nat-zh-cn-16k-common-vocab8404-pytorch/model.pt'],
        'whisper': [*speech, GSV/'models/faster-whisper-medium/model.bin'],
        'tts': [*speech,sample,GSV/'GPT_SoVITS/configs/tts_infer.yaml',
                v2.parent/'chinese-roberta-wwm-ext-large/pytorch_model.bin',
                v2.parent/'chinese-hubert-base/pytorch_model.bin',
                v2/'s1bert25hz-5kh-longer-epoch=12-step=369668.ckpt',v2/'s2G2333k.pth'],
    }


def _fixture_tokens(root: Path) -> dict[str, str]:
    """Only metadata for the eight selectable product fixtures, never WAV bytes or user paths."""
    directory = root / 'reports/gsv_training/samples'
    tokens = {}
    for index in '12345678':
        try:
            info = (directory / f'fixture-0{index}.wav').stat()
        except OSError:
            continue
        stamp = info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino
        tokens[index] = hashlib.sha256(str(stamp).encode()).hexdigest()[:16]
    return tokens


def _run_resources(info: dict, value: str) -> dict:
    """The worker and the UI depend on the chosen file, not every available input."""
    selected = info.copy()
    tokens = selected.pop('sampleTokens', {})
    if isinstance(value, str) and value.strip() in tuple('12345678') and 'sampleTokens' in info:
        selected['sampleToken'] = tokens.get(value.strip())
    return selected


def inventory(root, weights=None):
    view = {}
    fixtures = _fixture_tokens(root)
    for key, paths in resources(root, weights).items():
        lab=root/'qa/M01/vector_lab'
        if key in ('asr','whisper','tts'):
            paths=[lab/'scope_trace.py',lab/'scope_voice.py',*paths]
        else:
            paths=[BASE/'probe.py', *(lab/f'scope_{item}.py' for item in ('trace','cpu','onnx')), *paths]
        missing = [p.name for p in paths if not p.is_file()]
        stamps = [(str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in paths if p.is_file()]
        view[key] = dict(missing=missing, token=hashlib.sha256(str(stamps).encode()).hexdigest()[:12],
                         source=paths[-1].name)
        if key in ('asr', 'whisper', 'vad', 'cam'):
            view[key]['sampleTokens'] = fixtures
    return view


def environment(home):
    allowed = ('SYSTEMROOT','WINDIR','SYSTEMDRIVE','COMSPEC','PATH','PATHEXT','PROGRAMDATA',
               'NUMBER_OF_PROCESSORS','PROCESSOR_ARCHITECTURE','PROCESSOR_IDENTIFIER')
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    for key in ('TEMP','TMP','USERPROFILE','HOME','APPDATA','LOCALAPPDATA'):
        env[key] = str(home)
    env.update(OMP_NUM_THREADS='2', MKL_NUM_THREADS='2', OPENBLAS_NUM_THREADS='1',
               HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', CUDA_VISIBLE_DEVICES='',
               VIVIAN_LEARN='0', VIVIAN_HOME=str(home/'data'), FUSION_WORKSPACE=str(home/'project'))
    return env


def drain(pipe, events):
    try:
        with pipe:
            for line in pipe:
                if line.startswith('VTEST '):
                    events.put(json.loads(line[6:]))
    finally:
        events.put(None)


def stream(proc, emit, cancel, home, uid, key):
    events = queue.Queue()
    reader = threading.Thread(target=drain, args=(proc.stdout, events), daemon=True)
    reader.start()
    deadline = time.monotonic()+300
    result = None
    count, pid = 0, None
    try:
        while True:
            if cancel() or time.monotonic() >= deadline:
                (home/'stop').touch()
                if cancel():
                    raise InterruptedError('测试已停止')
                raise TimeoutError('测试超过 5 分钟，已停止')
            try:
                event = events.get(timeout=.08)
            except queue.Empty:
                continue
            if event is None:
                break
            if 'error' in event:
                raise RuntimeError(event['error'])
            if 'scope' in event:
                frame = event['scope']
                if (frame['uid'],frame['key'],frame['seq'],frame['pid'])!=(uid,key,count+1,event['pid']):
                    raise RuntimeError(f"观察台采样与当前测试不匹配，期待第 {count+1} 帧，收到第 {frame['seq']} 帧。")
                if pid is not None and pid!=event['pid']:
                    raise RuntimeError('观察进程发生变化。')
                pid = event['pid']
                count += 1
            if 'result' in event:
                result = event['result']
            else:
                emit(event)
        if proc.wait(8) or not result:
            raise RuntimeError(f'模型进程退出，未取得有效输出（{proc.returncode}）。')
        if not count or result.get('pid')!=pid:
            raise RuntimeError('没有收到本次模型进程的内部采样，不能标为已实测。')
        return dict(result,samples=count)
    finally:
        if proc.poll() is None:
            try:
                proc.wait(2 if (home/'stop').exists() else .5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        reader.join(2)


def run_model(root, key, value, emit, weights=None, cancel=lambda:False, *, audio_b64=None):
    root = Path(root).resolve(strict=True)
    before = _run_resources(inventory(root, weights)[key], value)
    if before['missing']:
        raise FileNotFoundError('缺少 ' + '、'.join(before['missing']))
    uid = uuid.uuid4().hex
    stamp = datetime.now().isoformat(' ', 'milliseconds')
    start = time.perf_counter()
    emit(dict(phase='正在启动独立 CPU 进程', uid=uid, stamp=stamp))
    with tempfile.TemporaryDirectory(prefix='VivianTest-') as tmp:
        home = Path(tmp)
        python = TRAIN if key=='tiny' else PYTHON
        args = [str(python), '-I', '-B', '-u', '-X', 'utf8', str(BASE/'probe.py'), str(root), key, uid]
        env, cwd = environment(home), home
        if key in ('asr','tts','whisper'):
            cwd = GSV
            args[0], args[6] = str(GSV/'runtime/python.exe'), str(BASE/'voice.py')
            args.append(str(home))
            env.update(NLTK_DATA=str(GSV/'runtime/nltk_data'), language='zh_CN',
                       NUMBA_CACHE_DIR=str(home/'numba'), MPLCONFIGDIR=str(home/'mpl'),
                       GRADIO_ANALYTICS_ENABLED='False', HF_HUB_DISABLE_TELEMETRY='1',
                       PATH=os.pathsep.join(map(str,(GSV, GSV/'runtime', Path(os.environ['SYSTEMROOT'])/'System32'))))
        proc = subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                encoding='utf-8', errors='replace', creationflags=subprocess.CREATE_NO_WINDOW)
        with proc.stdin:
            proc.stdin.write(json.dumps(dict(input=value, weight=(weights or {}).get(key),audio_b64=audio_b64))+'\n')
        result = stream(proc, emit, cancel, home, uid, key)
        # The Windows venv launcher can be the parent of the Python worker.
        if result.pop('nonce') != uid or not result['pid']:
            raise RuntimeError('模型结果与这次请求不匹配。')
    if before != _run_resources(inventory(root, weights)[key], value):
        raise RuntimeError('运行期间模型文件发生变化，请重新测试。')
    if 'sampleToken' in before:
        result['sampleToken'] = before['sampleToken']
    return dict(result, key=key, stamp=stamp, uid=uid, input=value,
                token=before['token'], total=round((time.perf_counter()-start)*1000,2))
