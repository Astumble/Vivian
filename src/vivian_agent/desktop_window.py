"""
桌面外壳窗口层：Tk 控制窗口、状态刷新、按钮动作、浏览器启动。

所属层：应用层（外壳）。
上游调用者：desktop.py 的 _Desktop（多重继承组合运行时 + 窗口）。
下游依赖：tkinter / ttk / messagebox / subprocess / ctypes；self（DesktopRuntime）的日志与生命周期。

M8 实测坑（用户反馈"点打开工作台没反应"）：
  webbrowser.open() 在默认浏览器已有实例但不弹窗时只返回 True、窗口不出现。
  所以这里改成：先找已有工作台窗口并置前；再显式用 Edge/Chrome --app 专用 profile 启动；
  再退到显式 --new-window；最后才用 webbrowser.open；全部失败就把地址复制到剪贴板并在窗口里提示。
"""

from __future__ import annotations

import os
import queue
import subprocess
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any

from vivian_agent.desktop_runtime import APP_NAME, APP_VERSION, POLL_MS

BROWSER_CANDIDATES: list[tuple[Path, str]] = [
    (Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"), "edge"),
    (Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"), "edge"),
    (Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"), "chrome"),
    (Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"), "chrome"),
]

WORKBENCH_TITLE = "VivianAgent 工作台"


def _enumerate_top_windows() -> list[tuple[int, str, str]]:
    """用 Win32 EnumWindows 列出顶层窗口 (hwnd, title, class)。"""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    results: list[tuple[int, str, str]] = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd: int, _lparam: int) -> bool:
        length = user32.GetWindowTextLengthW(hwnd)
        title = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title, length + 1)
        class_name = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, class_name, 256)
        results.append((int(hwnd), title.value, class_name.value))
        return True

    user32.EnumWindows(callback_type(callback), 0)
    return results


def _focus_window(hwnd: int) -> None:
    """把窗口从最小化恢复并置前（失败也不抛）。"""
    import ctypes

    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    try:
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002)  # topmost
        user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 0x0001 | 0x0002)  # notopmost
    except Exception:  # noqa: BLE001
        pass


