"""观察本进程 Vivian 的语义检索。只读取本次调用的向量，不重建排序。"""
from contextlib import contextmanager
from threading import RLock
from time import perf_counter
import sys

import numpy as np

from vivian_agent.application.memory_policy import classify
from vivian_agent.application.memory_v7 import MEMORY, Registry
from vivian_agent.application.memory_v7.semantic import SemanticMemory
from vivian_agent.application.memory_v7.projection import gradient
from vivian_agent.application.memory_v7.privacy import disclose


class Axes:
    """第一次有效采样后冻结主成分与原点，后续位移保持可比。"""
    def __init__(self, points):
        self.center = points.mean(axis=0)
        matrix = points - self.center
        # 三个主方向。在少量样本、秩不足时使用固定正交补，不伪造散点。
        if not matrix.any():
            self.basis = np.eye(matrix.shape[1], 3)
        else:
            _, _, axes = np.linalg.svd(matrix, full_matrices=len(points) < 3)
            self.basis = axes[:3].T
            for axis in self.basis.T:
                if axis[np.argmax(np.abs(axis))] < 0:
                    axis *= -1

    def project(self, x):
        return ((x - self.center) @ self.basis).round(7).tolist()


def norm(x):
    return x / max(1e-12, float(np.linalg.norm(x)))


