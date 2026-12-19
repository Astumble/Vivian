@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
set "PYTHONPATH=%CD%\src;%CD%"
set "PYTHONHOME="
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" goto setup
call :check
if not errorlevel 1 goto launch

:setup
set "UV=uv.exe"
if exist "%USERPROFILE%\.local\bin\uv.exe" set "UV=%USERPROFILE%\.local\bin\uv.exe"
set "UV_PROJECT_ENVIRONMENT=%CD%\.venv"
echo Preparing VivianAgent with uv...
"%UV%" sync --frozen --no-build --python 3.14 --no-python-downloads
if errorlevel 1 goto setup_failed
call :check
if errorlevel 1 goto setup_failed

:launch
set "APP_WORKSPACE=.fusion-dev\Workspace"
if not exist ".fusion-dev\workspace.txt" goto ready
set "APP_WORKSPACE="
set /p "APP_WORKSPACE=" < ".fusion-dev\workspace.txt"
if not defined APP_WORKSPACE goto missing
if exist "%APP_WORKSPACE%\.fusion-workbench\" goto ready
:missing
echo Configured workspace unavailable. Check .fusion-dev\workspace.txt.
set "RESULT=1"
goto failed
:ready
echo Starting VivianAgent. Keep this window open while using the app.
"%PY%" -B -m native_app.commercial --workspace "%APP_WORKSPACE%"
set "RESULT=%ERRORLEVEL%"
if "%RESULT%"=="0" goto done
if "%RESULT%"=="20" (
    echo This workspace is already open. Switch to the existing VivianAgent window.
) else (
    echo VivianAgent exited with code %RESULT%. See the error above.
)
goto failed

:check
"%PY%" -I -B -c "import sys, sqlite3, jsonschema, langgraph, openai; from PySide6 import QtWebEngineWidgets; sys.exit(0 if (3,14,7) <= sys.version_info < (3,15) else 1)"
exit /b %ERRORLEVEL%

:setup_failed
set "RESULT=1"
echo Setup failed. Check uv and Python 3.14.7 or later in the 3.14 series. See README.md.
:failed
echo Press any key to close this window.
pause >nul
:done
popd
exit /b %RESULT%
