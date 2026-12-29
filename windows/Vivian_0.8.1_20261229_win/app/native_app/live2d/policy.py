"""Semantic intent, decaying affect, constrained candidate selection and timing."""

import math
import time
from collections import deque

from vivian_agent.extensions.agents.expression import Expression, trajectory
from .learning import ACTIONS, SCENES, VALENCE, ENERGY, baseline, controls
from .profile import read, save, slug, within

PRIORITY = dict(greet=3, think=1, work=2, success=3, failure=4, comfort=5, idle=0, quiet=9)
POSES = {
    "welcome": (0.7, 0.3, 0.3, -0.55, 0.8, 0),
    "ponder": (0.05, 0.56, 0.6, 0.58, 0.1, 0),
    "focus": (0.04, -0.46, -0.54, 0.22, 0.18, 0),
    "cheer": (0.98, 0.26, 0.5, 0.36, 1, 0),
    "concern": (-0.64, -0.34, -0.48, -0.29, 0, 0.52),
    "comfort": (-0.26, 0.06, -0.2, 0.55, 0.46, 0),
    "observe": (0, -0.56, 0.19, -0.32, 0, 0),
}


def number(v, lo=0, hi=1):
    if type(v) not in (int, float) or not lo <= v <= hi:
        raise ValueError("数值超出允许范围")
    return v


def meaning(text, scene):
    if not isinstance(text, str) or len(text) > 512 or type(scene) is not str or scene not in SCENES:
        raise ValueError("请使用有效场景和简短文字")
    if any(word in text for word in ("安静", "别动", "先别说", "不用回应")):
        return "quiet", 0
    if scene != "quiet" and any(
        word in text
        for word in (
            "高兴不起来",
            "不开心",
            "难过",
            "想哭",
            "好累",
            "伤心",
            "沮丧",
            "不想庆祝",
            "焦虑",
            "不高兴",
        )
    ):
        return "comfort", -0.92
    if scene == "idle":
        for name, words in [
            ("failure", ("失败", "出错")),
            ("success", ("通过了", "做完了", "成功")),
            ("greet", ("你好", "早上好", "嗨")),
            ("think", ("为什么", "思考", "？")),
        ]:
            if any(word in text for word in words):
                scene = name
                break
    return scene, VALENCE[SCENES.index(scene)]


