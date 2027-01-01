"""工作台结构化记录。磁盘正文、工具目录和审批账本具有独立的生命周期。"""
import json
from pathlib import Path
from typing import Any

from vivian_agent.infrastructure.storage import JsonRepository
from vivian_agent.ports.storage import WorkspaceRepository


class Records:
    """所有键相对于工作区的 .fusion-workbench，与现有迁移清单一致。"""

    def __init__(self, root: Path, repository: WorkspaceRepository | None = None):
        self.root = root
        self.repository = JsonRepository(root) if repository is None else repository

    def key(self, file: Path) -> str:
        if file.suffix != ".json":
            raise ValueError("expected JSON record")
        return file.relative_to(self.root).as_posix()

    def read(self, file: Path) -> Any:
        try:
            raw = self.repository.read(self.key(file))
        except KeyError as exc:
            raise FileNotFoundError(file.name) from exc
        return json.loads(raw.decode("utf8"))

    def write(self, file: Path, data: Any) -> None:
        raw = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        self.repository.write(self.key(file), raw.encode("utf8"))

    def exists(self, file: Path) -> bool:
        try:
            self.repository.read(self.key(file))
        except KeyError:
            return False
        return True

    def children(self, folder: Path) -> list[Path]:
        key = folder.relative_to(self.root).as_posix()
        return [self.root / item for item in self.repository.children(key)]

    def remove(self, file: Path) -> None:
        self.repository.delete(self.key(file))
