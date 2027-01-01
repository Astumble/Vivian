"""可选的本机数值旁路。只有观察台在线期间发布，不写文件，不接受指令。"""
import atexit
from functools import wraps
from heapq import nlargest
import re
import itertools
import json
import os
from pathlib import Path
import queue
import threading
import time
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[2]

def endpoint() -> str:
    """Stable per Windows logon. Never fall back to a live endpoint from a test."""
    scope = os.environ.get("VIVIAN_INSPECTOR_TEST")
    if scope is not None:
        if not re.fullmatch("[0-9a-f]{32}", scope):
            raise ValueError("Invalid inspector test namespace")
        return "VivianAgent-Observations-test-" + scope
    if os.name != "nt":
        return "VivianAgent-Observations-local"
    import ctypes
    # TOKEN_STATISTICS.AuthenticationId is the logon LUID, following TokenId.
    stats = ctypes.create_string_buffer(128)
    if not ctypes.windll.advapi32.GetTokenInformation(
            ctypes.c_void_p(-4), 10, stats, len(stats), ctypes.byref(ctypes.c_ulong())):
        # No unscoped fallback. Keep the application usable without monitoring.
        return "VivianAgent-Observations-disabled-" + str(os.getpid())
    return "VivianAgent-Observations-" + stats.raw[8:16].hex()


PIPE = endpoint()
SLOTS = 32
ACK = b"Vivian/1\n"


def _reserve():
    import _winapi as win
    for slot in range(SLOTS):
        handle = win.CreateEventW(0, False, False, f"Local\\{PIPE}-probe-{slot}")
        if win.GetLastError() != win.ERROR_ALREADY_EXISTS:
            return slot, handle
        win.CloseHandle(handle)
    raise OSError("No available observation slot")


def _hello(slot, vectors):
    version = re.fullmatch(r"Vivian_(\d{1,5}\.\d{1,5}\.\d{1,5})_\d{8}_win", ROOT.name)
    return dict(protocol=1, slot=slot, capabilities=["metrics", "vectors"] if vectors else ["metrics"],
                version=version[1] if version else "",
                edition="test" if ROOT.parent.name=="current_test_version" else
                        "work" if ROOT.parent.name=="VivianAgent" else "local")


_context = threading.local()
_operations = itertools.count(1)


