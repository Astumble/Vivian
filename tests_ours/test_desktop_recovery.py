"""Exercise renderer failure recovery while the Qt event loop keeps running."""
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from native_app.recovery import page_failed, page_recovered


@pytest.fixture
def failed_window(monkeypatch):
    monkeypatch.setenv("FUSION_DESKTOP_SESSION", "test-recovery")
    monkeypatch.delenv("M9_AUTO_CLOSE_MS", raising=False)
    monkeypatch.delenv("M9_QT_FALLBACK", raising=False)
    monkeypatch.delenv("FUSION_RESTART_COMPAT", raising=False)
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    window = QWidget()
    reloads = []
    window.view = SimpleNamespace(reload=lambda: reloads.append(True))
    window.show()
    app.processEvents()
    yield app, window, reloads
    page_recovered(window)
    window.close()
    app.processEvents()


def test_failure_defers_and_deduplicates_dialog_then_reloads(failed_window):
    app, window, reloads = failed_window
    page_failed(window)
    assert not window.findChildren(QMessageBox)
    page_failed(window)
    app.processEvents()
    dialog, = window.findChildren(QMessageBox)
    assert dialog.isVisible()
    dialog.defaultButton().click()
    app.processEvents()
    assert reloads == [True]
    assert window.isVisible()
    assert not window.recovery_pending


def test_failure_restarts_in_compatibility_mode_only_on_request(failed_window):
    import os

    app, window, reloads = failed_window
    page_failed(window)
    app.processEvents()
    dialog = window.recovery_dialog
    assert "FUSION_RESTART_COMPAT" not in os.environ
    next(button for button in dialog.buttons() if button.text() == "以兼容模式重启").click()
    app.processEvents()
    assert os.environ["FUSION_RESTART_COMPAT"] == "1"
    assert not reloads
    assert not window.isVisible()


def test_success_dismisses_recovery_without_closing_the_workbench(failed_window):
    app, window, _ = failed_window
    page_failed(window)
    app.processEvents()
    page_recovered(window)
    app.processEvents()
    assert window.isVisible()
    assert window.recovery_dialog is None


def test_supervised_failure_signals_launcher_without_opening_qt_dialog(failed_window, monkeypatch, tmp_path):
    app, window, _ = failed_window
    monkeypatch.setenv("FUSION_EXTERNAL_RECOVERY", "1")
    monkeypatch.setenv("M9_QT_READY_PATH", str(tmp_path / "qt-shell-ready"))
    page_failed(window)
    assert (tmp_path / "qt-page-failed").exists()
    assert not window.findChildren(QMessageBox)
    app.processEvents()
    assert not window.isVisible()
