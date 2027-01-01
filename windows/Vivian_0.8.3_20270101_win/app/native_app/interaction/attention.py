"""Single latest revision, in-process only. No transcript history or disk cache."""

from . import affect, affect_model
import re
from threading import Condition, Thread
import time

TRAIN = {
    "question": "怎样去车站|这是哪里|为什么会下雪|需要带伞吗|还要等多久呢|怎么设置铃声|是否值得一试|你觉得呢|能讲一下吗|何时发车|我们该如何处理|几楼有食堂",
    "success": "太好了终于搞定|恭喜你赢得冠军|我已经完成啦|全部搞定了|干得漂亮|顺利通关|安装成功|我做到了|我的愿望实现了|太棒啦|问题排除了|结果符合预期",
    "concern": "身体不舒服|好累好累|心里好委屈啊|我很着急|感觉压力好大|好烦躁|我担心出错|我很害怕|我好失落|有一点伤心|状态不好|真难受",
    "negative": "不是那样|不可以|我没办完|没有搞定|并未取得胜利|拒绝这项申请|不是的|无法做到|我不要|请别继续|还未结束|这不正确",
    "quote": "报纸上说会下雨|文中提到时间|他说他不去|母亲问我饿不饿|她说了句晚安|“这是一段引文”|文案写着欢迎|老师让我们背诵|原文如下|故事的名字叫作|这是引用|他说他做到了",
    "neutral": "这里有两把椅子|我住在北京|吃完午饭去图书馆|一串红灯笼|我的笔记本|上午十点集合|我在学习数学|给我一个例子|从前有座山|一块石头|日程表|晚饭吃面",
}


def baseline(text: str) -> str:
    for kind, pattern in (
        ("question", "吗|怎么|为什么|？"),
        ("success", "成功|完成|搞定"),
        ("concern", "难过|担心|累"),
        ("negative", "不|没"),
        ("quote", "说|“"),
    ):
        if re.search(pattern, text):
            return kind
    return "neutral"


class Intent:
    """Ridge classifier over normalized frozen BGE features with syntax guards."""

    def __init__(self):
        self.encoder = None
        self.expression = None

    def predict(self, text: str) -> str:
        import numpy as np

        self.expression = None
        if self.encoder is None:
            encoder = affect_model.encoder()
            pairs = [(j, x) for j, group in enumerate(TRAIN.values()) for x in group.split("|")]
            x = np.array(encoder.encode([s for _, s in pairs]))
            self.center = x.mean(axis=0)
            x -= self.center
            self.weights = x.T @ np.linalg.solve(
                x @ x.T + 0.1 * np.eye(len(x)), np.eye(len(TRAIN))[[j for j, _ in pairs]]
            )
            self.encoder = encoder
        point = affect_model.text_point(text)
        scores = (point - self.center) @ self.weights
        if re.search(
            "说[他她我]|[他她师]说|问[你我他她]|[他她]问|引[用号]|[「“《]|原[话文句]|写着|摘录|台词|日志显示",
            text,
        ):
            return "quote"
        # Share the same encoding. Only the revision owner can publish this result.
        self.expression = affect_model.expression(point)
        if re.search("怎么|怎样|[哪几]|为什么|是否|能否|什么|如何|多久|要不要|是不是|吗|[?？]", text):
            return "question"
        if re.search(
            "不[是必能用行需想对要同打]|没有|还没|没[有能拿通办]|别[去做动点]|拒绝|未能", text
        ):
            return "negative"
        if re.search("成功|完成|顺利|终于|搞定|通过|做[好完成]|达成", text):
            return "success"
        if re.search("累|伤心|难过|担心|紧张|焦虑|烦|伤感|害怕|难受|压力", text):
            return "concern"
        winner = int(scores.argmax())
        return list(TRAIN)[winner] if scores[winner] > 0.16 else "neutral"


class Drafts:
    def __init__(self, publish, model=None):
        self.publish = publish
        self.model = model or Intent()
        self.changed = Condition()
        self.revision = 0
        self.latest = None
        self.worker = None
        self.until = 0
        self.closed = False
        self.semantic = True

    def change(self, action: str, text: str = "") -> None:
        with self.changed:
            if self.closed:
                return
            self.revision += 1
            ticket = affect.text_revision()
            self.latest = None
            self.until = 0 if action == "clear" else time.monotonic() + 3
            self.publish("typing" if self.until else "")
            if action == "text" and self.semantic and text.strip():
                self.latest = (self.revision, ticket, text[-192:])
                if self.worker is None:
                    self.worker = Thread(target=self._process, daemon=True, name="draft-intent")
                    self.worker.start()
                self.changed.notify()

    def _process(self):
        while True:
            with self.changed:
                self.changed.wait_for(lambda: self.closed or self.latest is not None)
                if self.closed:
                    return
                (revision, ticket, text), self.latest = self.latest, None
            try:
                kind = self.model.predict(text)
            except Exception:
                kind = "typing"
            finally:
                del text
            with self.changed:
                if not self.closed and revision == self.revision and self.until > time.monotonic():
                    if self.semantic and kind not in ("quote", "typing"):
                        affect.publish_text(ticket, getattr(self.model, "expression", None))
                    self.publish(kind)
                del kind

    def close(self) -> None:
        with self.changed:
            self.closed = True
            affect.text_revision()
            self.latest = None
            self.changed.notify_all()
        if self.worker:
            self.worker.join(0.1)
