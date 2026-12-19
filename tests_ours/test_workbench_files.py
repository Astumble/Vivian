"""
项目文件浏览器（只读）测试：目录列表 / 文本预览 / 路径越界 / symlink / 大小上限 / HTTP 路由契约。

所属层：测试（tests_ours）。
说明：
  A1 决策 = 主窗口左侧「项目文件（只读）」；本文件验证它只读、只列文本、且挡得住越界。
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from vivian_agent.service import LocalService
from vivian_agent.ui import routes
from vivian_agent.workbench import files


def _workspace(tmp_path: Path) -> Path:
    """造一个迷你工作区：docs/src 文本、assets 图片、raven/node_modules 拒绝目录。"""
    root = tmp_path / "ws"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "readme.md").write_text("# readme\nhello\n", encoding="utf-8")
    (root / "docs" / "guide.md").write_text("# guide\n", encoding="utf-8")
    (root / "src").mkdir()
    (root / "src" / "app.py").write_text("print('ok')\n", encoding="utf-8")
    (root / "assets").mkdir()
    (root / "assets" / "img.png").write_bytes(b"\x89PNG\r\n")
    (root / "raven").mkdir()
    (root / "raven" / "x.md").write_text("hidden", encoding="utf-8")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "a.js").write_text("ignored", encoding="utf-8")
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("x", encoding="utf-8")
    (root / "big.txt").write_text("a" * (files.MAX_READ_BYTES + 1024), encoding="utf-8")
    return root


def test_list_root_only_text_files_and_dirs(tmp_path: Path) -> None:
    """根目录：列出 docs/src/assets 目录与 big.txt，不列 raven/node_modules/.git/img.png。"""
    root = _workspace(tmp_path)
    result = files.list_directory(root)
    assert result["ok"] is True
    names = {entry["name"] for entry in result["entries"]}
    assert {"docs", "src", "assets", "big.txt"} <= names
    assert "raven" not in names and "node_modules" not in names
    assert "img.png" not in names
    dirs = [entry for entry in result["entries"] if entry["type"] == "dir"]
    assert all(entry["ext"] == "" for entry in dirs)
    assert result["parent"] == ""
    assert any(item["path"] == "docs" for item in result["roots"])


def test_list_subdir_and_parent(tmp_path: Path) -> None:
    """子目录：返回文件清单与 parent 链，路径是工作区相对 posix。"""
    root = _workspace(tmp_path)
    result = files.list_directory(root, "docs")
    assert result["ok"] is True
    assert result["path"] == "docs"
    assert result["parent"] == ""
    assert {entry["name"] for entry in result["entries"]} == {"readme.md", "guide.md"}
    assert all(entry["type"] == "file" and entry["ext"] == ".md" for entry in result["entries"])
    nested = files.list_directory(root, "src")
    assert nested["path"] == "src"


def test_denied_directory_is_rejected(tmp_path: Path) -> None:
    """反例：raven / node_modules / 隐藏目录一律拒绝（不是只不显示，而是真拒绝）。"""
    root = _workspace(tmp_path)
    for path in ("raven", "node_modules", ".git"):
        with pytest.raises(files.FilesError):
            files.list_directory(root, path)


def test_traversal_and_absolute_paths_are_rejected(tmp_path: Path) -> None:
    """反例：../ 越界、绝对路径、盘符路径都必须失败。"""
    root = _workspace(tmp_path)
    for path in ("../outside", "docs/../../outside", "/etc/passwd", "C:/Windows/win.ini"):
        with pytest.raises(files.FilesError):
            files.list_directory(root, path)


def test_read_text_file(tmp_path: Path) -> None:
    """正例：读工作区文本文件，返回相对路径、内容与大小。"""
    root = _workspace(tmp_path)
    result = files.read_text(root, "docs/readme.md")
    assert result["ok"] is True
    assert result["path"] == "docs/readme.md"
    assert "hello" in result["text"]
    assert result["bytes"] > 0
    assert result["truncated"] is False


def test_read_rejects_non_text_file(tmp_path: Path) -> None:
    """反例：图片等非文本扩展名不允许预览。"""
    root = _workspace(tmp_path)
    with pytest.raises(files.FilesError):
        files.read_text(root, "assets/img.png")


def test_read_truncates_large_file(tmp_path: Path) -> None:
    """大文件只读前 512KB，并如实标 truncated。"""
    root = _workspace(tmp_path)
    result = files.read_text(root, "big.txt")
    assert result["ok"] is True
    assert result["truncated"] is True
    assert len(result["text"]) == files.MAX_READ_BYTES


def test_symlink_escape_is_not_listed_or_read(tmp_path: Path) -> None:
    """symlink 逃逸：列表跳过 symlink，读取 resolve 后越界必须失败。"""
    root = _workspace(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text("secret", encoding="utf-8")
    link = root / "docs" / "link"
    try:
        os.symlink(outside, link, target_is_directory=True)
    except OSError:
        pytest.skip("本机不允许创建 symlink（无权限）")
    listing = files.list_directory(root, "docs")
    assert "link" not in {entry["name"] for entry in listing["entries"]}
    with pytest.raises(files.FilesError):
        files.read_text(root, "docs/link/secret.md")


def test_http_routes_contract(tmp_path: Path) -> None:
    """HTTP 契约：GET /api/files?path=docs 与 /api/files/content?path=... 走同一套校验。"""
    root = _workspace(tmp_path)
    service = LocalService(root)
    listing = routes.handle_get(service, "/api/files?path=docs")
    assert listing["ok"] is True
    assert {entry["name"] for entry in listing["entries"]} == {"readme.md", "guide.md"}
    content = routes.handle_get(service, "/api/files/content?path=docs/readme.md")
    assert content["ok"] is True and "hello" in content["text"]
    denied = routes.handle_get(service, "/api/files?path=raven")
    assert denied["ok"] is False
