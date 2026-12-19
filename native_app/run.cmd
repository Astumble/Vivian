@echo off
rem M11: DEBUG ENTRY ONLY -- this console window is expected here.
rem Daily use: native_app\run-silent.vbs (pythonw.exe, no console) or the desktop shortcut.
setlocal
cd /d "%~dp0.."
set "PYTHONPATH=%CD%"
set "PYTHONUTF8=1"
set "RAVEN_DIR=%CD%\raven"
if exist ".fusion-dev\raven.txt" set /p "RAVEN_DIR=" < ".fusion-dev\raven.txt"
"%RAVEN_DIR%\.venv\Scripts\python.exe" -m native_app.launch
