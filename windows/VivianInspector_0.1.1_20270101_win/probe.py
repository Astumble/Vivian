"""One offline request per process. Only report results returned by the live models."""
from pathlib import Path
import hashlib
import inspect
import json
import os
import re
import sys
import time

root, key, nonce = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
home = Path.cwd()
scope_dir = root/'qa/M01/vector_lab'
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


def continuous(logic, decision, policy, text):
    """Observe one actual plan without starting a live character, audio or a camera."""
    from native_app.live2d import generator
    from native_app.interaction import affect_model
    from scope_trace import heat, series
    seen = {}
    affect = None
    if text:
        sample = affect_model.expression(affect_model.text_point(text))
        if sample is not None:
            now = time.monotonic()
            affect = affect_model.fuse({1:(now,sample)},now,1)

    def watch(local, result):
        hidden, raw, _ = result
        seen.update(inputs=local["x"].copy(), hidden=hidden.copy(), raw=raw.copy())

    # The installed profile is the standard fish model. This child has an empty calibration directory.
    with cpu.returned(generator._forward, watch):
        plan = logic.plan("fish", decision, None, None, policy.text_shape(text), affect)
    frames = plan["frames"]
    if not seen or len(frames)!=len(seen["inputs"]):
        raise RuntimeError("没有取得与本次控制点相符的生成器计算过程。")
    time_axis = [f"{p['time']:.3f}s" for p in frames]
    angles = [p["values"]["AngleX"] for p in frames]
    controls = list(frames[0]["values"])
    mapped = [[p["values"][name] for name in controls] for p in frames]
    info = {"控制点数":len(frames),"计划秒数":round(plan["duration"],3),
            "头 X 最小角":round(min(angles),4),"头 X 最大角":round(max(angles),4)}
    if affect:
        info.update({"文字倾向估计":round(affect["valence"],4),
                     "文字活跃度":round(affect["arousal"],4)})
    w,_,u,_ = logic.motions.active[1]["weights"]
    stream.frame("连续动作 · 参数生成", [
        [heat("输入 × 相位",seen["inputs"],"行是 17 个时刻，列是 8 个信号与 4 个相位量"),
         heat("输入层权重",w)],
        [heat("隐藏层 · tanh",seen["hidden"],"17 个时刻 × 32 个实际激活"),
         heat("输出层权重",u)],
        [heat("生成网络原始输出",seen["raw"],"包络和角色幅度映射前的 10 个控制量"),
         heat("动作计划",mapped,"按角色参数缩放后的控制点")],
        [series("头 X 计划角度",angles,"角度 · 生成结果，未启动渲染器",time_axis),
         *[series(name,[p["values"][name] for p in frames],"计划参数，未启动渲染器",time_axis)
           for name in controls if name!="AngleX"]]
    ], info)
    return info


