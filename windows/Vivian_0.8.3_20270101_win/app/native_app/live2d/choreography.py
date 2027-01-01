"""Project-scoped continuous motions, distinct from the legacy intent classifier."""
from pathlib import Path
from uuid import uuid4
import math

import numpy as np

from .generator import PHASE, fit, load_weights, normalized, operations, predict
from .profile import read, save, slug, within


def bounded(value, lo: float, hi: float) -> float:
    if type(value) not in (float, int) or not lo <= value <= hi:
        raise ValueError(f"请输入 {lo} 到 {hi} 之间的数值")
    return value


def check_curve(points: list, duration: float) -> None:
    bounded(duration, .6, 8)
    if not isinstance(points, list) or len(points) != 17:
        raise ValueError("每段需要 17 个时刻")
    for row in points:
        normalized(row, 10)
    if any(points[0]) or any(points[-1]):
        raise ValueError("起点和终点必须回到中立位置")
    if not any(any(row) for row in points):
        raise ValueError("请先绘制或生成动作")


def check_title(title: str) -> str:
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 40 or not title.isprintable():
        raise ValueError("名称须为 1 到 40 个可见字符")
    return title.strip()


class Motions:
    def __init__(self, root: Path):
        self.root = within(root, "motions")
        self.active = ("bundled", load_weights(Path(__file__).parent / "seed/continuous-v1.json"))
        self.warning = ""
        try:
            pointer = within(self.root, "selected.json")
            if pointer.is_file():
                self.select(read(pointer)["id"], persist=False)
        except (ValueError, OSError, KeyError, TypeError):
            self.warning = "项目生成器不可用，已切回随附权重"

    def select(self, key: str, persist: bool = True) -> dict:
        file = (Path(__file__).parent / "seed/continuous-v1.json" if key == "bundled"
                else within(self.root, "weights/" + slug(key) + ".json"))
        model = load_weights(file)
        if persist:
            save(within(self.root, "selected.json"), dict(id=key))
        self.active = (key, model)
        self.warning = ""
        return dict(id=key, info=model["info"])

    def generate(self, signal: list, duration: float, parent: int = 0) -> dict:
        bounded(duration, .2, 60)
        opid = next(operations)
        key, model = self.active
        points = predict(model, signal, opid=opid, parent=parent)
        return dict(points=points, signal=signal, duration=duration, opid=opid, generator=key)

    def _store(self, kind, title, **content):
        key = kind + "-" + uuid4().hex[:16]
        row = dict(id=key, kind=kind, title=check_title(title), **content)
        save(within(self.root, "assets/" + key + ".json"), row)
        return row

    def create(self, title: str, points: list, signal: list, duration: float) -> dict:
        check_curve(points, duration)
        key, model = self.active
        # Verify provenance by recomputing, not by trusting a client-provided label.
        automatic = np.allclose(points, predict(model, signal), rtol=0, atol=1e-7)
        return self._store("clip", title, signal=signal, points=points, duration=duration,
                           source=key if automatic else "authored")

    def asset(self, key: str, *, clip_only: bool = False) -> dict:
        row = read(within(self.root, "assets/" + slug(key) + ".json"))
        if not isinstance(row, dict) or row.get("id") != key:
            raise ValueError("动作文件无效")
        check_title(row["title"])
        if row["kind"] == "clip":
            check_curve(row["points"], row["duration"])
            normalized(row["signal"])
        elif row["kind"] != "sequence" or clip_only:
            raise ValueError("请选择独立动作片段")
        return row

    def library(self) -> dict:
        assets, versions = [], ["bundled"]
        for file in sorted(within(self.root, "assets").glob("*.json"), key=lambda f: f.stat().st_mtime,
                           reverse=True):
            try:
                row = self.asset(file.stem)
                assets.append({k: row[k] for k in ("id", "title", "kind", "duration", "source")})
            except (ValueError, KeyError, OSError, TypeError):
                continue
        for file in within(self.root, "weights").glob("gen-*.json"):
            versions.append(slug(file.stem))
        key, model = self.active
        return dict(assets=assets, versions=versions, active=key, info=model["info"], warning=self.warning)

    def _schedule(self, items):
        if not isinstance(items, list) or not 1 <= len(items) <= 12:
            raise ValueError("一次编排需要 1 到 12 段")
        end, previous, segments = 0., 0., []
        for item in items:
            if not isinstance(item, dict) or set(item) != {"clip", "speed", "gain", "blend"}:
                raise ValueError("每段需指定片段、速度、幅度与交叠秒数")
            clip = self.asset(item["clip"], clip_only=True)
            length = clip["duration"] / bounded(item["speed"], .5, 2.)
            gain = bounded(item["gain"], .1, 1.)
            overlap = bounded(item["blend"], 0., min(previous, length)/2)
            start = end - overlap
            end = start + length
            previous = length
            segments.append((start, length, gain, overlap, clip["points"]))
        if end > 45:
            raise ValueError("单次编排最长 45 秒")
        return end, segments

    def arrange(self, title: str, items: list) -> dict:
        duration, _ = self._schedule(items)
        return self._store("sequence", title, items=items, duration=duration, source="arranged")

    def compose(self, key: str) -> dict:
        row = self.asset(key)
        if row["kind"] == "clip":
            return row
        length, segments = self._schedule(row["items"])
        clock = np.linspace(0, length, 1 + math.ceil(length*40))
        points = np.zeros((len(clock), 10))
        for start, duration, gain, overlap, curve in segments:
            mask = (clock >= start) & (clock <= start + duration)
            elapsed = clock[mask] - start
            values = np.array([np.interp(elapsed/duration, PHASE, axis) for axis in zip(*curve)]).T
            alpha = np.clip(elapsed[:, None]/overlap, 0, 1) if overlap else np.ones((len(values), 1))
            alpha = alpha*alpha*(3 - 2*alpha)
            points[mask] = (1-alpha)*points[mask] + gain*alpha*values
        return dict(duration=length, points=points.tolist())

    def training_clips(self, clips: list) -> list:
        if not isinstance(clips, list) or len(clips) > 24:
            raise ValueError("最多可选 24 段已创建曲线")
        return [self.asset(key, clip_only=True) for key in clips]

    def train(self, clips: list, seed: int, progress) -> dict:
        data = self.training_clips(clips)
        opid = next(operations)
        model = fit(seed, clips=data, progress=progress, opid=opid)
        key = "gen-" + uuid4().hex[:16]
        progress(99)
        save(within(self.root, "weights/" + key + ".json"), model)
        return dict(id=key, opid=opid, info=model["info"])
