"""安全回归只生成一次性随机测试记录，不读取用户提供者配置。"""
from uuid import uuid4
import os
import pytest
from vivian_agent.infrastructure.windows_secrets import WindowsSecrets, target
from vivian_agent.infrastructure.migration import convert
from vivian_agent.ports.secrets import MemorySecrets
from vivian_agent.workbench.api import WorkbenchService


@pytest.mark.parametrize("factory", [MemorySecrets] + ([WindowsSecrets] if os.name == "nt" else []))
def test_secret_contract(factory):
    """同一契约验证存储、覆盖、清理。"""
    store = factory()
    name = "qa-" + uuid4().hex
    assert store.get(name) is None
    try:
        store.put(name, "离线测试")
        assert store.get(name) == "离线测试"
        store.put(name, "changed")
        assert store.get(name) == "changed"
    finally:
        store.delete(name)
    assert store.get(name) is None
    store.delete(name)


def test_security_exclusion(tmp_path):
    """旧配置必须在进入临时目录前被拒绝。"""
    with pytest.raises(ValueError):
        target("../profile")
    src = tmp_path / "src"
    WorkbenchService(src)
    (src / ".env").touch()
    with pytest.raises(ValueError):
        convert(src, tmp_path / "copy")
    assert not list(tmp_path.glob("copy*"))
