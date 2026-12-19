"""
图索引：由 nodes/ + edges.json + zones/ 重建 graph.json（可删可重建，R3.4）。

所属层：领域层（workbench）。
上游调用者：workbench/api.py（GET/POST /api/graph）、flows.py（规划链路）。
下游依赖：contract.py。

为什么 graph.json 不是真相：
  它只是给 UI 一次性取回"节点+边+方框"的汇总索引；删掉它必须能由三份真相完整重建。
  所以本模块只做纯函数：吃 list[dict]，吐 dict，不碰磁盘。
"""

from __future__ import annotations

from typing import Any

from vivian_agent.workbench import contract


def build_graph(notes: list[dict[str, Any]], edges: list[dict[str, Any]], zones: list[dict[str, Any]]) -> dict[str, Any]:
    """把三份真相汇总成 graph.json 的内容（纯函数，方便测试与重建）。"""
    zone_by_id = {zone["id"]: zone for zone in zones}
    nodes = [
        {
            "id": meta["id"],
            "title": meta["title"],
            "kind": meta.get("kind") or "note",
            "folder": meta.get("folder") or "",
            "zone_id": meta["zone_id"],
            "visibility": contract.visibility_of(meta),
            "model": meta.get("model") or "",
            "provider": meta.get("provider") or "",
        }
        for meta in notes
    ]
    return {
        "builtAt": contract.utc_now(),
        "nodes": nodes,
        "edges": [dict(edge) for edge in edges],
        "zones": [
            {
                "id": zone["id"],
                "name": zone["name"],
                "capability": zone["capability"],
                "color": zone.get("color") or contract.CAPABILITY_COLOR[zone["capability"]],
                "members": list(zone.get("members") or []),
            }
            for zone in zones
        ],
        "stats": {
            "notes": len(nodes),
            "edges": len(edges),
            "zones": len(zones),
            # 不变式 1：zone_id 找不到方框的笔记会被按 readonly 处理；这里把它计数暴露出来。
            "zoneMissing": sum(1 for node in nodes if node["zone_id"] not in zone_by_id),
        },
    }


def outgoing(edges: list[dict[str, Any]], node_id: str, *, auto_only: bool = False) -> list[dict[str, Any]]:
    """从某个节点出发的箭头（direction=both 的箭头反向也算一条出边）。"""
    result: list[dict[str, Any]] = []
    for edge in edges:
        if auto_only and edge.get("mode") != "auto":
            continue
        if edge.get("from") == node_id:
            result.append(edge)
        elif edge.get("direction") == "both" and edge.get("to") == node_id:
            reverse = dict(edge)
            reverse["from"], reverse["to"] = edge.get("to"), edge.get("from")
            result.append(reverse)
    return result


def detect_cycles(node_ids: list[str], edges: list[dict[str, Any]]) -> list[list[str]]:
    """
    找出所有箭头环（用 DFS 的"栈上节点"判定；节点数 <= 30，不需要更复杂的算法）。

    返回：
        每个环 = 节点 id 列表（首尾不重复），按字典序去重。
    """
    adjacency: dict[str, list[str]] = {node_id: [] for node_id in node_ids}
    for edge in edges:
        if edge.get("from") in adjacency and edge.get("to") in adjacency:
            adjacency[edge["from"]].append(edge["to"])
        if edge.get("direction") == "both" and edge.get("to") in adjacency and edge.get("from") in adjacency:
            adjacency[edge["to"]].append(edge["from"])
    cycles: dict[tuple[str, ...], list[str]] = {}
    stack: list[str] = []
    on_stack: set[str] = set()

    def walk(node: str) -> None:
        stack.append(node)
        on_stack.add(node)
        for neighbour in adjacency.get(node, []):
            if neighbour in on_stack:
                start = stack.index(neighbour)
                cycle = stack[start:]
                key = tuple(cycle)
                cycles.setdefault(key, list(cycle))
            else:
                walk(neighbour)
        stack.pop()
        on_stack.discard(node)

    for node_id in node_ids:
        walk(node_id)
    # 同一个环从不同起点会被找到多次：按"排序后集合"去重，保留最短表示。
    unique: dict[tuple[str, ...], list[str]] = {}
    for cycle in cycles.values():
        unique.setdefault(tuple(sorted(cycle)), cycle)
    return list(unique.values())


def auto_cycles(node_ids: list[str], edges: list[dict[str, Any]]) -> list[list[str]]:
    """只看 auto 边的环（R2.3：图上存在环 => 默认禁止 auto 边）。"""
    return detect_cycles(node_ids, [edge for edge in edges if edge.get("mode") == "auto"])


def plan_chain(start: str, edges: list[dict[str, Any]], *, max_hops: int = contract.DEFAULT_MAX_HOPS) -> dict[str, Any]:
    """
    规划一条串行链路：从 start 沿 auto 出边一路走（R5.1 只支持串行）。

    返回：
        {chain:[id...], hops:int, refused:str|None, cycle:list|None}

    跳数的定义（M7 数据契约）：1 跳 = 执行 1 个笔记的回合（含起点）。
    所以 A->B 是 2 跳；max_hops=8 表示一条链路最多执行 8 个笔记回合。
    """
    node_ids = sorted({edge.get("from") for edge in edges} | {edge.get("to") for edge in edges} | {start})
    chain = [start]
    if start not in node_ids:
        return {"chain": [], "hops": 0, "refused": f"起点不存在: {start}", "cycle": None}
    while True:
        if len(chain) >= max_hops:
            return {"chain": chain, "hops": len(chain), "refused": f"达到最大跳数 {max_hops}（已执行 {len(chain)} 个回合）", "cycle": None}
        next_edges = outgoing(edges, chain[-1], auto_only=True)
        if not next_edges:
            return {"chain": chain, "hops": len(chain), "refused": None, "cycle": None}
        if len(next_edges) > 1:
            targets = [edge.get("to") for edge in next_edges]
            return {"chain": chain, "hops": len(chain), "refused": f"串行链路出现分叉（{targets}）：M7 只支持单链（R5.1）", "cycle": None}
        nxt = str(next_edges[0].get("to") or "")
        if nxt in chain:
            return {"chain": chain, "hops": len(chain), "refused": "链路回环，已停止", "cycle": chain[chain.index(nxt):] + [nxt]}
        chain.append(nxt)
