@echo off
rem One-time installer: run outside the sandbox (double-click).
rem Creates/updates the desktop shortcut to native_app\run-silent.vbs.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install_desktop_shortcut.ps1"
pause
