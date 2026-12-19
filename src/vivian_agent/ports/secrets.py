"""宿主注入凭据端口。只接受应用自己的逻辑名称。"""
from typing import Protocol


class SecretStore(Protocol):
    """返回缺失和空值需要明确区分。"""
    def get(self, name: str) -> str | None: ...
    def put(self, name: str, value: str) -> None: ...
    def delete(self, name: str) -> None: ...


class MemorySecrets:
    """仅用于隔离测试。"""

    def __init__(self):
        self.values = {}

    def get(self, name):
        return self.values.get(name)

    def put(self, name, value):
        self.values[name] = value

    def delete(self, name):
        self.values.pop(name, None)
