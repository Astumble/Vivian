"""Frozen Chinese encoder + two continuous ridge outputs. No input cache."""
from functools import lru_cache
from math import exp, isfinite, log10, prod, sqrt, tanh
from pathlib import Path
from typing import NamedTuple


class Signal(NamedTuple):
    valence: float | None
    arousal: float
    quality: float

    def valid(self, bit):
        direction = self.valence
        return (
            (direction is None if bit == 2 else direction is not None and -1 <= direction <= 1)
            and 0 <= self.arousal <= 1 and 0 < self.quality <= 1
        )


# Synthetic, independently labelled examples. Fit once locally on the embeddings.
_EXAMPLES = (
    (.96, .92, "太高兴了简直要跳起来|好兴奋啊今天真是太棒啦|这件事让我快乐得欢呼起来|我开心得快要飞起来了"),
    (.77, .70, "谢谢你我真的很喜欢|没想到居然成功了真惊喜|真不错我很满意|见到你真让人愉快"),
    (.87, .83, "太逗了哈哈笑死我了|我笑得好开心呀|简直乐开了花|我都笑出声啦"),
    (.72, .39, "真的很幸福|今天心满意足|我挺高兴的|此刻充满了喜悦"),
    (-.70, .84, "焦虑得坐立不安|我害怕得想逃走|紧张得手心冒汗|现在心烦意乱"),
    (0., .33, "早上我喝了杯水|午饭吃面条|我在路边等车|刚才来了一位客人"),
    (.53, .24, "好自在，安心地休息一下|这里很舒服我很放松|心里暖暖的很踏实|心情不错挺舒畅的"),
    (.29, .36, "有一点期待|我比刚才开心了些|总算松了一口气|还行，略有好转"),
    (-.96, .92, "我都快气炸了|吓死我了我慌得发抖|太愤怒了根本静不下来|我好生气啊受够了"),
    (-.83, .52, "今天过得很糟心情特别差|我很难过想哭|心里好痛苦啊|我一点也不快乐"),
    (-.74, .18, "我好失望提不起劲|很沮丧没有精神|我特别伤心什么都不想做|心情很低落很悲伤"),
    (-.38, .39, "我有点担忧|今天不太开心|唉真有点烦|心情不太好"),
    (0., .25, "桌子上有一本书|我在整理文件|下午三点开会|这是今天的日程|帮我把门关上|一条普通的消息|当前时间是多少|窗外有一棵树"),
    (0., .30, "这件事我知道了|怎么去火车站|请把结果发给我|这里是测试内容|我没有特别的感觉|今天星期五|请介绍一下这本书|我们几点出发"),
)


@lru_cache(maxsize=1)
def encoder():
    import native_app
    from vivian_agent.application.memory_v7.semantic import LocalBGE

    return LocalBGE(Path(native_app.__file__).resolve().parents[2] / "models/bge-small-zh-v1.5")


@lru_cache(maxsize=1)
def _fit():
    import numpy as np

    data = [(s, v, a) for v, a, group in _EXAMPLES for s in group.split("|")]
    x = np.array(encoder().encode([s for s, _, _ in data]), dtype=np.float64)
    y = np.array([(v, a) for _, v, a in data])
    # Cubic kernel ridge shrinks unrelated requests towards the neutral prior.
    prior = np.array([0., .30])
    kernel = (x @ x.T)**3
    coefficients = np.linalg.solve(kernel + .08 * np.eye(len(x)), y - prior)
    return x, prior, coefficients


def text_point(text):
    # Let the inspector finish any cold calibration before observing the single draft.
    _fit()
    (point,) = encoder().encode([text[-192:]])
    return point


def expression(point):
    import numpy as np

    x, prior, coefficients = _fit()
    cosines = x @ point
    v, a = prior + cosines**3 @ coefficients
    similarity = float(np.max(cosines))
    if not isfinite(similarity) or similarity <= .35:
        return None
    return Signal(float(np.clip(v, -1, 1)), float(np.clip(a, 0, 1)), min(.85, 1.5 * (similarity - .35)))


class Prosody:
    """Eight voiced blocks per update. Keep only scalar features, never PCM."""
    def __init__(self, publish):
        self.publish = publish
        self.frames = []
        self.gap = 0

    def feed(self, pcm, rms, score):
        import numpy as np

        if score is None or not .35 <= score <= 1 or not .002 < rms <= 1 or len(pcm) < 2:
            self.gap += 1
            if self.gap >= 8 or score is None:
                self.frames.clear()
                if self.gap == 8 or score is None:
                    self.publish(None)
            return
        self.gap = 0
        level = 20 * log10(rms)
        brightness = min(1., float(np.sqrt(np.mean(np.diff(pcm)**2))) / rms)
        self.frames.append((level, brightness, score))
        if len(self.frames) < 8:
            return
        db, high, quality = np.array(self.frames).T
        self.frames.clear()
        level = min(1., max(0., (db.mean() + 50) / 40))
        change = min(1., float(db.std()) / 10)
        a = .35 * level + .35 * change + .30 * high.mean()
        self.publish(Signal(None, float(a), .7 * float(quality.mean())))


def face_expression(row, weights):
    """Aggregate in the isolated vision worker. No geometry or identity crosses here."""
    if not (row["reliable"] and row["front"] and not row["multiple"] and row["quality"] >= .6):
        return None

    def pair(name):
        return .5 * (weights[name + "Left"] + weights[name + "Right"])

    try:
        if not all(0 <= w <= 1 for w in weights.values()):
            return None
        smile, frown, cheek = pair("mouthSmile"), pair("mouthFrown"), pair("cheekSquint")
        brow = .5 * (weights["browInnerUp"] + pair("browOuterUp"))
        eyes = pair("eyeWide")
    except (KeyError, TypeError):
        return None
    v = tanh(1.8 * (smile * (.65 + .35 * cheek) - .85 * frown))
    a = 1 - exp(-1.6 * (brow + eyes + .5 * (smile + frown)))
    return [v, a]


TTL = {1: 3., 2: .48, 4: .75}


def fuse(active, now, opid):
    inputs, weights, directions = [], [], []
    row = dict(opid=opid, mask=sum(active))
    for bit in sorted(active):
        at, signal = active[bit]
        v, a, q = signal
        w = q * exp(-max(0., now - at) / TTL[bit])
        weights.append(w)
        if v is not None:
            directions.append((w, v))
            row["text_val" if bit == 1 else "face_val"] = v
            inputs.append(v)
        inputs.extend([a, q])
    total, directional = sum(weights), sum(w for w, _ in directions)
    probabilities = [w / total for w in weights]
    arousal = sum(p * active[b][1].arousal for p, b in zip(probabilities, sorted(active)))
    valence = disagreement = 0.
    if directional:
        valence = sum(w * v for w, v in directions) / directional
        disagreement = sqrt(sum(w * (v - valence)**2 for w, v in directions) / directional)
    support = 1 - prod(1 - w for w in weights)
    row.update(
        valence=valence, arousal=arousal, confidence=support * (1 - .5 * disagreement),
        inputs=inputs, hidden=[total, directional, support, disagreement], probabilities=probabilities,
    )
    return row
