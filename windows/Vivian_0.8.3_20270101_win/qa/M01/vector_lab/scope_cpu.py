"""Tap the model that serves the request, without an additional forward pass."""
import sys
from contextlib import contextmanager
import numpy as np
from scope_trace import bars, heat, norm, points, series


@contextmanager
def returned(function, capture):
    prior = sys.getprofile()
    def tap(frame,event,value):
        if event=='return' and frame.f_code is function.__code__ and value is not None:
            capture(frame.f_locals,value)
        if prior is not None:
            prior(frame,event,value)
    sys.setprofile(tap)
    try:
        yield
    finally:
        sys.setprofile(prior)


def choreography(stream, m, model, x, labels, policy=None, scene=None):
    def capture(local, result):
        h, p, control = result[:3]
        w,b,v,c = local['weights']
        stream.frame('动作网络 · 前向传播', [
            bars('场景与角色输入',x,['打招呼','思考','工作','成功','失败','安慰','空闲','安静',
                 '情绪倾向','唤醒度','情绪延续','重复','忙碌','头部','眼睛','微笑'],'前 8 项代表场景，其余为情绪和角色约束'),
            [series('隐藏层 · tanh',h[0],'28 个单元的真实激活'),series('输出层原始得分',local['z'][0])],
            [heat('输入 → 隐藏层权重',w),heat('隐藏层 → 输出权重',v),series('隐藏偏置',b),series('输出偏置',c)],
            [bars('动作概率',p[0],labels,'网络输出，未经过场景规则'),bars('连续控制量',control[0],['强度','延时','混合'])]
        ],{'权重':model.info['id'],'隐藏层范数':round(norm(h),4),'场景':scene or m.SCENES[np.argmax(x[:8])]})
    # New policies compute the original logits in _evaluate and expose just
    # three outputs via forward. Older policies still compute them in forward.
    evaluate = getattr(m, '_evaluate', m.forward)
    with returned(evaluate,capture):
        if policy is not None:
            return policy.choose(x,scene)
        return model.predict(x)


def train(stream, model):
    history, grads, indices = [], [], []
    # The local line trigger is located from the project's parameter update statement.
    import inspect
    if 'persist' not in inspect.signature(model.fit).parameters:
        raise RuntimeError('当前分类器源码不支持纯内存训练，请使用支持 persist=False 的版本。')
    lines,first = inspect.getsourcelines(model.fit)
    target = next((first+i for i,l in enumerate(lines) if l.strip().startswith('w -=')),None)
    if target is None:
        raise ValueError('未识别到预测模型的参数更新位置，请检查训练器版本。')
    def trace(frame,event,arg):
        if event=='line' and frame.f_lineno==target:
            f = frame.f_locals
            step = f['step']+1
            if step==1 or step%10==0:
                history.append(float(-np.log(np.maximum(f['target'],1e-12)).mean()))
                grads.append(norm(f['grad_w']))
                indices.append(str(step))
                stream.frame('短句训练 · 第 %d 步'%step,[
                    series('交叉熵损失',history,'更新前的训练批次',indices),
                    heat('训练批次隐藏层',f['h'],'行是样本，列是隐藏单元'),
                    [series('输入层梯度范数',grads,'每 10 步采集一次',indices),heat('权重梯度',f['grad_w'])],
                    [heat('更新前输入权重',f['w']),heat('训练样本的分类概率',f['prob'])]
                ],{'训练步':step,'损失':round(history[-1],6),'梯度':round(grads[-1],6)})
        return trace
    def start(frame,event,arg):
        return trace if frame.f_code is model.fit.__code__ else None
    old = sys.gettrace()
    sys.settrace(start)
    try:
        model.fit(persist=False)
    finally:
        sys.settrace(old)


def rank(stream,m,model,value):
    captured = {}
    class Tap:
        def __getattr__(self,name):
            return getattr(np,name)
        def tanh(self,x):
            y = np.tanh(x)
            captured.update(pre=x,hidden=y)
            return y
    def on_rank(f,answer):
        captured.update(p=f['p'],z=f['z'])
    def on_encode(f,encoded):
        captured['x'] = encoded
    original = m.np
    try:
        m.np = Tap()
        with returned(m.Predictor.rank,on_rank),returned(m.encode,on_encode):
            picks = model.rank(value)
    finally:
        m.np = original
    names,w,v,b,_ = model.net
    stream.frame('回复预测 · 分类与拦截',[
        series('输入编码',captured['x'],'短句的一元与二元字符特征'),
        [series('隐藏层 · tanh',captured['hidden']),series('激活前',captured['pre'])],
        [heat('输入权重',w),heat('输出权重',v),bars('原始得分',captured['z'],names)],
        bars('拦截前概率',captured['p'],names,'最终可用候选还需通过语义约束')
    ],{'放行':len(picks),'输出':picks[0]['text'] if picks else '拦截'})
    return picks,captured['p'].tolist()


