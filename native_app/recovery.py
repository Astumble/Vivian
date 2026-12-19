"""Give desktop users a native recovery path when the embedded renderer exits."""
import os
from pathlib import Path

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QMessageBox


def page_failed(window):
    if not os.environ.get("FUSION_DESKTOP_SESSION") or getattr(window, "recovery_pending", False):
        return
    window.recovery_pending = True
    supervised = os.environ.get("M9_QT_READY_PATH") if os.environ.get("FUSION_EXTERNAL_RECOVERY") == "1" else None
    if supervised:
        try:
            Path(supervised).with_name("qt-page-failed").touch()
        except OSError:
            pass  # The launcher also handles startup timeouts and early exits.
        QTimer.singleShot(0, window, window.close)
        return
    # Return from WebEngine's signal before opening or closing a native window.
    QTimer.singleShot(0, window, lambda: _show_recovery(window))


def page_recovered(window):
    window.recovery_pending = False
    dialog = getattr(window, "recovery_dialog", None)
    if dialog is not None:
        dialog.close()


def _show_recovery(window):
    if not window.recovery_pending or not window.isVisible():
        return
    if os.environ.get("M9_AUTO_CLOSE_MS"):
        window.close()
        return
    dialog = QMessageBox(window)
    window.recovery_dialog = dialog
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.setWindowTitle("工作台页面加载失败")
    dialog.setIcon(QMessageBox.Icon.Warning)
    dialog.setText("当前渲染器无法显示工作台。")
    retry = dialog.addButton("重新加载", QMessageBox.ButtonRole.AcceptRole)
    compat = None
    if os.environ.get("M9_QT_FALLBACK") != "1":
        dialog.setInformativeText("兼容模式使用单进程显示本机工作台，并关闭 Chromium 渲染沙箱。")
        compat = dialog.addButton("以兼容模式重启", QMessageBox.ButtonRole.ActionRole)
    exit_button = dialog.addButton("退出", QMessageBox.ButtonRole.RejectRole)
    dialog.setDefaultButton(retry)
    dialog.setEscapeButton(exit_button)

    def finish(_result):
        window.recovery_dialog = None
        if not window.recovery_pending:
            return
        window.recovery_pending = False
        button = dialog.clickedButton()
        if button is retry:
            QTimer.singleShot(0, window, window.view.reload)
        else:
            if button is compat and compat is not None:
                os.environ["FUSION_RESTART_COMPAT"] = "1"
            QTimer.singleShot(0, window, window.close)

    dialog.finished.connect(finish)
    dialog.open()
