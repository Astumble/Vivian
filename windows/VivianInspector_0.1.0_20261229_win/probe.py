"""One offline request per process. Only report results returned by the live models."""
from pathlib import Path
import hashlib
import json
import os
import sys
import time

root, key, nonce = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
home = Path.cwd()
scope_dir = Path(__file__).resolve().parents[1]/'Vivian_0.8.1_20261229_win/qa/M01/vector_lab'
sys.path.insert(0,str(scope_dir))
from scope_trace import Stream
import scope_cpu as cpu
import scope_onnx as onnx_tap
sys.path[:0] = [str(root/p) for p in ('.','app','app/src','harness/python/sdk/src')]
request = json.loads(sys.stdin.readline())
value = request['input'].strip()
weight = Path(request['weight']) if request.get('weight') else None


def send(**fields):
    fields['pid'] = os.getpid()
    print('VTEST '+json.dumps(fields, ensure_ascii=False, allow_nan=False), flush=True)


def measure(action, *args):
    t = time.perf_counter()
    result = action(*args)
    return result, round((time.perf_counter()-t)*1000, 4)


def proof(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def stage():
    from native_app.live2d import learning as m
    folder = weight or Path(m.__file__).parent/'seed'
    brain = m.Brain(folder)
    if brain.weights is None:
        raise RuntimeError('没有有效的动作权重，已阻止规则回退。')
    i = m.SCENES.index(value)
    x = [float(j == i) for j in range(8)] + [m.VALENCE[i], m.ENERGY[i], 0,0,0,1,1,1]
    send(phase='动作网络前向计算 · '+brain.info['id'])
    labels = ['欢迎','思考','专注','庆祝','担心','安慰','观察','静止']
    answer, ms = measure(cpu.choreography, stream, m, brain, x, labels)
    bars = list(zip(labels, answer['scores']))
    return dict(title=max(bars, key=lambda b:b[1])[0], bars=bars, ms=ms,
                model=answer['id'], fingerprint=proof(folder/(answer['id']+'.json')),
                note='16 维输入 → 28 个隐藏单元 → 8 个动作和 3 个控制量。仅展示网络输出。',
                stats=dict(zip(['强度','延时','混合'], [round(n,4) for n in answer['controls']])))


def predict():
    from native_app.interaction import predict as m
    model = m.Predictor(weight or home/'fresh')
    if not weight:
        send(phase='用内置短句现场训练 · 200 步')
        cpu.train(stream,model)
    if model.net is None:
        raise RuntimeError('未加载预测网络，已阻止规则回退。')
    send(phase='测量网络概率与确认门槛')
    (picks,scores), ms = measure(cpu.rank,stream,m,model,value)
    if not scores:
        raise RuntimeError('没有捕获到网络输出。')
    bars = sorted(zip(model.net[0],scores), key=lambda b:-b[1])
    stats = {'首选概率':f'{bars[0][1]*100:.2f}%','允许候选':len(picks)}
    if not weight:
        stats['训练句数'] = model.report['training']
        stats['留出准确率'] = f"{model.report['accuracy']*100:.1f}%"
    return dict(title=picks[0]['text'] if picks else '候选已拦截', bars=bars, ms=ms, stats=stats,
                model=('所选模型 ' if weight else '现场训练 ')+model.report['id'][:12],
                fingerprint=proof(model.root/(model.report['id']+'.npz')),
                note='下图显示拦截前的概率。候选不会播放，也不会写入历史。')


def bge():
    from vivian_agent.application.memory_v7.semantic import LocalBGE
    model = LocalBGE(root/'models/bge-small-zh-v1.5')
    choices = ['周报怎么排版？','飞船正沿着航线前进。','封面图片用哪种文件格式？','机器人机身是什么颜色？','会议等会儿开始。']
    send(phase='正在加载 ONNX 并计算句向量')
    matrix = model.encode(choices)
    model.model = onnx_tap.TextProbe(stream,model)
    out, ms = measure(lambda:model.encode([value],query=True)[0])
    scores = sorted([(x, float(out @ v)) for x,v in zip(choices,matrix)],key=lambda x:-x[1])
    return dict(title=scores[0][0], bars=scores, ms=ms, stats={'维度':len(out),'候选':len(choices),
                '最高相似度':round(scores[0][1],4)}, model=model.version, fingerprint=proof(model.folder/'model.onnx'),
                note='用本次查询向量和五句合成候选计算余弦相似度。数值范围为 −1 到 1。')


def memory():
    from qa.M01.vector_lab.lab import Lab
    lab = Lab(home, lambda frame:None, lambda text:send(phase=text))
    try:
        lab.seed()
        before,ms = measure(cpu.personal,stream,lab,value)
        hits = before['hits']
        now = lab.last
        if now['engine']!='local-bge' or not now['learning']:
            raise ValueError('没有捕获到有效的 BGE 与个人映射梯度，请换一组候选。')
        nodes = {n['id']:n for n in now['nodes']}
        stats = {'节点':len(before['nodes']), '梯度步数':len(now['learning']),
                 '参数变化':round(sum(s['delta'] for s in now['learning']),7)}
        rank = next((h['rank'] for h in now['hits'] if h['id']==hits[1]['id']), '前五外')
        return dict(title='第二条候选的排名  2 → '+str(rank), ms=ms, stats=stats,
                    bars=[[nodes[h['id']]['title'],float(h['score'])] for h in now['hits']],
                    nodes=now['nodes'], model='M01 · BGE 512 → 个人映射 128',
                    fingerprint=proof(lab.model.folder/'model.onnx'),
                    note='只在临时工作区把第二条选为更相关。图中是本次观察台采集的投影和反馈后得分。')
    finally:
        lab.close()


def tiny():
    send(phase='正在加载 PyTorch 与原观察台的训练器')
    from qa.M01.vector_lab import tiny_train as t
    if set(value)-t.vocab.keys() or len(value)>32:
        raise ValueError('仅支持训练词表内的 1 至 32 个字。请试“夜航日志：青松号”。')
    t.model, t.stats = t.Transformer(), []
    latest = {}
    def capture(line):
        frame = json.loads(line)
        latest.update(frame)
        cpu.language(stream,frame)
    trace = t.TrainingTrace(capture,'夜航 · TinyGPT')
    t.train_model(trace,False)
    _, ms = measure(t.generate,trace,value,.8)
    if not latest.get('text'):
        raise RuntimeError('没有收到生成帧')
    sha = hashlib.sha256()
    for w in t.model.parameters():
        sha.update(w.detach().cpu().numpy().tobytes())
    m = t.stats[-1]
    return dict(title=latest['text'], model='夜航 · TinyGPT / '+latest['run_id'][:12], ms=ms,
                stats={'训练步':m['step'],'验证损失':m['val_loss'],'更新量':m['delta']},
                bars=[[i['token'],i['probability']] for i in latest['next_token_topk']],
                fingerprint=sha.hexdigest(), note='使用本轮新训练的六层字符模型。柱图为最后一帧的下一字概率。')
def sample(index):
    if not str(index) in tuple('12345678'):
        raise ValueError('请选择合成测试语音')
    return root/f'reports/gsv_training/samples/fixture-0{index}.wav'


def acoustic():
    from native_app.interaction.audio import read_wav, resample
    from native_app.gsv_training import timbre, voicing
    rate, x = read_wav(sample(value))
    if key=='cam':
        send(phase='正在计算两个片段的说话人向量')
        ref_rate, ref = read_wav(sample(1))
        result, ms = measure(onnx_tap.compare, stream,timbre,x,rate,ref,ref_rate)
        if result['score'] is None:
            raise RuntimeError(result['reason'])
        return dict(title=f"余弦相似度 {result['score']:.4f}", ms=ms, model='CAM++ / ONNX',
                    fingerprint=proof(timbre.VOICE_MODEL), stats={'相似度':result['score'],'参考片段':'01',
                    '测试片段':'0'+value}, note='两条均为合成测试音。相似度仅用于检查音色一致性。')
    send(phase='正在逐帧运行 Silero VAD')
    detector = voicing.Detector()
    x = resample(x, rate, 16000)
    data, ms = measure(onnx_tap.detect,stream,detector,x)
    speech_frames = sum(p>=.5 for p in data)
    return dict(title=f'{speech_frames} / {len(data)} 帧检测到语音', ms=ms, model='Silero VAD / ONNX',
                fingerprint=proof(voicing.MODEL), stats={'语音帧':speech_frames,'峰值':round(max(data),4),'帧长':'32 ms'},
                curve=data, note='按时间显示每帧的语音概率，统计阈值为 0.5。')


def offline(event, args):
    if event in ('socket.connect','socket.getaddrinfo'):
        raise PermissionError('本地测试禁止联网')


sys.addaudithook(offline)
stream = Stream(send,key,nonce)
try:
    send(phase='正在加载当前目录的模型和代码')
    if not value or len(value)>400:
        raise ValueError('请输入 1 至 400 字的测试文本。')
    result = dict(stage=stage, predict=predict, memory=memory, bge=bge, tiny=tiny,
                  cam=acoustic, vad=acoustic)[key]()
    send(result=dict(result, nonce=nonce, pid=os.getpid()))
except Exception as exc:
    send(error=type(exc).__name__+' · '+str(exc)[:220])
    raise SystemExit(1)
