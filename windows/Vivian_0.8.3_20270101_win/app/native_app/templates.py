"""桌面新图向导。只初始化空白新目录，节点与房间沿用工作台服务，不启动席位。"""
import json
from pathlib import Path

from vivian_agent.hive.service import Hive
from vivian_agent.workbench.api import WorkbenchService

TEMPLATES = {
    "code": ("软件开发", "需求与验收", "源文件", "审查补丁", "交付补丁与检查报告"),
    "wiki": ("知识管理", "来源笔记", "补充资料", "核对来源", "交付 Markdown 与索引"),
    "files": ("文件整理", "整理范围", "待整理文件", "核对清单", "交付清单与回滚记录"),
}
SAMPLES = {
    "code": {"main.py": "def greet(name):\n    return 'Hello'\n"},
    "files": {"会议记录.md": "# 样例会议\n", "清单.csv": "名称,数量\n笔记,2\n", "demo.py": "x = 1\n"},
}


def seed(path: Path, template: str, sample: bool) -> None:
    """任务、讨论和复核共用一个未接入的房间，关系边不触发外部请求。"""
    label, first, second, review, end = TEMPLATES[template]
    wb = WorkbenchService(path)
    try:
        ids = []
        kinds = ["note", "note" if template == "wiki" else "script", "hive", "tasks"]
        for title, kind in zip([first, second, review, end], kinds, strict=True):
            result = wb.create_note(dict(title=title, kind=kind))
            if not result["ok"]:
                raise ValueError(result["error"])
            ids.append(result["note"]["meta"]["id"])
        a, b, h, t = ids
        for src, dst in [(a, h), (b, h), (h, t)]:
            result = wb.create_edge({"from": src, "to": dst, "canvas": True, "mode": "manual"})
            if not result["ok"]:
                raise ValueError(result["error"])
        positions = [(44, 55), (44, 230), (370, 142), (688, 142)]
        nodes = {key: dict(x=x, y=y, s=1) for key, (x, y) in zip(ids, positions, strict=True)}
        # 不预设固定屏幕坐标，首次打开时画布按实际窗口大小居中。
        wb.records.write(wb.root / "flow-layout.json", dict(nodes=nodes))
        members = [dict(name=name, profile=name, provider="unbound") for name in ("执行", "复核")]
        rid = Hive(wb.root).create("template", goal=label + " · " + review, members=members)["id"]
        config = dict(template=template, inputs=[a, b], review=h, rooms={h: rid, t: rid})
        (wb.root / "studio.json").write_text(json.dumps(config), encoding="utf8")
        if template != "wiki":
            base = path / "Scripts" / b
            base.mkdir(parents=True)
            if sample:
                for name, body in SAMPLES[template].items():
                    (base / name).write_text(body, encoding="utf8")
        elif sample:
            wb.notes.write_tab(a, "task", "示例笔记 · 阅读后，用自己的话写下关键观点。")
            wb.notes.write_tab(b, "task", "示例笔记 · 记录材料出处和日期，方便回查。")
    finally:
        wb.turns.shutdown()
