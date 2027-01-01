@echo off
setlocal
set "project=%~f1"
cd /d "%~dp0"
if "%~1"=="" (
  ".venv\Scripts\python.exe" -I -B -X utf8 app\desktop.py
) else (
  ".venv\Scripts\python.exe" -I -B -X utf8 app\desktop.py --workspace "%project%"
)
if errorlevel 1 pause
