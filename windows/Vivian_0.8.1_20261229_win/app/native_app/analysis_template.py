"""可直接编排的 CSV 汇总示例。建图与授权相互独立，创建过程中不运行代码。"""
import json
from pathlib import Path
from typing import Any

from vivian_agent.workbench.api import WorkbenchService

FILTER = '''# 首次读取笔记上下文或上游 JSON，返工时沿用相同范围。
import json
if not isinstance(upstream, dict) or "context" not in upstream:
    raise ValueError("缺少筛选范围")
scope = upstream["context"]
settings = json.loads(scope) if isinstance(scope, str) else scope
if not isinstance(settings, dict) or set(settings) != {"部门"}:
    raise ValueError("上下文只接受部门筛选条件")
selected = settings["部门"].strip()
'''
GROUP = FILTER + '''# 按部门汇总，数量只接受非负整数。
totals = {}
rows = 0
for row in data:
    team = row.get("部门", "").strip()
    units = row.get("数量", "").strip()
    if not team or not units.isdecimal() or len(units) > 12:
        result = {"ok": False, "reason": "检查部门和数量列，数量应为不超过 12 位的非负整数"}
        break
    if not selected or selected == team:
        totals[team] = totals.get(team, 0) + int(units)
        rows += 1
else:
    result = ({"ok": True, "data": {"rows": rows, "groups": totals}} if totals
              else {"ok": False, "reason": "没有匹配的记录，请检查数据和部门范围"})
'''
COUNT = FILTER + '''# 排序后分组复算，不读取主脚本的结果。
from itertools import groupby
pairs = [(r.get("部门", "").strip(), r.get("数量", "").strip()) for r in data]
if all(t and v.isdecimal() and len(v) <= 12 for t, v in pairs):
    items = sorted((t, int(v)) for t, v in pairs if not selected or t == selected)
    groups = {t: sum(v for _, v in g) for t, g in groupby(items, key=lambda item: item[0])}
    result = {"ok": True, "data": {"rows": len(items), "total": sum(v for _, v in items),
                                   "groups": groups, "filter": selected}}
else:
    result = {"ok": False, "reason": "数量列格式错误"}
'''
CHECK = '''# 汇合两个进程的结果。只有核对通过才允许写入报告。
main = upstream["data"]["primary"]
groups = main["groups"]
check = upstream["data"]["parallel"]
total = sum(groups.values())
if total != check["total"] or main["rows"] != check["rows"] or groups != check["groups"]:
    result = {"ok": False, "reason": "行数、总量或分组不一致", "context": {"部门": check["filter"]}}
else:
    lines = ["# 部门汇总", "", f"共 {check['rows']} 条记录，合计 {total} 件。", ""]
    lines.extend(f"- {team} · {n} 件" for team, n in sorted(groups.items()))
    result = {"ok": True, "data": upstream["data"], "report": "\\n".join(lines)}
'''


def enable(wb: Any, key: str, confirmed: bool) -> dict:
    """仅按明示选择为单个脚本创建执行区。此操作不签发执行审批。"""
    if confirmed is not True or wb.turns.guard({"note_id": key})[3] != "workspace":
        raise ValueError("请确认仅为当前工作区脚本开启逐次执行审批。")
    meta = wb.notes.read_meta(key)
    if meta["kind"] != "script":
        raise ValueError("请选择脚本节点。")
    reply = wb.create_zone(dict(name="逐次审批 · " + meta["title"][:16], capability="danger", members=[key]))
    if not reply["ok"]:
        raise ValueError(reply["error"])
    return dict(zone=reply["zone"])


def step(agent: str, target: str = "", **extra: Any) -> dict:
    """使用编排接口的原生步骤结构。"""
    return dict(agent=agent, next=target, match="", contains="", review=agent != "note-input") | extra


def build(wb: WorkbenchService, sample: bool, grant: bool, review: bool,
          source: str = "", team: str = "") -> None:
    """构建可编辑的计算、校验、返工、可选复核和报告节点。"""
    kinds = [("分析要求", "note"), ("分组与独立统计", "script"), ("核对总量", "script"), ("分析报告", "note")]
    if review:
        kinds.insert(3, ("蜂巢复核", "hive"))
    ids = [wb.create_note(dict(title=t, kind=k))["note"]["meta"]["id"] for t, k in kinds]
    first, calc, verify, last = ids[0], ids[1], ids[2], ids[-1]
    wb.notes.write_tab(first, "task", "按部门汇总数量，独立核对行数、总量和各组结果。可在上下文指定部门，留空汇总全部。")
    wb.notes.write_tab(first, "context", json.dumps({"部门": team}, ensure_ascii=False))
    steps = {first: step("note-input", calc),
             calc: step("python-script", verify, file="group.py", parallel="count.py", source="data.csv"),
             verify: step("python-script", ids[3], file="check.py", match=calc, retries=1),
             last: step("note-report")}
    if review:
        steps[ids[3]] = step("hive-room", last)
    for src, dst in [*zip(ids, ids[1:]), (verify, calc)]:
        answer = wb.create_edge({"from": src, "to": dst, "canvas": True, "mode": "manual", "confirm_cycle": True})
        if not answer["ok"]:
            raise ValueError(answer["error"])
    csv = "部门,数量\n" + ("研发,120\n运营,80\n研发,145\n" if sample else "")
    for key, files in [(calc, {"group.py": GROUP, "count.py": COUNT, "data.csv": source or csv}), (verify, {"check.py": CHECK})]:
        base = wb.workspace / "Scripts" / key
        base.mkdir(parents=True, exist_ok=True)
        for name, code in files.items():
            (base / name).write_text(code, encoding="utf8", newline="\n")
        if grant:
            enable(wb, key, True)
    coords = [(55, 55), (425, 55), (425, 290), (55, 290), (55, 515)]
    nodes = {key: dict(x=x, y=y, s=1) for key, (x, y) in zip(ids, coords)}
    wb.records.write(wb.root / "flow-layout.json", dict(nodes=nodes))
    wb.records.write(wb.root / "orchestration.json", dict(entry=first, steps=steps, limit=len(ids) + 2))
    config = dict(template="analysis", inputs=[first, calc], review=ids[3] if review else "", rooms={})
    (wb.root / "studio.json").write_text(json.dumps(config), encoding="utf8")


def seed_analysis(path: Path, sample: bool, grant: bool, review: bool, *,
                  source: str = "", team: str = "") -> None:
    """使用工作台接口落盘，不依赖 JS 和屏幕交互。"""
    wb = WorkbenchService(path)
    try:
        build(wb, sample, grant, review, source, team)
    finally:
        wb.turns.shutdown()
