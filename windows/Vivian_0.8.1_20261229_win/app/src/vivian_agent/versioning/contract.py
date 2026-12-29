"""
版本档案的**数据类型与契约**：所有落盘结构在这里定义成不可变 dataclass。

所属层：领域层（versioning）。
上游调用者：store / ledger / verify / rollback / activate / cli。
下游依赖：`shared.hashing`。

学习提示：
`@dataclass(frozen=True)` = 创建后不可修改（相当于只读记录）。
为什么数据类要冻结：版本档案是**审计证据**，任何「顺手改一个字段」都可能是事故，
所以宁可创建新对象，也不允许原地改。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# 账本 action 枚举：M2 契约 §5.1 的 9 个 + M3 新增 swap-generation（记录一次真实替换）。
LEDGER_ACTIONS: tuple[str, ...] = (
    "create-version",
    "activate-version",
    "edit-file",
    "snapshot",
    "restore-snapshot",
    "revert-entry",
    "delete-version",
    "pin-version",
    "unpin-version",
    "swap-generation",
)

# 账本 actor 枚举（契约 §5）。
ACTORS: tuple[str, ...] = ("curator", "agent", "user")


@dataclass(frozen=True)
class FileRecord:
    """
    一个被纳入版本的文件记录。

    参数：
        path:   相对受管树根的 POSIX 路径（跨平台存储格式，见契约 §0）。
        sha256: 文件内容的 sha256（小写）。
        bytes:  文件字节数（写进快照 TSV 的那一列）。
        blob:   在 `archive/blobs/` 下的键（= sha256）。
    """

    path: str
    sha256: str
    bytes: int
    blob: str

    def to_dict(self) -> dict[str, Any]:
        """把记录转成可直接 json 序列化的字典。"""
        return {"path": self.path, "sha256": self.sha256, "bytes": self.bytes, "blob": self.blob}

    @staticmethod
    def from_dict(raw: dict[str, Any]) -> FileRecord:
        """从字典还原记录（读既有 manifest 时用）。"""
        return FileRecord(
            path=str(raw["path"]),
            sha256=str(raw["sha256"]),
            bytes=int(raw.get("bytes", 0)),
            blob=str(raw.get("blob", raw["sha256"])),
        )


@dataclass(frozen=True)
class Manifest:
    """
    一个版本的清单（`versions/<id>/manifest.json`，契约 §2，字段与 M2 逐字相同）。

    tests 字段故意保持宽松（任意 JSON 对象）：M2 契约 §2.2 就是这么定的，
    M4 的接纳门禁才强制 `staticCheck/smoke/selfCheck` 三键。
    """

    id: str
    source: str
    parent: str | None
    createdAt: str
    contentHash: str
    fileCount: int
    files: tuple[FileRecord, ...]
    tests: dict[str, Any] | None
    pinned: bool
    note: str | None

    def to_dict(self) -> dict[str, Any]:
        """序列化成 manifest.json 的形状（字段名是契约的一部分，不要改）。"""
        return {
            "id": self.id,
            "source": self.source,
            "parent": self.parent,
            "createdAt": self.createdAt,
            "contentHash": self.contentHash,
            "fileCount": self.fileCount,
            "files": [record.to_dict() for record in self.files],
            "tests": self.tests,
            "pinned": self.pinned,
            "note": self.note,
        }

    @staticmethod
    def from_dict(raw: dict[str, Any]) -> Manifest:
        """从 manifest.json 的字典还原（未知字段忽略，缺省值按契约填）。"""
        return Manifest(
            id=str(raw["id"]),
            source=str(raw.get("source", "unknown")),
            parent=raw.get("parent"),
            createdAt=str(raw.get("createdAt", "")),
            contentHash=str(raw.get("contentHash", "")),
            fileCount=int(raw.get("fileCount", 0)),
            files=tuple(FileRecord.from_dict(item) for item in raw.get("files", [])),
            tests=raw.get("tests"),
            pinned=bool(raw.get("pinned", False)),
            note=raw.get("note"),
        )


@dataclass(frozen=True)
class VersionInfo:
    """`list_versions()` 返回的一行（给人看/给 M4 门禁看的摘要，不含整份 files）。"""

    id: str
    source: str
    parent: str | None
    createdAt: str
    contentHash: str
    fileCount: int
    tests: dict[str, Any] | None
    pinned: bool
    note: str | None
    active: bool

    def to_dict(self) -> dict[str, Any]:
        """转成字典，方便 CLI 打 JSON 与测试断言。"""
        return {
            "id": self.id,
            "source": self.source,
            "parent": self.parent,
            "createdAt": self.createdAt,
            "contentHash": self.contentHash,
            "fileCount": self.fileCount,
            "tests": self.tests,
            "pinned": self.pinned,
            "note": self.note,
            "active": self.active,
        }


@dataclass(frozen=True)
class SnapshotInfo:
    """一个整体快照的元数据（`snapshots/<stamp>/snapshot.json`，契约 §6）。"""

    stamp: str
    label: str | None
    createdAt: str
    treeRoot: str
    fileCount: int

    def to_dict(self) -> dict[str, Any]:
        """转成 snapshot.json 的形状。"""
        return {
            "stamp": self.stamp,
            "label": self.label,
            "createdAt": self.createdAt,
            "treeRoot": self.treeRoot,
            "fileCount": self.fileCount,
        }


@dataclass(frozen=True)
class RestoreResult:
    """整体恢复的结果（回滚/前滚都用它）。"""

    ok: bool
    stamp: str
    restored: int
    purged: tuple[str, ...] = field(default_factory=tuple)
    mismatches: tuple[dict[str, Any], ...] = field(default_factory=tuple)
