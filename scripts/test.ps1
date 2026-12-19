param(
    [ValidateSet('All','Contract','Storage','Migration','Agent','Runtime','Desktop','Security','Smoke')]
    [string]$Suite = 'All', [switch]$Coverage
)
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
$keys = 'FUSION_WORKSPACE','RAVEN_HOME','COVERAGE_FILE','QT_QPA_PLATFORM','PYTHONDONTWRITEBYTECODE','PYTHONPATH'
$old = @{}
foreach ($key in $keys) { $old[$key] = [Environment]::GetEnvironmentVariable($key) }
try {
    $tmp = Join-Path $PWD ('.handoff-tmp/qa-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $tmp | Out-Null
    $env:FUSION_WORKSPACE = "$tmp/workspace"
    $env:RAVEN_HOME = "$tmp/raven-home"
    $env:QT_QPA_PLATFORM = 'offscreen'
    $env:PYTHONDONTWRITEBYTECODE = '1'
    $env:PYTHONPATH = "$PWD/src;$PWD"
    $env:COVERAGE_FILE = "$tmp/.coverage"
    $py = Join-Path $PWD '.venv/Scripts/python.exe'
    $cases = @{
      Contract='contract or workbench_api'
      Storage='repository or workbench_store or sqlite'
      Migration='migration or sqlite_workspace or sqlite_atomic'
      Agent='agent or adapter or stream_provider'
      Runtime='runtime or event_stream or stream_provider or agent_registration'
      Desktop='desktop or edge or flow or project_folders'
      Security='security or zones or workbench_files or stream_provider_config or stream_provider_url'
      Smoke='test_stub_runner_is_marked_simulated or test_adapter_delivery_and_replay'
    }
    $folder = @('tests_ours')
    if (Test-Path 'tests') { $folder += 'tests' }
    $params = @('-B','-m','pytest')
    if ($Coverage) { $params = @('-B','-m','coverage','run','--source=src/vivian_agent,native_app','-m','pytest') }
    if ($Suite -ne 'All') { $params += @('-k',$cases[$Suite]) }
    & $py @params @folder -q -rs --tb=short --disable-plugin-autoload "--basetemp=$tmp/tests"
    if ($LASTEXITCODE) { throw "pytest failed ($Suite)" }
    if ($Coverage) {
        & $py -B -m coverage report --skip-covered
        if ($LASTEXITCODE) { throw 'Coverage report failed' }
    }
    Write-Output "Evidence: $tmp"
} finally {
    foreach ($key in $keys) { [Environment]::SetEnvironmentVariable($key,$old[$key]) }
    Pop-Location
}
