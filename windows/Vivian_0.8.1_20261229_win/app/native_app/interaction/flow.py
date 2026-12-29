"""Single foreground timeline. Cancellation fences asynchronous speech and controls."""

from dataclasses import dataclass, field
from threading import Event, RLock
import re
from uuid import uuid4

PREFERENCES = dict(
    dnd=False,
    initiative=0.6,
    cooldown=90,
    interrupt=True,
    length=160,
    emotion=0.6,
    motion=0.7,
    pause_ms=540,
    memory=0.6,
    predict=0.4,
)

# The recognizer may omit punctuation. Match the entire spoken command so a
# reference to a button, a negative, or a question cannot operate it.
_REQUEST = r"(?:麻烦|请)?(?:你)?(?:帮我)?(?:先|暂时|现在)?"
_CONTROL = re.compile(
    _REQUEST
    + r"(?:(?P<cancel>(?:紧急|马上|立即|立刻|全部)?(?:停止(?:全部|任务)?|取消(?:任务)?|停下))"
    r"|(?P<pause>暂停(?:一下|播放|任务)?|停一下|等一下|等一等|稍等(?:一下)?)"
    r"|(?P<resume>(?:可以)?(?:继续|恢复)(?:播放|任务)?(?:了)?))"
    r"(?:吧|谢谢)?"
)
_LISTEN = re.compile(_REQUEST + r"(?:我还没(?:有)?说完|(?:让|等)我(?:先|把话)?说完|别打断我)")
_QUIET = re.compile(
    _REQUEST
    + r"(?:(?:保持)?安静(?:一下)?|(?:先别|别|不要|不用|无需)(?:打扰我?|出声|说话?|朗读|回应|播报|发声)"
    r"|(?:仅|只)(?:用|要)?文字(?:回复|回答|沟通)?)"
)
_REST = re.compile(r"^我(?:现在)?(?:先)?(?:要|准备)?(?:去)?(?:睡觉|休息|睡)了")
_MEETING = re.compile(r"^我(?:现在)?(?:正?在|正)(?:开会|上课|通话)(?:中|呢)?")


def _quiet_context(phrase):
    """Return whether to suppress audio and retain a possible text request."""
    if _QUIET.fullmatch(phrase):
        return True, False
    if _REST.match(phrase) or _MEETING.match(phrase):
        # Silence is local to this request. The user might still want a job
        # completed in text. Do not change persistent settings automatically.
        return True, True
    if re.match(_REQUEST + r"(?:仅|只)(?:用|要)?文字(?:回复|回答|沟通)", phrase):
        return True, True
    return False, False


@dataclass(frozen=True)
class Ticket:
    turn: str
    task: str
    character: str
    generation: str = field(default_factory=lambda: uuid4().hex)
    stop: Event = field(default_factory=Event)
    paused: Event = field(default_factory=Event)


class Timeline:
    def __init__(self):
        self.lock = RLock()
        self.current = None

    def begin(self, turn, task, character):
        with self.lock:
            self.cancel()
            self.current = Ticket(turn, task, character)
            return self.current

    def valid(self, ticket):
        with self.lock:
            return self.current is ticket and not ticket.stop.is_set()

    def cancel(self, ticket=None):
        with self.lock:
            if not self.current or (ticket and self.current is not ticket):
                return False
            self.current.stop.set()
            self.current = None
            return True


def decide(
    text,
    *,
    prefs=None,
    addressed=True,
    finished=True,
    busy=False,
    playing=False,
    task="idle",
    recent=99999,
    hits=0,
    repeated=False,
):
    p = {**PREFERENCES, **(prefs or {})}
    phrase = re.sub(r"[\s，。！？!?,.]", "", text)

    def choice(action, reason, scene="idle"):
        active = action in {"brief", "deep", "interrupt", "proactive"}
        return dict(
            action=action,
            reason=reason,
            scene=scene,
            memory_hits=hits,
            length=p["length"] if action == "deep" else min(56, p["length"]),
            emotion=p["emotion"] if active else 0,
            intensity=0 if action == "silent" else p["motion"] * (0.45 if busy else 1),
            prediction=p["predict"] if active and not busy else 0,
        )

    if not addressed:
        return choice("silent", "背景声或未授权的上下文")
    control = _CONTROL.fullmatch(phrase)
    intent = control.lastgroup if control else None
    if intent == "cancel":
        return choice("cancel", "明确停止，立即撤权", "quiet")
    if intent == "pause":
        return choice("pause", "保留进度，等待继续", "quiet")
    if intent == "resume" and task == "paused":
        return choice("resume", "用户请求继续", "work")
    if p["dnd"]:
        return choice("silent", "已开启免打扰", "quiet")
    quiet, keep = _quiet_context(phrase)
    if quiet:
        result = choice("silent", "当前场景需要安静，本轮不朗读", "quiet")
        if keep:
            result["keep_draft"] = True
        return result
    if not finished or _LISTEN.fullmatch(phrase):
        return choice("listen", "还没有说完", "think")
    if not phrase:
        if task not in ("done", "failed") or p["initiative"] == 0:
            return choice("silent", "没有需要主动报告的事项")
        if busy or recent < p["cooldown"]:
            return choice("delay", "用户正忙或仍在冷却")
        if p["initiative"] < 0.5 and task == "done":
            return choice("gesture", "低主动程度，仅提示结果", "success")
        return choice("proactive", "有新的任务结果", "success" if task == "done" else "failure")
    if playing:
        return choice(
            "interrupt" if p["interrupt"] else "delay",
            "允许插话" if p["interrupt"] else "等待当前播放结束",
            "think",
        )
    if repeated or phrase in ("嗯", "好", "知道了", "明白了", "我明白了", "我知道了", "我懂了"):
        return choice("gesture", "避免重复回答", "greet")
    if busy or any(
        s in phrase for s in ("简短", "简单说", "一句话", "不用解释", "只说结论", "我在忙")
    ):
        return choice("brief", "用户忙碌或要求简答", "work")
    if len(phrase) > 20 or any(x in phrase for x in ("为什么", "详细", "解释", "如何", "怎么")):
        return choice("deep", "需要解释或分步骤", "think")
    if hits * p["memory"] >= 1:
        return choice("deep", "有相关且获准使用的项目记忆", "think")
    return choice(
        "brief",
        "简短交流",
        "comfort" if any(x in phrase for x in ("累", "难过", "沮丧")) else "greet",
    )
