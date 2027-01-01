@echo off
setlocal
pushd "%~dp0..\.."
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Vivian Python runtime not found.
  pause
  popd
  exit /b 1
)
"%PY%" -I -B -X utf8 "qa\M01\vector_lab\run.py" --specialists
if errorlevel 1 pause
popd
endlocal
