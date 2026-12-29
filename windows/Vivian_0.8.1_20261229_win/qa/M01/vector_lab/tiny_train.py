"""隔离的中文字符 Transformer。仅用合成句子，训练和探针推理均在 CPU 执行。"""
import argparse
import json
from pathlib import Path
import sys
import time

import torch
from torch import nn
from torch.nn import functional as F

sys.path.insert(0, str(Path(__file__).resolve().parent))
from trace_hook import TrainingTrace

torch.set_num_threads(2)
torch.manual_seed(81)
PROBE = "夜航日志：青松号穿过星云，沿着蓝色航线飞向北方的"
N = 32
DIM = 48
STEPS = 120
ships = ["青松号","银杏号","云杉号","海棠号","木棉号","白桦号"]
colors = ["蓝色","银色","紫色","绿色","金色","白色"]
places = ["北方的星港","南方的月台","东方的灯塔","西方的码头"]
events = ["穿过星云","绕过行星","离开月球","越过山谷","穿过薄雾"]
sentences = [f"夜航日志：{ship}{event}，沿着{colors[i]}航线飞向{place}。"
             for i,ship in enumerate(ships) for event in events for place in places]
chars = sorted(set(''.join(sentences)))
vocab = {c:i for i,c in enumerate(chars)}
tokens = lambda text: torch.tensor([vocab[c] for c in text], dtype=torch.long)
# 按整句留出验证样本，相邻输入与目标错开一个字符。
data = torch.stack([tokens(s) for s in sentences])
perm = torch.randperm(len(data))
train, val = data[perm[18:]], data[perm[:18]]


class Block(nn.Module):
    def __init__(self):
        super().__init__()
        self.norm=nn.LayerNorm(DIM)
        self.att=nn.MultiheadAttention(DIM,4,batch_first=True)
        self.ff=nn.Sequential(nn.LayerNorm(DIM),nn.Linear(DIM,96),nn.GELU(),nn.Linear(96,DIM))

    def forward(self,x,mask,inspect):
        h=self.norm(x)
        y,_=self.att(h,h,h,attn_mask=mask,need_weights=inspect,average_attn_weights=False)
        return x+y+self.ff(x+y)


class Transformer(nn.Module):
    def __init__(self):
        super().__init__()
        self.embed=nn.Embedding(len(chars),DIM)
        self.position=nn.Parameter(torch.randn(N,DIM)*.04)
        self.layers=nn.ModuleList(Block() for _ in range(6))
        self.readout=nn.Sequential(nn.LayerNorm(DIM),nn.Linear(DIM,len(chars)))
        self.register_buffer("mask",torch.ones(N,N,dtype=torch.bool).triu(1))

    def forward(self,ids,inspect=False):
        n=ids.shape[1]
        x=self.embed(ids)+self.position[:n]
        for layer in self.layers:
            x=layer(x,self.mask[:n,:n],inspect)
        return self.readout(x)


def loss(logits, target):
    return F.cross_entropy(logits.flatten(0,1),target.flatten())


def magnitude(tensors):
    return float(torch.stack([torch.sum(t*t) for t in tensors]).sum().sqrt())


@torch.no_grad()
def probe(trace, step, prompt, generated=""):
    context=prompt[-N:]
    h,a,handles=[],[],[]
    try:
        handles.append(model.embed.register_forward_hook(lambda m,i,o: h.append(o+model.position[:len(context)])))
        for block in model.layers:
            handles.append(block.att.register_forward_hook(lambda m,i,o:a.append(o[1])))
            handles.append(block.register_forward_hook(lambda m,i,o:h.append(o)))
        logits=model(tokens(context)[None],True)
        trace.capture(step,list(context),a,hidden_states=h,readout=model.readout,
                      decode=chars.__getitem__,logits=logits,metrics=stats,total=STEPS,text=generated)
    finally:
        for handle in handles:
            handle.remove()


def train_model(trace, packaged):
    optim=torch.optim.AdamW(model.parameters(),lr=.004,weight_decay=.01)
    for step in range(STEPS+1):
        tick=time.perf_counter()
        if step:
            model.train()
            batch=train[torch.randint(len(train),(12,))]
            optim.zero_grad(set_to_none=True)
            loss(model(batch[:,:-1]),batch[:,1:]).backward()
            per_layer=[magnitude(p.grad for p in block.parameters()) for block in model.layers]
            grad=float(nn.utils.clip_grad_norm_(model.parameters(),1.))
            before=[p.detach().clone() for p in model.parameters()]
            optim.step()
            delta=magnitude(p.detach()-old for old,p in zip(before,model.parameters()))
        if step % 2 == 0:
            model.eval()
            with torch.no_grad():
                def ev(d):
                    return round(float(loss(model(d[:,:-1]),d[:,1:])),6)
                m=dict(step=step,train_loss=ev(train[:24]),val_loss=ev(val),lr=.004)
                if step:
                    m.update(grad=round(grad,6),delta=round(delta,6),clip=1.,
                             layers=[round(v,6) for v in per_layer],step_ms=round((time.perf_counter()-tick)*1000,2))
                stats.append(m)
            if step % (30 if packaged else 4) == 0:
                probe(trace,step,PROBE)
                if not packaged:
                    time.sleep(.10)  # 节制采样事件，给交互显示留出时间


@torch.no_grad()
def generate(trace, prompt, temperature):
    if not prompt or set(prompt)-vocab.keys():
        raise ValueError("仅支持示例汉字，请试试“夜航日志：青松号”。")
    model.eval()
    text=prompt[:64]
    for _ in range(30):
        logits=model(tokens(text[-N:])[None])[0,-1]
        p=torch.softmax(logits/max(.1,min(float(temperature),2.)),0)
        c=chars[int(torch.multinomial(p,1))]
        text+=c
        probe(trace,STEPS,text,text)
        if c=="。":
            break
        time.sleep(.085)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--package",action="store_true")
    args=parser.parse_args()
    model=Transformer()
    stats=[]
    trace=TrainingTrace(lambda s: print(s,flush=True),"夜航 · TinyGPT")
    train_model(trace,args.package)
    if not args.package:
        print('{"ready":true}',flush=True)
        for line in sys.stdin:
            request=json.loads(line)
            try:
                generate(trace,request["prompt"],request["temperature"])
            except ValueError as exc:
                print(json.dumps(dict(error=str(exc))),flush=True)
            print('{"ready":true}',flush=True)