def stage():
    from native_app.live2d import learning as m, policy, profile
    folder = weight or Path(m.__file__).parent/'seed'
    brain = m.Brain(folder)
    if brain.weights is None:
        raise RuntimeError('没有有效的动作权重，已阻止规则回退。')
    # Use the installed model's public parameter catalogue. Never read a desktop session.
    manifest = profile.read(profile.home()/'web/data/model-profile.json')
    allowed = {p['id'] for p in manifest['parameters']} - set(manifest['physicsOutputIds'])
    ranges = {p['id'] for p in manifest['allParameters'] if p['id'] in allowed}
    modern = "motions" in inspect.signature(policy.Policy).parameters
    if modern:
        from native_app.live2d.choreography import Motions
        logic = policy.Policy(brain, home, Motions(home))
    else:
        logic = policy.Policy(brain, home)
    scene,mood = policy.meaning('',value) if value in m.SCENES else policy.meaning(value,'idle')
    x = logic.features(ranges,scene,mood,False,False)
    send(phase='动作网络前向计算 · '+brain.info['id'])
    labels = ['欢迎','思考','专注','庆祝','担心','安慰','观察','静止']
    decision, ms = measure(cpu.choreography, stream, m, brain, x, labels, logic, scene)
    answer = decision['output']
    bars = list(zip(labels, answer['scores']))
    stats = dict(zip(['强度','延时','混合'], [round(n,4) for n in answer['controls']]))
    stats.update({'场景':scene,'策略动作':decision['action'],'策略依据':decision['reason'],
                  '网络首选':max(bars,key=lambda b:b[1])[0]})
    note = '柱图为分类概率。'
    if modern and decision['action']!='still':
        send(phase='正在生成本次动作参数')
        detail, elapsed = measure(continuous, logic, decision, policy, '' if value in m.SCENES else value)
        stats.update(detail)
        stats['生成权重']=proof(Path(m.__file__).parent/'seed/continuous-v1.json')[:12]
        ms += elapsed
        note += '第二帧显示生成器的实际输入、隐藏状态及计划曲线。'
    elif modern:
        note += '本次策略要求静止，未调用连续生成器。'
    else:
        note += '所选程序仅提供动作分类。'
    return dict(title=labels[m.ACTIONS.index(decision['action'])], bars=bars, ms=ms,
                model=answer['id'], fingerprint=proof(folder/(answer['id']+'.json')),
                note=note+'单测不驱动桌面角色，实际绘制请在现场监测核对。',
                stats=stats)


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
        labels,w,v,b,_ = model.net
        digest = hashlib.sha256(json.dumps(labels,ensure_ascii=False).encode('utf-8'))
        for matrix in (w,v,b):
            digest.update(matrix.tobytes())
        fingerprint = digest.hexdigest()
    else:
        fingerprint = proof(model.root/(model.report['id']+'.npz'))
    return dict(title=picks[0]['text'] if picks else '候选已拦截', bars=bars, ms=ms, stats=stats,
                model=('所选模型 ' if weight else '现场训练 ')+model.report['id'][:12],
                fingerprint=fingerprint,
                note=('只读所选权重。' if weight else '用项目内置短句在内存中训练，指纹来自分类标签与本轮权重。')+
                     '下图显示拦截前的概率。候选不会播放，也不会写入历史。')


def retrieval_input():
    query,*choices = [line.strip() for line in value.splitlines() if line.strip()]
    if not choices:
        choices = [x.strip() for x in re.split('[，,。.；;！？!?]+',query) if x.strip()]
    choices = list(dict.fromkeys(choices))
    if not 2<=len(choices)<=32:
        raise ValueError('第一行输入查询，另起行输入 2 至 32 条不同候选。')
    return query,choices


def bge():
    query, choices = retrieval_input()
    from vivian_agent.application.memory_v7.semantic import LocalBGE
    model = LocalBGE(root/'models/bge-small-zh-v1.5')
    send(phase='正在加载 ONNX 并计算句向量')
    matrix = model.encode(choices)
    model.model = onnx_tap.TextProbe(stream,model)
    out, ms = measure(lambda:model.encode([query],query=True)[0])
    scores = sorted([(x, float(out @ v)) for x,v in zip(choices,matrix)],key=lambda x:-x[1])
    return dict(title=scores[0][0], bars=scores, ms=ms, stats={'维度':len(out),'候选':len(choices),
                '最高相似度':round(scores[0][1],4)}, model=model.version, fingerprint=proof(model.folder/'model.onnx'),
                note='仅用本次输入的查询和候选计算余弦相似度。四个编码层在同一次 ONNX 调用中返回，逐层显示，未测量单层耗时。')


