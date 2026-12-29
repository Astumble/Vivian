"""
staged：skill 的待审区与生效区（stage 不生效，批准才 active）。

所属层：领域层（skills）。
上游调用者：cli、register.py、tests_ours。
下游依赖：contract.py（校验）、scan.py（安检）、provenance.py、shared.atomic_io。

目录：
  <root>/staged/<name>/SKILL.md      待审（运行时不读这里）
  <root>/active/<name>/SKILL.md      生效（运行时读这里）
  <root>/approvals/<name>.json       审批记录（谁批的、批的 hash、时间）
  <root>/journal.jsonl               变更流水

为什么 staged 必须物理隔离：
  「不生效」不能靠一个布尔标记（进程重启就丢了）；目录不同才是硬隔离。
"""

from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from vivian_agent.shared.errors import FusionError
from vivian_agent.skills.contract import SkillDoc
from vivian_agent.skills.scan import ScanResult, scan_skill


class ApprovalDenied(FusionError):
    """审批被拒（或超时未批）⇒ 停在 staged，不生效。"""


class StageRejected(FusionError):
    """入库前校验不通过（结构 / provenance / 静态安检）。"""


def _utc_now() -> str:
    """当前 UTC 时间串。"""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _sha256(text: str) -> str:
    """文本的 sha256（审批记录里的 hash）。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class SkillStore:
    """staged / active 两个区的管理器。"""

    def __init__(self, root: Path) -> None:
        """
        参数：
            root: skill 库根（工作区 .fusion-skills）。
        """
        self.root = Path(root)
        self.staged_dir = self.root / "staged"
        self.active_dir = self.root / "active"
        self.approvals_dir = self.root / "approvals"
        self.registry_file = self.root / "registry.json"
        self.journal_file = self.root / "journal.jsonl"
        for directory in (self.staged_dir, self.active_dir, self.approvals_dir):
            directory.mkdir(parents=True, exist_ok=True)

    # ---------- 写 ----------
    def stage(self, doc: SkillDoc, *, scripts: dict[str, str] | None = None) -> dict[str, Any]:
        """
        把一份 skill 放进 staged（先校验结构 + provenance，再静态安检）。

        参数：
            doc: SkillDoc（compose 的产物）。
            scripts: 可选，随 skill 一起落的脚本文本（只写不执行）。

        返回：
            {ok, name, sha256, path, scan}。

        异常：
            StageRejected: 校验或安检不通过（不会写 staged）。
        """
        errors = doc.validate()
        if errors:
            raise StageRejected(f"结构非法: {errors}")
        text = doc.render()
        scan: ScanResult = scan_skill(text, scripts)
        if not scan.ok:
            raise StageRejected(f"静态安检拒绝: {[item.to_dict() for item in scan.findings]}")
        target = self.staged_dir / doc.name
        if target.exists():
            shutil.rmtree(target)
        target.mkdir(parents=True)
        (target / "SKILL.md").write_text(text, encoding="utf-8")
        for rel_path, content in (scripts or {}).items():
            script_path = target / rel_path
            script_path.parent.mkdir(parents=True, exist_ok=True)
            script_path.write_text(content, encoding="utf-8")
        digest = _sha256(text)
        self._update_registry("staged", doc.name, digest)
        self._journal({"action": "stage", "name": doc.name, "sha256": digest, "at": _utc_now()})
        return {"ok": True, "name": doc.name, "sha256": digest, "path": str(target), "scan": scan.to_dict()}

    def approve(
        self,
        name: str,
        *,
        decider: Callable[[dict[str, Any]], bool],
        actor: str = "user",
    ) -> dict[str, Any]:
        """
        审批：把 staged/<name> 移到 active/<name>（decider 返回 False 即拒绝）。

        参数：
            name: staged 里的 skill 名。
            decider: 拿到预览（全文 + 安检结果）后返回 True/False；CLI 里它就是交互问答。
            actor: 谁批准的（写进审批记录）。

        返回：
            {ok, name, sha256, approvedAt, approvedBy}。

        异常：
            ApprovalDenied: decider 拒绝（skill 原样留在 staged）。
            FusionError: staged 里没有该 skill。
        """
        staged_skill = self.staged_dir / name
        skill_md = staged_skill / "SKILL.md"
        if not skill_md.is_file():
            raise FusionError(f"staged 里没有 skill: {name}")
        text = skill_md.read_text(encoding="utf-8")
        digest = _sha256(text)
        preview = {
            "name": name,
            "sha256": digest,
            "skill_md": text,
            "scan": scan_skill(text).to_dict(),
        }
        if not decider(preview):
            self._journal({"action": "reject", "name": name, "sha256": digest, "at": _utc_now()})
            raise ApprovalDenied(f"未批准（超时未答视为未批准）: {name}")
        target = self.active_dir / name
        if target.exists():
            shutil.rmtree(target)
        shutil.move(str(staged_skill), str(target))
        approved_at = _utc_now()
        record = {"name": name, "sha256": digest, "approvedAt": approved_at, "approvedBy": actor}
        (self.approvals_dir / f"{name}.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        self._update_registry("staged", name, None)
        self._update_registry("active", name, digest)
        self._journal({"action": "approve", **record})
        return {"ok": True, **record}

    # ---------- 读 ----------
    def list_active(self) -> list[dict[str, Any]]:
        """列出 active 区（生效的 skill 集合）。"""
        return self._list(self.active_dir)

    def list_staged(self) -> list[dict[str, Any]]:
        """列出 staged 区（待审的 skill 集合）。"""
        return self._list(self.staged_dir)

    def active_hash(self) -> str:
        """active 集合的内容哈希（版本化用）。"""
        rows = [f"{item['name']}:{item['sha256']}" for item in self.list_active()]
        return _sha256("\n".join(sorted(rows)))

    def snapshot_active(self) -> dict[str, str]:
        """把 active 区整份读进内存（回滚用）。"""
        return {item["name"]: (self.active_dir / item["name"] / "SKILL.md").read_text(encoding="utf-8") for item in self.list_active()}

    def restore_active(self, snapshot: dict[str, str]) -> None:
        """
        把 active 区恢复到快照状态（多退少补）。

        参数：
            snapshot: snapshot_active() 的返回值。
        """
        for current in self.list_active():
            if current["name"] not in snapshot:
                shutil.rmtree(self.active_dir / current["name"])
        for name, text in snapshot.items():
            target = self.active_dir / name / "SKILL.md"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            self._update_registry("active", name, _sha256(text))
        self._journal({"action": "restore", "names": sorted(snapshot), "at": _utc_now()})

    def replace_active_from(self, source: Path) -> None:
        """
        用一棵目录树整体替换 active 区（回滚用：来源一般是版本的 materialize 结果）。

        参数：
            source: 含 <name>/SKILL.md 的目录。
        """
        for current in self.list_active():
            shutil.rmtree(self.active_dir / current["name"], ignore_errors=True)
        source = Path(source)
        if source.is_dir():
            for child in sorted(source.iterdir()):
                if child.is_dir() and (child / "SKILL.md").is_file():
                    target = self.active_dir / child.name
                    if target.exists():
                        shutil.rmtree(target)
                    shutil.copytree(child, target)
                    self._update_registry("active", child.name, _sha256((child / "SKILL.md").read_text(encoding="utf-8")))
        self._journal({"action": "replace-active", "source": str(source), "at": _utc_now()})

    # ---------- 内部 ----------
    def _list(self, directory: Path) -> list[dict[str, Any]]:
        """列出一个区里的 skill（按名字排序）。"""
        rows: list[dict[str, Any]] = []
        for skill_dir in sorted(directory.iterdir()) if directory.is_dir() else []:
            skill_md = skill_dir / "SKILL.md"
            if skill_dir.is_dir() and skill_md.is_file():
                text = skill_md.read_text(encoding="utf-8")
                rows.append({"name": skill_dir.name, "sha256": _sha256(text), "path": str(skill_md)})
        return rows

    def _registry(self) -> dict[str, Any]:
        """读 registry.json（缺失/损坏则返回空结构）。"""
        if not self.registry_file.is_file():
            return {"staged": {}, "active": {}}
        try:
            data = json.loads(self.registry_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {"staged": {}, "active": {}}
        data.setdefault("staged", {})
        data.setdefault("active", {})
        return data

    def _update_registry(self, zone: str, name: str, digest: str | None) -> None:
        """更新 registry.json 的某区某条（digest=None 表示删除）。"""
        data = self._registry()
        if digest is None:
            data[zone].pop(name, None)
        else:
            data[zone][name] = digest
        self.registry_file.parent.mkdir(parents=True, exist_ok=True)
        self.registry_file.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def _journal(self, record: dict[str, Any]) -> None:
        """追加一条流水（审批/拒绝都留痕）。"""
        self.journal_file.parent.mkdir(parents=True, exist_ok=True)
        with self.journal_file.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