def personal(stream, lab, query, candidates=None):
    from vivian_agent.application.memory_v7.semantic import SemanticMemory
    from vivian_agent.application.memory_v7.projection import gradient
    sampled = {}
    def keep_projection(locals_,result):
        sampled.update(w=locals_['weights'].copy(),q=locals_['q'].copy(),raw=locals_['point'].copy())
    def keep_gradient(locals_,result):
        sampled.update(grad=result.copy())
    def current():
        now = lab.last
        if not candidates:
            return now
        # The live service thresholds the combined retrieval score. A unit test
        # can inspect its real, pre-threshold personal scores for every supplied
        # candidate without counting an excluded document as a returned hit.
        nodes = [n for n in now['nodes'] if n['id'] in candidates]
        ordered = sorted(nodes,key=lambda n:-n['cos'])
        hits = [dict(id=n['id'],score=n['cos'],rank=i) for i,n in enumerate(ordered,1)]
        return dict(now,nodes=nodes,hits=hits,
                    returned=sum(h['id'] in candidates for h in now['hits']))
    def capture(phase,now):
        nodes = now['nodes']
        names = {n['id']:n['title'] for n in nodes}
        stats = {'节点':len(nodes),'梯度步':now['updates']}
        if candidates:
            stats['实际召回候选'] = now['returned']
        weights = [heat('个人映射权重',sampled['w'],'行是 128 维个人空间，列是 512 维语义空间')]
        if 'grad' in sampled:
            weights.append(heat('最近一次梯度',sampled['grad']))
        if now['learning']:
            item = now['learning'][-1]
            stats.update({'损失':f"{item['loss']:.5g} → {item['remaining']:.5g}",'参数变化':round(item['delta'],6)})
            if not now['updates']:
                stats['训练状态'] = '已满足间隔，未更新权重'
        stream.frame(phase,[
            [series('个人查询向量',sampled['q']),series('基础语义向量',sampled['raw'])],
            weights,points('个人空间投影',[n['pos'][:2] for n in nodes],list(names.values()),
                'M01 固定主成分的前两轴，线段表示位移',[n['prev'][:2] for n in nodes]),
            bars('个人映射余弦排序' if candidates else '本次检索排序',
                 [h['score'] for h in now['hits']],[names[h['id']] for h in now['hits']],
                 '所有本轮候选，实际召回还受工作台检索门槛约束' if candidates else '')
        ],stats)
    with returned(SemanticMemory._personal,keep_projection),returned(gradient,keep_gradient):
        lab.search(query)
        before = current()
        hits = before['hits']
        if len(hits)<2:
            raise ValueError('请换一个能查出两条候选的问题。')
        capture('反馈前 · 本次检索',before)
        if candidates:
            anchor, = lab.load_candidates([query])
            lab.memory.feedback(anchor,hits[1]['id'],hits[0]['id'],source='test')
            lab.search(query,'测试反馈')
        else:
            lab.compare(hits[1]['id'],hits[0]['id'])
        after = current()
        capture('反馈后 · 参数与排名',after)
    return (before,after) if candidates else before


def language(stream,frame):
    tokens,stats = frame['tokens'],frame['metrics']
    heads = [heat(f'第 {i+1} 层 · 头 {j+1}',head,'行关注列',32,32,tokens)
             for i,layer in enumerate(frame['attention']) for j,head in enumerate(layer)]
    paths = [points('隐藏状态 · '+('入口' if i==0 else f'第 {i} 层'),layer,tokens,'M01 固定二维投影')
             for i,layer in enumerate(frame['hidden'])]
    metric = stats[-1]
    curves = []
    for name,attr in [('训练损失','train_loss'),('验证损失','val_loss'),('梯度范数','grad'),('参数改变量','delta')]:
        valid = [m for m in stats if attr in m]
        if valid:
            curves.append(series(name,[m[attr] for m in valid],'横轴为训练步',[str(m['step']) for m in valid]))
    if metric.get('layers'):
        curves.append(bars('逐层梯度',metric['layers'],[f'L{i+1}' for i in range(len(metric['layers']))],
                           '各 Transformer 块反向传播梯度的二范数，裁剪前采集'))
    guesses = [bars(label,[t['probability'] for t in row],[t['token'] for t in row])
               for label,row in [('下一字概率',frame['next_token_topk'])]+
               [(f'第 {i+1} 层的下一字',r) for i,r in enumerate(frame['lens'])]]
    title = '续写 · '+frame['text'] if frame['text'] else f"训练中 · {frame['step']} / {frame['total']}"
    stream.frame(title,[heads,paths,curves,guesses],
        {'训练步':frame['step'],'损失':metric['train_loss'],'验证损失':metric['val_loss']},
        step=frame['step'],loss=metric['train_loss'],val=metric['val_loss'],grad=metric.get('grad'))