class Feed:
    def __init__(self, name: str | None = None, *, preview: bool = False) -> None:
        self.discover = name is None
        self.name = PIPE if self.discover else name
        self.preview = preview
        self.online = False
        self.vectors = None
        self.stop = threading.Event()
        self.pending = queue.Queue(512)
        self.sequence = itertools.count(1)
        self.run = uuid4().hex[:12]
        self.thread = threading.Thread(target=self._pump, daemon=True, name="VivianMetrics")

    def start(self) -> None:
        self.thread.start()

    def close(self) -> None:
        self.stop.set()
        if self.vectors:
            _guard(self.vectors.connection, False)
        self.thread.join(.2)

    def send(self, channel: str, phase: str, *, _group: str | None = None, **values: object) -> bool:
        if not self.online:
            return False
        try:
            packet = dict(channel=channel, phase=phase, time=time.time(),
                          group=_group if _group is not None else getattr(_context,"group",""),
                          values=values)
            # Optional envelope extension. Older inspectors enforce an exact values schema.
            if channel == "vector" and "delivery" in values:
                packet["delivery"] = values.pop("delivery")
            self.pending.put_nowait(packet)
            return True
        except queue.Full:
            return False

    def _pump(self) -> None:
        if not self.discover:
            self._serve(None, None)
            return
        import _winapi as win
        while not self.stop.is_set():
            try:
                slot, handle = _reserve()
            except OSError:
                self.stop.wait(2)
                continue
            try:
                self._serve(slot, handle)
            finally:
                win.CloseHandle(handle)
            return

    def _handshake(self, fd, slot):
        import _winapi as win
        import msvcrt
        packet = dict(channel="system", phase="start", time=time.time(), pid=os.getpid(),
                      run=self.run, seq=next(self.sequence), preview=self.preview,
                      values=_hello(slot, self.vectors is not None))
        line = json.dumps(packet, separators=(",", ":")).encode() + b"\n"
        if os.write(fd, line) != len(line):
            return False
        # Only accept the fixed acknowledgement. No command or model input channel.
        deadline = time.monotonic() + 1.5
        while not self.stop.wait(.01) and time.monotonic() < deadline:
            if win.PeekNamedPipe(msvcrt.get_osfhandle(fd), 0)[0] >= len(ACK):
                return os.read(fd, len(ACK)) == ACK
        return False

    def _serve(self, slot, handle) -> None:
        path = "\\\\.\\pipe\\" + self.name
        while not self.stop.is_set():
            if handle is not None:
                import _winapi as win
                if win.WaitForSingleObject(handle, 150) != win.WAIT_OBJECT_0:
                    continue
            try:
                fd = os.open(path, (os.O_RDWR if self.discover else os.O_WRONLY) | os.O_BINARY)
            except OSError:
                self.stop.wait(.45)
                continue
            try:
                if self.discover and not self._handshake(fd, slot):
                    continue
                self.online = True
                if self.vectors:
                    _guard(self.vectors.connection, True)
                packet = dict(channel="system", phase="pulse" if self.discover else "start", time=time.time(), values={})
                while not self.stop.is_set():
                    try:
                        line = json.dumps(dict(packet, pid=os.getpid(), run=self.run, seq=next(self.sequence), preview=self.preview),
                                          allow_nan=False, separators=(",",":")).encode()+b"\n"
                        cap = 262144 if packet.get("channel")=="vector" else 16384
                        if len(line) <= cap and os.write(fd,line)!=len(line):
                            break
                    except (TypeError, ValueError, OverflowError):
                        pass
                    try:
                        packet = self.pending.get(timeout=.7)
                    except queue.Empty:
                        packet = dict(channel="system", phase="pulse", time=time.time(), values={})
            except OSError:
                pass
            finally:
                was_online, self.online = self.online, False
                if was_online and self.vectors:
                    _guard(self.vectors.connection, False)
                os.close(fd)
                while not self.pending.empty():
                    try:
                        self.pending.get_nowait()
                    except queue.Empty:
                        break


_feed = None


def sample(channel: str, phase: str, **values: object) -> None:
    """仅传明确选择的统计量，旁路故障不改变业务返回值。"""
    if _feed is not None:
        # 一次检索或训练的进程内序号。它与会话、素材、检查点和作业 ID 无关。
        scope = ("search" if channel in ("search","memory","bge") else
                 "audio" if channel in ("tts","asr","whisper") else channel)
        opid = getattr(_context, "op_" + scope, None)
        if opid is not None:
            values["opid"] = opid
        if channel == "bge" and getattr(_context, "op_bge", None):
            values["eid"] = _context.op_bge
            # A non-query encode can also be the in-process intent classifier.
            values["purpose"] = (3 if getattr(_context, "op_intent", None) else
                                 1 if values.get("query") else
                                 2 if getattr(_context, "op_index", None) else 0)
        _feed.send(channel, phase, **values)


def _guard(fn, *args):
    try:
        return fn(*args)
    except Exception:
        return None


def vector_event(method, *args):
    """Local only. A focus change can precede the first inspector connection."""
    vectors = getattr(_feed, "vectors", None)
    if vectors:
        return _guard(getattr(vectors, method), *args)


def _hook(owner, name, handler, *, scope=None):
    previous = getattr(owner, name)

    @wraps(previous)
    def observed(*args, **kwargs):
        if not _feed.online:
            return previous(*args, **kwargs)
        if scope:
            field = "op_" + scope
            parent = getattr(_context, field, None)
            if scope == "search":
                # recall 会调用 search，再按当前会话、权限及证据过滤。只发布最外层返回值。
                if parent is not None:
                    return previous(*args, **kwargs)
                _context.candidate_ranks = {}
            setattr(_context, field, next(_operations))
        try:
            tick = time.perf_counter()
            _guard(handler, args, kwargs, "start", None, 0.)
            try:
                result = previous(*args, **kwargs)
            except BaseException:
                _guard(handler, args, kwargs, "failed", None, (time.perf_counter()-tick)*1000)
                raise
            _guard(handler, args, kwargs, "done", result, (time.perf_counter()-tick)*1000)
            return result
        finally:
            if scope:
                if scope == "search":
                    _context.candidate_ranks = None
                setattr(_context, field, parent)

    setattr(owner, name, observed)


