"""Workspace-local declarative extensions. No import paths or executable payloads."""
import json
import re
from threading import RLock

LIVE = dict(id="live2d", name="鲸语", version="1.5.0", api=1, widgets=["live2d"])
WIDGETS = ("timer", "counter", "new-note")
RESERVED = {"鲸语", "交互", "插件", "笔记", "流程图", "版本", "技能", "进化", "计划", "探索"}


def validate(item):
    if not isinstance(item, dict) or set(item) - {"id", "name", "api", "widgets", "minutes", "accent", "version"}:
        raise ValueError("只接受插件清单字段，不能包含脚本或外部资源")
    if len(json.dumps(item, ensure_ascii=False).encode("utf8")) > 8192:
        raise ValueError("清单不能超过 8 KiB")
    if type(item.get("api")) is not int or item["api"] != 1:
        raise ValueError("仅支持插件协议 1")
    for key, pattern in (("id", "[a-z][a-z0-9-]{1,31}"), ("version", r"[0-9]{1,4}(\.[0-9]{1,4}){2}")):
        if not isinstance(item.get(key), str) or not re.fullmatch(pattern, item[key]):
            raise ValueError("插件字段无效 " + key)
    name = item.get("name")
    if not isinstance(name, str) or not re.fullmatch(r"[\w\- ]{1,16}", name) or not name.strip():
        raise ValueError("插件名请用 1 至 16 个文字、数字或连字符")
    if item["id"] == "live2d" or name.strip() in RESERVED:
        raise ValueError("内置标识或名称已保留")
    widgets = item.get("widgets", [])
    if not isinstance(widgets, list) or len(widgets) > len(WIDGETS) or any(w not in WIDGETS for w in widgets):
        raise ValueError("不支持此组件")
    if len(set(widgets)) != len(widgets) or (not widgets and "accent" not in item):
        raise ValueError("至少提供一个组件或主题，组件不能重复")
    if "minutes" in item and ("timer" not in widgets or type(item["minutes"]) is not int or not 1 <= item["minutes"] <= 180):
        raise ValueError("计时器需设为 1 到 180 分钟")
    if "accent" in item:
        color = item["accent"]
        if not isinstance(color, str) or not re.fullmatch("#[a-fA-F0-9]{6}", color):
            raise ValueError("主题色格式应为 #RRGGBB")
        r, g, b = (int(color[i:i+2], 16) for i in (1, 3, 5))
        if 299*r + 587*g + 114*b > 125000:
            raise ValueError("请选择较深的主题色，以保证白字清晰")
    return dict(item, name=name.strip(), widgets=widgets)


class Registry:
    def __init__(self, records, room):
        self.records = records
        self.path = records.root / "ui-plugins.json"
        self.room = room
        self.lock = RLock()

    def _load(self):
        try:
            data = self.records.read(self.path)
        except FileNotFoundError:
            return {"live2d": dict(LIVE, enabled=True)}
        if not isinstance(data, list) or len(data) > 33:
            raise ValueError("插件记录异常，已暂停加载")
        rows = {}
        for row in data:
            if not isinstance(row, dict) or type(row.get("enabled")) is not bool:
                raise ValueError("插件状态异常")
            item = {k: v for k, v in row.items() if k != "enabled"}
            manifest = LIVE if item == LIVE else validate(item)
            rows[manifest["id"]] = dict(manifest, enabled=row["enabled"])
        return rows

    def request(self, data, *, stage=False):
        with self.lock:
            try:
                rows = self._load()
                if stage:
                    if not rows.get("live2d", {}).get("enabled"):
                        return dict(ok=False, error="请在插件中启用鲸语")
                    return self.room.request(data)
                action = data.get("action")
                if action == "discover":
                    from native_app.page_packages import discover
                    return dict(ok=True, pages=discover(validate))
                if action != "list":
                    self._change(rows, data, action)
                    self.records.write(self.path, list(rows.values()))
                    if not rows.get("live2d", {}).get("enabled"):
                        self.room.suspend()
                return dict(ok=True, items=list(rows.values()))
            except (ValueError, OSError, RecursionError) as error:
                return dict(ok=False, error=str(error) if isinstance(error, ValueError) else "插件配置读写失败")

    def _change(self, rows, data, action):
        if action in ("restore", "install"):
            item = LIVE if action == "restore" else validate(data.get("manifest"))
            if item["id"] in rows or any(row["name"] == item["name"] for row in rows.values()):
                raise ValueError("插件已安装或名称重复")
            if action == "install" and len(rows.keys() - {"live2d"}) >= 32:
                raise ValueError("最多可安装 32 个外部插件")
            rows[item["id"]] = dict(item, enabled=True)
            return
        key = data.get("id")
        if not isinstance(key, str) or key not in rows:
            raise ValueError("未找到插件")
        if action == "remove":
            del rows[key]
        elif action in ("enable", "disable"):
            rows[key]["enabled"] = action == "enable"
        else:
            raise ValueError("未知插件操作")
