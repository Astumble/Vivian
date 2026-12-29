"""
原子写盘：先写同目录临时文件，再 os.replace 覆盖目标。

所属层：shared（无业务语义）。
上游调用者：`versioning.store`（manifest / current / snapshot.json）、`versioning.ledger`。
下游依赖：无。

学习提示：
① `os.replace()` 在**同一卷**内是原子的：读的人要么看到旧内容、要么看到新内容，不会看到写了一半；
② 所以临时文件必须放**目标同目录**（跨卷会退化成复制，就不原子了）；
③ Windows 上杀软/编辑器可能短暂占用目标文件，`os.replace` 会抛 PermissionError ⇒ 有限重试。
"""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from typing import Any

_REPLACE_RETRIES = 5
_REPLACE_DELAY_S = 0.05


def _replace_with_retry(source: Path, target: Path) -> None:
    """
    用 os.replace 覆盖目标；遇到 Windows 的短暂占用就重试几次。

    参数：
        source: 已经写完的临时文件。
        target: 目标文件（会被覆盖）。

    异常：
        OSError: 重试后仍失败（**必须让调用方知道**，不能吞掉）。
    """
    last_error: OSError | None = None
    for attempt in range(_REPLACE_RETRIES):
        try:
            os.replace(source, target)
            return
        except OSError as error:  # 常见于 Windows：目标被杀软/进程短暂占用
            last_error = error
            time.sleep(_REPLACE_DELAY_S * (attempt + 1))
    assert last_error is not None
    raise last_error


def write_text_atomic(path: Path, text: str) -> None:
    """
    原子地写一个文本文件（**不带 BOM**、内容原样写入）。

    参数：
        path: 目标路径（父目录必须已存在，或由调用方先建好）。
        text: 要写入的完整内容（调用方自己带上行尾）。

    为什么不用 Set-Content / `>` 重定向：
        那些会加 BOM 或改变换行，破坏 `versions/current` 「恰好一行 + \n」的契约。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".tmp-{os.getpid()}-{uuid.uuid4().hex[:8]}")
    tmp.write_text(text, encoding="utf-8", newline="")
    try:
        _replace_with_retry(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


def write_json_atomic(path: Path, value: Any) -> None:
    """
    原子地写一个 JSON 文件（缩进 2、末尾带换行，便于人读与 diff）。

    参数：
        path: 目标路径。
        value: 可被 json 序列化的值。
    """
    write_text_atomic(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def write_current_atomic(path: Path, version_id: str) -> None:
    """
    原子地写「唯一生效点」`versions/current`：恰好 `<version_id>\n`。

    参数：
        path: current 文件路径。
        version_id: 要生效的版本 id。

    异常：
        ValueError: version_id 为空或含换行（否则会破坏单行契约）。
    """
    if not version_id or "\n" in version_id or "\r" in version_id:
        raise ValueError("version_id 必须非空且不含换行")
    write_text_atomic(path, version_id + "\n")
