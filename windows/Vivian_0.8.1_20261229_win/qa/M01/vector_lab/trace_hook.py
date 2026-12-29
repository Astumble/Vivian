"""可独立复制的 PyTorch 采集器。只记录调用者显式传入的探针，写入 UTF-8 JSONL。"""
import json
from pathlib import Path
import time
import torch


class TrainingTrace:
    def __init__(self, output, model_name, run_id=None):
        self.output, self.name = output, model_name
        self.run_id = run_id or str(time.time_ns())
        self.basis = None

    @torch.no_grad()
    def capture(self, step, tokens, attentions, *, hidden_states=None, readout=None,
                decode=str, logits=None, metrics=(), total=0, text=""):
        """attentions 为逐层 [B,H,T,T]，hidden_states 为逐层 [B,T,D]，只取样本 0。"""
        n = len(tokens)
        if not 1 <= n <= 256 or attentions is None:
            raise ValueError("探针需要 1 到 256 个词元和逐头注意力")
        att = []
        heads = None
        for tensor in attentions:
            if tensor is None or tensor.ndim != 4 or tuple(tensor.shape[-2:]) != (n,n):
                raise ValueError("请提供未合并注意力头的 [B,H,T,T] 张量")
            if heads is None:
                heads = tensor.shape[1]
            if tensor.shape[1] != heads or not 1 <= heads <= 128:
                raise ValueError("每层请保留相同数量的头，最多 128 头")
            if len(att)>=96 or (len(att)+1)*heads*n*n>950000:
                raise ValueError("注意力快照过大，请缩短探针或减少采样层")
            att.append(tensor[0].detach().float().cpu().numpy().astype('float64').round(6).tolist())
        if not att:
            raise ValueError("未采集注意力，请在探针前向时开启模型的注意力输出")

        def top(z):
            p = torch.softmax(z.float(), -1).flatten()
            values, ids = p.topk(min(len(p),5))
            return [dict(token=str(decode(i)), probability=round(v,7))
                    for i, v in zip(ids.tolist(),values.tolist())]

        hidden, lens = [], []
        if hidden_states is not None:
            states = list(hidden_states)
            if len(states) not in (len(att), len(att)+1):
                raise ValueError("请传入每层输出，可附带入口嵌入")
            if readout is not None:
                lens = [top(readout(h[0,-1])) for h in states[-len(att):]]
            x = torch.stack([h[0].detach().float().cpu() for h in states])
            if x.shape[1]!=n or x.shape[-1]<2:
                raise ValueError("隐藏状态维度与词元不一致")
            # 同次训练所有快照共用首帧的二维投影。
            if self.basis is None:
                m=x.flatten(0,1)
                origin=m.mean(0)
                # 单层单词元没有两个主方向，退回固定的前两维。
                if len(m)<2:
                    basis=torch.eye(m.shape[1],2,dtype=m.dtype)
                else:
                    basis=torch.linalg.svd(m-origin,full_matrices=False).Vh[:2].T
                self.basis=origin,basis
            center, axes=self.basis
            hidden=((x-center)@axes).numpy().astype('float64').round(5).tolist()
        frame=dict(event="attention_snapshot",model=self.name,run_id=self.run_id,step=int(step),
                   total=int(total),tokens=list(tokens),attention=att,hidden=hidden,lens=lens,
                   next_token_topk=top(logits[0,-1]) if logits is not None else (lens[-1] if lens else []),
                   metrics=list(metrics),text=text)
        line=json.dumps(frame,ensure_ascii=False,separators=(",",":"),allow_nan=False)
        if len(line.encode("utf-8"))+2>5*1024*1024:
            raise ValueError("快照超过 5 MiB，请缩短探针或指标历史")
        if callable(self.output):
            self.output(line)
        else:
            with Path(self.output).open("a",encoding="utf-8") as file:
                file.write(line+"\n")
        return frame
