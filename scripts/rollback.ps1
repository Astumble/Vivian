[CmdletBinding(SupportsShouldProcess)]
param([string]$Snapshot, [string]$Target, [switch]$Restore, [string]$Portable, [string]$SHA256)
$ErrorActionPreference='Stop'
$root = Split-Path -Parent $PSScriptRoot
if ($Portable -or $SHA256) {
    if (!$Portable -or !$SHA256 -or $Snapshot -or $Target -or $Restore) {
        throw 'Use only -Portable with -SHA256 for read-only verification.'
    }
    & "$root/.venv/Scripts/python.exe" -B "$PSScriptRoot/portable.py" $Portable --verify-sha256 $SHA256
    if ($LASTEXITCODE) { throw 'Portable verification failed.' }
    return
}
if ($Restore -and (!$Snapshot -or !$Target)) { throw 'Specify -Snapshot and a NEW -Target directory.' }
if (!$Snapshot) {
    $previous = & "$root/.venv/Scripts/python.exe" -B "$PSScriptRoot/release-kit.py" previous
    if ($LASTEXITCODE -or !$previous) { throw 'No prior release. Specify -Snapshot.' }
    $Snapshot = Join-Path $root $previous
}
$params = @('-B', "$PSScriptRoot/verify-snapshot.py", (Resolve-Path -LiteralPath $Snapshot).Path)
if ($Restore -and $PSCmdlet.ShouldProcess($Target,'Extract verified snapshot to new directory')) {
    $params += @('--target', [IO.Path]::GetFullPath($Target, $PWD.Path))
}
& "$root/.venv/Scripts/python.exe" @params
if ($LASTEXITCODE) { throw "Snapshot verification failed." }