class Monitor:
    def __init__(self, project, emit, notice):
        self.project, self.emit, self.notice = project, emit, notice
        self.axes = None
        self.prior = {}
        self.lock = RLock()
        self.count = 0
        self.kind = "检索"
        self.enabled = True

    @contextmanager
    def label(self, name):
        before, self.kind = self.kind, name
        try:
            yield
        finally:
            self.kind = before

    def registry(self, model, database):
        monitor = self

        class Observed(SemanticMemory):
            _inside_recall = False

            def connect(self):
                # 同一工作线程串行操作。SQLite 的上下文管理器负责提交或回滚。
                return database

            def _personal(self, point, whole, best):
                # 仅本线程、仅指定原版函数返回处，保留原计算，退出时恢复已有探针。
                original = super()._personal
                code = original.__func__.__code__
                prior = sys.getprofile()
                steps, pending = [], []

                def measure(weights):
                    if not pending:
                        return
                    old, grad, x, p, n = pending.pop()
                    def gap(w):
                        return float(norm(w @ x) @ (norm(w @ p) - norm(w @ n)))
                    before, after = gap(old), gap(weights)
                    steps.append(dict(before=before, after=after, loss=max(0.0, .25-before),
                                      remaining=max(0.0, .25-after), grad=grad,
                                      delta=float(np.linalg.norm(weights-old))))

                def tap(frame, event, result):
                    if prior is not None:
                        prior(frame, event, result)
                    if event != "return":
                        return
                    if frame.f_code is gradient.__code__ and frame.f_back.f_code is code:
                        vals=frame.f_locals
                        if all(k in vals for k in ("w","q","pos","neg")):
                            measure(vals["w"])
                            pending.append((vals["w"].copy(),float(np.linalg.norm(result)) if result is not None else 0.,
                                            vals["q"],vals["pos"],vals["neg"]))
                    if frame.f_code is code and result is not None:
                        values = frame.f_locals
                        if "weights" in values:
                            measure(values["weights"])
                        if all(k in values for k in ("adjusted", "q", "base")):
                            self._capture = (point, whole, values["q"], values["adjusted"],
                                             values["base"], result[0],steps)

                if not monitor.enabled or self.project != monitor.project or (prior is not None and not callable(prior)):
                    return original(point, whole, best)
                try:
                    sys.setprofile(tap)
                    return original(point, whole, best)
                finally:
                    sys.setprofile(prior)

            def search(self, query, *args, **kwargs):
                self._capture = None
                start = perf_counter()
                results = super().search(query, *args, **kwargs)
                if not self._inside_recall:
                    monitor.observe(self, query, results, start)
                return results

            def recall(self, query, note):
                start = perf_counter()
                self._inside_recall = True
                try:
                    results, previous = super().recall(query, note)
                finally:
                    self._inside_recall = False
                monitor.observe(self, query, results, start)
                return results, previous

            def index_turn(self, key):
                result = super().index_turn(key)
                if not self.index_error:
                    monitor.changed(self, "入库")
                return result

            def feedback(self, *args, **kwargs):
                result = super().feedback(*args, **kwargs)
                monitor.changed(self, "反馈")
                return result

            def retract(self, event):
                result = super().retract(event)
                monitor.changed(self, "撤销")
                return result

        def create(ctx):
            memory = Observed(ctx, model)
            memory.recover()
            return memory
        return Registry().register(MEMORY, create).freeze()

    def changed(self, memory, kind):
        if self.enabled and memory.project == self.project:
            try:
                self.notice(kind)
            except Exception:
                # 已完成的写入不应因为观察窗口关闭而被报告为失败。
                return

    def observe(self, memory, query, hits, start):
        elapsed = round((perf_counter() - start) * 1000, 1)
        capture, memory._capture = memory._capture, None
        if not self.enabled or memory.project != self.project or classify(query) != 1:
            return
        try:
            with self.lock:
                self._publish(memory, query, hits, elapsed, capture)
        except Exception as exc:
            # 监测失败不能把成功的业务检索改成失败。
            self.changed(memory, "采样失败 · " + type(exc).__name__)

    def _publish(self, memory, query, hits, elapsed, capture):
        trace = memory.trace
        if capture is None or trace.get("fallback") or trace.get("engine") != "local-bge":
            self.notice("无向量帧 · " + (trace.get("fallback") or trace.get("engine", "未知")))
            return
        point, whole, q, adjusted, base, scores, steps = capture
        with memory.connect() as db:
            rows = db.execute("""SELECT s.id,s.prompt,s.answer FROM sessions s
                JOIN privacy p ON p.id=s.id WHERE s.project=? AND p.level=1
                ORDER BY s.rowid""", (self.project,)).fetchall()
        items = {r["id"]: r for r in rows if r["id"] in adjusted
                 and classify(r["prompt"] + "\n" + r["answer"]) == 1}
        if not items:
            return
        vectors = {key: norm(adjusted[key]) for key in items}
        # 小样本逐条写入时让新维度参与投影，足够建立三条轴后再固定。
        # 反馈会新增比较锚点，比较前后必须沿用同一坐标系。
        added = self.kind in ("写入并检索", "联动写入")
        if self.axes is None or (added and len(self.prior) < 4 and len(items) > len(self.prior)):
            self.axes = (Axes(np.array([whole[k] for k in items], dtype=float)),
                         Axes(np.array(list(vectors.values()))))
        raw, personal = self.axes
        nodes = []
        for key, row in items.items():
            v = vectors[key]
            old = self.prior.get(key, v)
            nodes.append(dict(id=key, title=row["prompt"][:120], answer=row["answer"][:200],
                              raw=raw.project(whole[key]), pos=personal.project(v),
                              prev=personal.project(old), delta=round(float(np.linalg.norm(v-old)), 7),
                              cos=round(float(scores[key]), 7), local=round(float(np.linalg.norm(v-base[key])), 7),
                              similarity=round(float(whole[key] @ point), 7)))
        selected = []
        for i, hit in enumerate(hits, 1):
            if hit["id"] in items:
                selected.append(dict(id=hit["id"], rank=i, score=hit.get("score"),
                                     summary=disclose(hit["summary"], level=1, ceiling=1) or "",
                                     routes=hit.get("routes", {})))
        self.count += 1
        self.prior = vectors
        self.emit(dict(seq=self.count, kind=self.kind, engine=trace["engine"], ms=elapsed,
                       query=query[:400], target=dict(raw=raw.project(point), pos=personal.project(q)),
                       nodes=nodes, hits=selected, updates=trace.get("updates", 0), learning=steps))
