"""Semantic intent, decaying affect, constrained candidate selection and timing."""

import math
import time
from collections import deque

from .generator import as_frames
from .learning import ACTIONS, SCENES, VALENCE, ENERGY, baseline, controls
from .profile import read, save, slug, within

PRIORITY = dict(greet=3, think=1, work=2, success=3, failure=4, comfort=5, idle=0, quiet=9)


def text_shape(text: str) -> tuple[float, float, float]:
    """Only aggregate form survives the draft worker."""
    return (math.tanh(len(text) / 30), math.tanh(sum(c in "！!…" for c in text)),
            math.tanh(sum(c in "?？" for c in text)))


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
    def __init__(self, brain, root, motions):
        self.brain = brain
        self.motions = motions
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
        shape = text_shape(text)
        repeat = (bool(self.recent) and self.last.get("scene") == scene and now - self.then < 2.6
                  and envelope is None and self.last.get("intent") == [mood, intensity, busy, *shape])
        if valence is not None and scene != "comfort":
            mood = valence
        x = self.features(stage.profile["ranges"], scene, mood, repeat, busy)
        decision = dict(self.choose(x, scene), scene=scene, intent=[mood, intensity, busy, *shape])
        if repeat and scene != "quiet":
            return dict(suppressed=True, decision=decision, seq=stage.packet["seq"])
        self.last = decision
        action = self.last["action"]
        self.mood = 0.3 * x[10] + 0.7 * mood
        self.then, self.turn, self.priority = now, turn, priority
        if action == "still":
            if scene == "quiet" and turn:
                self.blocked.append(turn)
            return dict(stage.publish(chosen=action), decision=self.last)
        self.recent.append((action, now))
        plan = self.plan(stage.profile["model"], decision, intensity, duration, shape)
        return dict(stage.publish(duration=plan["duration"], frames=plan["frames"], envelope=envelope,
                                  started=started, chosen=action, opid=plan["opid"]), decision=decision)

    def draft(self, profile: dict, tag: str, affect=None) -> dict | None:
        scene = {"question": "think", "concern": "comfort", "success": "success",
                 "negative": "failure", "quote": "idle", "neutral": "idle",
                 "greet": "greet", "quiet": "quiet"}.get(tag)
        if not scene:
            return None
        # The preview reads the selected weights and mood without changing an agent turn.
        preview = Policy(self.brain, self.root, self.motions)
        preview.mode, preview.mood, preview.then = self.mode, self.mood, self.then
        inputs = preview.features(profile["ranges"], scene, VALENCE[SCENES.index(scene)], False, False)
        decision = preview.choose(inputs, scene)
        if decision["action"] == "still":
            return dict(action="still", frames=[], duration=0)
        return preview.plan(profile["model"], decision, None, None, getattr(tag, "shape", (0, 0, 0)), affect)

    def plan(self, model, decision, intensity, duration, shape, affect=None) -> dict:
        # The scene label is descriptive only. No action index enters the trajectory decoder.
        x = decision["input"]
        strength, delay, mix = decision["controls"]
        size, exclaim, question = shape
        v, a, c, parent = x[8], x[9], .65, 0
        if affect:
            c, parent = affect["confidence"], affect["opid"]
            if affect["mask"] & 5:
                v += .75 * c * (affect["valence"] - v)
            a += c * (affect["arousal"] - a)
        a = min(1., .82*a + .18*strength + .22*exclaim)
        focus = math.tanh(1.4*question + .6*size + .8*x[12] - .5*v)
        lateral = math.tanh(1.1*v - .75*focus + .48*size + .6*(mix-.5))
        tilt = math.tanh(.87*focus + .55*v + .32*exclaim + .6*(delay-.5))
        signal = [v, a, c, focus, lateral, tilt, min(1., .25*a + .5*mix + .35*exclaim), x[10]]
        length = duration or 2.85 - .86*a + .28*delay
        clip = self.motions.generate(signal, length, parent)
        gain = self.calibrate(model)["gain"]
        frames = as_frames(clip["points"], length, gain * (1 if intensity is None else number(intensity)))
        decision.update(generator=clip["generator"], opid=clip["opid"])
        return dict(action=decision["action"], duration=length, frames=frames, opid=clip["opid"])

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
                keep_motion=True,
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
