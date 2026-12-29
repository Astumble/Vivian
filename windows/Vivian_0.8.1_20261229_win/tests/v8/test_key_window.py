"""Use the offscreen platform's private clipboard, never the user's Windows clipboard."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_windows_key_window_pastes_and_saves_hidden_value(tmp_path):
    result = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", __file__, str(tmp_path)],
                            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
                            cwd=ROOT, capture_output=True, timeout=25)
    assert result.returncode == 0, result.stderr.decode("utf8", "replace")[-600:]
    assert b"sk-" not in result.stdout + result.stderr


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "app"))
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLineEdit
    from key_window import KeyWindow
    from vivian_settings import load
    app = QApplication([])
    assert app.platformName() == "offscreen"
    path = Path(sys.argv[1]) / "temp.dpapi"
    window = KeyWindow(path)
    window.show()
    app.processEvents()
    field = window.findChild(QLineEdit)
    assert field.echoMode() == QLineEdit.EchoMode.Password
    assert not window.local.isEnabled()
    app.clipboard().setText("short")
    window.paste.click()
    assert field.text() == "short" and window.local.isEnabled() and window.verify.isEnabled()
    window.local.click()
    assert "过短" in window.status.text() and not path.exists()
    secret = "sk-" + "mock-secret-01-" * 3 + "end"
    app.clipboard().setText(secret)
    window.paste.click()
    assert field.text() == secret and secret not in field.displayText()
    assert str(len(secret)) in window.status.text() and secret not in window.status.text()
    field.clear()
    QTest.keyClick(field, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert field.text() == secret and window.local.isEnabled() and window.verify.isEnabled()
    window.local.click()
    assert load(path) == {"chat": secret} and not field.text()
    assert "已保存" in window.status.text() and secret not in window.status.text()
    QTest.keyClick(field, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert "尚未保存" in window.status.text()
    QTest.keyClick(field, Qt.Key.Key_Return)
    assert not field.text() and "已保存" in window.status.text()
    for value in ("00000000-1111-2222-3333-444444444444", "sk-" + "a" * 32 + "\n",
                  "\ufeff" + secret, "Bearer " + secret, 'DEEPSEEK_API_KEY="' + secret + '"'):
        app.clipboard().setText(value)
        window.paste.click()
        assert window.local.isEnabled() and window.verify.isEnabled()
        window.local.click()
        expected = value if value.startswith("0000") else (value.strip() if value.startswith("sk-") else secret)
        assert load(path)["chat"] == expected and not field.text()
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QMessageBox
    from unittest.mock import patch
    import httpx

    # Simulate a user returning from the unsaved-close warning.
    field.setText(secret)

    def keep_editing():
        message = QApplication.activeModalWidget()
        assert isinstance(message, QMessageBox)
        message.defaultButton().click()

    QTimer.singleShot(0, keep_editing)
    window.close()
    assert window.isVisible() and field.text() == secret

    # Exercise the real Qt worker against the HTTP boundary, without using the network.
    old = path.read_bytes()
    for code in (401, 200):
        def provider(request):
            assert request.method == "GET" and str(request.url) == "https://api.deepseek.com/models"
            return httpx.Response(code, json={"data": [{"id": "deepseek-flash"}], "message": secret})

        client = httpx.Client(transport=httpx.MockTransport(provider), trust_env=False)
        with patch("httpx.Client", return_value=client):
            window.verify.click()
            for _ in range(300):
                if window.worker is None:
                    break
                QTest.qWait(10)
            assert window.worker is None and client.is_closed
        assert secret not in window.status.text()
        if code == 401:
            assert path.read_bytes() == old and "认证失败" in window.status.text()
            assert field.text() == secret and window.verify.isEnabled()
        else:
            assert not field.text() and "验证通过" in window.status.text()
            assert load(path)["chat"] == secret and path.read_bytes() != old
    window.close()
