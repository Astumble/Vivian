$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $product = 'windows/Vivian_0.8.3_20270101_win'
    & .\.venv\Scripts\python.exe -I -B -X utf8 scripts/check_product.py
    if ($LASTEXITCODE) { throw 'Offline product checks failed' }
    foreach ($script in 'local-memory.js', 'diagram-tabs.js', 'flow-alignment.js') {
        & node --check "$product/app/src/vivian_agent/ui/app/$script"
        if ($LASTEXITCODE) { throw "Invalid JavaScript in $script" }
    }
    if ($env:GITHUB_ACTIONS -eq 'true') {
        & "./$product/scripts/build-gui.ps1"
        if (!(Test-Path "$product/Vivian.exe")) { throw 'Missing Windows launcher' }
    }
} finally { Pop-Location }
