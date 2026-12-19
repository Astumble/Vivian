"""
P0-C：代码指纹（build + 关键文件 mtime）与 health 字段。

所属层：测试（tests_ours）。
"""

from __future__ import annotations

import re
from pathlib import Path

from vivian_agent import code_fingerprint
from vivian_agent import service as service_mod


def test_code_mtime_detects_key_files(tmp_path: Path) -> None:
    assert code_fingerprint.code_mtime(tmp_path) == ""
    target = tmp_path / code_fingerprint.KEY_FILES[0]
    target.parent.mkdir(parents=True)
    target.write_text("x", encoding="utf-8")
    stamp = code_fingerprint.code_mtime(tmp_path)
    assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", stamp)


def test_build_id_is_nonempty() -> None:
    value = code_fingerprint.build_id(Path("."))
    assert isinstance(value, str) and value


def test_health_exposes_fingerprint(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(service_mod, "_http", lambda *args, **kwargs: {"ok": True})
    service = service_mod.LocalService(tmp_path, host_url="http://127.0.0.1:9")
    data = service.health()
    assert data["ok"] is True
    for key in ("build", "loaded_code_mtime", "code_mtime"):
        assert key in data

def test_health_caches_build_id(tmp_path: Path, monkeypatch) -> None:
    """P0-C 回归：build_id 只在服务启动时算一次（否则每次 health 都弹 cmd）。"""
    calls = {"n": 0}

    def fake_build(root: Path) -> str:
        calls["n"] += 1
        return "abc1234"

    monkeypatch.setattr(code_fingerprint, "build_id", fake_build)
    monkeypatch.setattr(service_mod, "_http", lambda *args, **kwargs: {"ok": True})
    service = service_mod.LocalService(tmp_path, host_url="http://127.0.0.1:9")
    assert service.health()["build"] == "abc1234"
    assert service.health()["build"] == "abc1234"
    assert calls["n"] == 1
