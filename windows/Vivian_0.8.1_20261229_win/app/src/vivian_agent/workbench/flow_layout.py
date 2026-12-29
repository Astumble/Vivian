"""Canvas coordinates are independent of desktop note window positions."""
import math



def point(row, low, high):
    if not isinstance(row, dict):
        return None
    x, y, s = (row.get(key) for key in ("x", "y", "s"))
    if all(type(v) in (int, float) and abs(v) <= 1e7 and math.isfinite(v)
           for v in (x, y, s)) and low <= s <= high:
        return dict(x=x, y=y, s=s)


def layout(wb, payload=None):
    path = wb.root / "flow-layout.json"
    save = payload is not None
    if not save:
        try:
            payload = wb.records.read(path)
        except (OSError, ValueError):
            payload = {}
    if not isinstance(payload, dict) or not isinstance(payload.get("nodes"), dict):
        return {"ok": not save, "error": "布局数据无效"}
    nodes = {}
    for key in wb.notes.ids():
        value = point(payload["nodes"].get(key), 0.35, 3)
        if value:
            nodes[key] = value
    view = point(payload.get("view"), 0.05, 4)
    if save:
        if not view:
            return {"ok": False, "error": "视口数据无效"}
        wb.records.write(path, dict(nodes=nodes, view=view))
    return dict(ok=True, nodes=nodes, view=view)
