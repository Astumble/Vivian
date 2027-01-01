"""Describe only the shortcut actually owned by this workbench."""
import json


def describe(status):
    if not status.get("ok"):
        return "全局快捷键暂不可用。在工作台点击「新建」创建笔记，Ctrl+N 默认新建聊天。"
    spec = status["spec"].title()
    if status.get("fallback"):
        return f"首选快捷键已被占用。本窗口使用 {spec} 全局新建浮窗笔记。"
    return f"按 {spec} 可随时新建浮窗笔记。"


def announce(controller, status):
    message = describe(status)
    controller.notify(message, "info", 7000 if status.get("fallback") or not status["ok"] else 4000)
    title = json.dumps("新建节点（Ctrl+Shift+J）  " + message, ensure_ascii=False)
    controller._run_js(
        "document.querySelectorAll('#btn-new,#btn-new-rail').forEach(b => b.title = " + title + ");"
    )
