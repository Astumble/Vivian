"""Prioritize confirmed speech, keeping speculative output volatile and silent."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import threading
import time
from uuid import uuid4

from native_app.live2d.profile import save, read, within
from vivian_agent.application.memory_policy import classify
from .audio import Player, Speaker
from .library import Library, scope
from .load import ForecastBudget
from .batch import Batch
from .predict import Predictor, Forecasts
from .quality import split


class Speech:
    def __init__(self, studio, models, timeline, stage, notify):
        self.studio, self.models, self.timeline = studio, models, timeline
        self.stage, self.notify = stage, notify
        self.root = studio.root
        self.library = Library(self.root)
        self.player = Player(timeline, stage)
        self.forecasts = Forecasts()
        self.budget = ForecastBudget()
        self.net = Predictor(self.root / "prediction")
        self.feedback_path = self.root / "prediction" / "feedback.json"
        self.feedback = read(self.feedback_path) if self.feedback_path.exists() else []
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="voice")
        self.route = "idle"
        self.last_rank = {}
        self.rendered = {}
        self.playback = {}
        self._cloud = None
        self._reserved = {}
        self.local_budget = 8.0
        self.local_slot = threading.BoundedSemaphore(1)
        self.batch = Batch(self)
        self.filler = True
        self.job = self.speculation = None
        self.last_text = ""
        self.last_output = 0.0
        self.on_spoken = lambda text: None
        self.capacity = threading.BoundedSemaphore(4)
        self.lock = threading.RLock()
        self.warming = None
        self.warm_stop = threading.Event()

    @property
    def cloud(self):
        return self._cloud

    @cloud.setter
    def cloud(self, provider):
        with self.lock:
            self._cloud = provider
            self._reserved.clear()

    def reserve(self, texts, confirm=False):
        """Session-local, single-use approvals for exact final replies in the default style."""
        if confirm is not True:
            raise PermissionError("请在本机确认要授权的每条短句")
        if (
            not isinstance(texts, list)
            or len(texts) > 24
            or any(
                not isinstance(t, str)
                or not 1 <= len(t) <= 72
                or t.strip() != t
                or not t.isprintable()
                or classify(t) > 1
                for t in texts
            )
        ):
            raise ValueError("最多授权 24 条不含敏感信息的单行回复，每条 1–72 字")
        with self.lock:
            if texts and (
                not self.cloud
                or self.cloud.key != scope(self.studio.snapshot(identity_only=True), "自然")
            ):
                raise PermissionError("请先绑定当前角色和自然表达方式的同音色云服务")
            self._reserved = dict.fromkeys(texts)

    def reply(self, ticket, text):
        if not self.timeline.valid(ticket):
            return
        with self.lock:
            if text in self._reserved:
                del self._reserved[text]
                return self.say(ticket, text, cloud_consent=True, whole_reply=True)
        return self.say(ticket, text)

    def status(self):
        with self.forecasts.lock:
            self.forecasts.prune()
            queue = [
                dict(text=r.text, score=r.score, state=r.state)
                for r in self.forecasts.items.values()
            ]
        with self.lock:
            reserved = list(self._reserved)
        return dict(
            route=self.route,
            predictor=self.last_rank.copy(), rendered=self.rendered.copy(), playback=self.playback.copy(),
            playing=bool(self.player.active),
            segment=self.player.segment,
            position=round(self.player.position, 2),
            sync=self.player.sync,
            queue=queue,
            headroom=self.budget.report.copy(),
            network=self.net.report,
            feedback=len(self.feedback),
            speaker=self.player.sink is Speaker,
            cloud=bool(self.cloud),
            reserved=reserved,
            local_budget=self.local_budget,
            batch=self.batch.status(),
            busy=bool(self.job and not self.job.done()),
        )

    def schedule(self, fn, *args):
        if not self.capacity.acquire(False):
            raise ValueError("语音队列已满")

        def task():
            try:
                fn(*args)
            except InterruptedError:
                pass
            except Exception as e:
                self.notify("语音任务失败", e)
            finally:
                self.capacity.release()

        return self.executor.submit(task)

    def cancel(self, ticket=None):
        if ticket is not None and not self.timeline.valid(ticket):
            return
        self.batch.stop()
        self.forecasts.invalidate(owner=ticket.generation if ticket else None)
        self.player.stop(ticket)
        self.route = "stopped"

    def warm(self, enabled):
        """Opt-in read-aloud initialization; no generation, mic, playback or turn."""
        with self.lock:
            if not enabled:
                self.warm_stop.set()
                return
            if self.warming and self.warming.is_alive():
                return
            if self.studio.thread and self.studio.thread.is_alive():
                return
            self.warm_stop = stop = threading.Event()

            def load():
                try:
                    settings = self.studio.snapshot()
                    if stop.is_set():
                        return
                    self.notify("正在准备本机语音模型")
                    self.models.prepare_tts(
                        settings["weights"], stop=stop.is_set, ref=settings["ref"]
                    )
                    self.models.prepare_asr(stop=stop.is_set)
                    if not stop.is_set():
                        self.notify("本机合成和转录模型已就绪")
                except InterruptedError:
                    pass
                except Exception as exc:
                    if not stop.is_set():
                        self.notify("语音预热未完成，可检查参考音和本地依赖", exc)

            self.warming = threading.Thread(target=load, daemon=True, name="voice-warm")
            self.warming.start()

    def close(self):
        self.warm(False)
        self.cancel()
        self.cloud = None
        self.models.close()
        self.executor.shutdown(wait=False, cancel_futures=True)

    def teach(self, query, answer, positive):
        if (
            not 1 <= len(query) <= 200
            or not 1 <= len(answer) <= 72
            or type(positive) is not bool
            or classify(query + answer) > 1
        ):
            raise ValueError("仅接受已授权的非敏感短句反馈")
        self.feedback = (self.feedback + [dict(query=query, answer=answer, positive=positive)])[
            -128:
        ]
        save(self.feedback_path, self.feedback)

    def train(self):
        self.net.fit(self.feedback)
        self.notify("预测权重已保存并加载")

    def forecast(self, ticket, query, eagerness, style="自然"):
        if (
            not eagerness
            or not self.timeline.valid(ticket)
            or self.studio.thread
            and self.studio.thread.is_alive()
        ):
            return
        try:
            key = scope(self.studio.snapshot(identity_only=True), style)
        except ValueError:
            return
        loaded = bool(getattr(getattr(self.models, "tts", None), "proc", None))
        limit = self.budget.limit(max(1, round(4 * eagerness)), loaded=loaded)
        if not limit:
            return
        candidates = self.net.rank(query, limit)
        self.last_rank = dict(model=self.net.report.get("id") if self.net.net else "rule",
                              count=len(candidates), at=time.strftime("%H:%M:%S"))
        for row in candidates:
            if row["score"] < 0.12 or self.library.match(key, row["text"], style):
                continue
            with self.forecasts.lock:
                if not self.timeline.valid(ticket):
                    return
                self.forecasts.add(key, row["text"], row["score"], owner=ticket.generation)
        if len(self.forecasts):
            self.speculation = self.schedule(self._forecast, ticket, style)

    def _forecast(self, ticket, style):
        while self.timeline.valid(ticket) and (row := self.forecasts.next(owner=ticket.generation)):

            def stopped():
                return row.stop.is_set() or ticket.stop.is_set() or time.monotonic() > row.expires

            try:
                if self.player.active or self.studio.thread and self.studio.thread.is_alive():
                    row.state = "skipped"
                    return
                settings = self.studio.snapshot()
                if row.scope != scope(settings, style):
                    return
                with tempfile.TemporaryDirectory(dir=self.root) as folder:
                    path = Path(folder) / "forecast.wav"
                    quality = self._render(row.text, path, settings, stopped, 31, style=style)
                    with self.forecasts.lock:
                        if not stopped() and quality["status"] == "pass":
                            row.value = path.read_bytes()
                            row.state = "ready"
                        else:
                            row.state = "rejected"
            except InterruptedError:
                return
            except Exception:
                row.state = "failed"
                raise
            finally:
                row.finished.set()

    def _render(self, text, path, settings, stopped, seed, *, cloud=False, log=False, style="自然"):
        ref = settings["ref"]
        key = scope(settings, style)
        if stopped():
            raise InterruptedError()
        if cloud:
            if self.cloud is not cloud:
                raise InterruptedError()
            cloud.synthesize(key, text, path, True)
        else:
            started = time.monotonic()
            self.models.synthesize(
                text, ref, path, settings["weights"], lang="zh", stop=stopped, seed=seed
            )
            self.rendered = dict(version=settings["version"], reference=ref["lang"], output="zh",
                                 model="trained" if settings["weights"] else "GPT-SoVITS v2",
                                 ms=round((time.monotonic()-started)*1000), at=time.strftime("%H:%M:%S"))
        if stopped():
            raise InterruptedError()
        try:
            transcript = self.models.transcribe(path, "zh", stopped)
        except InterruptedError:
            raise
        except Exception as e:
            transcript = ""
            self.notify("转录不可用，需人工复核", e)
        if log:
            return self.library.screen(
                key,
                text,
                style,
                path,
                transcript,
                ref["path"],
                source="cloud" if cloud else "local",
                stop=stopped,
            )["quality"]
        return self.library.check(key, text, style, path, transcript, ref["path"])

    def _limited(self, deadline, text, path, settings, stopped, seed, style):
        # A worker can be waiting for a model lock or inside CPU inference.
        # Fence late results, never submit them to playback, and bound concurrent work.
        def expired():
            return stopped() or time.monotonic() >= deadline

        done = threading.Event()
        result = []

        def run():
            try:
                result.append(
                    self._render(text, path, settings, expired, seed, log=True, style=style)
                )
            except Exception as error:
                result.append(error)
            finally:
                self.local_slot.release()
                done.set()

        while not expired():
            if self.local_slot.acquire(timeout=0.025):
                threading.Thread(target=run, daemon=True, name="voice-budget").start()
                break
        while not expired():
            if done.wait(0.015):
                if expired():
                    break
                if isinstance(result[0], Exception):
                    raise result[0]
                return result[0]
        raise InterruptedError()

    def _play(self, ticket, path, text):
        if not self.timeline.valid(ticket):
            return False
        self.on_spoken(text)
        played = self.player.play(ticket, path)
        if played:
            self.playback = dict(route=self.route, at=time.strftime("%H:%M:%S"),
                                 speaker=self.player.sink is Speaker)
            self.last_output = time.monotonic()
            self.last_text = text
        return played

    def audition(self, ticket, path, text):
        self.route = "audition"
        self.job = self.schedule(self._play, ticket, path, text)

    def say(
        self,
        ticket,
        text,
        style="自然",
        version=None,
        preview=False,
        cloud_consent=False,
        *,
        whole_reply=False,
    ):
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 2000 or classify(text) > 2:
            raise ValueError("请使用不含隐私标记和密钥的 1–2000 字文本")
        if any("぀" <= ch <= "ヿ" for ch in text):
            raise ValueError("当前仅支持中文朗读，请提供中文正文")
        if not isinstance(style, str) or not 1 <= len(style) <= 24:
            raise ValueError("表达方式需为 1–24 个字")
        if not self.timeline.valid(ticket):
            return
        # Bind approval to the provider at submission. Never inherit a later binding.
        provider = self.cloud if cloud_consent is True and not preview else None
        self.job = self.schedule(
            self._say, ticket, text, style, version, preview, provider, whole_reply
        )

    def _say(self, ticket, text, style, version, preview, provider, whole_reply):
        try:
            identity = self.studio.snapshot(version, preview, identity_only=True)
            key = scope(identity, style)
            used_filler = False
            available = () if preview else self.library.phrases(key, text, style)
            for sentence in split(text, available):
                if not self.timeline.valid(ticket):
                    return
                if not sentence.strip():
                    continue
                cache = None if preview else self.library.match(key, sentence, style)
                allowed = (
                    provider is not None
                    and provider is self.cloud
                    and (not whole_reply or sentence == text)
                    and provider.key == key
                    and classify(text) <= 1
                    and classify(sentence) <= 1
                )
                deadline = time.monotonic() + self.local_budget if allowed else None
                forecast = None
                if not preview and not cache:

                    def pending():
                        if self.timeline.valid(ticket):
                            self.route = "local"
                            self.stage(
                                "motion.perform",
                                scene="think",
                                turn=self.player.turn_for(ticket),
                                intensity=0.35,
                            )

                    forecast = self.forecasts.take(
                        key,
                        sentence,
                        owner=ticket.generation,
                        stop=ticket.stop.is_set,
                        wait=max(0.0, deadline - time.monotonic()) if deadline else 120.0,
                        on_wait=pending,
                    )
                self.forecasts.invalidate(owner=ticket.generation)
                if not self.timeline.valid(ticket):
                    return
                if cache:
                    self.route = "library"
                    if not self._play(ticket, cache, sentence):
                        return
                    continue
                if forecast:
                    self.route = "forecast"
                    with tempfile.TemporaryDirectory(dir=self.root) as folder:
                        path = Path(folder) / "confirmed.wav"
                        path.write_bytes(forecast)
                        if not self._play(ticket, path, sentence):
                            return
                    continue
                settings = self.studio.snapshot(version, preview)
                if scope(settings, style) != key:
                    raise InterruptedError()
                self.route = "local"
                self.stage(
                    "motion.perform",
                    scene="think",
                    turn=self.player.turn_for(ticket),
                    intensity=0.4,
                )
                stopped = ticket.stop.is_set

                def transition():
                    if not stopped():
                        self.stage(
                            "motion.perform",
                            scene="work",
                            turn=self.player.turn_for(ticket),
                            intensity=0.32,
                        )
                        filler = "请稍等一下。"
                        ready = self.library.match(key, filler, style)
                        if ready and not stopped() and filler != sentence:
                            self._play(ticket, ready, filler)

                timer = None
                if not preview and not used_filler and self.filler:
                    timer = threading.Timer(2.0, transition)
                    timer.daemon = True
                    timer.start()
                    used_filler = True
                try:
                    passed = None
                    for attempt in range(3):
                        if stopped():
                            raise InterruptedError()
                        cloud = attempt == 2
                        if cloud and (not allowed or provider is not self.cloud):
                            break
                        if not cloud and deadline and time.monotonic() >= deadline:
                            continue
                        dest = within(self.root, "audio/" + uuid4().hex + ".wav")
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        try:
                            if deadline and not cloud:
                                q = self._limited(
                                    deadline, sentence, dest, settings, stopped, 31 + attempt, style
                                )
                            else:
                                q = self._render(
                                    sentence,
                                    dest,
                                    settings,
                                    stopped,
                                    31 + attempt,
                                    cloud=provider if cloud else False,
                                    log=True,
                                    style=style,
                                )
                            if stopped():
                                raise InterruptedError()
                        except InterruptedError:
                            if stopped() or cloud or not deadline or time.monotonic() < deadline:
                                raise
                            self.notify("本地合成超时，切换到本句已授权的同音色服务")
                            continue
                        except Exception as e:
                            self.notify("云合成失败" if cloud else "本地合成失败", e)
                            if not allowed:
                                break
                            continue
                        if q["status"] == "pass":
                            passed = dest
                            self.route = "cloud" if cloud else "local"
                            break
                        self.notify("未通过质检 · " + "、".join(q["issues"]))
                finally:
                    if timer:
                        timer.cancel()
                        timer.join()
                if not passed:
                    raise ValueError("语音未通过，已保留文字和表情")
                if not self._play(ticket, passed, sentence):
                    return
        except InterruptedError:
            return
        except Exception as e:
            if self.timeline.valid(ticket):
                self.route = "text"
                self.stage(
                    "motion.perform", scene="idle", turn=self.player.turn_for(ticket), intensity=0.3
                )
                self.notify("文字回退", e)