def _turn(args, kwargs, phase, result, elapsed):
    if phase != "done":
        return
    job, event = args[:2]
    state = job.state
    kind = {"TurnStarted":"start","TextDelta":"delta","ApprovalRequested":"approval",
            "ToolCallRequested":"tool","ToolResult":"result","AgentError":"error",
            "TurnFinished":state["status"]}.get(event)
    if not kind:
        return
    now = time.perf_counter()
    # Harness 的工具和审批回调可以来自线程池。计时属于 Job，
    # 只在执行线程为检索保留轮次，临时回调退出时恢复原有上下文。
    previous = getattr(_context, "group", "")
    if kind == "start":
        job._inspector_tick = now
        job._inspector_parent = previous
    start = getattr(job, "_inspector_tick", None)
    timing = {} if start is None else {"ms": 1000*(now-start)}
    _context.group = state["turn_id"][:12]
    try:
        sample("agent", kind, input=len(job.request["prompt"]), output=len(state["text"]),
               chunk=len(kwargs.get("text", "")),
               calls=sum(v["type"]=="ToolCallRequested" for v in state["calls"]), **timing)
    finally:
        if event == "TurnFinished":
            _context.group = getattr(job, "_inspector_parent", previous)
        elif kind != "start":
            _context.group = previous


def _search(args, kwargs, phase, result, ms):
    if phase == "start":
        _context.vector_query = []
        note = args[2] if len(args) > 2 and isinstance(args[2], str) else kwargs.get("note")
        _context.vector_token = vector_event("search", args[0], note, _context.op_search)
    else:
        selected = result[0] if isinstance(result, tuple) else result
        args[0]._delivery_token = vector_event("result", getattr(_context, "vector_token", None),
                     getattr(_context, "vector_query", []), selected or [],
                     args[0].trace.get("fallback"), phase == "failed", ms)
        _context.vector_query = _context.vector_token = None
    info = {}
    if phase=="done":
        hits = result[0] if isinstance(result, tuple) else result
        fallback = args[0].trace.get("fallback")
        # 最近一轮可能被置顶且没有分数。分数和名次分开上报，不能用 0 代替缺项。
        scored = [(i,h) for i,h in enumerate(hits[:12], 1) if h.get("score") is not None]
        fragments = [(i,h["routes"]["fragment"]) for i,h in scored
                     if h.get("routes",{}).get("fragment") is not None]
        ranks = getattr(_context, "candidate_ranks", None) or {}
        info = dict(hits=len(hits), scores=[float(h["score"]) for _,h in scored],
                    positions=[i for i,_ in scored], ranks=[ranks.get(h.get("id"),0) for _,h in scored],
                    fragments=[float(v) for _,v in fragments], fragmentPositions=[i for i,_ in fragments],
                    noIndex=int(fallback=="NO_INDEX"), fallback=int(bool(fallback)))
    sample("search",phase,ms=ms,**info)


def project_candidates(query: object, before: dict, after: dict, keys: list) -> dict:
    """相同的三条正交轴，查询在原点。六个数代表局部反馈前后的位置。"""
    import numpy as np
    from vivian_agent.application.memory_v7.projection import unit
    axes = np.linalg.qr(np.random.default_rng(81).normal(size=(len(query),3)))[0]
    fields = {}
    for index, vectors in enumerate((before, after)):
        xyz = (np.stack([unit(vectors[k]) for k in keys])-query) @ axes
        for axis, data in zip("xyz", xyz.T):
            fields[axis+str(index)] = data.round(5).tolist()
    return fields


def _base_projection(point, vectors):
    import numpy as np
    axes = np.linalg.qr(np.random.default_rng(81).normal(size=(len(point),3)))[0]
    xyz = (np.stack(vectors)-point) @ axes
    return {axis+"b":data.round(5).tolist() for axis,data in zip("xyz",xyz.T)}


