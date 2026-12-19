<#
快照：把当前工作树打包，供接手者/回滚使用。
用法: powershell -NoProfile -ExecutionPolicy Bypass -File scripts\snapshot.ps1 [-Tag before-gpt] [-OutDir dist\handoff]
输出: snapshot-YYYYMMDD-HHmmss[-tag].zip / .patch / -MANIFEST.txt
说明: zip 只收源码子集（不含 raven/数据/venv/.git）；patch 是 git diff --binary HEAD。
#>
param(
    [string]$Tag = '',
    [string]$OutDir = 'dist\handoff'
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$suffix = ''
if ($Tag) { $suffix = '-' + $Tag }
$name = 'snapshot-' + $stamp + $suffix
$zipPath = Join-Path $OutDir ($name + '.zip')
$patchPath = Join-Path $OutDir ($name + '.patch')

$dirs = @('vivian_agent', 'native_app', 'tests_ours', 'scripts', 'docs', 'tools')
$files = @()
foreach ($d in $dirs) {
    if (Test-Path $d) {
        $files += Get-ChildItem $d -Recurse -File -ErrorAction SilentlyContinue |
            Where-Object { $_.FullName -notmatch '\\__pycache__\\' -and $_.Extension -ne '.pyc' -and $_.FullName -notmatch '\\.runtime\\' }
    }
}
$files += Get-ChildItem $root -File | Where-Object { $_.Extension -in '.md', '.ps1', '.cmd', '.vbs', '.py', '.json', '.toml', '.txt' }
$files = $files | Sort-Object FullName -Unique

Add-Type -AssemblyName System.IO.Compression.FileSystem
if (Test-Path $zipPath) { Remove-Item $zipPath -Force }
$archive = [System.IO.Compression.ZipFile]::Open($zipPath, 'Create')
try {
    foreach ($f in $files) {
        $rel = $f.FullName.Substring($root.Length + 1)
        [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive, $f.FullName, $rel) | Out-Null
    }
} finally {
    $archive.Dispose()
}

& cmd /c ('git diff --binary HEAD > "' + $patchPath + '"')
$head = git rev-parse --short HEAD
$dirty = (git status --porcelain=v1 | Measure-Object -Line).Lines
$lines = @(
    'snapshot: ' + $name,
    'time: ' + (Get-Date).ToString('s'),
    'head: ' + $head,
    'dirty_files: ' + $dirty,
    'zip: ' + $zipPath,
    'patch: ' + $patchPath
)
[System.IO.File]::WriteAllText((Join-Path $OutDir ($name + '-MANIFEST.txt')), ($lines -join [Environment]::NewLine) + [Environment]::NewLine, (New-Object System.Text.UTF8Encoding($false)))
Write-Output ('snapshot OK: ' + $zipPath)
Write-Output ('patch: ' + $patchPath)
Write-Output ('head=' + $head + ' dirty=' + $dirty)
