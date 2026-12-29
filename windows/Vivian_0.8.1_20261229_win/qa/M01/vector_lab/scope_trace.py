"""In-process M01 measurements, for the current invocation only (Python 3.9+)."""
import os
import time
import numpy as np


def array(x):
    if hasattr(x,'detach'):
        x = x.detach().float().cpu().numpy()
    a = np.asarray(x,dtype=np.float64)
    if not a.size or not np.isfinite(a).all():
        raise ValueError('内部张量为空或非有限值')
    return a


def heat(name, x, note='', rows=32, cols=64, labels=None):
    a = array(x)
    mat = a.reshape(-1,a.shape[-1])
    ri,ci = [np.linspace(0,n-1,min(n,k),dtype=int) for n,k in zip(mat.shape,(rows,cols))]
    return dict(name=name, kind='heat', shape=list(a.shape), note=note, labels=labels,
                ri=ri.tolist(), ci=ci.tolist(), values=mat[np.ix_(ri,ci)].round(6).tolist())


def series(name, x, note='', labels=None, kind='curve'):
    a = array(x).flatten()
    return dict(name=name,kind=kind,shape=[len(a)],note=note,
                values=a.round(6).tolist(),labels=labels)


def bars(name, x, labels, note=''):
    return series(name,x,note,labels,'bars')


def points(name, coords, labels, note='', previous=None):
    return dict(name=name,kind='points',shape=list(np.shape(coords)),note=note,labels=labels,
                values=array(coords).round(6).tolist(),previous=previous)


def norm(x):
    return float(np.linalg.norm(array(x)))


class Stream:
    def __init__(self, send, key, uid):
        self.send, self.key, self.uid = send, key, uid
        self.start = time.perf_counter()
        self.seq = 0

    def frame(self,title,panels,metrics=None,**extra):
        blocks = [p if isinstance(p,list) else [p] for p in panels]
        if len(blocks)!=4 or not all(blocks):
            raise ValueError('M01 未收到完整的一组采样')
        self.seq += 1
        scope = dict(uid=self.uid,key=self.key,pid=os.getpid(),seq=self.seq,title=title,
                     ms=round((time.perf_counter()-self.start)*1000,2),panels=blocks,
                     metrics=metrics or {})
        self.send(phase=title,scope=scope,**extra)
