# Install only the locked offline-check dependencies. See the product README for desktop setup.
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $product = 'windows/Vivian_0.8.3_20270101_win'
    if (!(Test-Path '.venv/Scripts/python.exe')) {
        & uv venv --python 3.14.7 .venv
        if ($LASTEXITCODE) { throw 'Unable to create the check environment' }
    }
    & uv pip install --only-binary :all: --python .venv/Scripts/python.exe -r "$product/requirements/requirements.lock"
    if ($LASTEXITCODE) { throw 'Locked check dependencies failed to install' }
} finally { Pop-Location }
