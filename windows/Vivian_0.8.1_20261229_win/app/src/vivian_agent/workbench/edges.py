"""
箭头存储层：edges.json 的读写（方向 / 模式 / 显隐 / 最大跳数）。

所属层：领域层（workbench）。
上游调用者：workbench/api.py、graph.py、flows.py。
下游依赖：contract.py、shared.atomic_io。

为什么箭头单独成文件：
  它是 A->B 数据流的唯一声明；graph.json 只是由它 + nodes/ + zones/ 生成的**可重建索引**（R3.4）。
"""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4
from typing import Any

from vivian_agent.workbench.records import Records
from vivian_agent.shared.errors import WorkbenchError
from vivian_agent.workbench import contract


def _with_layer(edge: dict[str, Any]) -> dict[str, Any]:
    """旧数据迁移：没有 layer 的按 hidden 推导（normal/hidden）；hidden 始终镜像 layer。"""
    if edge.get("layer") not in contract.EDGE_LAYERS:
        edge["layer"] = "hidden" if edge.get("hidden") else "normal"
    edge["hidden"] = edge["layer"] == "hidden"
    return edge


class DuplicateEdge(WorkbenchError):
    """同一对端点已有连线。"""


class EdgeStore:
    """edges.json 的读写（数组顺序 = 创建顺序，UI 渲染保持稳定）。"""

    def __init__(self, root: Path, *, records: Records | None = None) -> None:
        """
        参数：
            root: 工作台存储根（<工作区>/.fusion-workbench）。
        """
        self.root = Path(root)
        self.file = self.root / "edges.json"
        self.records = records or Records(self.root)

    def ensure(self) -> None:
        """确保 edges.json 存在（空数组也要有文件，删了能重建）。"""
        self.root.mkdir(parents=True, exist_ok=True)
        if not self.records.exists(self.file):
            self.records.write(self.file, [])

    def list(self) -> list[dict[str, Any]]:
        """读全部箭头（文件缺失/损坏时返回空表，不让 UI 白屏）。"""
        try:
            raw = self.records.read(self.file)
        except (ValueError, FileNotFoundError):
            return []
        rows = [item for item in raw if isinstance(item, dict) and item.get("from") and item.get("to")]
        return [_with_layer(dict(item)) for item in rows]

    def save(self, rows: list[dict[str, Any]]) -> None:
        """整表原子写（dedupe 由 add 保证，这里只负责落盘）。"""
        self.records.write(self.file, rows)

    def add(self, raw: dict[str, Any], note_ids: set[str]) -> dict[str, Any]:
        """
        新增一条箭头；端点必须真实存在。

        异常：
            WorkbenchError: 字段非法 / 重复（旧客户端保留端点去重，画布按独立编号修改）。
        """
        edge = contract.normalize_edge(raw, note_ids)
        rows = self.list()
        if raw.get("canvas") is True:
            edge["id"] = "edge-" + uuid4().hex
            self.save([*rows, edge])
            return edge
        for existing in rows:
            same_pair = {existing.get("from"), existing.get("to")} == {edge["from"], edge["to"]}
            if same_pair:
                raise DuplicateEdge(f"箭头已存在：{existing.get('from')} -> {existing.get('to')}")
        rows.append(edge)
        self.save(rows)
        return edge

    def update(self, edge_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        """改一条箭头的 mode / direction / hidden / maxHops / fromSide / toSide（端点不可改，要改请重连）。"""
        rows = self.list()
        for edge in rows:
            if edge.get("id") == edge_id:
                for key in ("mode", "direction", "maxHops"):
                    if key in patch:
                        edge[key] = patch[key]
                if "layer" in patch:
                    layer = str(patch.get("layer") or "")
                    if layer not in contract.EDGE_LAYERS:
                        raise WorkbenchError(f"layer 必须是 {contract.EDGE_LAYERS} 之一：{layer}")
                    edge["layer"] = layer
                elif "hidden" in patch:
                    edge["layer"] = "hidden" if patch.get("hidden") else "normal"
                for key in ("fromSide", "toSide"):
                    if key in patch:
                        side = str(patch.get(key) or "")
                        if side and side not in contract.EDGE_SIDES:
                            raise WorkbenchError(f"{key} 必须是 {contract.EDGE_SIDES} 之一或留空：{side}")
                        edge[key] = side
                edge["mode"] = str(edge.get("mode") or "manual")
                if edge["mode"] not in contract.EDGE_MODES:
                    raise WorkbenchError("mode 必须是 auto / manual")
                edge["direction"] = str(edge.get("direction") or "one")
                if edge["direction"] not in contract.EDGE_DIRECTIONS:
                    raise WorkbenchError("direction 必须是 one / both")
                _with_layer(edge)
                edge["maxHops"] = contract.clamp_int(edge.get("maxHops"), 1, contract.DEFAULT_MAX_HOPS, contract.DEFAULT_MAX_HOPS)
                self.save(rows)
                return edge
        raise WorkbenchError(f"箭头不存在: {edge_id}")

    def remove(self, edge_id: str) -> bool:
        """删除一条箭头；返回是否真的删掉了。"""
        rows = self.list()
        kept = [item for item in rows if item.get("id") != edge_id]
        if len(kept) == len(rows):
            return False
        self.save(kept)
        return True

    def remove_for_note(self, note_id: str) -> int:
        """删掉所有碰到某个笔记的箭头（删除笔记时调用，避免悬空边）。"""
        rows = self.list()
        kept = [item for item in rows if note_id not in (item.get("from"), item.get("to"))]
        removed = len(rows) - len(kept)
        if removed:
            self.save(kept)
        return removed
