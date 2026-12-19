param([string]$Out = "dist/commercial", [string]$PythonPath,
    [ValidatePattern('^[\w-]+\.exe$')][string]$InstallerName = "VivianAgent-Setup-x64.exe",
    [ValidatePattern('^[\w-]+\.zip$')][string]$PortableName,
    [switch]$TrialOnly,
    [switch]$UsePreparedTrial)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$compiler = "$env:WINDIR/Microsoft.NET/Framework64/v4.0.30319/csc.exe"
$app = (Resolve-Path -LiteralPath "$Out/VivianAgent").Path
if ($UsePreparedTrial) {
    foreach ($file in 'VivianAgent.exe','VivianAgent Launcher.exe','ProjectUI/index.html','ThirdPartyNotices/inventory.json') {
        if (!(Test-Path -LiteralPath (Join-Path $app $file) -PathType Leaf)) {
            throw "The prepared trial is missing $file"
        }
    }
} else {
    $manuals = @('UI操作与快捷键.md', 'Agent使用说明.md')
    $release = Split-Path -Leaf (Split-Path -Parent $app)
    $versioned = $release -match '^VivianAgent-(.+)_(\d{4}-\d{2}-\d{2})$'
    if ($versioned) { $stamp = "适用版本 $($Matches[1]) · $($Matches[2])" }
    foreach ($name in $manuals) {
        $source = Join-Path $root "docs/handoff/$name"
        if ($versioned -and !(Get-Content -LiteralPath $source -Raw -Encoding utf8).Contains($stamp)) {
            throw "请先更新 $name 并核对 $stamp"
        }
        Copy-Item -LiteralPath $source -Destination (Join-Path $app $name)
    }
    & (Join-Path $PSScriptRoot 'build-project-library.ps1') -ApplicationDirectory $app
    if (!$PythonPath) { $PythonPath = Join-Path $root ".venv/Scripts/python.exe" }
    & $PythonPath (Join-Path $PSScriptRoot "desktop-notices.py") "$app/ThirdPartyNotices"
    if ($LASTEXITCODE) { throw "Dependency inventory failed" }
}
$startScript = @(
    '@echo off'
    '"%~dp0VivianAgent Launcher.exe" --project-home "%~dp0Workspace" %*'
)
if ($TrialOnly) {
    $entry = Join-Path (Split-Path -Parent $app) 'start-vivian-agent.cmd'
    $startScript.Replace('%~dp0VivianAgent Launcher.exe', '%~dp0VivianAgent\VivianAgent Launcher.exe') |
        Set-Content -LiteralPath $entry -Encoding ascii
    $trialRoot = Split-Path -Parent $app
    @('@echo off', '"%~dp0VivianAgent\VivianAgent Launcher.exe" --workspace "%~dp0Workspace" %*') |
        Set-Content -LiteralPath (Join-Path $trialRoot 'Start Minimal Agent.cmd') -Encoding ascii
    @('@echo off', '"%~dp0VivianAgent\VivianAgent Launcher.exe" --workspace "%~dp0Workspace" --compat %*') |
        Set-Content -LiteralPath (Join-Path $trialRoot 'Start Compatibility.cmd') -Encoding ascii
    foreach ($name in 'UI操作与快捷键.md', 'Agent使用说明.md') {
        $manual = Join-Path $app $name
        if (Test-Path -LiteralPath $manual) { Copy-Item -LiteralPath $manual -Destination $trialRoot }
    }
    Get-Item -LiteralPath $entry
    if (!$PortableName) { return }
}
$stage = Join-Path $root ".handoff-tmp/commercial/installer"
New-Item -ItemType Directory -Force -Path $stage | Out-Null
$payload = Join-Path $stage "desktop.zip"
if (Test-Path $payload) { Remove-Item -LiteralPath $payload }
Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::CreateFromDirectory($app, $payload, "Fastest", $false)
if (!$TrialOnly) {
    $target = Join-Path $root "dist/handoff/$InstallerName"
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $target) | Out-Null
    & $compiler /nologo /target:winexe /platform:x64 /optimize+ "/out:$target" "/win32icon:$root/src/vivian_agent/ui/vivian-agent.ico" /reference:System.IO.Compression.dll /reference:System.IO.Compression.FileSystem.dll /reference:System.Windows.Forms.dll /reference:Microsoft.CSharp.dll "/resource:$payload,VivianAgent.zip" (Join-Path $PSScriptRoot "DesktopSetup.cs")
    if ($LASTEXITCODE) { throw "Installer compilation failed" }
    Get-FileHash $target
}
if ($PortableName) {
    $portable = Join-Path $root "dist/handoff/$PortableName"
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $portable) | Out-Null
    Copy-Item -LiteralPath $payload -Destination $portable
    $zip = [IO.Compression.ZipFile]::Open($portable, "Update")
    try {
        $entry = $zip.CreateEntry("start-vivian-agent.cmd")
        $writer = [IO.StreamWriter]::new($entry.Open(), [Text.Encoding]::ASCII)
        try {
            foreach ($line in $startScript) { $writer.WriteLine($line) }
        } finally { $writer.Dispose() }
    } finally { $zip.Dispose() }
    Get-FileHash $portable
}

