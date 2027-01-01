"""Conservative local gates. No authorization can originate in speech or a gesture."""

import re
from .flow import decide

NAME = re.compile(r"^\s*(?:[薇微维]{2}安|Vivian(?![a-z]))[，,。!！ ]*", re.I)
PARTIAL = re.compile(r"(?:然后|但是|如果|比如|因为|等我|那个|就是|还有|以及|我想|帮我|请)$")
OTHER = re.compile(
    r"^(?:小[王李张赵陈明林]|[爸妈哥姐]{1,2}|老师|同学|大家|你们|我自己|自言自语|他说|她说|电视)"
)
DIRECT = re.compile("^(?:请|帮我|能帮我|再讲|你能|麻烦你|刚才你|我想问|继续讲|解释一下)")


def addressed(text: str, face: dict | None, recent: bool) -> tuple[str, str]:
    phrase = text.strip(" ，。！!?？")
    named = bool(NAME.match(phrase))
    body = NAME.sub("", phrase)
    if not body or PARTIAL.search(body) or OTHER.search(body):
        return "review", "未说完或对象不明"
    if face is not None and (
        not face.get("reliable")
        or face.get("multiple")
        or not face.get("front")
        or not face.get("speaking")
    ):
        return "review", "未确认单人正面说话"
    action = decide(body, task="paused")["action"]
    control = action in ("cancel", "pause", "resume", "silent", "listen")
    if not named and not (recent and (control or face is not None and DIRECT.search(body))):
        return "review", "请先称呼薇薇安，或手动核对"
    if control:
        return action, "本机语音控制"
    if len(body) < 2 or re.fullmatch("[嗯啊呃哦]+", body):
        return "review", "片段过短"
    return "submit", "明确称呼" if named else "连续对话与口部动作相符"


def initiative(
    event: str, greet: bool, remote: bool, quiet: bool, elapsed: float, cooldown: int
) -> str:
    if event != "back" or quiet or elapsed < cooldown:
        return "gesture"
    return "remote" if remote else "local" if greet else "gesture"
