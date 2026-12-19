"""最小 ASAR 打包器（无第三方依赖），用于把 electron_app 目录打成 resources/app.asar。"""
from __future__ import annotations
import json
import os
import struct
import sys
from pathlib import Path


def iter_files(root: Path):
    """按相对路径递归返回文件列表（排序保证偏移稳定）。"""
    entries = []
    for base, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(files):
            path = Path(base) / name
            entries.append(path)
    return entries


def build_tree(root: Path):
    """构造 asar header 的 files 树，offset 相对数据区。"""
    files = {}
    offset = 0
    for path in iter_files(root):
        rel = path.relative_to(root).as_posix()
        data = path.read_bytes()
        parts = rel.split("/")
        node = files
        for part in parts[:-1]:
            node = node.setdefault(part, {}).setdefault("files", {})
        node[parts[-1]] = {"size": len(data), "offset": str(offset)}
        offset += len(data)
    return {"files": files}


def build_asar(root: Path, out: Path):
    header = build_tree(root)
    header_bytes = json.dumps(header, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    length = len(header_bytes)
    # 与 Electron 自带 default_app.asar 的 16 字节前导完全一致
    prefix = struct.pack("<IIII", 4, length + 8, length + 4, length)
    data = bytearray(prefix)
    data += header_bytes
    for path in iter_files(root):
        data += path.read_bytes()
    out.write_bytes(data)
    return length


if __name__ == "__main__":
    src = Path(sys.argv[1])
    dst = Path(sys.argv[2])
    length = build_asar(src, dst)
    print("asar written", dst, "json_len", length, "bytes", dst.stat().st_size)
