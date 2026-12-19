param(
    [Parameter(Mandatory)][ValidateSet('New','Import','Export','Restore')][string]$Action,
    [Parameter(Mandatory)][ValidateNotNullOrEmpty()][string]$Target,
    [string]$Source
)
$ErrorActionPreference = 'Stop'
if ([string]::IsNullOrWhiteSpace($Target)) { throw 'Specify a new target directory' }
if (($Action -eq 'New') -ne [string]::IsNullOrWhiteSpace($Source)) {
    throw 'Specify -Source for Import, Export and Restore only'
}
$repo = Split-Path -Parent $PSScriptRoot
$previous = $env:PYTHONPATH
try {
    $env:PYTHONPATH = "$repo/src;$repo"
    $params = @($Action.ToLowerInvariant(), $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Target))
    if ($Source) { $params += (Resolve-Path -LiteralPath $Source).ProviderPath }
    & (Join-Path $repo '.venv/Scripts/python.exe') -B (Join-Path $PSScriptRoot 'workspace.py') @params
    if ($LASTEXITCODE) { throw "Workspace operation failed ($Action)" }
} finally { $env:PYTHONPATH = $previous }
