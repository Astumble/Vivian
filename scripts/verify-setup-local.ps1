param(
    [Parameter(Mandatory)][string]$Setup,
    [Parameter(Mandatory)][string]$OutputDirectory,
    [Parameter(Mandatory)][string]$ExpectedExecutable
)
$ErrorActionPreference = 'Stop'
$exe = (Resolve-Path -LiteralPath $Setup).Path
$expected = (Get-FileHash -LiteralPath $ExpectedExecutable).Hash
$output = [IO.Path]::GetFullPath($OutputDirectory)
if (Test-Path -LiteralPath $output) { throw 'Use a new output directory' }
New-Item -ItemType Directory -Path $output | Out-Null

function Invoke-LocalSetup([string]$Parent) {
    $info = [Diagnostics.ProcessStartInfo]::new()
    $info.FileName = $exe
    $info.Arguments = '--local "' + $Parent + '"'
    $info.UseShellExecute = $false
    $info.RedirectStandardError = $true
    $info.StandardErrorEncoding = [Text.Encoding]::UTF8
    $process = [Diagnostics.Process]::Start($info)
    try {
        if (!$process.WaitForExit(45000)) {
            $process.Kill()
            throw "Local installer timed out for $Parent"
        }
        $errorText = $process.StandardError.ReadToEnd()
        if ($errorText) { Write-Verbose $errorText.Trim() }
        return $process.ExitCode
    } finally { $process.Dispose() }
}

function Installed-Executable([string]$Root) {
    $launcher = Get-Content -LiteralPath (Join-Path $Root 'start-vivian-agent.cmd') -Raw
    $pattern = 'release-[a-f0-9]{32}'
    if ($launcher -notmatch $pattern) { throw 'Launcher missing release directory' }
    $file = Join-Path $Root "$($Matches[0])/VivianAgent.exe"
    if ((Get-FileHash -LiteralPath $file).Hash -ne $expected) { throw 'Installed executable mismatch' }
    return $file
}

$unwritable = Join-Path $output 'not-a-directory'
[IO.File]::WriteAllText($unwritable, 'fixture')
if ((Invoke-LocalSetup $unwritable) -ne 1) { throw 'Installer did not report an invalid location' }

$deepParent = Join-Path $output ('long-path-' + 'a' * 150)
if ((Invoke-LocalSetup $deepParent) -ne 1) { throw 'Installer did not report an unsupported long path' }
if (Test-Path -LiteralPath $deepParent) { throw 'Installer wrote to an unsupported long path' }

$parent = Join-Path $output 'local program test'
$root = Join-Path $parent 'VivianAgent'
if ((Invoke-LocalSetup $parent) -ne 0) { throw 'First local installation failed' }
$first = Installed-Executable $root
$workspace = Join-Path $root 'Workspace'
New-Item -ItemType Directory -Path $workspace | Out-Null
$sentinel = Join-Path $workspace 'keep.txt'
[IO.File]::WriteAllText($sentinel, 'workbench content')
if ((Invoke-LocalSetup $parent) -ne 0) { throw 'Local update failed' }
$second = Installed-Executable $root
if ($second -eq $first) { throw 'Launcher did not update' }
if ([IO.File]::ReadAllText($sentinel) -ne 'workbench content') { throw 'The workspace changed' }
[ordered]@{
    rejected_invalid_location = $true
    rejected_deep_location_before_writing = $true
    installed_verified_executable = $true
    local_update_changed_launcher = $true
    workspace_preserved = $true
    launcher = Join-Path $root 'start-vivian-agent.cmd'
    executable = $second
} | ConvertTo-Json