def _indexed(whole, points):
    link = getattr(_context, "encoded_index", None)
    if not _feed.online or not link or link[0] != getattr(_context, "op_index", None):
        return
    selected = points[:64]
    sample("memory", "indexed", eid=link[1], count=len(points),
           base=[float(p @ whole) for p in selected], **_base_projection(whole, selected))


def _personal(started, point, whole, query, before, after, scores, updates):
    if not _feed.online:
        return
    ms = (time.perf_counter()-started)*1000
    keys = nlargest(64, scores, key=scores.get)
    if getattr(_context, "op_search", None) is not None:
        _context.candidate_ranks = {key:i for i,key in enumerate(keys, 1)}
    coords = project_candidates(query,before,after,keys) if keys else {}
    if keys:
        coords.update(_base_projection(point, [whole[k] for k in keys]))
    # 按当前个人相似度排序，不发原始向量、文本或条目 ID。
    raw = [float(whole[k] @ point) for k in keys]
    values = [float(scores[k]) for k in keys]
    sample("memory","done",ms=ms,count=len(scores),updates=int(updates),scores=values,base=raw,**coords)


def _audio(args, kwargs, phase, result, ms):
    payload = args[1]
    op = payload["op"].split(".")[0]
    key = "tts" if op=="tts" else "asr" if payload.get("lang","zh")=="zh" else "whisper"
    if isinstance(result,dict) and result.get("model")=="whisper":
        key = "whisper"
    if phase=="done" and key=="whisper" and payload.get("lang")=="zh":
        sample("asr","fallback",ms=ms)
    sample(key,phase,ms=ms,worker=getattr(args[0].proc,"pid",0),
           input=len(payload.get("text","")),output=len(result.get("text","")) if isinstance(result,dict) else 0,
           warm=int(payload["op"].endswith(".ready")))


def _observe_models() -> None:
    from native_app.live2d import learning
    from native_app.interaction import predict, models
    from native_app.gsv_training import voicing, timbre
    from native_app import gsv_training

    def hidden(key, x, h, p):
        if _feed is None or not _feed.online or not getattr(_context,"op_"+key,None):
            return
        import numpy as np
        # 对 384 维短句编码按顺序分 24 组，只传每组的均方根。
        features = np.asarray(x,dtype=float).ravel()
        if key=="predict":
            features = np.sqrt(np.mean(features.reshape(24,-1)**2,axis=1))
        setattr(_context,key+"_layers",dict(inputs=features.tolist(),
                hidden=h.tolist(),probabilities=p[:64].tolist()))

    learning.Brain._on_hidden = staticmethod(lambda *args: _guard(hidden,"stage",*args))
    predict.Predictor._on_hidden = staticmethod(lambda *args: _guard(hidden,"predict",*args))

    def stage(a, kw, phase, out, ms):
        if phase=="start":
            _context.stage_layers={}
            return
        layers, _context.stage_layers = _context.stage_layers, {}
        if phase=="done" and not out:
            sample("stage","skip",ms=ms)
        elif phase!="start":
            sample("stage",phase,ms=ms,**(dict(scores=out["scores"],controls=out["controls"],**layers) if out else {}))

    def predict_rank(a, kw, phase, out, ms):
        if phase=="start":
            _context.predict_layers={}
            return
        layers, _context.predict_layers = _context.predict_layers, {}
        sample("predict",phase,ms=ms,network=int(a[0].net is not None),**layers,
               hits=len(out or []),scores=[float(row["score"]) for row in (out or [])])

    def voice_activity(a, kw, phase, out, ms):
        if phase=="failed":
            sample("vad",phase,ms=ms)

    def compare(a, kw, phase, out, ms):
        if phase!="start":
            score = (out or {}).get("score")
            sample("cam","skip" if phase=="done" and score is None else phase,ms=ms,score=score)

    def training(key):
        return lambda a,kw,phase,out,ms: sample(key, "train" if phase=="start" else phase,ms=ms)

    _hook(learning.Brain,"predict",stage,scope="stage")
    _hook(learning.Brain,"train",training("stage"),scope="stage")
    _hook(predict.Predictor,"rank",predict_rank,scope="predict")
    _hook(predict.Predictor,"fit",training("predict"),scope="predict")
    _hook(models.Worker,"call",_audio,scope="audio")
    _hook(voicing.Detector,"feed",voice_activity)
    _hook(timbre,"compare",compare)
    _hook(gsv_training,"train",training("voicefit"),scope="voicefit")
    from native_app.interaction.desktop import Desk
    _hook(Desk,"_run",lambda a,kw,phase,out,ms:
          sample("desktop",phase,ms=ms,steps=getattr(a[0],"used",0)))


