"""
M11 证据探针：窗口几何、PrintWindow、交互与页签巡览、S1 首帧计时。

所属层：桌面外壳（native_app，验证专用）。
上游调用者：windows.py（schedule_note_probes）、main.py（open_probe_notes）。
下游依赖：js_console.m11_dir、print_window.capture_hwnd、PySide6。

为什么要单独成文件（阶段 1.1）：
    阶段 0 把这些逻辑塞进 windows.py / main.py，使两个文件超过 400 行（CODE-STANDARD R1）。
    拆出来后窗口代码只剩一行调用，且所有探针都由环境变量开启，正常使用不触发。
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

from PySide6.QtCore import QTimer

from native_app.js_console import m11_dir
from native_app.print_window import capture_hwnd

INTERACTION_JS = (
    "(() => JSON.stringify({"
    "readyState: document.readyState,"
    "tabs: document.querySelectorAll('#editor-tabs button').length,"
    "dataTabs: document.querySelectorAll('[data-tab]').length,"
    "switchTab: typeof window.switchTab,"
    "activeTabLabel: (document.querySelector('#editor-tabs button.on') || {}).textContent || '',"
    "chatInput: !!document.getElementById('chat-input'),"
    "editorVisible: !!document.getElementById('editor-main') && "
    "getComputedStyle(document.getElementById('editor-main')).display !== 'none',"
    "bodyClass: document.body.className"
    "}))()"
)
CLICK_TASK_JS = (
    "(() => {"
    "const tabs=[...document.querySelectorAll('#editor-tabs button')];"
    "const target=tabs.find(b => (b.textContent||'').indexOf('任务') >= 0);"
    "if (target) target.click();"
    "return JSON.stringify({clicked: !!target, count: tabs.length,"
    "onclickTypes: tabs.map(b => typeof b.onclick)});"
    "})()"
)
STATE_AFTER_CLICK_JS = (
    "(() => {"
    "const on=document.querySelector('#editor-tabs button.on');"
    "return JSON.stringify({"
    "activeText: on ? on.textContent : '',"
    "activeClass: on ? on.className : '',"
    "editorDisplay: getComputedStyle(document.getElementById('md-editor')).display,"
    "chatDisplay: getComputedStyle(document.getElementById('chat-panel')).display,"
    "editorValueLength: (document.getElementById('md-editor').value || '').length"
    "});"
    "})()"
)
TAB_KEYS = ("chat", "task", "log", "context")


def _size_pair(size: Any) -> list[int]:
    """把 QSize/QSizeF 转成 [w, h]（JSON 友好）。"""
    return [int(size.width()), int(size.height())]


def dump_geometry(window: Any, view: Any, label: str, phase: str) -> None:
    """把窗口 / WebView / 页面 contentsSize 追加到 .m11-tmp/window-geometry.jsonl。"""
    try:
        record = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "label": label,
            "phase": phase,
            "window": _size_pair(window.size()),
            "windowGeometry": [int(window.x()), int(window.y()), int(window.width()), int(window.height())],
            "view": _size_pair(view.size()),
            "viewGeometry": [int(view.x()), int(view.y()), int(view.width()), int(view.height())],
            "contentsSize": _size_pair(view.page().contentsSize()),
        }
        target = m11_dir() / "window-geometry.jsonl"
        with target.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001 - 探针失败绝不能影响窗口
        pass


def print_window(window: Any, label: str, suffix: str) -> int:
    """用 PrintWindow 抓当前合成画面，返回 PNG 字节数（0 = 失败）。"""
    try:
        target = m11_dir() / "screen" / ("print-" + label + "-" + suffix + ".png")
        ok, reason = capture_hwnd(int(window.winId()), target)
        if not ok:
            with (m11_dir() / "print-window.log").open("a", encoding="utf-8") as handle:
                handle.write(time.strftime("%Y-%m-%dT%H:%M:%S") + " " + label + " " + suffix + " " + reason + "\n")
            return 0
        return target.stat().st_size
    except Exception as error:  # noqa: BLE001 - 探针失败不影响窗口
        with (m11_dir() / "print-window.log").open("a", encoding="utf-8") as handle:
            handle.write(time.strftime("%Y-%m-%dT%H:%M:%S") + " exception " + repr(error) + "\n")
        return 0


def record_s1_ready(window: Any, view: Any, label: str, screenshot_bytes: int) -> None:
    """记录 S1 验收：从窗口对象创建到 1200ms 截图时的耗时与 contentsSize。"""
    try:
        created = float(getattr(window, "created_monotonic", time.monotonic()))
        record = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "label": label,
            "elapsed_ms": int((time.monotonic() - created) * 1000),
            "screenshot_bytes": screenshot_bytes,
            "contentsSize": _size_pair(view.page().contentsSize()),
        }
        target = m11_dir() / "s1" / "windows.jsonl"
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001 - 探针失败不影响窗口
        pass


def run_interaction_probe(view: Any, label: str) -> None:
    """M11 阶段 0.5：页面内 DOM 探针 + 点击任务页签后的状态。"""
    payload: dict[str, Any] = {"label": label, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}
    target = m11_dir() / ("interaction-probe-" + label + ".json")

    def _finish(state_result: Any) -> None:
        try:
            after = json.loads(state_result) if isinstance(state_result, str) else {"raw": str(state_result)}
        except ValueError:
            after = {"raw": str(state_result)}
        payload.update(after)
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def _after_click(click_result: Any) -> None:
        try:
            payload["click_task_tab"] = json.loads(click_result) if isinstance(click_result, str) else {}
        except ValueError:
            payload["click_task_tab"] = {"raw": str(click_result)}
        QTimer.singleShot(300, lambda: view.page().runJavaScript(STATE_AFTER_CLICK_JS, _finish))

    def _after_initial(result: Any) -> None:
        try:
            payload.update(json.loads(result) if isinstance(result, str) else {"raw": str(result)})
        except ValueError:
            payload["raw"] = str(result)
        view.page().runJavaScript(CLICK_TASK_JS, _after_click)

    try:
        view.page().runJavaScript(INTERACTION_JS, _after_initial)
    except Exception:  # noqa: BLE001 - 探针失败不影响窗口
        pass


def _tab_tour(window: Any, view: Any, label: str) -> None:
    """四页签巡览：逐个调用 window.switchTab，截图并记录 activeClass。"""
    results: list[dict[str, Any]] = []
    target = m11_dir() / ("tab-tour-" + label + ".json")

    def _save() -> None:
        target.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def _after_state(tab: str, state_result: Any) -> None:
        try:
            entry = json.loads(state_result) if isinstance(state_result, str) else {"raw": str(state_result)}
        except ValueError:
            entry = {"raw": str(state_result)}
        entry["tab"] = tab
        results.append(entry)
        QTimer.singleShot(100, lambda: _step(len(results)))

    def _after_shot(tab: str, _bytes: int) -> None:
        view.page().runJavaScript(STATE_AFTER_CLICK_JS, lambda result: _after_state(tab, result))

    def _step(index: int) -> None:
        if index >= len(TAB_KEYS):
            _save()
            return
        tab = TAB_KEYS[index]
        view.page().runJavaScript(
            "window.switchTab && window.switchTab('" + tab + "')",
            lambda _value: QTimer.singleShot(450, lambda: _after_shot(tab, print_window(window, label, "tab-" + tab))),
        )

    _step(0)


def schedule_note_probes(window: Any, view: Any, label: str) -> None:
    """按环境变量排程阶段 0/1 探针（正常使用全部关闭）。"""
    if os.environ.get("M11_GEOM_DUMP") == "1":
        QTimer.singleShot(100, lambda: dump_geometry(window, view, label, "load+100ms"))
        QTimer.singleShot(1500, lambda: dump_geometry(window, view, label, "load+1500ms"))
    if os.environ.get("M11_PRINTWINDOW") == "1":
        tokens = (os.environ.get("M11_PRINT_TIMES") or "300,1200").split(",")
        for token in tokens:
            token = token.strip()
            if not token.isdigit():
                continue
            delay = int(token)

            def _shot(value: int = delay) -> None:
                size = print_window(window, label, str(value))
                if value >= 300:
                    record_s1_ready(window, view, label, size)

            QTimer.singleShot(delay, _shot)
    if os.environ.get("M11_INTERACTION_PROBE") == "1":
        QTimer.singleShot(900, lambda: run_interaction_probe(view, label))
    if os.environ.get("M11_TAB_TOUR") == "1":
        QTimer.singleShot(900, lambda: _tab_tour(window, view, label))
    if os.environ.get("M11_CONSOLE_PROBE") == "1":
        QTimer.singleShot(
            700,
            lambda: view.page().runJavaScript("console.error('M11 console hook selftest: expected error')"),
        )
    resize_ms = os.environ.get("M11_PROBE_RESIZE_MS", "")
    if resize_ms.isdigit():
        def _resize() -> None:
            dump_geometry(window, view, label, "before-probe-resize")
            window.resize(window.width() + 80, window.height() + 40)
            QTimer.singleShot(300, lambda: dump_geometry(window, view, label, "after-probe-resize"))

        QTimer.singleShot(int(resize_ms), _resize)


def open_probe_notes(open_note: Any, notes: list[dict], origin: tuple[int, int]) -> list[str]:
    """M11 阶段 1：按 M11_PROBE_NOTE_IDS 连续打开多个笔记窗口（探针用）。"""
    raw = os.environ.get("M11_PROBE_NOTE_IDS") or os.environ.get("M11_PROBE_NOTE_ID") or ""
    ids = [item.strip() for item in raw.split(",") if item.strip()]
    if not ids:
        return []
    by_id = {str(item.get("id") or ""): item for item in notes}
    opened: list[str] = []
    x0, y0 = origin
    stagger_ms = os.environ.get("M11_PROBE_STAGGER_MS", "350")
    stagger = int(stagger_ms) if stagger_ms.isdigit() else 350
    for index, note_id in enumerate(ids[:20]):
        note = by_id.get(note_id)
        if note is None:
            continue
        QTimer.singleShot(
            400 + index * stagger,
            lambda item=note, i=index: open_note(item, x0 + i * 30, y0 + i * 30),
        )
        opened.append(note_id)
    return opened