class Policy:
    def __init__(self, brain, root):
        self.brain = brain
        self.root = root
        self.last = {}
        self.mood = self.then = 0
        self.blocked = deque(maxlen=64)
        self.turn = ""
        self.priority = -1
        self.mode = "auto"
        self.recent = deque(maxlen=4)

    def affect(self):
        return self.mood * math.exp(-(time.monotonic() - self.then) / 14)

    def calibrate(self, model, gain=None):
        file = within(self.root, "calibration-" + slug(model) + ".json")
        if gain is not None:
            save(file, dict(gain=number(gain, 0.15, 1)))
        return dict(gain=number(read(file)["gain"], 0.15, 1) if file.is_file() else 1)

    def stop(self, stage, turn=""):
        if turn:
            self.blocked.append(slug(turn))
            if self.turn != turn:
                return dict(suppressed=True, seq=stage.packet["seq"])
        elif self.turn:
            self.blocked.append(self.turn)
        self.turn = ""
        self.priority = -1
        self.recent.clear()
        return stage.publish()

    def choose(self, x, scene):
        output = self.brain.predict(x)
        default = self.brain.info.get("default", "rules")
        use = output and (self.mode == "network" or self.mode == "auto" and default == "network")
        reference = baseline(x)
        scores = output["scores"][:] if use else [0.85 if j == reference else 0.02 for j in range(8)]
        for j, action in enumerate(ACTIONS):
            scores[j] -= 0.075 * sum(a == action for a, _ in self.recent)
        order = sorted(range(8), key=lambda i: -scores[i])
        pick = order[0]
        reason = "网络排序" if use else "规则基线"
        if scene == "quiet" or x[11] or not (x[13] or x[14]):
            pick, reason = 7, "静默、重复或能力不足"
        elif scene == "comfort" or (scene == "success" and x[10] < -0.55):
            pick, reason = 5, "先回应低落情绪"
        elif pick in (0, 3) and (not x[15] or x[8] < 0):
            pick, reason = 6, "缺少笑容控制或负面情绪"
        aux = output["controls"] if use else controls(x, pick)
        return dict(
            action=ACTIONS[pick],
            input=x,
            output=output,
            controls=aux,
            reason=reason,
            candidates=[ACTIONS[i] for i in order[:3]],
            baseline=ACTIONS[reference],
        )

    def features(self, ranges, scene, mood, repeat, busy):
        i = SCENES.index(scene)
        return [
            *map(int, (j == i for j in range(8))),
            mood,
            ENERGY[i],
            self.affect(),
            int(repeat),
            int(busy),
            int("AngleX" in ranges or "ParamAngleX" in ranges),
            int("ParamEyeBallX" in ranges),
            int("ParamMouthForm" in ranges or "EyeSmile" in ranges),
        ]

    def play(
        self,
        stage,
        scene="idle",
        text="",
        turn="",
        intensity=None,
        valence=None,
        busy=False,
        duration=None,
        envelope=None,
        started=None,
    ):
        now = time.monotonic()
        scene, mood = meaning(text, scene)
        if valence is not None:
            number(valence, -1, 1)
        if intensity is not None:
            number(intensity)
        if valence is not None and scene == "idle":
            scene = "comfort" if valence < -0.4 else "greet" if valence > 0.4 else "idle"
            mood = valence
        if turn:
            slug(turn)
        if type(busy) is not bool or type(turn) is not str:
            raise ValueError("回合或状态格式无效")
        active = time.time() < stage.packet.get("started", 0) + stage.packet["duration"]
        priority = PRIORITY[scene] if envelope is None else 6
        if turn in self.blocked or (active and self.priority > priority and (not turn or self.turn == turn)):
            return dict(suppressed=True, seq=stage.packet["seq"], reason="过期回合或更高优先级动作")
        repeat = (
            bool(self.recent) and self.last.get("scene") == scene and now - self.then < 2.6 and envelope is None
        )
        if valence is not None and scene != "comfort":
            mood = valence
        x = self.features(stage.profile["ranges"], scene, mood, repeat, busy)
        decision = dict(self.choose(x, scene), scene=scene)
        if repeat and scene != "quiet":
            return dict(suppressed=True, decision=decision, seq=stage.packet["seq"])
        self.last = decision
        action = self.last["action"]
        self.mood = 0.3 * x[10] + 0.7 * mood
        self.then, self.turn, self.priority = now, turn, priority
        if action == "still":
            if scene == "quiet" and turn:
                self.blocked.append(turn)
            return dict(stage.publish(), decision=self.last)
        self.recent.append((action, now))
        return self.animate(stage, action, intensity, duration, envelope, started)

    def animate(self, stage, action, intensity, duration, envelope, started=None):
        gain = self.calibrate(stage.profile["model"])["gain"]
        strength, delay, mix = self.last["controls"]
        scale = gain * (number(intensity) if intensity is not None else strength)
        emotion, gx, gy, tilt, nod, shake = POSES[action]
        expression = Expression(
            emotion * scale,
            scale,
            gx * scale,
            gy * scale,
            tilt * scale,
            min(1, scale * (nod + 0.24 * mix)),
            shake * scale,
        )
        plan = trajectory(expression)["actions"][0]
        delay = 0 if envelope else delay * 0.48
        length = duration or plan["duration"] + delay
        for frame in plan["frames"]:
            frame["time"] = delay + frame["time"] * (length - delay) / plan["duration"]
        return dict(
            stage.publish(duration=length, frames=plan["frames"], envelope=envelope, started=started),
            decision=self.last,
        )

    def speech(self, stage, duration, envelope, turn="", scene=None, played_at_ms=None):
        if not isinstance(envelope, list) or not 2 <= len(envelope) <= 1200:
            raise ValueError("需要 2–1200 个等时长音量样本")
        duration = number(duration, 0.2, 60)
        envelope = [number(v) for v in envelope]
        packet = stage.packet
        now = time.time()
        origin = now
        if played_at_ms is not None:
            if type(played_at_ms) is not int or not -100 <= now * 1000 - played_at_ms <= 60000:
                raise ValueError("播放起点超出本机有效时间范围")
            origin = min(now, played_at_ms / 1000)
            if origin + duration <= now:
                return dict(suppressed=True, seq=packet["seq"], reason="语音已结束")
        t = max(0, origin - packet.get("started", 0))
        if (
            scene is None
            and self.turn == turn
            and turn not in self.blocked
            and packet.get("frames")
            and 0 <= t < packet["duration"]
        ):
            length = packet.get("motionDuration", packet["duration"])
            self.priority = 6
            combined = stage.publish(
                duration=max(length, t + duration),
                started=packet["started"],
                frames=packet["frames"],
                motionDuration=length,
                voiceStart=t,
                voiceDuration=duration,
                envelope=envelope,
            )
            return dict(combined, decision=self.last)
        return self.play(
            stage, scene=scene or "work", turn=turn, duration=duration, envelope=envelope,
            started=origin if played_at_ms is not None else None,
        )
