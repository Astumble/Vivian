"""Read-only inferences. Hardware capture and stage playback are never initiated here."""
from pathlib import Path
from tempfile import TemporaryDirectory

from vivian_agent.application.memory_v7.privacy import disclose

ROOT = Path(__file__).resolve().parents[2]


def recall(port, text):
    memory = port.memory()
    # No current-note boost for an explicit follow-up search.
    hits, _ = memory.recall(text, "")
    trace = getattr(memory, "trace", {})
    rows, sources = [], []
    for h in hits:
        if h["project"] != memory.project:
            continue
        excerpt = disclose(h["summary"], level=1, ceiling=min(2, memory.ceiling))
        if excerpt:
            item = dict(id=h["id"], excerpt=excerpt)
            ref = h.get("evidence") or {}
            if isinstance(ref,dict) and ref.get("message_id"):
                item["speaker"] = "用户" if ref["message_id"].endswith("/0") else "助手"
            if h.get("context") == "historical_city":
                item["context"]="历史居住地待确认"
            rows.append(item)
            sources.append(dict(h, summary=excerpt))
    forest = trace.get("forest",{})
    return dict(model=trace.get("engine","sparse"), fallback=trace.get("fallback"),
                personal=trace.get("personal_dimension"), updates=trace.get("updates"),
                forest={k:forest[k] for k in ("roots","routed","global","candidates") if k in forest},
                hits=rows[:5]), sources[:5], trace


def _rank(port, text, choices):
    from vivian_agent.application.memory_v7.semantic import LocalBGE
    encoder = getattr(port.memory(), "model", None)
    if not isinstance(encoder,LocalBGE):
        encoder = LocalBGE(ROOT/"models/bge-small-zh-v1.5")
    try:
        q, = encoder.encode([text],query=True)
        scores = [float(q@v) for v in encoder.encode(choices)]
        name, fallback = "BGE-small-zh-v1.5", None
    except Exception:
        from vivian_agent.application.memory import features
        q = features(text)
        scores = [sum(value*q.get(k,0.) for k,value in features(s).items()) for s in choices]
        name, fallback = "terms", "BGE 不可用，仅比较词项"
    order = sorted(range(len(scores)), key=lambda i:-scores[i])
    return dict(model=name, fallback=fallback,
                ranking=[dict(index=i+1,similarity=round(scores[i],6)) for i in order])


def _intent(text):
    from .interaction import attention
    detector = attention.Intent()
    try:
        label = detector.predict(text)
    except Exception:
        return dict(model="rules",intent=attention.baseline(text),affect=None,
                    fallback="BGE 意图模型不可用，仅采用文本规则")
    signal = detector.expression
    affect = None if signal is None else dict(valence=round(signal.valence,4),
              arousal=round(signal.arousal,4),quality=round(signal.quality,4))
    return dict(model="BGE + ridge + syntax",intent=label,affect=affect)


def _reply(live, text):
    from .interaction.predict import Predictor
    net = getattr(getattr(live,"speech",None),"net",None)
    if net is not None and net.net is not None:
        candidates = []
        for item in net.rank(text, 3):
            phrase = disclose(item["text"], level=1, ceiling=2)
            if phrase:
                candidates.append(dict(text=phrase, score=item["score"]))
        return dict(model="reply-MLP", source="active", candidates=candidates)
    # Use only bundled examples when no trained user model is active.
    with TemporaryDirectory() as tmp:
        net = Predictor(Path(tmp))
        net.fit(persist=False)
        return dict(model="reply-MLP", source="bundled examples, RAM only",
                    candidates=net.rank(text,3))


def _motion(args):
    from .live2d import learning, generator, policy
    folder = Path(learning.__file__).parent/"seed"
    brain = learning.Brain(folder)
    scene, mood = policy.meaning(args.get("text",""),args.get("scene","idle"))
    logic = policy.Policy(brain,folder,None)
    logic.mode="network"
    x = logic.features({"ParamAngleX","ParamEyeBallX","ParamMouthForm"},scene,mood,False,False)
    decision = logic.choose(x,scene)
    pred = decision.get("output")
    results = dict(model="Live2D action MLP" if pred else "Live2D rules",
                   source="bundled",scene=scene,action=decision["action"],played=False,
                   fallback=None if pred else "未加载动作分类权重，仅规则选择")
    if pred:
        results["scores"] = {k:round(v,4) for k,v in zip(learning.ACTIONS,pred["scores"])}
    # Predict samples, without applying a pose or altering the live policy.
    try:
        weights = generator.load_weights(folder/"continuous-v1.json")
        confidence = max(pred["scores"]) if pred else 0.
        points = generator.predict(weights,[mood,x[9],confidence,0.,0.,0.,x[9]*.25,0.])
        results.update(continuous="continuous-v1",frames=len(points), channels=len(points[0]),
                       peak=round(max(abs(v) for row in points for v in row),5))
    except (OSError,ValueError,KeyError):
        results.update(continuous=None,fallback="连续控制不可用，仅返回动作选择")
    return results


def run(port, op, args):
    live = getattr(port.interaction, "live", None)
    if op=="status":
        from vivian_agent.extensions.agents.specialist import OPERATIONS
        return dict(model="catalog",operations=list(OPERATIONS),interactionActive=bool(live),
                    deviceStarted=False, note="可申请的入口，权重和授权在实际调用时核对")
    if op=="rank":
        return _rank(port,args["text"],args["choices"])
    if op=="intent":
        return _intent(args["text"])
    if op=="reply":
        return _reply(live,args["text"])
    if op=="motion":
        return _motion(args)
    if op=="face":
        if not live:
            raise PermissionError()
        frame = live.controls.camera.snapshot()
        return dict(model="Face Landmarker",fresh=bool(frame),measured=bool(frame.get("measured")))
    if op=="tiny":
        from .specialist_tiny import experiment
        return experiment(port,args["text"])
    from .specialist_audio import process
    return process(port,op,args,live)
