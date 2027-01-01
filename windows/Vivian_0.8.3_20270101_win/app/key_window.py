"""Native entry for a DeepSeek key. No secret goes through the command line or WebEngine."""
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QThread
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout,
)

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from vivian_settings import FILE, key_issue, key_valid, load, normalize_key, save, verify_access  # noqa: E402


class Verify(QThread):
    def __init__(self, key, parent):
        super().__init__(parent)
        self.key = key
        self.result = False, "验证未完成。"

    def run(self):
        try:
            self.result = verify_access(self.key)
        except Exception:
            self.result = False, "连接失败，请稍后再试。"
        finally:
            self.key = None


class KeyWindow(QDialog):
    def __init__(self, path=FILE):
        super().__init__()
        self.path, self.worker = path, None
        self.setWindowTitle("Vivian 0.8.3 · DeepSeek 密钥设置")
        self.setWindowIcon(QIcon(str(ROOT / "src/vivian_agent/ui/vivian-agent.ico")))
        self.setMinimumWidth(520)
        self.setStyleSheet("""
            QDialog {background:#f8f8fe; color:#333451}
            QWidget {font: 10pt 'Microsoft YaHei UI'; color:#333451}
            QLabel#title {font-size:15pt; font-weight:bold}
            QLabel#help {color:#636481}
            QPushButton, QLineEdit {padding:8px 12px; border-radius:7px; border:1px solid #c1c3db; background:white}
            QLineEdit:focus {border-color:#565aa4}
            QPushButton:hover {background:#e8e9fb}
            QPushButton#verify {border:1px solid #565aa4; background:#565aa4; color:white}
            QPushButton#verify:hover {background:#474b8c}
            QPushButton:disabled, QPushButton#verify:disabled {background:#e9edf4; border-color:#e9edf4; color:#727d92}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(12)
        title = QLabel("设置 DeepSeek API Key")
        title.setObjectName("title")
        layout.addWidget(title)
        layout.addWidget(QLabel("复制完整密钥，点「粘贴」或在输入框中按 Ctrl+V。"))
        row = QHBoxLayout()
        self.field = QLineEdit()
        self.field.setAccessibleName("DeepSeek API Key")
        self.field.setEchoMode(QLineEdit.EchoMode.Password)
        self.field.setInputMethodHints(Qt.InputMethodHint.ImhHiddenText | Qt.InputMethodHint.ImhNoPredictiveText)
        self.field.setPlaceholderText("粘贴完整的 API Key")
        self.paste = QPushButton("粘贴")
        self.paste.clicked.connect(self.paste_key)
        row.addWidget(self.field, 1)
        row.addWidget(self.paste)
        layout.addLayout(row)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(45)
        self.status.setAccessibleName("密钥状态")
        layout.addWidget(self.status)
        help_text = QLabel("仅保存会使用当前 Windows 账户加密。验证只向 api.deepseek.com 查询模型列表，不发送聊天记录。BGE 在本机运行，无需额外密钥。")
        help_text.setWordWrap(True)
        help_text.setObjectName("help")
        layout.addWidget(help_text)
        buttons = QHBoxLayout()
        self.done_button = QPushButton("关闭")
        self.done_button.clicked.connect(self.reject)
        self.local = QPushButton("仅保存")
        self.local.clicked.connect(lambda: self.store())
        self.verify = QPushButton("验证并保存")
        self.verify.setObjectName("verify")
        self.verify.clicked.connect(self.check)
        for btn in (self.paste, self.done_button, self.local, self.verify):
            btn.setAutoDefault(False)
        buttons.addWidget(self.done_button)
        buttons.addStretch()
        buttons.addWidget(self.local)
        buttons.addWidget(self.verify)
        layout.addLayout(buttons)
        self.field.textChanged.connect(self.changed)
        self.field.returnPressed.connect(self.store)
        self.changed()
        try:
            current = load(path).get("chat")
            if current:
                self.status.setText("已有本机密钥。可在此替换。" if key_valid(current)
                                    else "原密钥格式异常，请重新粘贴完整密钥。")
        except (OSError, ValueError, AttributeError):
            self.status.setText("当前 Windows 账户无法读取原配置。保存会替换原设置。")
        self.field.setFocus()

    def paste_key(self):
        self.field.setFocus()
        self.field.selectAll()
        self.field.paste()
        if not self.field.text():
            self.status.setText("未粘贴到文字。请先复制完整密钥，再点「粘贴」。")

    def changed(self):
        key = normalize_key(self.field.text())
        entered = bool(self.field.text())
        self.local.setEnabled(entered)
        self.verify.setEnabled(entered)
        self.done_button.setText("关闭")
        note = key_issue(key) or "尚未保存。点「验证并保存」，或按回车仅保存到本机。"
        self.status.setText(f"已输入 {len(key)} 个字符。{note}")

    def check(self):
        if self.worker or not self.verify.isEnabled():
            return
        key = normalize_key(self.field.text())
        if not key_valid(key):
            self.status.setText(key_issue(key) + "未发送，原设置未改动。")
            return
        self.worker = Verify(key, self)
        for widget in (self.field, self.paste, self.verify, self.local, self.done_button):
            widget.setEnabled(False)
        self.status.setText("正在查询 DeepSeek 模型列表…")
        self.worker.finished.connect(self.checked)
        self.worker.start()

    def checked(self):
        ok, message = self.worker.result
        self.worker.deleteLater()
        self.worker = None
        for widget in (self.field, self.paste, self.done_button):
            widget.setEnabled(True)
        self.changed()
        if ok:
            self.store("验证通过，")
        else:
            self.status.setText(message + "原配置未改动。")
            self.field.setFocus()
            self.field.selectAll()

    def store(self, prefix=""):
        key = normalize_key(self.field.text())
        if self.worker:
            return
        if not key_valid(key):
            self.status.setText(key_issue(key) + "原设置未改动。")
            return
        try:
            save({"chat": key}, self.path)
            if load(self.path).get("chat") != key:
                raise ValueError
        except (OSError, ValueError, AttributeError):
            self.status.setText("保存或回读失败，请检查当前 Windows 账户和 .venv 目录。")
            return
        self.field.clear()
        self.status.setText(prefix + "密钥已保存。下次发送时生效，不会自动重发。")
        self.done_button.setText("完成")
        self.done_button.setFocus()

    def reject(self):
        if self.worker:
            return
        if self.field.text():
            confirm = QMessageBox(self)
            confirm.setWindowTitle("密钥尚未保存")
            confirm.setText("关闭后将丢失本次粘贴的内容。")
            back = confirm.addButton("返回继续", QMessageBox.ButtonRole.RejectRole)
            discard = confirm.addButton("放弃输入", QMessageBox.ButtonRole.DestructiveRole)
            confirm.setDefaultButton(back)
            confirm.exec()
            if confirm.clickedButton() is not discard:
                return
        self.field.clear()
        super().reject()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = KeyWindow()
    window.show()
    window.raise_()
    window.activateWindow()
    sys.exit(app.exec())
