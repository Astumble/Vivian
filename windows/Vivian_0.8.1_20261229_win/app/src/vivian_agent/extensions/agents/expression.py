"""Affect and motion are numeric controls. No text or user paths reach the renderer."""
from dataclasses import dataclass
import json
import math
import random


@dataclass(frozen=True)
class Expression:
    mood: float = 0
    energy: float = .35
    gaze_x: float = 0
    gaze_y: float = 0
    tilt: float = 0
    nod: float = 0
    shake: float = 0
    speech: float = 0
    path: tuple = ()

    def __post_init__(self):
        for key, value in vars(self).items():
            if key == "path":
                if not isinstance(value, (tuple, list)) or len(value) not in (0, 2, 3, 4, 5, 6):
                    raise ValueError("invalid path")
                for point in value:
                    if (not isinstance(point, (tuple, list)) or len(point) != 3
                            or any(type(v) not in (int, float) or not -1 <= v <= 1 for v in point)):
                        raise ValueError("invalid point")
                object.__setattr__(self, key, tuple(map(tuple, value)))
                continue
            low = 0 if key in {"energy", "nod", "shake", "speech"} else -1
            if type(value) not in (int, float) or not low <= value <= 1:
                raise ValueError("invalid expression")


def trajectory(intent, rng=random):
    """Synthesize an eased gaze lead, head lag, oscillation and soft return from the current intent."""
    energy = intent.energy
    speed = rng.uniform(.9, 1.1)
    duration = round((2.7 - .95 * energy) * speed, 3)
    phase = rng.uniform(0, math.tau)
    amplitude = rng.uniform(.87, 1.06)
    frames = []
    for i in range(12):
        t = i / 11
        head = math.sin(math.pi * t) ** 1.25
        eye = math.sin(math.pi * min(1, t + .065))
        swing = math.sin(math.tau * (1 + energy) * t)
        drift = math.sin(math.tau * t + phase) * (1 + energy * 3)
        x = head * (intent.gaze_x * 12 + intent.shake * 11 * swing + drift)
        y = head * (intent.gaze_y * 9 + intent.mood * 4 - intent.nod * 10 * swing)
        blink = 1 - .18 * max(intent.mood, 0) * head
        values = dict(AngleX=x * amplitude, AngleY=y * amplitude, AngleZ=head * (14 * intent.tilt + drift),
                      PositionX=x * .23, ParamEyeBallX=.7 * eye * intent.gaze_x,
                      ParamEyeBallY=.6 * eye * intent.gaze_y, ParamMouthForm=.8 * head * intent.mood,
                      EyeSmile=head * max(0, intent.mood), BrowInnerUp=.65 * max(0, -intent.mood) * head,
                      ParamEyeLOpen=blink, ParamEyeROpen=blink,
                      ParamMouthOpenY=head * intent.speech * (.32 + .29 * math.sin(i * 2.7 + phase)))
        if intent.path:
            points = [(0, 0, 0), *intent.path, (0, 0, 0)]
            while len(points) > 1:
                points = [tuple(a + t * (b - a) for a, b in zip(left, right))
                          for left, right in zip(points, points[1:])]
            x, y, z = points[0]
            values.update(AngleX=26*x, AngleY=22*y, AngleZ=20*z, PositionX=x*6)
        frames.append({"time": round(.16 + (duration - .32) * t, 4),
                       "values": {k: round(v, 4) for k, v in values.items()}})
    return {"version": 1, "actions": [{"kind": "trajectory", "duration": duration, "frames": frames}]}


GUIDE = """
你正在控制一个 Live2D 角色。请先根据本轮内容和你想表达的情绪，自主决定身体动作。
第一行仅写 @motion 后接一行 JSON（不要代码围栏），再换行给出正常答复。
可用连续数值 mood（消沉到愉悦）、gaze_x（左到右）、gaze_y（下到上）、tilt（歪头）范围 -1 到 1，
energy、nod、shake、speech 的强度范围 0 到 1。可选 path 为 2 到 6 个三元数组 [左右,上下,侧倾] 组成的曲线控制点，各轴 -1 到 1。可自行创造轨迹。不需要的维度可省略。不要输出路径、指令或工具调用。
"""


def expressive_stream(chunks, deliver):
    """Consume at most one bounded first line. Preserve ordinary model responses verbatim."""
    pending = ""
    probing = True
    for chunk in chunks:
        if not probing:
            yield chunk
            continue
        pending += chunk
        line, sep, rest = pending.partition("\n")
        if len(line) <= 400 and ("@motion ".startswith(line) or line.startswith("@motion ")):
            if not sep:
                continue
            try:
                intent = Expression(**json.loads(line[8:]))
            except (TypeError, ValueError, RecursionError):
                pass
            else:
                deliver(intent)
                pending = rest
        probing = False
        if pending:
            yield pending
        pending = ""
    if pending:
        yield pending
