"""Local file protocol shared with the CPU lab. No checkpoint deserialization."""
from collections import deque
import json
import math
from pathlib import Path

MAX_FRAME = 5 * 1024 * 1024
METRICS = ("train_loss", "val_loss", "grad", "clip", "delta", "lr", "step_ms")


def number(x):
    if type(x) not in (float, int) or not math.isfinite(x):
        raise ValueError("数值无效")
    return x


def token(x):
    if not isinstance(x, str) or len(x) > 128:
        raise ValueError("词元格式错误")
    return x


def probability(x):
    if not 0 <= number(x) <= 1:
        raise ValueError("概率必须在 0 到 1 之间")
    return x


def top(items):
    return [dict(token=token(v["token"]), probability=probability(v["probability"])) for v in items[:10]]


def metrics(r):
    if not isinstance(r, dict) or "step" not in r:
        raise ValueError("指标需要提供 step")
    values = {key: number(r[key]) for key in METRICS if r.get(key) is not None}
    if "loss" in r and "train_loss" not in values:
        values["train_loss"] = number(r["loss"])
    if isinstance(r.get("layers"), list):
        values["layers"] = [number(x) for x in r["layers"][:256]]
    return dict(step=int(number(r["step"])), **values)


def normalize(row):
    if not isinstance(row, dict) or not isinstance(row.get("tokens"),list) or not isinstance(row.get("attention"),list):
        raise ValueError("请提供包含 tokens 与 attention 数组的快照")
    tokens = [token(t) for t in row["tokens"]]
    size = len(tokens)
    layers = row["attention"]
    if not layers or not 1 <= size <= 256 or not layers[0]:
        raise ValueError("需要完整的注意力张量与 1 到 256 个词元")
    heads = len(layers[0])
    if len(layers) > 96 or heads > 128 or len(layers)*heads*size*size > 950000:
        raise ValueError("快照过大，请缩短训练探针或减少采样层数")
    for layer in layers:
        if len(layer) != heads:
            raise ValueError("层间注意力头数量不一致")
        for head in layer:
            if len(head) != size:
                raise ValueError("注意力行数与词元不符")
            for line in head:
                if len(line) != size:
                    raise ValueError("注意力列数与词元不符")
                for value in line:
                    if value is not None:
                        probability(value)
    lens = [top(group) for group in row.get("lens", [])]
    hidden = row.get("hidden", [])
    if hidden:
        if len(hidden) not in (len(layers), len(layers)+1):
            raise ValueError("隐藏状态层数不匹配")
        for layer in hidden:
            if len(layer) != size or any(len(pt) != 2 for pt in layer):
                raise ValueError("hidden 需要按层提供每个词元的 XY 投影")
            for x, y in layer:
                number(x), number(y)
    if lens and len(lens) != len(layers):
        raise ValueError("逐层预测数量不匹配")
    return dict(model=token(row.get("model", "Transformer")), run_id=token(str(row.get("run_id", ""))),
                step=int(number(row.get("step", 0))), tokens=tokens, attention=layers, lens=lens,
                next_token_topk=top(row.get("next_token_topk", [])), hidden=hidden,
                metrics=[metrics(v) for v in row.get("metrics", [])[-500:]],
                total=int(number(row.get("total",0))), text=token(row.get("text","")))


class TraceReader:
    """Follow complete JSONL records only. Keep a partial last line for the next read."""
    def __init__(self, path):
        self.path = Path(path)
        if self.path.suffix.lower() not in (".json", ".jsonl"):
            raise ValueError("请选择 .json 或 .jsonl")
        self.cursor = {}
        self.stats = deque(maxlen=3000)
        self.series = deque(maxlen=500)
        self.run = None
        self.epoch = 0

    def rows(self, file):
        stat = file.stat()
        offset, prior = self.cursor.get(file, (0, None))
        if prior == (stat.st_size, stat.st_mtime_ns):
            return
        if file.suffix.lower()==".jsonl" and (stat.st_size <= offset or (prior and prior[0] > stat.st_size)):
            offset = 0
            if file == self.path:
                self.epoch += 1
                self.series.clear()
            else:
                self.stats.clear()
        if file.suffix.lower() == ".json":
            if stat.st_size > MAX_FRAME*4:
                raise ValueError("大文件请使用 JSONL")
            obj = json.loads(file.read_text(encoding="utf-8-sig"))
            yield from (obj if isinstance(obj,list) else [obj])
            offset = stat.st_size
        else:
            with file.open("rb") as stream:
                stream.seek(offset)
                while line := stream.readline(MAX_FRAME+1):
                    if len(line)>MAX_FRAME:
                        raise ValueError("单帧超过 5 MiB，请缩短探针")
                    if not line.endswith(b"\n"):
                        break
                    offset = stream.tell()
                    if line.strip():
                        yield json.loads(line.decode("utf-8-sig"))
        self.cursor[file] = offset, (stat.st_size, stat.st_mtime_ns)

    def standalone(self, row):
        run = token(str(row.get("run_id", "")))
        m = metrics(row)
        if run!=self.run or (self.series and self.series[-1]["step"]>m["step"]):
            self.series.clear()
        self.run=run
        self.series.append(m)
        return dict(model=token(row.get("model", "训练指标")), run_id=run, step=m["step"],
                    total=int(number(row.get("total",0))), metrics=list(self.series),
                    attention=[], tokens=[], lens=[], hidden=[], next_token_topk=[], text="")

    def read(self):
        side = self.path.with_name("metrics.jsonl")
        if self.path.name in ("attention_history.jsonl","attention_latest.json") and side.is_file():
            for m in self.rows(side):
                if isinstance(m,dict) and m.get("event") in ("update","eval","train"):
                    self.stats.append((str(m.get("run_id","")), metrics(m)))
        batch = deque()
        count = 0
        def cells(f):
            if not f["attention"]:
                return 0
            return len(f["tokens"])**2 * len(f["attention"]) * len(f["attention"][0])
        for row in self.rows(self.path):
            if isinstance(row,dict) and "attention" not in row and "tokens" not in row:
                if row.get("event") in ("start","finish"):
                    continue
                if not any(k in row for k in (*METRICS, "loss", "layers")):
                    raise ValueError("缺少注意力或训练指标")
                f = self.standalone(row)
            else:
                f = normalize(row)
            if self.stats and not f["metrics"]:
                f["metrics"] = [m for run,m in self.stats if run==f["run_id"] and m["step"]<=f["step"]][-500:]
            batch.append(f)
            count += cells(f)
            while len(batch)>1 and (len(batch)>100 or count>3500000):
                count -= cells(batch.popleft())
        return list(batch)
