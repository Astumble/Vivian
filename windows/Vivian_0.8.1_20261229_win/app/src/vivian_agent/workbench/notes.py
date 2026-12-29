"""
笔记存储层：nodes/<id>/{meta.json,task.md,context.md,log.md,plugins.json} 的读写。

所属层：领域层（workbench）。
上游调用者：workbench/api.py、flows.py。
下游依赖：workbench/contract.py、shared.atomic_io。

不变式（M7 §4）：
  1. md 文件是唯一真相：本层每次 read 都从磁盘重新读，**不做内存缓存**（R3.3）；
  2. log.md 只追加，不整篇覆盖；
  3. 删除笔记 = 删目录（真实文件消失，不是数据库软删）。
"""

from __future__ import annotations

from vivian_agent.workbench.records import Records
from vivian_agent.workbench.transactions import make_note_dir, remember, remove_note_dir
import shutil
from pathlib import Path
from typing import Any

from vivian_agent.shared.atomic_io import write_text_atomic
from vivian_agent.shared.errors import NoteNotFound, WorkbenchError
from vivian_agent.workbench import contract


class NoteStore:
    """笔记的目录与文件读写（一个笔记 = 一个目录，md 是唯一真相）。"""

    def __init__(self, root: Path, limit: int = contract.MAX_NOTES, *, records: Records | None = None) -> None:
        """
        参数：
            root: 工作台存储根（<工作区>/.fusion-workbench）。
        """
        import threading
        self.write_lock = threading.RLock()
        self.area_lock = threading.Lock()
        self.limit = limit
        self.root = Path(root)
        self.records = records or Records(self.root)
        self.notes_dir = self.root / "nodes"

    # ---------- 目录 ----------
    def ensure(self) -> None:
        """建好 nodes/ 目录（幂等；外壳启动时调用）。"""
        self.notes_dir.mkdir(parents=True, exist_ok=True)

    def note_dir(self, note_id: str) -> Path:
        """
        返回笔记目录；id 非法或不存在都抛 NoteNotFound。

        为什么先校验正则：id 会直接拼进路径，不校验就能用 ../ 穿越到工作区外。
        """
        if not contract.valid_note_id(note_id):
            raise NoteNotFound(f"非法笔记 id: {note_id}")
        path = self.notes_dir / note_id
        if not path.is_dir():
            raise NoteNotFound(f"笔记不存在: {note_id}")
        return path

    # ---------- 读 ----------
    def count(self) -> int:
        """当前笔记数（用于 MAX_NOTES 上限判断）。"""
        if not self.notes_dir.is_dir():
            return 0
        return len([item for item in self.notes_dir.iterdir() if item.is_dir()])

    def ids(self) -> list[str]:
        """所有合法笔记 id（按创建时间排序由 list 负责）。"""
        if not self.notes_dir.is_dir():
            return []
        return [item.name for item in self.notes_dir.iterdir() if item.is_dir() and contract.valid_note_id(item.name)]

    def read(self, note_id: str) -> dict[str, Any]:
        """
        读一个笔记的完整内容：meta + 三个页签的 md + plugins。

        返回：
            {meta, tabs:{task,context,log}, plugins}
        """
        directory = self.note_dir(note_id)
        meta = self._read_meta(directory, note_id)
        tabs: dict[str, str] = {}
        for tab, filename in contract.TAB_FILES.items():
            file = directory / filename
            # md 被外部删掉时不编造内容，返回空串让 UI 显示"缺失，可保存重建"。
            tabs[tab] = file.read_text(encoding="utf-8") if file.is_file() else ""
        try:
            plugins = self.records.read(directory / "plugins.json")
        except FileNotFoundError:
            plugins = []
        return {"meta": meta, "tabs": tabs, "plugins": plugins}

    def _read_meta(self, directory: Path, note_id: str) -> dict[str, Any]:
        try:
            raw = self.records.read(directory / "meta.json")
        except FileNotFoundError as exc:
            raise NoteNotFound(f"笔记缺 meta.json: {note_id}") from exc
        return contract.normalize_meta(raw, note_id)

    def read_meta(self, note_id: str) -> dict[str, Any]:
        return self._read_meta(self.note_dir(note_id), note_id)

    def list_notes(self) -> list[dict[str, Any]]:
        """列出所有笔记的 meta（按 createdAt 升序；树/浮层都靠它）。"""
        rows: list[dict[str, Any]] = []
        for note_id in self.ids():
            try:
                rows.append(self._read_meta(self.notes_dir / note_id, note_id))
            except (NoteNotFound, ValueError, OSError):
                # 单个笔记坏掉不许让整棵树崩：跳过它，由 health 之外的入口暴露。
                continue
        rows.sort(key=lambda item: (item.get("createdAt") or "", item["id"]))
        return rows

    # ---------- 写 ----------
    def create(
        self,
        *,
        title: str = "",
        layout: dict[str, Any] | None = None,
        zone_id: str = contract.DEFAULT_ZONE_ID,
        model: str = "",
        provider: str = "",
        kind: str = "note",
        folder: str = "",
        color: str = "",
        initial_tabs: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """
        新建一个笔记（落 5 个文件），返回完整内容。

        异常：
            WorkbenchError: 达到 MAX_NOTES 上限（R4.3 初定 30）。
        """
        self.ensure()
        if self.count() >= self.limit:
            raise WorkbenchError(f"笔记数已达上限 {self.limit}：请先折叠或删除一些笔记")
        note_id = contract.new_note_id()
        while (self.notes_dir / note_id).exists():
            note_id = contract.new_note_id()
        directory = self.notes_dir / note_id
        make_note_dir(directory)
        meta = contract.default_meta(note_id, title=title, layout=layout, zone_id=zone_id, kind=kind, folder=folder)
        meta["model"] = str(model or "")
        meta["provider"] = str(provider or "")
        meta["color"] = color if color in contract.NOTE_COLORS else ""
        try:
            for tab, text in contract.default_tabs(meta["title"]).items():
                write_text_atomic(directory / contract.TAB_FILES[tab], (initial_tabs or {}).get(tab, text))
            self.records.write(directory / "plugins.json", [])
            self.records.write(directory / "meta.json", meta)
        except (OSError, ValueError):
            shutil.rmtree(directory, ignore_errors=True)
            self._forget(directory)
            raise
        return self.read(note_id)

    def update_meta(self, note_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        """
        更新 meta（标题 / 模型 / 布局 / 显隐 / 所属方框由调用方处理）。

        参数：
            patch: 只允许 contract 认识的键；未知键忽略（前端多传字段不许把文件写脏）。
        """
        with self.write_lock:
            current = self.read(note_id)["meta"]
            allowed = ("title", "model", "provider", "zone_id", "layout", "folder", "color", "agent_area")
            for key in allowed:
                if key in patch:
                    value = patch[key]
                    if key == "layout":
                        current["layout"] = contract.normalize_layout(value)
                    elif key == "title":
                        current["title"] = str(value or "未命名笔记").strip()[:200] or "未命名笔记"
                    else:
                        current[key] = str(value or "")
            if "visibility" in patch:
                visibility = str(patch.get("visibility") or "normal")
                current["pinned"] = visibility == "pinned"
                current["hidden"] = visibility == "hidden"
            if "pinned" in patch:
                current["pinned"] = bool(patch["pinned"])
                if current["pinned"]:
                    current["hidden"] = False
            if "hidden" in patch:
                current["hidden"] = bool(patch["hidden"])
                if current["hidden"]:
                    current["pinned"] = False
            if current["zone_id"] and not contract.valid_zone_id(current["zone_id"]):
                current["zone_id"] = contract.DEFAULT_ZONE_ID
            current["updatedAt"] = contract.utc_now()
            normalized = contract.normalize_meta(current, note_id)
            self.records.write(self.note_dir(note_id) / "meta.json", normalized)
            return self.read(note_id)

    def write_tab(self, note_id: str, tab: str, text: str) -> None:
        """
        覆盖写一个页签的 md（真正的 md 落盘，R3.2）。

        异常：
            WorkbenchError: tab 不是 task/context/log（log 应走 append_tab）。
        """
        with self.write_lock:
            if tab not in contract.TAB_FILES:
                raise WorkbenchError(f"未知页签: {tab}")
            self.read(note_id)
            remember(self.note_dir(note_id) / contract.TAB_FILES[tab])
            write_text_atomic(self.note_dir(note_id) / contract.TAB_FILES[tab], str(text))
            self._touch(note_id)

    def append_tab(self, note_id: str, tab: str, text: str) -> None:
        """向一个页签追加内容（log.md 的 append-only 语义靠它保证）。"""
        with self.write_lock:
            if tab not in contract.TAB_FILES:
                raise WorkbenchError(f"未知页签: {tab}")
            file = self.note_dir(note_id) / contract.TAB_FILES[tab]
            existing = file.read_text(encoding="utf-8") if file.is_file() else ""
            addition = str(text)
            if existing and not existing.endswith("\n"):
                existing += "\n"
            remember(file)
            write_text_atomic(file, existing + addition + ("" if addition.endswith("\n") else "\n"))
            self._touch(note_id)

    def write_plugins(self, note_id: str, plugins: Any) -> None:
        """写 plugins.json（M7 只是预留槽，但仍真实落盘，避免假字段）。"""
        self.records.write(self.note_dir(note_id) / "plugins.json", plugins)
        self._touch(note_id)

    def _touch(self, note_id: str) -> None:
        """只更新 meta 的 updatedAt（内容写入后调用，不重写内容文件）。"""
        directory = self.note_dir(note_id)
        meta_file = directory / "meta.json"
        try:
            meta = self.records.read(meta_file)
        except FileNotFoundError:
            return
        meta["updatedAt"] = contract.utc_now()
        self.records.write(meta_file, contract.normalize_meta(meta, note_id))

    # ---------- 删 ----------
    def delete(self, note_id: str) -> dict[str, Any]:
        """删除笔记目录（真实 md 一起消失），返回被删的 meta 供上层清引用。"""
        meta = self.read(note_id)["meta"]
        directory = self.note_dir(note_id)
        remove_note_dir(directory)
        self._forget(directory)
        return meta

    def _forget(self, directory: Path) -> None:
        for key in ("plugins.json", "meta.json"):
            self.records.remove(directory / key)
