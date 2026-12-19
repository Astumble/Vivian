param([string]$Out = "dist/commercial", [string]$PythonPath,
    [ValidatePattern('^[\w-]+\.exe$')][string]$InstallerName = "VivianAgent-Setup-x64.exe",
    [ValidatePattern('^[\w-]+\.zip$')][string]$PortableName,
    [switch]$TrialOnly)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    $build = Join-Path $root (".handoff-tmp/commercial/" + [guid]::NewGuid().ToString("N"))
    $python = if ($PythonPath) { (Resolve-Path -LiteralPath $PythonPath).Path } else { Join-Path $root ".venv/Scripts/python.exe" }
    $Out = [IO.Path]::GetFullPath($Out, $root)
    # Only selected UI files enter PyInstaller. Never copy local interpreter caches.
    $ui = Join-Path $build 'ui'
    $uiRoot = Join-Path $root 'src/vivian_agent/ui'
    $null = New-Item -ItemType Directory -Path $ui -Force
    Get-ChildItem -LiteralPath $uiRoot -File -Recurse -Force | ForEach-Object {
        $rel = [IO.Path]::GetRelativePath($uiRoot, $_.FullName)
        if ($rel -notmatch '(^|[\\/])__pycache__([\\/]|$)|\.py[co]$') {
            $target = Join-Path $ui $rel
            $null = New-Item -ItemType Directory -Force -Path (Split-Path -Parent $target)
            Copy-Item -LiteralPath $_.FullName -Destination $target
        }
    }
    Push-Location "$root/src"
    try {
    & $python -m PyInstaller --noconfirm --windowed --onedir --name VivianAgent --icon "$root/src/vivian_agent/ui/vivian-agent.ico" --add-data "$root/pyproject.toml;." --add-data "$root/contracts;contracts" --additional-hooks-dir "$root/scripts/pyi-hooks" --paths "$root/src" --paths "$root" --collect-data jsonschema_specifications --collect-data jsonschema --specpath $build --workpath $build --distpath $Out --add-data "$ui;vivian_agent/ui" --add-data "$root/native_app/minimal_worker.py;native_app" --exclude-module raven --exclude-module numpy --exclude-module tkinter --exclude-module matplotlib --exclude-module torch "$root/native_app/commercial.py"
    } finally { Pop-Location }
    if ($LASTEXITCODE) { throw "Desktop build failed ($LASTEXITCODE)" }
    if (Select-String -Path "$build/VivianAgent/warn-VivianAgent.txt" -Pattern "missing module named '?vivian_agent" -Quiet) {
        throw "PyInstaller did not resolve the src package"
    }
    $packageArgs = @{ Out = $Out; PythonPath = $python; InstallerName = $InstallerName }
    if ($PortableName) { $packageArgs.PortableName = $PortableName }
    if ($TrialOnly) { $packageArgs.TrialOnly = $true }
    & (Join-Path $PSScriptRoot "package-commercial.ps1") @packageArgs
} finally { Pop-Location }

