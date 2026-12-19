param([switch]$Compatibility, [string]$Workspace)
if ($PSBoundParameters.ContainsKey('Workspace')) {
    if ([string]::IsNullOrWhiteSpace($Workspace)) {throw 'Workspace path required'}
    $Workspace = (Resolve-Path -LiteralPath $Workspace -ErrorAction Stop).ProviderPath
    if (!(Test-Path -LiteralPath (Join-Path $Workspace '.fusion-workbench') -PathType Container)) {
        throw 'Choose an existing workbench or create a new one using workspace.ps1'
    }
}
$ErrorActionPreference='Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
$old = $env:PYTHONPATH
try {
    $env:PYTHONPATH = "$PWD/src;$PWD"
    if (!$Workspace -and (Test-Path -LiteralPath '.fusion-dev/workspace.txt')) {
        $Workspace = (Get-Content -LiteralPath '.fusion-dev/workspace.txt' -Raw).Trim()
        if (!$Workspace -or !(Test-Path -LiteralPath (Join-Path $Workspace '.fusion-workbench') -PathType Container)) {
            throw 'Configured workspace unavailable. Check .fusion-dev/workspace.txt.'
        }
    }
    if (!$Workspace) { $Workspace = Join-Path $PWD '.fusion-dev/Workspace' }
    $params = @('--workspace',$Workspace)
    if ($Compatibility) { $params += '--compat' }
    & .\.venv\Scripts\python.exe -B -m native_app.commercial @params
    if ($LASTEXITCODE) { throw "Desktop exit code $LASTEXITCODE" }
} finally { $env:PYTHONPATH = $old; Pop-Location }