def snapshot_step(parameters):
    """Only take a private, short-lived copy of the sampled step while connected."""
    if _feed and _feed.online:
        return _guard(lambda: [p.copy() for p in parameters])


def _norm(group):
    import numpy as np
    return float(np.sqrt(sum(float(np.vdot(g, g)) for g in group)))


def observe_step(before, parameters, gradients, split):
    """Norms only. Never send weights, example text, targets or individual gradients."""
    def measure():
        layers = [_norm(gradients[:split]), _norm(gradients[split:])]
        return dict(layers=layers, grad=_norm(gradients),
                    delta=_norm(p-q for p,q in zip(parameters,before,strict=True)))
    return (_guard(measure) or {}) if before is not None else {}


def observe_prediction(step, before, parameters, grad_w, h, grad, target, weights):
    if before is None:
        return

    def report():
        import numpy as np
        # Positive examples use -w log p. Rejections use w log(1-p+eps), w < 0.
        loss = np.where(weights > 0, -weights*np.log(np.maximum(target, np.finfo(target.dtype).tiny)),
                        weights*np.log(1-target+1e-5))
        metrics = observe_step(before, parameters, (grad_w, h.T @ grad, grad.sum(0)), 1)
        sample("predict","update",steps=step,loss=float(loss.mean()),
               score=float(target.mean()),**metrics)
    _guard(report)


