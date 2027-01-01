"""Trusted host owns all paths, selections, reviews and weight versions."""

from __future__ import annotations
from copy import deepcopy
import hashlib
from pathlib import Path
from threading import RLock, Thread, Event
import time
from uuid import uuid4
import numpy as np

from native_app.live2d.profile import slug, within, read, save
from .audio import read_wav, write_wav, resample


TEMPORARY = {
    "baiteng-short": ("baiteng_ja_short.wav", "a7af5dffd2ff24554e4d33d665683a48f5ed016e789092d6c7e07ae339bde708"),
    "baiteng-clean": ("baiteng_ja_clean.wav", "73217998caecb175bd0a2da18a72b3409999bad4cdb05345708135bbcb991dcf"),
    "baiteng-original": ("baiteng_ja.wav", "a213534e75a15fd826336e45affe8575fbe7b44ac824113269fa6922cf383080"),
}


def fingerprint(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def clean(x, rate, denoise, normalize):
    x = x - x.mean()
    if denoise:
        # Estimate a noise floor independently in each frequency band.
        hop = int(0.0125 * rate)
        frames = np.lib.stride_tricks.sliding_window_view(np.pad(x, (hop, 2 * hop)), 2 * hop)[::hop]
        window = np.sqrt(np.hanning(2 * hop))
        spec = np.fft.rfft(frames * window)
        floor = np.quantile(abs(spec), 0.12, axis=0)
        spec *= np.clip(1 - 1.3 * floor / (abs(spec) + 1e-7), 0.15, 1)
        out = np.zeros(len(x) + 3 * hop)
        for i, block in enumerate(np.fft.irfft(spec) * window):
            out[i * hop : i * hop + 2 * hop] += block
        x = out[hop : hop + len(x)]
    if normalize:
        x *= min(0.86 / max(0.001, abs(x).max()), 0.095 / max(0.001, np.sqrt((x * x).mean())))
    return x


def slices(rate, x):
    # Prefer a quiet boundary, keep every sample and avoid tiny tails.
    start = 0
    while len(x) - start > rate * 10:
        lo = start + rate * 5
        hi = min(start + int(rate * 9.8), len(x) - rate * 3)
        windows = np.lib.stride_tricks.sliding_window_view(x[lo:hi], rate // 20)[:: rate // 100]
        end = lo + int(np.argmin(np.mean(windows**2, axis=1))) * (rate // 100) + rate // 40
        yield x[start:end]
        start = end
    yield x[start:]


def profile(binding):
    return dict(
        binding=binding,
        clips={},
        active="base",
        previous="base",
        reference=None,
        versions={"base": dict(id="base", approved=True)},
    )


class Studio:
    def __init__(self, workspace, root):
        self.workspace, self.root = workspace, root
        self.file = within(root, "profiles.json")
        self.lock = RLock()
        self.data = (
            read(self.file)
            if self.file.exists()
            else dict(selected="fish", profiles={"fish": profile("fish")}, tasks={})
        )
        self.thread = None
        self.abort, self.paused = Event(), Event()
        self.closed = False
        for task in self.data["tasks"].values():
            if task["status"] in ("running", "paused", "cancelling"):
                task.update(status="interrupted", message="上次运行中断，可重新训练")

    @property
    def current(self):
        return self.data["profiles"][self.data["selected"]]

    def persist(self):
        save(self.file, self.data)

    def state(self):
        with self.lock:
            p = self.current
            return deepcopy(
                dict(
                    selected=self.data["selected"],
                    profiles=list(self.data["profiles"]),
                    binding=p["binding"],
                    active=p["active"],
                    temporary=p.get("temporary", ""),
                    reference=p["reference"],
                    previous=p["previous"],
                    clips=list(p["clips"].values()),
                    versions=[
                        {k: v for k, v in row.items() if k not in ("weights", "digest")}
                        for row in p["versions"].values()
                    ],
                    tasks=list(self.data["tasks"].values())[-15:],
                )
            )

    def select(self, name, binding=None):
        with self.lock:
            if binding:
                self.data["profiles"].setdefault(slug(name), profile(slug(binding)))["binding"] = slug(
                    binding
                )
            if name not in self.data["profiles"]:
                raise ValueError("未找到音色档案")
            self.data["selected"] = name
            self.persist()

    def ingest(self, filename, rights=False, denoise=True, normalize=True):
        if rights is not True:
            raise PermissionError("请先确认有权导入、训练和合成该声音")
        inbox = within(self.workspace, "VoiceInbox")
        path = within(inbox, filename)
        if path.parent != inbox or path.suffix.lower() != ".wav" or path.stat().st_size > 100 * 1024**2:
            raise ValueError("请在 VoiceInbox 选择 100 MiB 内的 WAV")
        rate, x = read_wav(path, 600)
        x = resample(x, rate, 32000)
        with self.lock:
            rows = []
            for part in slices(32000, x):
                if len(part) < 22400 or abs(part).max() < 0.002:
                    continue
                clip = uuid4().hex
                dest = within(self.root, "clips/" + clip + ".wav")
                dest.parent.mkdir(parents=True, exist_ok=True)
                write_wav(dest, 32000, clean(part, 32000, denoise, normalize))
                rows.append(
                    dict(
                        id=clip,
                        seconds=round(len(part) / 32000, 3),
                        lang="zh",
                        text="",
                        emotion="自然",
                        approved=False,
                        rights=True,
                        digest=fingerprint(dest),
                    )
                )
            if not rows:
                raise ValueError("没有足够长的有效语音")
            self.current["clips"].update({row["id"]: row for row in rows})
            self.persist()
            return deepcopy(rows)

    def label(self, clip, text, lang, emotion, approved):
        if (
            lang not in ("zh", "ja", "en")
            or not isinstance(text, str)
            or not 1 <= len(text.strip()) <= 512
            or any(c in text for c in "|\n\r\t\0")
            or not 1 <= len(emotion) <= 24
            or type(approved) is not bool
        ):
            raise ValueError("检查语言、情绪和单行转录")
        with self.lock:
            p = self.current
            row = p["clips"][clip]
            if p["reference"] == clip:
                p["reference"] = None
            row.update(text=text.strip(), lang=lang, emotion=emotion, approved=approved)
            self.persist()

    def clip_path(self, clip):
        with self.lock:
            row = self.current["clips"][slug(clip)]
            path = within(self.root, "clips/" + slug(clip) + ".wav")
            if fingerprint(path) != row["digest"]:
                raise ValueError("切片已改变，需重新导入审核")
            return path

    def _sample(self, key):
        row = self.current["clips"].get(key)
        if not row or not row["approved"] or not row["rights"]:
            raise ValueError("请先选择已审核的参考切片")
        return dict(path=str(self.clip_path(key)), text=row["text"], lang=row["lang"])

    def reference(self, clip):
        with self.lock:
            self._sample(clip)
            if not 3 <= self.current["clips"][clip]["seconds"] <= 10:
                raise ValueError("参考声音必须为 3–10 秒")
            self.current["temporary"] = ""
            self.current["reference"] = clip
            self.persist()

    def temporary(self, name: str, confirm: bool) -> None:
        with self.lock:
            if confirm is not True or name and name not in TEMPORARY:
                raise PermissionError("请先试听并明确确认临时参考")
            if name:
                self.snapshot(name, preview=True)
            self.current["temporary"] = name
            self.persist()

    def snapshot(self, version=None, preview=False, *, identity_only=False):
        with self.lock:
            p = self.current
            selected = version or p.get("temporary")
            if selected in TEMPORARY:
                from .models import GSV
                if not preview and selected != p.get("temporary"):
                    raise PermissionError("请先试听并确认临时音色")
                filename, digest = TEMPORARY[selected]
                path = GSV / "refs" / filename
                if not path.is_file() or fingerprint(path) != digest:
                    raise ValueError("白藤参考缺失或已变化，请恢复原参考或更换音色")
                text = "私にとって、ここは夢の終わりだ" + ("" if selected == "baiteng-short" else "。")
                ref = dict(path=str(path), text=text, lang="ja")
                return dict(profile=self.data["selected"], binding=p["binding"],
                            version=selected, ref=ref, weights=None,
                            key=hashlib.sha256((digest+text+"ja:v2.1").encode()).hexdigest())
            ref = self._sample(p["reference"])
            row = p["versions"][version or p["active"]]
            if not preview and not row["approved"]:
                raise PermissionError("请先在本机试听并批准该版本")
            weights = {}
            for key, relative in ({} if identity_only else row.get("weights", {})).items():
                path = within(self.root, relative)
                if fingerprint(path) != row["digest"][key]:
                    raise ValueError("权重发生变化，已拒绝加载")
                weights[key] = str(path)
            ref_key = hashlib.sha256((p["clips"][p["reference"]]["digest"] + ref["text"] + ref["lang"] + str(sorted(row.get("digest", {}).items()))).encode()).hexdigest()
            return dict(
                profile=self.data["selected"],
                binding=p["binding"],
                version=row["id"],
                ref=ref,
                key=ref_key,
                weights=weights or None,
            )

    def activate(self, version=None, confirm=False):
        with self.lock:
            p = self.current
            key = version or p["previous"]
            row = p["versions"][key]
            if confirm is not True and not row["approved"]:
                raise PermissionError("请先确认试听效果")
            self.snapshot(key, preview=True)
            p["temporary"] = ""
            row["approved"] = True
            p["previous"], p["active"] = p["active"], key
            self.persist()

    def submit(self, gpt_epochs=2, sovits_epochs=2, batch_size=1, *, expected=None):
        with self.lock:
            if self.closed or self.thread and self.thread.is_alive():
                raise ValueError("请等待当前训练结束")
            if any(
                type(k) is not int or not 1 <= k <= n
                for k, n in ((gpt_epochs, 100), (sovits_epochs, 100), (batch_size, 8))
            ):
                raise ValueError("训练轮数 1–100，批量 1–8")
            p = self.current
            clips = [self._sample(k) for k, row in p["clips"].items() if row["approved"]]
            if not clips:
                raise ValueError("至少审核一段训练素材")
            if expected is not None and expected != [
                hashlib.sha256(str(c).encode()).hexdigest() for c in clips
            ]:
                raise ValueError("标注已改变，请新建任务")
            key = uuid4().hex
            params = dict(gpt_epochs=gpt_epochs, sovits_epochs=sovits_epochs, batch_size=batch_size)
            row = dict(
                id=key,
                profile=self.data["selected"],
                status="running",
                stage="prepare",
                progress=0.0,
                message="准备训练",
                params=params,
                created=time.time(),
                losses=[],
                changes={},
                input=[hashlib.sha256(str(c).encode()).hexdigest() for c in clips],
            )
            self.abort.clear()
            self.paused.clear()
            self.data["tasks"][key] = row
            self.persist()
            self.thread = Thread(target=self._train, args=(row, clips), daemon=True)
            self.thread.start()
            return key

    def _train(self, row, clips):
        key = row["id"]

        def progress(data):
            with self.lock:
                row.update(
                    {
                        k: data[k]
                        for k in ("message", "stage", "progress", "loss", "epoch", "step")
                        if k in data
                    }
                )
                if "loss" in data:
                    stage = data["stage"]
                    point = dict(stage=stage, value=data["loss"])
                    point.update({k: data[k] for k in ("step", "epoch") if k in data})
                    values = row["losses"]
                    # Retain samples from each stage even after a long GPT run.
                    if sum(v["stage"] == stage for v in values) >= 100:
                        values.pop(next(i for i, v in enumerate(values) if v["stage"] == stage))
                    values.append(point)
                if "changed_values" in data:
                    row["changes"][data["stage"]] = data["changed_values"]
                self.persist()

        try:
            from native_app.gsv_training import train

            dest = within(self.root, "training/" + key)
            result = train(
                dest,
                clips,
                **row["params"],
                progress=progress,
                cancelled=self.abort.is_set,
                paused=self.paused.is_set,
            )
            if not result.get("ok"):
                raise RuntimeError("未导出权重")
            weights, digest = {}, {}
            for name, ext in (("gpt", ".ckpt"), ("sovits", ".pth")):
                path = Path(result[name])
                if path.suffix != ext or not path.resolve().is_relative_to(dest):
                    raise ValueError("训练返回的权重超出任务目录")
                weights[name] = str(path.relative_to(self.root))
                digest[name] = fingerprint(within(self.root, weights[name]))
            with self.lock:
                if self.abort.is_set():
                    raise InterruptedError()
                p = self.data["profiles"][row["profile"]]
                p["versions"][key] = dict(id=key, approved=False, weights=weights, digest=digest)
                row.update(status="done", message="权重待试听", progress=1)
        except InterruptedError:
            row.update(status="cancelled", message="已取消，保留上次训练参数")
        except Exception as e:
            row.update(
                status="failed",
                message=(
                    str(e)[:200]
                    if isinstance(e, (RuntimeError, ValueError))
                    else type(e).__name__ + "，请检查本地依赖与可用空间"
                ),
            )
        finally:
            with self.lock:
                self.persist()

    def control(self, task, action):
        with self.lock:
            row = self.data["tasks"][task]
            if action == "resume" and row["status"] in ("failed", "cancelled", "interrupted"):
                if row["profile"] != self.data["selected"]:
                    raise ValueError("请切回原档案")
                return self.submit(**row["params"], expected=row["input"])
            if row["status"] not in ("running", "paused"):
                raise ValueError("当前状态不能进行此操作")
            if action == "cancel":
                self.abort.set()
                self.paused.clear()
                row["status"] = "cancelling"
            elif action == "pause":
                self.paused.set()
                row["status"] = "paused"
            elif action == "resume":
                self.paused.clear()
                row["status"] = "running"
            else:
                raise ValueError("未知操作")
            self.persist()
            return task

    def close(self):
        self.closed = True
        self.abort.set()
        self.paused.clear()
        if self.thread:
            self.thread.join(8)
