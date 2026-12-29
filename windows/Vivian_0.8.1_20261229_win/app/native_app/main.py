"""
M9 PySide6 桌面外壳入口：主工作台窗口 + 每个笔记一个独立浮空窗口 + 全局热键秒建笔记。

所属层：桌面外壳（native_app）。
上游调用者：launch.py / python -m native_app.main。
下游依赖：windows.py（Qt 窗口）、service.py（后端 18700）、hotkey.py（Ctrl+Shift+N）、QtWebEngine。

安全/参数策略：
- 默认使用 QtWebEngine 多进程 + 沙箱；
- 只有 launcher 检测到默认参数启动失败时，才设置 M9_QT_FALLBACK=1 重试一次；
  回退参数会写日志（禁止把 --no-sandbox 当默认值）。

"""

from __future__ import annotations

import json
import logging
import os
from vivian_agent import config
import sys
import threading
import time
from pathlib import Path

WORKSPACE = config.workspace()
RUNTIME = WORKSPACE / "native_app" / ".runtime"
RUNTIME.mkdir(parents=True, exist_ok=True)
LOG_PATH = RUNTIME / "pyside-shell.log"
READY_PATH = Path(os.environ.get("M9_QT_READY_PATH", str(WORKSPACE / ".m9-tmp" / "qt-shell-ready")))
# 阶段 4：两段 marker —— visible（主窗口可见，≤8s 指标）与 page_loaded（引擎真能用，判启动模式）。
PAGE_READY_PATH = READY_PATH.with_name("qt-page-ready")

if os.environ.get("M9_QT_FALLBACK") == "1":
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (
        "--no-proxy-server --no-sandbox --disable-gpu --single-process --disable-gpu-sandbox --no-zygote --disable-dev-shm-usage"
    )
    os.environ["QTWEBENGINE_DISABLE_SANDBOX"] = "1"

from PySide6.QtCore import QCoreApplication, QObject, QTimer, QUrl, Qt, Signal  # noqa: E402
from PySide6.QtGui import QCursor  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from native_app.diagnostics import capture_windows, run_js_file  # noqa: E402
from native_app.hotkey import HotkeyManager, foreground_window_title, post_thread_hotkey  # noqa: E402
from native_app.service import (  # noqa: E402
    create_note,
    delete_note,
    ensure_service,
    fetch_note,
    fetch_notes,
    service_workspace,
    stop_service,
)
from native_app.window_state import MAX_RESTORE_WINDOWS, elapsed_ms, read_open_window_ids, write_open_window_ids  # noqa: E402
from native_app.m11_probes import open_probe_notes
from native_app.recovery import page_failed, page_recovered
from native_app.windows import APP_BASE, MainWindow, NoteWindow, hotkey_window_position  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.FileHandler(LOG_PATH, encoding="utf-8"), logging.StreamHandler()],
)
LOG = logging.getLogger("pyside")


