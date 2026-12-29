"""One low priority, local-only batch per session. Only reviewed audio can be used."""

from threading import Condition, Event, RLock
from uuid import uuid4

from native_app.live2d.profile import within
from vivian_agent.application.memory_policy import classify
from .library import scope


DEFAULT_LINES = (
    "你好。",
    "我在听。",
    "好的，我先检查一下。",
    "好的，已暂停。",
    "好的，继续。",
    "可以再说一遍吗？",
    "请稍等一下。",
    "不客气。",
    "再见。",
)


class Batch:
    def __init__(self, speech):
        self.speech = speech
        self.future = None
        self.cancel = Event()
        self.lock = RLock()
        self.changed = Condition(self.lock)
        self.state = dict(id="", status="idle", total=0, current="", rows=[], pending=[])
        self.profile = None

    def status(self):
        with self.lock:
            if self.profile and self.profile != self.speech.studio.data["selected"]:
                return dict(id="", status="idle", total=0, current="", rows=[], pending=[], defaults=DEFAULT_LINES)
            return dict(self.state, rows=list(self.state["rows"]), pending=list(self.state["pending"]),
                        defaults=DEFAULT_LINES)

    def control(self, action, task, text=None):
        with self.changed:
            state = self.state
            if not task or task != state["id"] or self.profile != self.speech.studio.data["selected"]:
                raise ValueError("预制任务已更换，请刷新")
            status = state["status"]
            if action == "pause" and status == "running" and state["pending"]:
                state["status"] = "pausing" if state["current"] else "paused"
            elif action == "resume" and status in ("pausing", "paused"):
                state["status"] = "running"
            elif action == "next" and status in ("running", "pausing", "paused") and text in state["pending"]:
                state["pending"].remove(text)
                state["pending"].insert(0, text)
            else:
                raise ValueError("任务已结束或该句已开始，无法更改")
            self.changed.notify_all()

    def start(self, texts=None, style="自然"):
        if texts is None:
            texts = list(DEFAULT_LINES)
        if (
            not isinstance(texts, list)
            or not 1 <= len(texts) <= 24
            or not isinstance(style, str)
            or not 1 <= len(style.strip()) <= 24
            or any(not isinstance(t, str) or not 1 <= len(t.strip()) <= 72 or classify(t) > 1 for t in texts)
        ):
            raise ValueError("请输入 1–24 条不含敏感信息的常用语，每条 1–72 字")
        lines = list(dict.fromkeys(t.strip() for t in texts))
        return self._start(lines, style)

    def regenerate(self, row):
        return self._start([row["text"]], row["style"], expected=row["scope"])

    def _start(self, lines, style, expected=None):
        engine = self.speech
        with self.lock:
            if (
                self.future
                and not self.future.done()
                or engine.job
                and not engine.job.done()
                or engine.studio.thread
                and engine.studio.thread.is_alive()
                or engine.speculation
                and not engine.speculation.done()
            ):
                raise ValueError("请等当前播放、训练或预生成结束")
            settings = engine.studio.snapshot(identity_only=True)
            key = scope(settings, style)
            if expected is not None and expected != key:
                raise ValueError("请先选择匹配的角色、权重和参考音色")
            self.profile = settings["profile"]
            self.cancel = Event()
            self.state = dict(id=uuid4().hex, status="running", total=len(lines), current="", rows=[],
                              pending=lines, style=style, regeneration=expected is not None)
            try:
                self.future = engine.schedule(self._run, style, key, expected is not None)
            except Exception:
                self.state["status"] = "failed"
                raise

    def stop(self, task=None):
        with self.changed:
            if task is not None and task != self.state["id"]:
                raise ValueError("预制任务已更换")
            if self.state["status"] in ("running", "pausing", "paused"):
                self.state["status"] = "stopping"
                self.cancel.set()
                self.changed.notify_all()

    def _take(self):
        with self.changed:
            if self.state["status"] == "pausing":
                self.state["status"] = "paused"
            self.changed.wait_for(lambda: self.state["status"] != "paused" or self.cancel.is_set())
            if self.cancel.is_set():
                raise InterruptedError()
            if not self.state["pending"]:
                return None
            text = self.state["pending"].pop(0)
            self.state["current"] = text
            return text

    def _run(self, style, key, regenerate):
        engine = self.speech
        stopped = self.cancel.is_set
        status = "done"
        try:
            settings = engine.studio.snapshot()
            while (text := self._take()) is not None:
                if stopped() or key != scope(settings, style):
                    raise InterruptedError()
                result = "cached"
                attempts = 0
                if regenerate or not engine.library.match(key, text, style):
                    first_seed = 100 + uuid4().int % 1000000 if regenerate else 31
                    for seed in (first_seed, first_seed + 1):
                        if stopped():
                            raise InterruptedError()
                        attempts += 1
                        path = within(engine.root, "audio/" + uuid4().hex + ".wav")
                        path.parent.mkdir(exist_ok=True)
                        quality = engine._render(text, path, settings, stopped, seed, log=True, style=style)
                        result = quality["status"]
                        if result == "pass":
                            break
                with self.lock:
                    self.state["current"] = ""
                    self.state["rows"].append(dict(text=text, status=result, attempts=attempts))
        except InterruptedError:
            status = "stopped"
        except Exception:
            status = "failed"
            raise
        finally:
            with self.lock:
                self.state.update(status="stopped" if stopped() else status, current="", pending=[])
            engine.notify(
                {
                    "done": "预制已完成，请到语音质检逐条审核",
                    "stopped": "常用语预制已停止",
                    "failed": "预制失败，请检查参考音和运行记录",
                }[self.state["status"]]
            )
