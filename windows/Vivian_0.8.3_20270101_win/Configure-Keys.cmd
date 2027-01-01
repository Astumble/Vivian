@echo off
setlocal
title Vivian 0.8.1 - API Keys
cd /d "%~dp0"
if /i "%~1"=="--console" goto :console
start "" ".venv\Scripts\pythonw.exe" -I -B -X utf8 app\key_window.py
exit /b
:console
".venv\Scripts\python.exe" -I -B -X utf8 app\vivian_settings.py
pause
