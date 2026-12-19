param([switch]$ChecksOnly)
$ErrorActionPreference='Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $py = '.\.venv\Scripts\python.exe'
    & $py -B scripts/github_source.py
    if ($LASTEXITCODE) { throw 'Source privacy' }
    & $py -B scripts/check-architecture.py
    if ($LASTEXITCODE) { throw 'Architecture' }
    if (Test-Path scripts/generate-client.py) {
        & $py -B scripts/generate-client.py --check
        if ($LASTEXITCODE) { throw 'Client drift' }
    }
    & .\.venv\Scripts\ruff.exe check --no-cache --select E9,F63,F7,F82 src vivian_agent native_app tests_ours tests scripts tools
    if ($LASTEXITCODE) { throw 'Ruff' }
    & $py -B -m mypy --cache-dir=nul
    if ($LASTEXITCODE) { throw 'mypy' }
    Get-ChildItem 'src/vivian_agent/ui/app' -Filter '*.js' | ForEach-Object {
        & node --check $_.FullName
        if ($LASTEXITCODE) { throw $_.Name }
    }
    if (!$ChecksOnly) { & .\scripts\test.ps1 -Coverage }
} finally { Pop-Location }
