"""
edge_actions：连线相关的右键菜单与模式切换（M13 P0-1 的可发现入口）。

所属层：桌面外壳（native_app）。
上游调用者：connector.ConnectorHandle（连接点右键）、connector.SelectionKeys（选中线右键）。
下游依赖：PySide6 的 QMenu/QMessageBox + controller.http（PATCH /api/edges/<id>）。

为什么单独成文件：
    connections.py（390 行）与 connector.py（348 行）都卡在 400 行硬约束上；
    菜单文案/失败提示属于"可发现的 UI 入口"，单独放置还能让探针直接 build 菜单、
    触发 action 做截图，而不必去点真实鼠标（沙箱禁止 SetCursorPos）。

三种入口（PROMPT §3.1）：
    1. 连接点右键 →「连线（手动）」/「连线（自动流转：上游输出进下游）」；
    2. 布线中按 A 切换 manual/auto（预览线颜色/线型立即变化）；
    3. 选中线右键 →「设为自动流转」/「设为手动」/「删除这条线」。
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QMenu, QMessageBox

LOG = logging.getLogger("vivian_agent.edge_actions")


def build_connector_menu(parent: Any, start: Callable[[str], None]) -> QMenu:
    """连接点右键菜单：两种连线模式（start 收到 "manual"/"auto"）。"""
    menu = QMenu(parent)
    manual = menu.addAction("连线（手动）")
    manual.setToolTip("只标记关系：不参与自动流转")
    auto = menu.addAction("连线（自动流转：上游输出进下游）")
    auto.setToolTip("对话结束后把输出写进下游的 context.md")
    manual.triggered.connect(lambda: start("manual"))
    auto.triggered.connect(lambda: start("auto"))
    return menu


def build_edge_menu(parent: Any, edge: dict[str, Any], on_mode: Callable[[str], None],
                    on_delete: Callable[[], None],
                    on_layer: Callable[[str], None] | None = None) -> QMenu:
    """选中线右键菜单：自动/手动 + 显隐三态子菜单 + 删除（当前项打勾）。"""
    menu = QMenu(parent)
    current = str(edge.get("mode") or "manual")
    auto = menu.addAction("设为自动流转" + ("（当前）" if current == "auto" else ""))
    manual = menu.addAction("设为手动" + ("（当前）" if current == "manual" else ""))
    layer = str(edge.get("layer") or ("hidden" if edge.get("hidden") else "normal"))
    layer_menu = menu.addMenu("显隐")
    for value, label in (("normal", "普通（可被笔记盖住）"), ("pinned", "置顶（永远在最上）"), ("hidden", "隐藏")):
        action = layer_menu.addAction(label + ("（当前）" if layer == value else ""))
        action.setCheckable(True)
        action.setChecked(layer == value)
        if on_layer is not None:
            action.triggered.connect(lambda _checked=False, target=value: on_layer(target))
    menu.addSeparator()
    delete = menu.addAction("删除这条线")
    auto.triggered.connect(lambda: on_mode("auto"))
    manual.triggered.connect(lambda: on_mode("manual"))
    delete.triggered.connect(on_delete)
    return menu


def popup(menu: QMenu) -> None:
    """在鼠标位置弹出（阻塞式；探针只 build 不 popup）。"""
    menu.exec(QCursor.pos())


def create_failed_message(error: str) -> str:
    """把后端拒绝文案翻成用户能照做的提示（重复建边最常见的坑）。"""
    if "箭头已存在" in error:
        return "这两个笔记之间已经有箭头了。\n选中那条线 → 右键「设为自动流转」，不需要再画一条。"
    return error or "建边失败"


def warn(parent: Any, title: str, text: str) -> None:
    """模态提示（探针里用 notify=False 避开阻塞）。"""
    if os.environ.get("M13_NO_MODAL") == "1":
        LOG.warning("%s: %s", title, text.replace("\n", " "))
        return
    QMessageBox.warning(parent, title, text)


def hide_transient(controller: Any) -> None:
    """兜底隐藏预览窗与目标虚线框（P2-1：残留虚线框来自没走 _stop 的布线/隐藏路径）。"""
    preview = getattr(controller, "_preview", None)
    if preview is not None and preview.isVisible():
        preview.hide()
    highlight = getattr(controller, "_highlight", None)
    if highlight is not None and highlight.isVisible():
        highlight.set_target(None)


def set_edge_layer(controller: Any, edge_id: str, layer: str, *, notify: bool = True) -> bool:
    """PATCH /api/edges/<id> {layer}：normal/pinned/hidden（P0-A 三态）。"""
    if layer not in ("normal", "pinned", "hidden"):
        return False
    edge = controller.edge_by_id(edge_id) or {}
    before = str(edge.get("layer") or ("hidden" if edge.get("hidden") else "normal"))
    try:
        result = controller.http("PATCH", "/api/edges/" + edge_id, {"layer": layer})
    except (OSError, ValueError) as error:
        LOG.warning("edge-layer-failed id=%s %s", edge_id, error)
        if notify:
            warn(None, "切换显隐失败", str(error))
        return False
    LOG.info("edge-layer id=%s %s->%s body=%s response=%s", edge_id, before, layer,
             json.dumps({"layer": layer}), json.dumps(result, ensure_ascii=False))
    if not isinstance(result, dict) or not result.get("ok"):
        message = str((result or {}).get("error") or "切换失败") if isinstance(result, dict) else "切换失败"
        if notify:
            warn(None, "切换显隐失败", message)
        return False
    controller.refresh()
    return True


def apply_layer_key(controller: Any, key: int) -> bool:
    """选中线按 H（隐藏↔普通）/ P（置顶）/ N（普通）。"""
    edge_id = controller.selected_edge_id()
    if not edge_id:
        return False
    edge = controller.edge_by_id(edge_id) or {}
    layer = str(edge.get("layer") or ("hidden" if edge.get("hidden") else "normal"))
    if key == Qt.Key.Key_H:
        target = "normal" if layer == "hidden" else "hidden"
    elif key == Qt.Key.Key_P:
        target = "pinned"
    else:
        target = "normal"
    return set_edge_layer(controller, edge_id, target)


def set_edge_mode(controller: Any, edge_id: str, mode: str, *, notify: bool = True) -> bool:
    """PATCH /api/edges/<id> {mode}：auto=自动流转，manual=只标记关系。"""
    if mode not in ("auto", "manual"):
        return False
    edge = controller.edge_by_id(edge_id) or {}
    before = str(edge.get("mode") or "manual")
    try:
        result = controller.http("PATCH", "/api/edges/" + edge_id, {"mode": mode})
    except (OSError, ValueError) as error:  # urllib.error.URLError 是 OSError 子类
        LOG.warning("edge-mode-failed id=%s %s", edge_id, error)
        if notify:
            warn(None, "切换自动流转失败", str(error))
        return False
    LOG.info("edge-mode id=%s %s->%s body=%s response=%s", edge_id, before, mode,
             json.dumps({"mode": mode}), json.dumps(result, ensure_ascii=False))
    if not isinstance(result, dict) or not result.get("ok"):
        message = str((result or {}).get("error") or "切换失败") if isinstance(result, dict) else "切换失败"
        if notify:
            warn(None, "切换自动流转失败", create_failed_message(message))
        return False
    controller.refresh()
    return True
