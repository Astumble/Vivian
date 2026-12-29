@echo off
setlocal
pushd "%~dp0..\.."
".venv\Scripts\python.exe" -I -B -X utf8 "qa\interaction\verify.py" %*
set "result=%ERRORLEVEL%"
popd
echo.
echo Vivian verification exit code %result%
if "%~1"=="" pause
exit /b %result%