class ShellController(QObject):
    """协调主窗口、笔记浮窗、全局热键和后端服务生命周期。"""

    ready = Signal(bool, str)

    def __init__(self, app: QApplication) -> None:
        super().__init__()
        self.app = app
        self.main = MainWindow()
        self.notes: list[dict] = []
        self.note_windows: dict[str, NoteWindow] = {}
        self.service_process = None
        self.service_ready = False
        self.page_initialized = False
        self.last_hotkey_note = ""
        self.hotkey_created = 0
        self.open_window_ids: list[str] = []
        self._closing_main = False
        self.hotkey = HotkeyManager()
        self.hotkey.triggered.connect(self.hotkey_new_note)
        self.ready.connect(self._on_service_ready)

    # ---------- 启动 ----------
    def start(self) -> None:
        self.main.closed.connect(self._on_main_closed)
        self.main.show()
        self.main.view.page().titleChanged.connect(self._on_title)
        # 阶段 3：窗口内改「置顶/普通/隐藏」后，外壳每 2.5s 把 meta 同步到 OS 窗口标志。
        self.sync_timer = QTimer(self)
        self.sync_timer.timeout.connect(self._sync_note_windows)
        self.sync_timer.start(2500)
        # 阶段 4：主窗口一可见就写 ready marker（不等服务/页面）；服务探测与建窗全部并行。
        QTimer.singleShot(50, self._mark_visible)
        threading.Thread(target=self._prepare_service, daemon=True).start()

    def _mark_visible(self) -> None:
        """主窗口可见即写 visible marker（不等服务就绪/页面加载）；启动计时证据在此落日志。"""
        READY_PATH.parent.mkdir(parents=True, exist_ok=True)
        READY_PATH.write_text(json.dumps({"event": "visible", "elapsed_ms": elapsed_ms()}), encoding="utf-8")
        LOG.info("startup visible_ms=%d marker=%s", elapsed_ms(), READY_PATH)
        splash_dir = os.environ.get("M9_SPLASH_CAPTURE_DIR")
        if splash_dir:
            # 验证用：窗口刚可见时抓一张（冷启动时这里还是 loading splash，页面尚未加载）。
            QTimer.singleShot(400, lambda: capture_windows(self.main, self.note_windows, splash_dir, suffix="-splash"))

    def _prepare_service(self) -> None:
        try:
            process = None if os.environ.get("FUSION_DESKTOP_SESSION") else ensure_service(WORKSPACE, RUNTIME / "service.log")
            self.service_process = process
            LOG.info("startup service_ready_ms=%d", elapsed_ms())
            self.ready.emit(True, "")
        except Exception as error:  # noqa: BLE001 - 启动失败要在界面上说清楚
            self.ready.emit(False, str(error))

    def _on_service_ready(self, ok: bool, error: str) -> None:
        if not ok:
            LOG.error("service failed: %s", error)
            self.main.view.setHtml("<h2>内服务启动失败</h2><pre>" + error + "</pre>")
            return
        self.service_ready = True
        self.main.view.loadFinished.connect(self._on_main_loaded)
        initial = "interaction" if os.getenv("VIVIAN_LIVE2D_PREVIEW") == "1" else "flow"
        self.main.view.setUrl(QUrl(APP_BASE + "?shell=1#" + initial))

    def _on_main_loaded(self, ok: bool) -> None:
        if not ok:
            LOG.error("main page load failed")
            page_failed(self.main)
            return
        page_recovered(self.main)
        if self.page_initialized:
            return
        self.page_initialized = True
        PAGE_READY_PATH.parent.mkdir(parents=True, exist_ok=True)
        PAGE_READY_PATH.write_text(json.dumps({"event": "page_loaded", "elapsed_ms": elapsed_ms()}), encoding="utf-8")
        self.notes = [note for note in fetch_notes() if not note.get("hidden")]
        LOG.info("notes=%d startup page_loaded_ms=%d", len(self.notes), elapsed_ms())
        restored = self._restore_windows()
        LOG.info("window-restore opened=%d ids=%s", len(restored), restored)
        if not os.getenv("VIVIAN_FLOW_WINDOW"):
            self._start_hotkey()
        open_probe_notes(self._open_note, self.notes, (self.main.x() + 120, self.main.y() + 120))
        if os.environ.get("M9_HOTKEY_SELFTEST") == "1":
            QTimer.singleShot(3000, self._hotkey_selftest)
        auto_close = os.environ.get("M9_AUTO_CLOSE_MS")
        if auto_close:
            QTimer.singleShot(int(auto_close), self.main.close)
        capture_dir = os.environ.get("M9_CAPTURE_DIR")
        capture_times = os.environ.get("M9_CAPTURE_TIMES")
        if capture_dir and capture_times:
            # 验证用：一次启动抓多张（配合 M9_JS_AFTER_LOAD 切场景），文件名带延时后缀。
            for token in capture_times.split(","):
                token = token.strip()
                if not token.isdigit():
                    continue
                delay = int(token)
                QTimer.singleShot(delay, lambda value=delay: capture_windows(self.main, self.note_windows, capture_dir, suffix="-" + str(value)))
        elif capture_dir:
            QTimer.singleShot(8000, lambda: capture_windows(self.main, self.note_windows, capture_dir))
        js_after_load = os.environ.get("M9_JS_AFTER_LOAD")
        if js_after_load:
            # 验证用：页面加载后注入一段 JS（切树/开预览/选笔记），配合多时点截图取证。
            QTimer.singleShot(1200, lambda: run_js_file(self.main.view, js_after_load))

    def _restore_windows(self) -> list[str]:
        """C1：只恢复上次打开的窗口集合（默认最多 6 个）；不自动打开全部笔记。"""
        override = os.environ.get("M9_MAX_NOTE_WINDOWS")
        limit = MAX_RESTORE_WINDOWS
        if override not in (None, ""):
            try:
                limit = int(override)
            except ValueError:
                limit = MAX_RESTORE_WINDOWS
        visible = {str(item.get("id") or ""): item for item in self.notes}
        opened: list[str] = []
        for note_id in read_open_window_ids():
            if len(opened) >= limit:
                break
            note = visible.get(note_id)
            if note is None:
                continue
            index = len(opened)
            # 单次批量排程（200ms 间隔），不再用旧版 550ms×N 的排队尾延迟。
            QTimer.singleShot(
                300 + index * 200,
                lambda item=note, i=index: self._open_note(
                    item, self.main.x() + 90 + (i % 3) * 40, self.main.y() + 110 + (i % 3) * 40
                ),
            )
            opened.append(note_id)
        return opened

    def _remember_open_window(self, note_id: str) -> None:
        """记录已打开的窗口 id（C1 持久化）。"""
        if note_id and note_id not in self.open_window_ids:
            self.open_window_ids.append(note_id)
            write_open_window_ids(self.open_window_ids)

    def _forget_open_window(self, note_id: str) -> None:
        """用户关掉一个窗口 → 从恢复集合里移除。"""
        if note_id in self.open_window_ids:
            self.open_window_ids.remove(note_id)
            write_open_window_ids(self.open_window_ids)

    def _start_hotkey(self) -> None:
        """注册全局热键并把结果说出来（成功/回退/失败都要在界面和日志里可见）。"""
        status = self.hotkey.start()
        LOG.info("hotkey-status %s", json.dumps(status, ensure_ascii=False))
        from native_app.hotkey_notice import announce
        announce(self, status)

    # ---------- 热键：建笔记 + 开窗 + 直接对话 ----------
    def hotkey_new_note(self) -> None:
        """全局热键动作：建一篇真实笔记、开浮窗停在对话页签、主窗口同步刷新。"""
        if not self.service_ready:
            LOG.warning("hotkey ignored: service not ready")
            self.notify("内服务还没就绪，稍后再按一次热键", "error")
            return
        note = create_note()
        if note is None:
            LOG.error("hotkey: create note failed")
            self.notify("新建笔记失败：18700 服务没有返回 ok（看 native_app/.runtime/service.log）", "error", 8000)
            return
        meta = note.get("meta") or {}
        note_id = str(meta.get("id") or "")
        if not note_id:
            LOG.error("hotkey: created note has no id")
            self.notify("新建笔记失败：服务返回的笔记没有 id", "error", 8000)
            return
        # 验收证据：记下"按热键时前台是哪个应用"（真实按键验收时用，平时只是日志）。
        LOG.info("hotkey-foreground title=%s", foreground_window_title())
        self.notes = [item for item in self.notes if item.get("id") != note_id] + [meta]
        cursor = QCursor.pos()
        screen = self.app.primaryScreen().availableGeometry()
        x, y = hotkey_window_position(
            (cursor.x(), cursor.y()),
            (screen.x(), screen.y(), screen.width(), screen.height()),
            index=self.hotkey_created,
        )
        self.hotkey_created += 1
        window = self._open_note(meta, x, y, focus_chat=True)
        window.showNormal()
        window.raise_()
        window.activateWindow()
        self.last_hotkey_note = note_id
        # 主窗口是同一份磁盘数据的另一个视图：让它切到"笔记"并选中新笔记、刷新树。
        self._run_js("window.__VA && window.__VA.openNote(" + json.dumps(note_id) + ")")
        self._run_js("window.__VA && window.__VA.refresh()")
        LOG.info("hotkey-note %s title=%s at=%d,%d", note_id, meta.get("title"), x, y)
        # 真实验收用：按下热键后延时抓一次图（包含刚弹出来的笔记浮窗）。
        hotkey_capture = os.environ.get("M9_CAPTURE_ON_HOTKEY_DIR")
        if hotkey_capture:
            QTimer.singleShot(2500, lambda: capture_windows(self.main, self.note_windows, hotkey_capture))

    def _run_js(self, script: str) -> None:
        """在主窗口页面里执行一小段 JS（只用我们自己挂的 window.__VA 桥）。"""
        try:
            self.main.view.page().runJavaScript(script)
        except Exception as error:  # noqa: BLE001 - 界面桥失败不影响建笔记
            LOG.warning("runJavaScript failed: %s", error)

    def notify(self, message: str, kind: str = "info", ms: int = 5000) -> None:
        """在主窗口右下角弹一条 toast（复用页面已有的 toast()，不另造 UI）。"""
        self._run_js(
            "window.__VA && window.__VA.toast(" + json.dumps(message, ensure_ascii=False) + ","
            + json.dumps(kind) + "," + str(int(ms)) + ")"
        )

    # ---------- 测试用：热键链路自检 ----------
    def _hotkey_selftest(self) -> None:
        """仅自检用：投递一条 WM_HOTKEY，验证"注册→消息泵→过滤器→建笔记+开窗"整条链。"""
        status = self.hotkey.status
        before = len(self.note_windows)
        posted = post_thread_hotkey(self.hotkey.hotkey_id)
        LOG.info("hotkey-selftest posted=%s status=%s", posted, json.dumps(status, ensure_ascii=False))
        QTimer.singleShot(1800, lambda: self._hotkey_selftest_report(status, before, posted))

    def _hotkey_selftest_report(self, status: dict, before: int, posted: bool) -> None:
        """把自检结果落成 JSON 证据文件（不冒充真实按键：字段 posted_wm_hotkey 明确写清机制）。"""
        note_id = self.last_hotkey_note
        # 不猜笔记落在哪个工作区（18700 可能是打包副本）：用 API 读回来证明服务端真的落盘。
        read_back = fetch_note(note_id) if note_id else None
        report = {
            "registered": bool(status.get("ok")),
            "backend": status.get("backend"),
            "active_spec": status.get("spec"),
            "requested_spec": status.get("requested"),
            "fallback": bool(status.get("fallback")),
            "reason": status.get("reason", ""),
            "posted_wm_hotkey": posted,
            "note_id": note_id,
            "note_read_back_ok": bool(read_back),
            "note_title": str((read_back or {}).get("meta", {}).get("title") or ""),
            "service_workspace": service_workspace(),
            "windows_before": before,
            "windows_after": len(self.note_windows),
            "hotkey_window_opened": bool(note_id and note_id in self.note_windows),
            "cleanup_on_exit": bool(os.environ.get("M9_HOTKEY_SELFTEST") == "1" and note_id),
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        target = WORKSPACE / ".m9-tmp" / "hotkey-selftest.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        LOG.info("hotkey-selftest-report %s", json.dumps(report, ensure_ascii=False))

    def _open_note(self, note: dict, x: int, y: int, *, focus_chat: bool = False) -> NoteWindow:
        note_id = str(note.get("id") or "")
        if note_id in self.note_windows:
            return self.note_windows[note_id]
        window = NoteWindow(note, x, y, focus_chat=focus_chat)
        window.closed.connect(self._on_note_closed)
        self.note_windows[note_id] = window
        window.show()
        self._remember_open_window(note_id)
        LOG.info("note-window %s title=%s alwaysOnTop=%s focus_chat=%s", note_id, note.get("title"), bool(note.get("pinned")), focus_chat)
        return window

    def _on_note_closed(self, note_id: str) -> None:
        """关闭浮窗只关窗口，不删笔记；主窗口仍保留它。"""
        self.note_windows.pop(note_id, None)
        # 关主窗口时的批量关闭不算"用户关掉窗口"，否则会把 C1 的恢复集合清空。
        if not self._closing_main:
            self._forget_open_window(note_id)
        LOG.info("note-window-closed %s remaining=%d", note_id, len(self.note_windows))

    def _on_title(self, title: str) -> None:
        if not title.startswith("VA:"):
            return
        note_id = title[3:]
        existing = self.note_windows.get(note_id)
        if existing is None:
            note = next((item for item in self.notes if item.get("id") == note_id), None)
            if note is None:
                self.notes = [item for item in fetch_notes() if not item.get("hidden")]
                note = next((item for item in self.notes if item.get("id") == note_id), None)
            if note is None:
                return
            existing = self._open_note(note, self.main.x() + 90, self.main.y() + 110)
        existing.showNormal()
        existing.raise_()
        existing.activateWindow()

    def _sync_note_windows(self) -> None:
        from native_app.window_sync import sync_notes
        sync_notes(self)

    def _on_main_closed(self) -> None:
        """关主窗口：注销热键、保存窗口集合、关闭全部浮窗并退出进程。"""
        self._closing_main = True
        if self.page_initialized:
            write_open_window_ids(self.open_window_ids)
        self.hotkey.stop()
        # 自检建的测试笔记在退出时删掉：验证要真实，但不能把测试数据留在用户工作区。
        if os.environ.get("M9_HOTKEY_SELFTEST") == "1" and self.last_hotkey_note:
            cleaned = delete_note(self.last_hotkey_note)
            LOG.info("hotkey-selftest-cleanup %s note=%s", cleaned, self.last_hotkey_note)
        for window in list(self.note_windows.values()):
            window.close()
        self.note_windows.clear()
        stop_service(self.service_process)
        LOG.info("main-closed")
        self.app.quit()


def main(companion=None) -> int:
    """应用入口。"""
    PAGE_READY_PATH.unlink(missing_ok=True)
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv)
    if companion is not None:
        from native_app.pet_window import attach
        attach(app, companion)
    controller = ShellController(app)
    controller.start()
    app.aboutToQuit.connect(lambda: stop_service(controller.service_process))
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
