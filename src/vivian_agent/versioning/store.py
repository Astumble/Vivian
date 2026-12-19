"""
存储层：版本库的目录布局、唯一生效点（current）、manifest 与内容寻址 blob 的读写。

所属层：领域层（versioning）。
上游调用者：versions / snapshots / rollback / verify / activate / cli。
下游依赖：`shared.atomic_io`、`shared.hashing`、`shared.errors`。

为什么把「布局」集中成 StoreLayout：路径一旦散落在各处，就会出现「读 / 写用了不同目录」
这类最难查的 bug（M2 就在 JS 版踩过一次：把版本库根当成受管树根）。
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path

from vivian_agent.shared.atomic_io import write_current_atomic, write_json_atomic
from vivian_agent.shared.errors import HashMismatch, VersionNotFound
from vivian_agent.shared.hashing import sha256_file
from vivian_agent.versioning.contract import Manifest


@dataclass(frozen=True)
class StoreLayout:
    """
    版本库与受管树的路径集合（契约 §1）。

    参数：
        root:        版本库根（如 `D:\\WarehouseProject\\VivianAgent\\.fusion-store`）。
        managed:     受管树根（如 `…\\vivian_agent`）。

    注意：`root` 与 `managed` 是**两个不同的目录**，绝不可混用 ——
    版本库存版本，受管树是被版本化的内容。
    """

    root: Path
    managed: Path

    @property
    def versions_dir(self) -> Path:
        """所有版本目录的父目录。"""
        return self.root / "versions"

    @property
    def current_file(self) -> Path:
        """唯一生效点文件。"""
        return self.versions_dir / "current"

    @property
    def blobs_dir(self) -> Path:
        """内容寻址存储目录。"""
        return self.root / "archive" / "blobs"

    @property
    def ledger_file(self) -> Path:
        """append-only 账本文件。"""
        return self.root / "archive" / "ledger.jsonl"

    @property
    def snapshots_dir(self) -> Path:
        """整体快照目录。"""
        return self.root / "snapshots"

    def version_dir(self, version_id: str) -> Path:
        """某个版本的目录。"""
        return self.versions_dir / version_id

    def manifest_file(self, version_id: str) -> Path:
        """某个版本的 manifest 路径。"""
        return self.version_dir(version_id) / "manifest.json"

    def version_tree(self, version_id: str) -> Path:
        """某个版本的内容副本根目录。"""
        return self.version_dir(version_id) / "tree"

    def blob_path(self, sha256: str) -> Path:
        """某个 blob 的路径（键 = 内容哈希）。"""
        return self.blobs_dir / sha256


def ensure_layout(layout: StoreLayout) -> None:
    """
    确保版本库的目录骨架存在（幂等）。

    参数：
        layout: 见 `StoreLayout`。

    为什么不在构造函数里建目录：读取操作（如 `list`）不应该有副作用；
    显式调用一次，调用点就能看懂「这里第一次落盘」。
    """
    for directory in (
        layout.versions_dir,
        layout.blobs_dir,
        layout.snapshots_dir,
    ):
        directory.mkdir(parents=True, exist_ok=True)
    if not layout.ledger_file.exists():
        layout.ledger_file.parent.mkdir(parents=True, exist_ok=True)
        layout.ledger_file.write_text("", encoding="utf-8")


def read_current(layout: StoreLayout) -> str | None:
    """
    读唯一生效点。

    参数：
        layout: 见 `StoreLayout`。

    返回：
        版本 id；文件不存在或内容空白返回 None。
    """
    if not layout.current_file.exists():
        return None
    value = layout.current_file.read_text(encoding="utf-8").strip()
    return value or None


def write_current(layout: StoreLayout, version_id: str) -> None:
    """
    原子改写唯一生效点（**整个项目只有 activate 会调它**，契约 §3）。

    参数：
        layout: 见 `StoreLayout`。
        version_id: 目标版本 id。
    """
    write_current_atomic(layout.current_file, version_id)


def read_manifest(layout: StoreLayout, version_id: str) -> Manifest | None:
    """
    读一个版本的 manifest。

    参数：
        layout: 见 `StoreLayout`。
        version_id: 版本 id。

    返回：
        解析后的 `Manifest`；文件缺失返回 None。
    """
    path = layout.manifest_file(version_id)
    if not path.exists():
        return None
    return Manifest.from_dict(json.loads(path.read_text(encoding="utf-8")))


def write_manifest(layout: StoreLayout, manifest: Manifest) -> None:
    """
    写 manifest（新建版本时写一次；之后只有 pin 翻转会重写，契约 §2.2）。

    参数：
        layout: 见 `StoreLayout`。
        manifest: 要写入的清单。
    """
    write_json_atomic(layout.manifest_file(manifest.id), manifest.to_dict())


def list_version_ids(layout: StoreLayout) -> list[str]:
    """
    列出全部版本 id（按目录名排序 = 约定里的创建顺序）。

    参数：
        layout: 见 `StoreLayout`。

    返回：
        版本 id 列表（空库返回 []）。
    """
    if not layout.versions_dir.is_dir():
        return []
    return sorted(
        entry.name
        for entry in layout.versions_dir.iterdir()
        if entry.is_dir() and (entry / "manifest.json").exists()
    )


def put_blob(layout: StoreLayout, source: Path) -> str:
    """
    把文件内容存进 blob 库（内容寻址、幂等）。

    参数：
        layout: 见 `StoreLayout`。
        source: 源文件。

    返回：
        内容的 sha256（= blob 文件名）。
    """
    digest = sha256_file(source)
    target = layout.blob_path(digest)
    if not target.exists():
        layout.blobs_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    return digest


def has_blob(layout: StoreLayout, digest: str) -> bool:
    """blob 库里是否有这个哈希的内容。"""
    return layout.blob_path(digest).is_file()


def restore_blob(layout: StoreLayout, digest: str, destination: Path) -> None:
    """
    从 blob 库把一个内容还原到目标路径，并**两端校验**。

    参数：
        layout: 见 `StoreLayout`。
        digest: 期望的内容哈希。
        destination: 写到哪。

    异常：
        VersionNotFound: blob 不存在。
        HashMismatch: 源 blob 损坏，或写出来的内容哈希不符。

    为什么两端都校验：只校验源或只校验目标，都可能在「复制过程被截断」时静默通过。
    """
    source = layout.blob_path(digest)
    if not source.is_file():
        raise VersionNotFound(f"blob 不存在: {digest}")
    if sha256_file(source) != digest:
        raise HashMismatch(f"blob 损坏: 期望 {digest}，实际 {sha256_file(source)}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
    written = sha256_file(destination)
    if written != digest:
        raise HashMismatch(f"写入不符: 期望 {digest}，实际 {written}")
