"""Hooks installed only in an isolated 3.9 voice worker. No external model files edited."""
from contextlib import contextmanager
import numpy as np
from scope_trace import array, bars, heat, series


@contextmanager
def observe_method(cls,name,after):
    original = getattr(cls,name)
    def measured(self,*a,**kw):
        result = original(self,*a,**kw)
        after(a,result)
        return result
    setattr(cls,name,measured)
    try:
        yield
    finally:
        setattr(cls,name,original)


def whisper(stream, run, args):
    from faster_whisper import WhisperModel
    state = {}
    def encoded(inputs,output):
        features = array(inputs[0])
        h = array(np.asarray(output))[0]
        state['panels'] = [heat('梅尔频谱',features,'频带 × 时间，含补齐区段'),
                           heat('编码器输出',h,'时间位置 × 特征 · CTranslate2 公开边界'),
                           series('各时间位置向量范数',np.linalg.norm(h,axis=-1),'编码器最终输出'),
                           series('通道平均绝对值',np.abs(h).mean(axis=0),'未公开各层注意力或梯度')]
        stream.frame('Whisper · 编码完成',state['panels'],{'位置':h.shape[0],'维度':h.shape[1]})
    def decoded(inputs,output):
        result,logp,temp,ratio = output
        tokens = result.sequences_ids[0]
        if not tokens:
            raise RuntimeError('Whisper 没有返回解码序列')
        stream.frame('Whisper · 解码完成',state['panels'][:3]+[
            series('解码词元编号',tokens,'解码器返回的编号，含时间戳，不表示置信度')
        ],{'词元':len(tokens),'平均对数概率':round(float(logp),4),'温度':float(temp),
           '无语音概率':round(float(result.no_speech_prob),5)})
        state['ready'] = True
    with observe_method(WhisperModel,'encode',encoded),observe_method(WhisperModel,'generate_with_fallback',decoded):
        result = run(args)
    if not state.get('ready'):
        raise RuntimeError('未收到 Whisper 编码与解码采样')
    return result


def paraformer(stream,run,args):
    import torch
    from funasr.models.paraformer.model import Paraformer
    from funasr.models.sanm.encoder import EncoderLayerSANM
    state = dict(layers=[],norms=[])
    def layer(module,inputs,output):
        if not isinstance(module,EncoderLayerSANM):
            return
        x = inputs[0][0]
        h = output[0][0]
        if not state['layers']:
            state['input'] = heat('编码器输入',x,'时间位置 × 输入特征')
        i = len(state['layers'])+1
        state['layers'].append(heat('SANM 编码层 '+str(i),h,'时间位置 × 隐藏通道',20,48))
        state['norms'].append(float(h.detach().float().square().mean().sqrt().item()))
        if i==1 or i%10==0:
            stream.frame('Paraformer · 编码层 '+str(i),[state['input'],state['layers'][-1],
                series('层输出均方根',state['norms'],'按编码层顺序'),
                series('各时间位置范数',torch.linalg.norm(h.float(),dim=-1))
            ],{'已观测层':i,'隐藏维度':h.shape[-1]})
    def predict(inputs,result):
        acoustic,length,alphas,peak = result
        state['cif'] = [series('CIF 帧权重',alphas[0],'按时间累积，达到阈值后形成词元'),
                        series('CIF 累积峰值',peak[0]),heat('声学嵌入',acoustic[0])]
        state['output'] = heat('编码器最终状态',inputs[0][0])
        stream.frame('Paraformer · 声学对齐',[state['input'],state['output'],state['cif'],
                     heat('待解码向量',acoustic[0])],{'预测长度':round(float(length[0]),3)})
    def decode(inputs,result):
        top,ids = result[0][0].max(dim=-1)
        stream.frame('Paraformer · 解码完成',[
            state['input'], [state['output']]+state['layers'],state['cif'],
            [series('逐位置首选概率',top.exp(),'各位置最大概率，未去掉特殊符号'),series('首选词元编号',ids)]
        ],{'编码层':len(state['layers']),'解码位置':len(ids)})
        state['ready'] = True
    handle = torch.nn.modules.module.register_module_forward_hook(layer)
    try:
        with observe_method(Paraformer,'calc_predictor',predict),observe_method(Paraformer,'cal_decoder_with_predictor',decode):
            result = run(args)
    finally:
        handle.remove()
    if result.get('model')!='paraformer' or not state.get('ready') or not state['layers']:
        raise RuntimeError('未取得完整的 Paraformer 层数据或发生模型回退。')
    return result


def synthesize(stream,run,args):
    scope = run.__globals__
    render = scope['render']
    states = dict(ids=[], peaks=[])
    def observe(engine,params,tag):
        model = engine.t2s_model.model
        voice = engine.vits_model
        def token(module,inputs,output):
            logits = output.detach().reshape(-1,output.shape[-1])[-1].float()
            top,ids = logits.softmax(-1).topk(6)
            states['ids'].append(int(ids[0]))
            states['peaks'].append(float(top[0]))
            n = len(states['ids'])
            if n==1 or n%5==0:
                stream.frame('GPT · 语义预测 '+str(n),[
                    series('每步首选概率',states['peaks'],'采样前概率，实际选取的编号可能不同'),
                    series('首选语义编号',states['ids']),
                    series('输出头输入',inputs[0].detach().reshape(-1,inputs[0].shape[-1])[-1]),
                    bars('当前前六名',top,[str(int(i)) for i in ids],'投影原始得分归一化')
                ],{'预测步':n,'词表':logits.numel()})
        def encoder(module,inputs,output):
            states['phonemes'] = heat('SoVITS 编码输出',output[0][0],'通道 × 时间')
        def decoder(module,inputs,output):
            z = inputs[0].detach()[0]
            wave = array(output).flatten()
            bounds = np.linspace(0,len(wave),min(len(wave),256)+1,dtype=int)
            env = np.maximum.reduceat(abs(wave),bounds[:-1])
            stream.frame('SoVITS · 波形解码',[
                [series('GPT 首选概率',states['peaks'],'语义投影头的每步首选概率'),
                 series('GPT 首选编号',states['ids'])],states['phonemes'],
                heat('声码器输入',z,'通道 × 时间'),
                series('生成波形峰值',env,'从生成器直接采集，各等长区间最大绝对值')
            ],{'GPT 步数':len(states['ids']),'生成采样点':len(wave)})
            states['ready'] = True
        handles = []
        try:
            for target,callback in [(model.ar_predict_layer,token),(voice.enc_p,encoder),(voice.dec,decoder)]:
                handles.append(target.register_forward_hook(callback))
            return render(engine,params,tag)
        finally:
            for handle in handles:
                handle.remove()
    scope['render'] = observe
    try:
        result = run(args)
    finally:
        scope['render'] = render
    if not states.get('ready') or not states['ids']:
        raise RuntimeError('未收到同一次 GPT 和 SoVITS 的中间结果')
    return result