def memory():
    query,choices = retrieval_input()
    from qa.M01.vector_lab.lab import Lab, validate
    validate(query)
    for choice in choices:
        validate(choice)
    if not hasattr(Lab,'load_candidates'):
        raise RuntimeError('请使用支持纯内存候选索引的 M01 版本。旧版持久索引已禁用。')
    lab = Lab(None, lambda frame:None, lambda text:send(phase=text))
    try:
        send(phase=f'仅索引本轮候选 · {len(choices)} 条 · 内存数据库')
        lab.monitor.enabled = False
        try:
            ids = lab.load_candidates(choices)
        finally:
            lab.monitor.enabled = True
        (before,now),ms = measure(cpu.personal,stream,lab,query,ids)
        hits = before['hits']
        if now['engine']!='local-bge' or not now['learning']:
            raise ValueError('没有捕获到有效的 BGE 与个人映射梯度，请换一组候选。')
        nodes = {n['id']:n for n in now['nodes']}
        stats = {'节点':len(before['nodes']), '梯度步数':now['updates'],'反馈前实际召回':before['returned'],
                 '反馈后实际召回':now['returned'],
                 '参数变化':round(sum(s['delta'] for s in now['learning']),7)}
        rank = next(h['rank'] for h in now['hits'] if h['id']==hits[1]['id'])
        return dict(title='第二条候选的排名  2 → '+str(rank), ms=ms, stats=stats,
                    bars=[[nodes[h['id']]['title'],float(h['score'])] for h in now['hits']],
                    nodes=now['nodes'], model='M01 · BGE 512 → 个人映射 128',
                    fingerprint=proof(lab.model.folder/'model.onnx'),
                    note='按本轮个人向量余弦排序，对第二名提交正反馈，对第一名提交负反馈。工作台实际召回仍受检索门槛约束。测试反馈只在内存中计算。')
    finally:
        lab.close()


def tiny():
    send(phase='M01 独立实验 · 仅使用本次输入训练字符模型')
    from qa.M01.vector_lab import tiny_train as t
    split = t.prepare(value)
    latest = {}
    def capture(line):
        frame = json.loads(line)
        latest.update(frame)
        cpu.language(stream,frame)
    trace = t.TrainingTrace(capture,'M01 · TinyGPT · 本轮语料')
    t.train_model(trace,False)
    _, ms = measure(t.generate,trace,t.PROBE,.8)
    if not latest.get('text'):
        raise RuntimeError('没有收到生成帧')
    sha = hashlib.sha256()
    for w in t.model.parameters():
        sha.update(w.detach().cpu().numpy().tobytes())
    m = t.stats[-1]
    return dict(title=latest['text'], model='M01 · 独立 TinyGPT / '+latest['run_id'][:12], ms=ms,
                stats={'训练步':m['step'],'验证损失':m['val_loss'],'更新量':m['delta'],
                       '训练目标字数':split-1,'留出目标字数':len(value)-split,'字表大小':len(t.chars)},
                bars=[[i['token'],i['probability']] for i in latest['next_token_topk']],
                fingerprint=sha.hexdigest(), note='M01 独立实验，仅用本轮输入建字表并从头训练，末段留作验证。用末 32 字内的上下文续写。柱图是下一字概率，不能代表工作台的远程大模型。')
def acoustic():
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from probe_audio import audio_input
    from native_app.interaction.audio import resample
    from native_app.gsv_training import timbre, voicing
    name,_,rate,x = audio_input(root,value,request.get('audio_b64'))
    if key=='cam':
        send(phase='正在计算两个片段的说话人向量')
        _,_,ref_rate,ref = audio_input(root,'1')
        result, ms = measure(onnx_tap.compare, stream,timbre,x,rate,ref,ref_rate)
        if result['score'] is None:
            raise RuntimeError(result['reason'])
        return dict(title=f"余弦相似度 {result['score']:.4f}", ms=ms, model='CAM++ / ONNX',
                    fingerprint=proof(timbre.VOICE_MODEL), stats={'相似度':result['score'],'参考片段':'01',
                    '测试片段':name}, note='以合成音 01 为参考，最后一帧显示本轮待测音。相似度仅用于检查音色一致性。')
    send(phase='正在逐帧运行 Silero VAD')
    detector = voicing.Detector()
    x = resample(x, rate, 16000)
    data, ms = measure(onnx_tap.detect,stream,detector,x)
    speech_frames = sum(p>=.5 for p in data)
    return dict(title=f'{speech_frames} / {len(data)} 帧检测到语音', ms=ms, model='Silero VAD / ONNX',
                fingerprint=proof(voicing.MODEL), stats={'语音帧':speech_frames,'峰值':round(max(data),4),'帧长':'32 ms','测试片段':name},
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