def _observe_core() -> None:
    from vivian_agent.application.runtime import Job
    from vivian_agent.extensions.agents import engine, vivian
    from vivian_agent.application.memory_v7 import semantic
    from vivian_agent.bootstrap.orchestration import GraphRun
    from vivian_agent.workbench.activity import Activity

    def encode(a,kw,phase,out,ms):
        if phase=="done" and not kw.get("query") and getattr(_context,"op_index",None):
            _context.encoded_index = (_context.op_index, _context.op_bge)
        sample("bge",phase,ms=ms,count=len(out or []),dimension=a[0].dimension,
               query=int(kw.get("query",False)))
        if phase == "done" and len(out) == 1 and getattr(_feed, "vectors", None):
            from .inspector_vectors import project
            if kw.get("query") and getattr(_context, "op_search", None):
                _context.vector_query = project(out[0])
            elif getattr(_context, "op_intent", None) and getattr(_context, "draft_token", None):
                vector_event("input_point", _context.draft_token, project(out[0]), _context.op_bge, ms)

    def flow(a,kw,phase,out,ms):
        if phase=="done":
            row=a[0].row
            sample("flow",row["status"],steps=len(row["history"]),count=len(a[0].plan["steps"]))

    def activity(a,kw,phase,out,ms):
        if phase=="done":
            sample("flow","step",steps=a[0].sequence)

    def update(values):
        sample("memory","update",**values)

    from vivian_agent.workbench.api import WorkbenchService
    from native_app.conversation import ConversationPanel

    def summary(a, kw, phase, out, ms):
        if phase == "start":
            sample("agent", "sumstart")
        elif phase == "done" and out.get("ok") and out.get("items"):
            latest = out["items"][-1]
            sample("agent", "sumdone", ms=ms, output=len(latest["text"]), count=latest["covered"])
        else:
            sample("agent", "sumfailed", ms=ms)

    _hook(ConversationPanel, "_summarize", summary)

    # 比较只记录偏好。到下一次检索时才可能产生梯度和位移。
    from native_app.local_memory import MemoryPanel

    def feedback(a, kw, phase, out, ms):
        data = a[1] if len(a) > 1 else kw.get("data", {})
        action = {"compare": "compared", "retract": "retracted"}.get(data.get("action"))
        if action and phase == "done" and out.get("ok"):
            sample("memory", action, ms=ms)

    _hook(MemoryPanel, "request", feedback)

    def created(a, kw, phase, out, ms):
        if phase == "done" and out.get("ok") and out["note"]["meta"].get("kind") == "chat":
            sample("agent", "created", ms=ms)
            vector_event("refresh", a[0])

    def changed(a, kw, phase, out, ms):
        if phase == "done" and out.get("ok"):
            vector_event("refresh", a[0])

    _hook(WorkbenchService, "create_note", created)
    _hook(WorkbenchService, "delete_note", changed)
    _hook(Job,"_publish",_turn)
    # Model notifications originate on the SDK reader, outside the job thread.
    engine.on_measurement = lambda group, phase, **values: _feed.send("llm", phase, _group=group, **values)
    _hook(GraphRun,"persist",flow)
    _hook(Activity,"publish",activity)
    def layers(model, inputs, query):
        if not _feed.online or not getattr(_context, "op_bge", None):
            return None
        from .inspector_layers import observe
        output = observe(model.folder, inputs, lambda row: sample("bge", "layer", query=int(query), **row))
        if output is None:
            sample("bge", "skip", query=int(query))
        return output

    _hook(semantic.LocalBGE,"encode",encode,scope="bge")
    semantic.LocalBGE._on_layers = staticmethod(lambda *args: _guard(layers,*args))
    def delivered(a, kw, phase, out, ms):
        if phase == "done":
            _, memory, note, _, hits = a
            stats = getattr(memory, "trace", {}).get("forest", {})
            parts = [[len(h.get("citations") or [1]), len(h["summary"])] for h in hits]
            vector_event("delivered", getattr(memory, "_delivery_token", None), note,
                         dict(roots=stats.get("roots"), routed=stats.get("routed"),
                              candidates=stats.get("candidates"), parts=parts))

    _hook(vivian, "_remember_delivery", delivered)
    _hook(semantic.SemanticMemory,"recall",_search,scope="search")
    _hook(semantic.SemanticMemory,"search",_search,scope="search")
    # 保留原计算函数与调用栈，让实验台的逐步梯度探针仍能独立工作。
    def indexed(a, kw, phase, out, ms):
        # The start event can reveal a new pending turn. A no-op index check
        # merely checks file changes, it must not invalidate projected rows.
        link = getattr(_context, "encoded_index", None)
        encoded = phase == "done" and link is not None and link[0] == _context.op_index
        vector_event("refresh", a[0], encoded)

    _hook(semantic.SemanticMemory,"_index_turn",indexed,scope="index")
    semantic.SemanticMemory._on_indexed = staticmethod(lambda *args: _guard(_indexed,*args))
    semantic.SemanticMemory._on_projection = staticmethod(lambda *args: _guard(_personal,*args))
    semantic.SemanticMemory._personal_update_enabled = staticmethod(lambda: bool(_feed and _feed.online))
    semantic.SemanticMemory._on_personal_update = staticmethod(lambda **values: _guard(update,values))
    from native_app.interaction.attention import Drafts, Intent

    def draft(a, kw, phase, out, ms):
        if phase == "start":
            vector_event("draft", a[0], a[1] if len(a) > 1 else kw["action"],
                         a[2] if len(a) > 2 else kw.get("text", ""))

    def intent(a, kw, phase, out, ms):
        _context.draft_token = (vector_event("intent", a[0], a[1] if len(a) > 1 else kw["text"])
                                if phase == "start" else None)

    _hook(Drafts, "change", draft)
    _hook(Intent, "predict", intent, scope="intent")


def install(name: str | None = None, *, preview: bool = False) -> None:
    """仅由本机运行入口显式启用，独立测试和离线回放不会自动发包。"""
    global _feed
    if _feed is not None or os.name!="nt":
        return
    _feed = Feed(name, preview=preview)
    if not preview:
        from .inspector_vectors import VectorFeed
        _feed.vectors = VectorFeed(_feed)
    _guard(_observe_core)
    _guard(_observe_models)
    _feed.start()
    atexit.register(_feed.close)
