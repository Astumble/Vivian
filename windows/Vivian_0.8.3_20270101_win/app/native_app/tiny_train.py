"""独立实验用的 CPU 字符 Transformer。语料只取本轮显式提供的文本。"""
import torch
from torch import nn
from torch.nn import functional as F

torch.set_num_threads(2)
N = 32
DIM = 48
STEPS = 120


def tokens(text):
    return torch.tensor([vocab[c] for c in text], dtype=torch.long)


def prepare(corpus):
    """全语料建字表，末段留作验证，切分边界只共享一个输入字，不共享目标。"""
    global chars, vocab, train, val, PROBE, model, stats
    text = corpus.strip() if isinstance(corpus,str) else ''
    if not 3 <= len(text) <= 400 or len(set(text)) < 2:
        raise ValueError('请提供 3 至 400 字的本轮训练语料，至少包含两种字符。')
    PROBE = text[-N:]
    chars = sorted(set(text))
    vocab = {c:i for i,c in enumerate(chars)}
    split = len(text)-max(1,round((len(text)-1)*.2))
    def windows(part):
        return tokens(part).unfold(0,min(N+1,len(part)),1)
    train, val = windows(text[:split]), windows(text[split-1:])
    model, stats = Transformer(), []
    return split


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


def train_model():
    optim=torch.optim.AdamW(model.parameters(),lr=.004,weight_decay=.01)
    for step in range(STEPS+1):
        if step:
            model.train()
            batch=train[torch.randint(len(train),(12,))]
            optim.zero_grad(set_to_none=True)
            loss(model(batch[:,:-1]),batch[:,1:]).backward()
            nn.utils.clip_grad_norm_(model.parameters(),1.)
            optim.step()
        if step % 2 == 0:
            model.eval()
            with torch.no_grad():
                def ev(d):
                    return round(float(loss(model(d[:,:-1]),d[:,1:])),6)
                m=dict(step=step,train_loss=ev(train),val_loss=ev(val),lr=optim.param_groups[0]['lr'])
                stats.append(m)


@torch.no_grad()
def generate(prompt, temperature):
    if not prompt or set(prompt)-vocab.keys():
        raise ValueError("请输入本次训练语料中的字符。")
    model.eval()
    text=prompt[-64:]
    for _ in range(30):
        logits=model(tokens(text[-N:])[None])[0,-1]
        p=torch.softmax(logits/max(.1,min(float(temperature),2.)),0)
        c=chars[int(torch.multinomial(p,1))]
        text+=c
        if c=="。":
            break
    return text
