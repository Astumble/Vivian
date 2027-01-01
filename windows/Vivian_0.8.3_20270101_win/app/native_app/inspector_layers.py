"""BGE 本机观测。一次推理同时返回业务向量和统计所需的中间量。"""
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

import numpy as np

_MODEL = "69a0b846f4f116b5e6aabf9546ea6754d02264f3211a13a1bd69b31b8040749a"
_BLOCKS = 16


def _graph_type():
    # 仅描述本版 ONNX 的已知字段，protobuf 原样保留其它字段及权重。
    # 不加载外部 Python 文件，也不要求在桌面环境额外安装 onnx。
    from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
    field = descriptor_pb2.FieldDescriptorProto
    proto = descriptor_pb2.FileDescriptorProto(name="inspector_onnx.proto", syntax="proto2")
    schema = {
        "Tensor": [(1, "elem_type", field.TYPE_INT32)],
        "Type": [(1, "tensor_type", "Tensor")],
        "Info": [(1, "name", field.TYPE_STRING), (2, "type", "Type")],
        "Node": [(2, "output", field.TYPE_STRING), (4, "op_type", field.TYPE_STRING)],
        "Graph": [(1, "node", "Node"), (12, "output", "Info")],
        "Model": [(7, "graph", "Graph")],
    }
    for name, entries in schema.items():
        message = proto.message_type.add(name=name)
        for number, key, kind in entries:
            item = message.field.add(name=key, number=number)
            item.label = field.LABEL_REPEATED if key in ("node", "output") else field.LABEL_OPTIONAL
            if isinstance(kind, str):
                item.type, item.type_name = field.TYPE_MESSAGE, "." + kind
            else:
                item.type = kind
    pool = descriptor_pool.DescriptorPool()
    pool.Add(proto)
    return message_factory.GetMessageClass(pool.FindMessageTypeByName("Model"))


@lru_cache(maxsize=1)
def _session(folder: Path):
    import onnxruntime as ort
    source = (folder / "model.onnx").read_bytes()
    if sha256(source).hexdigest() != _MODEL:
        raise ValueError("BGE_VERSION")
    model = _graph_type().FromString(source)
    del source
    graph = model.graph
    attention = [n.output[0] for n in graph.node if n.op_type == "Softmax"]
    hidden = [n.output[0] for n in graph.node if n.output and
              "/output/LayerNorm/Add_1_output" in n.output[0] and "/attention/" not in n.output[0]]
    if ([out.name for out in graph.output] != ["last_hidden_state"]
            or len(attention) != 4 or len(hidden) != 3):
        raise ValueError("BGE_SHAPE")
    for name in attention + hidden:
        graph.output.add(name=name).type.tensor_type.elem_type = 1  # ONNX FLOAT
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    return ort.InferenceSession(model.SerializeToString(), options, providers=["CPUExecutionProvider"])


@lru_cache(maxsize=1)
def _axes():
    return np.linalg.qr(np.random.default_rng(81).normal(size=(512, 2)))[0]


def _normalize(x):
    return x / np.maximum(1e-12, np.linalg.norm(x, axis=1, keepdims=True))


def _pack(outputs: list) -> list[dict]:
    """按连续位置分组。查询行求均值，列求和，保留每行概率质量。"""
    states = outputs[5:] + outputs[:1]
    tokens = states[-1].shape[1]
    n = min(_BLOCKS, tokens)
    edges = np.arange(n + 1) * tokens // n
    starts = edges[:-1]
    sizes = np.diff(edges)
    blocks = [_normalize(np.add.reduceat(h[0], starts, axis=0) / sizes[:, None]) for h in states]
    rows = []
    for index, (attention, vectors) in enumerate(zip(outputs[1:5], blocks, strict=True), 1):
        if attention.shape != (1, 8, tokens, tokens):
            raise ValueError("BGE_HEADS")
        mean = np.add.reduceat(attention[0], starts, axis=1) / sizes[None, :, None]
        pooled = np.add.reduceat(mean, starts, axis=2)
        xy = vectors @ _axes()
        cos = (vectors * blocks[-1]).sum(axis=1).clip(-1, 1)
        if not all(np.isfinite(v).all() for v in (pooled, xy, cos)):
            raise ValueError("BGE_VALUES")
        rows.append(dict(layer=index, tokens=tokens,
                         attn=np.rint(pooled.clip(0, 1)*10000).astype(np.int32).ravel().tolist(),
                         hx=xy[:, 0].round(6).tolist(), hy=xy[:, 1].round(6).tolist(),
                         cos=cos.round(6).tolist()))
    return rows


def observe(folder: Path, feed: dict, publish) -> list | None:
    """取不到中间量时回退原会话。统计或显示失败时仍交付已有业务结果。"""
    try:
        outputs = _session(folder).run(None, feed)
    except Exception:
        return None
    try:
        for layer in _pack(outputs):
            publish(layer)
    except Exception:
        pass
    return outputs[:1]
