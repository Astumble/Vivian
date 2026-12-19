$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
$oldEnvironment = $env:UV_PROJECT_ENVIRONMENT
try {
    if (!(Get-Command uv -ErrorAction SilentlyContinue)) { throw 'Install uv first.' }
    $env:UV_PROJECT_ENVIRONMENT = Join-Path $PWD '.venv'
    & uv sync --frozen --no-build --python 3.14 --no-python-downloads
    if ($LASTEXITCODE) { throw 'Locked wheel installation failed' }
    & .\.venv\Scripts\python.exe -B -c "from PySide6 import QtWebEngineWidgets; import sqlite3, pytest, openai; print('SQLite', sqlite3.sqlite_version)"
    if ($LASTEXITCODE) { throw 'Environment check failed' }
} finally { $env:UV_PROJECT_ENVIRONMENT = $oldEnvironment; Pop-Location }