class DesktopWindowMixin:
    """Tk 窗口与按钮（依赖 DesktopRuntime 提供的字段与方法）。"""

    # ---------- 窗口 ----------
    def build_window(self) -> tk.Tk:
        """建 Tk 控制窗口：状态 + 按钮 + 事件日志。"""
        window = tk.Tk()
        self.window = window
        window.title(f"{APP_NAME} · {APP_VERSION}")
        window.geometry("840x560+80+60")
        window.minsize(680, 460)
        if self.topmost:
            window.attributes("-topmost", True)
        window.protocol("WM_DELETE_WINDOW", self.stop_all)

        header = ttk.Frame(window, padding=(14, 12, 14, 4))
        header.pack(fill="x")
        ttk.Label(header, text=APP_NAME, font=("Segoe UI", 16, "bold")).pack(side="left")
        ttk.Label(header, text=f"{APP_VERSION} · 双击应用 / 关窗即退出", foreground="#5c6370").pack(side="left", padx=(10, 0))

        status = ttk.LabelFrame(window, text="运行状态", padding=10)
        status.pack(fill="x", padx=12, pady=8)
        rows = [
            ("服务", "service"), ("地址", "url"), ("宿主", "host"),
            ("宿主回合", "turns"), ("数据目录", "root"), ("工作台窗口", "browser"),
        ]
        for index, (label, key) in enumerate(rows):
            ttk.Label(status, text=label + "：", foreground="#5c6370").grid(row=index, column=0, sticky="w", pady=1)
            variable = tk.StringVar(value="检测中…")
            self._status_labels[key] = variable
            ttk.Label(status, textvariable=variable).grid(row=index, column=1, sticky="w", padx=(4, 0), pady=1)
        self._status_labels["url"].set(f"http://127.0.0.1:{self.port}/")
        self._status_labels["root"].set(str(self.root))
        self._status_labels["browser"].set(getattr(self, "browser_status", "正在打开…"))

        actions = ttk.Frame(window, padding=(12, 0, 12, 6))
        actions.pack(fill="x")
        ttk.Button(actions, text="打开工作台", command=self.open_workbench).pack(side="left", padx=(0, 6))
        ttk.Button(actions, text="复制地址", command=self.copy_url).pack(side="left", padx=(0, 6))
        ttk.Button(actions, text="刷新状态", command=self.refresh_status).pack(side="left", padx=(0, 6))
        ttk.Button(actions, text="打开数据目录", command=self.open_data_dir).pack(side="left", padx=(0, 6))
        ttk.Button(actions, text="退出", command=self.stop_all).pack(side="right")

        log_frame = ttk.LabelFrame(window, text="生命周期事件（JSON 一行一个）", padding=6)
        log_frame.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        log_widget = tk.Text(log_frame, height=10, wrap="none", font=("Consolas", 9))
        scroll = ttk.Scrollbar(log_frame, orient="vertical", command=log_widget.yview)
        log_widget.configure(yscrollcommand=scroll.set)
        log_widget.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self._log_widget = log_widget
        self._drain_log_file()

        window.after(300, self.refresh_loop)
        window.after(700, self._drain_health_queue)
        if self.smoke_seconds is not None:
            window.after(int(self.smoke_seconds * 1000), self.stop_all)
        return window

    def _drain_log_file(self) -> None:
        """把启动早期写到文件的日志搬进窗口（窗口还没建好时写的事件）。"""
        try:
            text = self.log_file.read_text(encoding="utf-8")
        except OSError:
            return
        if self._log_widget is not None and text:
            self._log_widget.insert("end", text)
            self._log_widget.see("end")

    def refresh_loop(self) -> None:
        """每 2 秒后台查一次健康状态（不阻塞 UI）。"""
        if self.closing:
            return

        def worker() -> None:
            self.poll_once()
            self._health_queue.put(dict(self.last_health))

        threading.Thread(target=worker, daemon=True).start()
        if self.window is not None:
            self.window.after(POLL_MS, self.refresh_loop)
            self._drain_health_queue()

    def _drain_health_queue(self) -> None:
        """主线程消费后台健康检查结果（Tk 只能在主线程更新控件）。"""
        while True:
            try:
                self.last_health = self._health_queue.get_nowait()
            except queue.Empty:
                break
            self.render_status()

    def refresh_status(self) -> None:
        """手动刷新（按钮）。"""
        def worker() -> None:
            self.poll_once()
            self._health_queue.put(dict(self.last_health))

        threading.Thread(target=worker, daemon=True).start()

    def render_status(self) -> None:
        """把健康状态写到窗口。"""
        health = self.last_health or {}
        labels = self._status_labels
        labels["service"].set("在线 · 127.0.0.1:" + str(self.port) if health.get("service") else "离线")
        labels["host"].set(("在线 · in_flight " + str(health.get("in_flight", 0))) if health.get("host") else "离线（真实对话不可用；可用演练模式）")
        labels["turns"].set(str(health.get("turns", 0)))

    # ---------- 浏览器 ----------
    def _set_browser_status(self, text: str) -> None:
        """更新"工作台窗口"状态（可能在 Tk 主线程外调用，用 after 兜住）。"""
        self.browser_status = text
        variable = self._status_labels.get("browser") if hasattr(self, "_status_labels") else None
        if variable is None:
            return
        try:
            self.window.after(0, lambda: variable.set(text))  # type: ignore[union-attr]
        except (tk.TclError, RuntimeError):
            pass

    def _find_workbench_hwnd(self, timeout_s: float) -> int | None:
        """等一个标题含"VivianAgent 工作台"的浏览器窗口出现（Chrome_WidgetWin_*）。"""
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            for hwnd, title, class_name in _enumerate_top_windows():
                if WORKBENCH_TITLE in title and "Chrome_WidgetWin" in class_name:
                    return hwnd
            time.sleep(0.25)
        return None

    def _try_browser(self, browser: Path, mode: str, url: str) -> bool:
        """用指定浏览器以 app / new-window 模式打开并等待窗口；成功则置前。"""
        profile = self.state_dir / "browser" / f"{mode}-{browser.stem}"
        if mode.endswith("app"):
            command = [
                str(browser), f"--app={url}",
                f"--user-data-dir={profile}",
                "--no-first-run", "--no-default-browser-check",
                "--proxy-server=direct://", "--proxy-bypass-list=*",
            ]
        else:
            command = [str(browser), "--new-window", url]
        try:
            subprocess.Popen(command, cwd=str(self.state_dir), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as error:
            self.log("browser-launch-failed", browser=browser.name, mode=mode, error=f"{type(error).__name__}: {error}")
            return False
        hwnd = self._find_workbench_hwnd(9.0 if mode.endswith("app") else 6.0)
        if hwnd is None:
            self.log("browser-window-missing", browser=browser.name, mode=mode)
            return False
        _focus_window(hwnd)
        self.log("workbench-opened", url=url, browser=browser.name, mode=mode, hwnd=hwnd)
        self._set_browser_status(f"已打开（{browser.name} · {'应用窗口' if mode.endswith('app') else '新窗口'}）")
        return True

    def open_workbench(self) -> None:
        """打开/前置工作台（后台线程执行，避免卡住 Tk）。"""
        threading.Thread(target=self._open_workbench_worker, daemon=True).start()

    def _open_workbench_worker(self) -> None:
        """M8 实测顺序：已有窗口 -> Edge/Chrome app 模式 -> 新窗口 -> 默认浏览器 -> 复制地址兜底。"""
        url = f"http://127.0.0.1:{self.port}/"
        # 1) 已经有一个工作台窗口：直接置前，不重复开
        existing = self._find_workbench_hwnd(0.1)
        if existing is not None:
            _focus_window(existing)
            self.log("workbench-focused", url=url, hwnd=existing)
            self._set_browser_status("已在前台（复用已打开的窗口）")
            return
        # 2) 显式浏览器 app 模式（专用 profile，不受用户日常浏览器状态影响）
        candidates = [(path, name) for path, name in BROWSER_CANDIDATES if path.is_file()]
        for browser, name in candidates:
            if not browser.is_file():
                continue
            if self._try_browser(browser, f"{name}-app", url):
                return
        # 3) 新窗口模式（普通标签页，但一定会把窗口拉起来）
        for browser, name in candidates:
            if self._try_browser(browser, f"{name}-window", url):
                return
        # 4) 默认浏览器兜底
        try:
            opened = webbrowser.open(url)
        except Exception:  # noqa: BLE001
            opened = False
        if opened:
            hwnd = self._find_workbench_hwnd(5.0)
            if hwnd is not None:
                _focus_window(hwnd)
            self.log("workbench-opened", url=url, mode="default-browser", opened=bool(opened), hwnd=hwnd)
            self._set_browser_status("已用默认浏览器打开")
            return
        # 5) 全失败：复制地址 + 窗口提示，不再假装成功
        self.log("browser-open-failed", url=url, hint="已复制地址到剪贴板")
        self._set_browser_status("未自动打开：地址已复制，粘贴到浏览器即可")
        try:
            if self.window is not None:
                self.window.clipboard_clear()
                self.window.clipboard_append(url)
        except tk.TclError:
            pass
        try:
            if self.window is not None:
                self.window.after(0, lambda: messagebox.showinfo(APP_NAME, "浏览器未能自动打开。\n\n服务已经在跑，请手动打开：\n" + url))
        except tk.TclError:
            pass

    def copy_url(self) -> None:
        """把地址复制到剪贴板。"""
        url = f"http://127.0.0.1:{self.port}/"
        try:
            self.window.clipboard_clear()
            self.window.clipboard_append(url)
            messagebox.showinfo(APP_NAME, "已复制：" + url)
        except tk.TclError:
            pass

    def open_data_dir(self) -> None:
        """打开数据目录（.fusion-workbench 的父目录）。"""
        try:
            os.startfile(str(self.root))  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            messagebox.showinfo(APP_NAME, "数据目录：\n" + str(self.root))
