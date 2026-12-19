"""
哈希工具：文件 / 文本的 sha256，以及版本层用的「树哈希」。

所属层：shared（无业务语义）。
上游调用者：`versioning.scope`、`versioning.store`、`versioning.verify`。
下游依赖：无。

学习提示：
① 哈希必须按**二进制**读（不能先解码成文本），否则换平台/换编码就变值；
② 「内容寻址」= 用内容哈希当文件名，同样的内容只存一份；
③ 树哈希把「路径 + 文件哈希」排序后拼起来再哈希，从而用一个值代表整棵树。
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Iterable

_CHUNK = 1024 * 1024  # 每次读 1 MiB：大文件不整块进内存


def sha256_file(path: Path) -> str:
    """
    计算一个文件的 sha256（小写十六进制）。

    参数：
        path: 文件路径。

    返回：
        64 字符的小写十六进制字符串。

    异常：
        OSError: 文件不存在或不可读（由调用方决定怎么处理）。
    """
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(_CHUNK)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    """
    计算一段 UTF-8 文本的 sha256（用于账本/清单的规范化）。

    参数：
        text: 任意字符串（内部按 UTF-8 编码后哈希）。

    返回：
        64 字符的小写十六进制字符串。
    """
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def tree_digest(entries: Iterable[tuple[str, str]]) -> str:
    """
    计算「树哈希」（= 契约 §2.1 的 contentHash，逐字节不可改）。

    参数：
        entries: 可迭代的 (相对 POSIX 路径, 文件 sha256) 二元组。

    返回：
        树哈希（小写十六进制）。空树 = sha256("")。

    为什么这样设计：
        只看 (路径, 内容哈希) 的排序结果，不看 mtime —— 重新检出不会产生假差异；
        换语言实现（M2 是 JS、M3 是 Python）也必须算出同一个值，所以算法锁死在契约里。
    """
    canonical = "\n".join(f"{path}\u0000{sha}" for path, sha in sorted(entries))
    return sha256_text(canonical)
