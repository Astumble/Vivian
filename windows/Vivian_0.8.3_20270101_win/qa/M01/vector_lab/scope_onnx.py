"""Expose existing ONNX graph values on the inference that supplies the answer."""
import hashlib
from pathlib import Path
import runpy
import numpy as np
from scope_trace import heat, norm, series

PROTO = Path('D:/Tools/GPT-SoVITS/runtime/Lib/site-packages/onnx/onnx_ml_pb2.py')


def observed(path, digest, select):
    import onnxruntime as ort
    if not PROTO.is_file():
        raise RuntimeError('缺少本机 ONNX 图描述组件，无法采样隐藏层。')
    proto = runpy.run_path(str(PROTO))
    source = path.read_bytes()
    if hashlib.sha256(source).hexdigest()!=digest:
        raise RuntimeError('模型文件校验失败。')
    model = proto['ModelProto']()
    model.ParseFromString(source)
    outputs = select(model.graph.node)
    names = {n.output[0] for n in model.graph.node}
    for name in outputs:
        if name not in names:
            raise RuntimeError('当前模型缺少指定观测节点 '+name)
        extra = model.graph.output.add()
        extra.name = name
        extra.type.tensor_type.elem_type = proto['TensorProto'].FLOAT
    cfg = ort.SessionOptions()
    cfg.intra_op_num_threads = 2
    cfg.inter_op_num_threads = 1
    return ort.InferenceSession(model.SerializeToString(),cfg,providers=['CPUExecutionProvider'])


class TextProbe:
    def __init__(self,stream,model):
        self.stream = stream
        self.tokenizer = model.tokenizer
        def layers(nodes):
            self.attention = [n.output[0] for n in nodes if n.op_type=='Softmax']
            self.states = [n.output[0] for n in nodes if '/output/LayerNorm/Add_1_output' in n.output[0]
                           and '/attention/' not in n.output[0]]
            if len(self.states)+1!=len(self.attention) or not self.attention:
                raise RuntimeError('BGE 层结构发生变化')
            return self.attention+self.states
        self.session = observed(model.folder/'model.onnx',
               '69a0b846f4f116b5e6aabf9546ea6754d02264f3211a13a1bd69b31b8040749a',layers)

    def run(self,names,feed):
        # One synchronous ONNX call. Hidden states are returned together, not timed per layer.
        result = self.session.run(None,feed)
        layers = len(self.attention)
        attention = result[1:layers+1]
        states = result[layers+1:]+result[:1]
        tokens = [self.tokenizer.id_to_token(int(t)) or str(t) for t in feed['input_ids'][0]]
        for i,(att,h) in enumerate(zip(attention,states),1):
            heads = [heat('注意力 · 头 '+str(j+1),a,'行关注列 · 同次 ONNX 返回',48,48,tokens)
                     for j,a in enumerate(att[0])]
            self.stream.frame(f'BGE · 编码层 {i} / {layers}',[
                heads,heat('词元隐藏状态',h[0],'行是查询词元，列是特征维度',48,64,tokens),
                series('首词元向量',h[0,0],'最后一层经归一化用于检索'),
                series('各词元收到的平均关注',att[0].mean(axis=(0,1)),'跨头和查询位置平均',tokens)
            ],{'层':i,'注意力头':len(heads),'词元':len(tokens),'特征维度':h.shape[-1]})
        return result[:1]


class SpeakerProbe:
    def __init__(self,stream,timbre):
        self.stream, self.index = stream, 0
        def taps(nodes):
            gates = [n.output[0] for n in nodes if n.op_type=='Sigmoid']
            chosen = [next(n for n in reversed(gates) if f'/block{i}/' in n) for i in (1,2,3)]
            return chosen + [f'/xvector/transit{i}/linear/Conv_output_0' for i in (1,2,3)]
        self.session = observed(timbre.VOICE_MODEL,timbre.SHA256,taps)

    def run(self,names,feed):
        results = self.session.run(None,feed)
        self.index += 1
        role = '参考音' if self.index==1 else '测试音'
        features = feed['x'][0]
        embed = results[0][0]
        self.stream.frame('CAM++ · '+role,[
            heat('梅尔滤组特征',features,'行是时间帧，列是频带'),
            [heat(f'门控 · 块 {i+1}',a[0],'块末的 Sigmoid，行是通道') for i,a in enumerate(results[1:4])],
            [heat(f'卷积输出 · 过渡层 {i+1}',a[0],'行是通道，列是时间') for i,a in enumerate(results[4:])],
            series('说话人向量',embed,'归一化前的网络输出')
        ],{'音频':role,'时间帧':len(features),'嵌入维度':len(embed),'范数':round(norm(embed),3)})
        return results[:1]


def compare(stream,timbre,x,rate,ref,ref_rate):
    session = SpeakerProbe(stream,timbre)
    factory = timbre._model
    try:
        timbre._model = lambda:session
        # Cosine is symmetric. Encode the fixed reference first so that the
        # latest displayed frame always belongs to the actual input.
        return timbre.compare(ref,ref_rate,x,rate)
    finally:
        timbre._model = factory


def detect(stream,detector,x):
    values, volume = [],[]
    count = len(x)//512
    for i in range(count):
        chunk = x[512*i:512*i+512]
        values.append(detector.feed(chunk))
        volume.append(float(np.sqrt(np.mean(chunk**2))))
        if i%8==0 or i+1==count:
            stream.frame(f'语音检测 · 帧 {i+1} / {count}',[
                [series('输入能量 · RMS',volume,'时间步长 32 毫秒'),
                 series('当前帧能量',np.sqrt(np.mean(chunk.reshape(-1,16)**2,axis=1)),'每毫秒的均方根')],
                heat('循环隐藏状态 h',detector.h[:,0,:],'两层各 64 个单元'),
                heat('循环记忆状态 c',detector.c[:,0,:],'跨帧传递的记忆'),
                series('逐帧语音概率',values,'本次判别阈值为 0.5')
            ],{'当前帧':i+1,'累计毫秒':(i+1)*32,'语音概率':round(values[-1],5)})
    return values
