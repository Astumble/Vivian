param([Parameter(Mandatory)][string]$Candidate)
$ErrorActionPreference='Stop'
$root = Split-Path -Parent $PSScriptRoot
$base = Join-Path $root ('.handoff-tmp/entries-' + [guid]::NewGuid().ToString('N'))
$src = (Resolve-Path -LiteralPath $Candidate).Path
$copy = Join-Path $base 'isolated/stage/candidate'
New-Item -ItemType Directory -Path $copy | Out-Null
Copy-Item -LiteralPath "$src/VivianAgent" -Destination $copy -Recurse
Get-ChildItem -LiteralPath $src -Filter '*.cmd' | ForEach-Object {
    Copy-Item -LiteralPath $_.FullName -Destination $copy
}
$samples = @{'Start Minimal Agent.cmd'=$copy; 'Start Compatibility.cmd'=$copy}
foreach ($entry in Get-ChildItem -LiteralPath $copy -Filter 'Open * Workspace.cmd' -File) {
    if ($entry.Name -notmatch '^Open M[0-9]+\.[0-9]+ Workspace\.cmd$') {throw 'Unexpected entry name'}
    $cmd = Get-Content -LiteralPath $entry.FullName -Raw
    if ($cmd -notmatch '(?m)^set "project=%~dp0((?:\.\.\\){1,3})(VivianAgent-M[0-9]+\.[0-9]+_[0-9]{4}-[0-9]{2}-[0-9]{2}|UserData\\M[0-9]+\.[0-9]+)\\Workspace"\r?$') {
        throw 'Unexpected workspace path'
    }
    $sample = [IO.Path]::GetFullPath(($Matches[1]+$Matches[2]),$copy)
    if (!$sample.StartsWith($base + '\',[StringComparison]::OrdinalIgnoreCase)) { throw 'Outside sample root' }
    $samples[$entry.Name] = $sample
    $old = Join-Path $samples[$entry.Name] 'Workspace/.fusion-workbench'
    New-Item -ItemType Directory -Path $old | Out-Null
}
New-Item -ItemType Directory -Path "$copy/Workspace" | Out-Null
Write-Output "Evidence $base"
$previousClose = $env:M9_AUTO_CLOSE_MS
try {
$env:M9_AUTO_CLOSE_MS='4300'
function Start-EntryCheck([string]$File) {
    Write-Host "Checking $File"
    return Start-Process -FilePath $env:ComSpec -ArgumentList ('/d /c call "' + $File + '"') -WorkingDirectory $copy -WindowStyle Hidden -PassThru
}
$child = Start-EntryCheck 'start-vivian-agent.cmd'
$launcher = $null
try {
    for ($i=0; $i -lt 60; $i++) {
        Start-Sleep -Milliseconds 300
        $launcher = Get-Process -Name 'VivianAgent Launcher' -ErrorAction SilentlyContinue |
            Where-Object { $_.Path -eq "$copy\VivianAgent\VivianAgent Launcher.exe" -and $_.MainWindowHandle -ne 0 } |
            Select-Object -First 1
        if ($launcher) { break }
    }
    if (!$launcher) { throw 'Library window missing' }
    Start-Sleep -Seconds 9
    $launcher.Refresh()
    if ($launcher.HasExited -or !$launcher.Responding) { throw 'Library unavailable' }
    if (!(Test-Path "$copy/Workspace/.m9-tmp/project-webview")) { throw 'WebView profile missing' }
    Write-Output "Project library opened $($launcher.MainWindowTitle)"
} finally {
    if ($launcher -and !$launcher.HasExited) { $launcher.CloseMainWindow() | Out-Null }
}
if (!$child.WaitForExit(12000)) { throw 'Library did not exit' }
foreach ($name in ($samples.Keys | Sort-Object)) {
    $child = Start-EntryCheck $name
    if (!$child.WaitForExit(30000) -or $child.ExitCode) { throw "Launch failure $name" }
    Start-Sleep -Seconds 6
    $sampleProject = $samples[$name]
    if (!(Test-Path "$sampleProject/Workspace/.fusion-workbench/edges.json")) { throw "No workspace $name" }
    if (Test-Path "$sampleProject/Workspace/.desktop.lock") { throw "Still running $name" }
    Write-Output "Ready and exited $name"
}
} finally { $env:M9_AUTO_CLOSE_MS = $previousClose }
