"""Read-only current workspace snapshot. The sender never transmits source IDs or text."""
import math
import re
import time


def _integer(value, low=0, high=99_999_999):
    return type(value) is int and low <= value <= high


def _real(value):
    return type(value) in (int, float) and -1e14 < value < 1e14 and math.isfinite(value)


def _xyz(values):
    return (isinstance(values, list) and len(values) == 3 and
            all(_real(x) for x in values) and math.hypot(*values) <= 1.001)


def sanitize_vector(packet, pid):
    """Validate one atomic snapshot before the receiver attaches its own connection ID."""
    if (not isinstance(packet, dict) or type(packet.get("pid")) is not int or packet["pid"] != pid
            or packet.get("channel") != "vector" or packet.get("phase") != "snapshot"
            or packet.get("preview", False) is not False or packet.get("group", "") != ""):
        return None
    run, seq, stamp = packet.get("run"), packet.get("seq"), packet.get("time")
    if (not isinstance(run, str) or not re.fullmatch("[0-9a-f]{12}", run)
            or not _integer(seq, 1, 2**53-1) or not _real(stamp) or abs(time.time()-stamp) > 6):
        return None
    v = packet.get("values")
    required = {"epoch", "active", "chats", "nodes", "state", "point", "opid"}
    if not isinstance(v, dict) or not required <= v.keys() <= required | {"ms"}:
        return None
    if ("ms" in v and (not _real(v["ms"]) or not 0 <= v["ms"] <= 86_400_000)):
        return None
    chats, nodes, point = v["chats"], v["nodes"], v["point"]
    state, active = v["state"], v["active"]
    if (not _integer(v["epoch"], 1, 2**53-1) or not _integer(active)
            or not _integer(state, 0, 8) or not _integer(v["opid"], 0, 2**53-1)
            or not isinstance(chats, list) or len(chats) > 2048
            or not isinstance(nodes, list) or len(nodes) > 1024
            or not (_xyz(point) if state in (2, 4) else point == [])):
        return None
    remaining = {}
    for pair in chats:
        if (not isinstance(pair, list) or len(pair) != 2 or not _integer(pair[0], 1)
                or not _integer(pair[1]) or pair[0] in remaining):
            return None
        remaining[pair[0]] = pair[1]
    if active and active not in remaining:
        return None
    if state == 8 and (chats or nodes or active):
        return None
    owners, ranks = {}, set()
    for row in nodes:
        if not isinstance(row, list) or len(row) not in (5, 8) or not all(_integer(x) for x in row[:5]):
            return None
        node, owner, prev, revision, rank = row[:5]
        if (not node or node in owners or remaining.get(owner, 0) <= 0 or node == prev
                or (len(row) == 8 and not _xyz(row[5:]))):
            return None
        if rank:
            if rank > 20 or state != 4 or len(row) != 8 or rank in ranks:
                return None
            ranks.add(rank)
        remaining[owner] -= 1
        owners[node] = owner
    if any(row[2] and owners.get(row[2]) != row[1] for row in nodes):
        return None
    result = dict(channel="vector", phase="snapshot", pid=pid, run=run, group="", seq=seq,
                  time=round(stamp * 1000), source="live", values=v)
    if "delivery" in packet:
        receipt = packet["delivery"]
        if (not active or not v["opid"] or state not in (4, 5, 7)
                or not isinstance(receipt, dict)
                or set(receipt) != {"roots", "routed", "candidates", "parts"}):
            return None
        parts = receipt["parts"]
        if (not isinstance(parts, list) or len(parts)>5 or max(ranks, default=0)>len(parts)
                or any(not isinstance(part, list) or len(part)!=2
                       or not _integer(part[0], 1, 3) or not _integer(part[1], 1, 400) for part in parts)):
            return None
        for name in ("roots", "routed", "candidates"):
            if receipt[name] is not None and not _integer(receipt[name], 0, 12 if name=="roots" else 99_999_999):
                return None
        result["delivery"] = receipt
    return result
