param([switch]$StageOnly)
$ErrorActionPreference='Stop'
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    $python = "$root/.venv/Scripts/python.exe"
    function Invoke-ReleaseKit {
        & $python -B scripts/release-kit.py @args
        if ($LASTEXITCODE) { throw 'Release verification failed' }
    }
    $product = Invoke-ReleaseKit version
    $date = Get-Date -Format 'yyyy-MM-dd'
    $name = "VivianAgent-${product}_$date"
    if (!$StageOnly -and (Get-ChildItem -LiteralPath $root -Directory -Filter "VivianAgent-${product}_*")) {
        throw "Release already exists"
    }
    $stage = Join-Path $root ('.handoff-tmp/build-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $stage | Out-Null
    $out = Join-Path $stage $name
    Write-Output "Candidate $out"
    Invoke-ReleaseKit snapshot "$stage/before.zip"
    & .\scripts\ci.ps1
    & .\scripts\build-commercial.ps1 -Out $out -PythonPath $python -TrialOnly
    if ($StageOnly) { Invoke-ReleaseKit prepare $out $date --staged }
    else { Invoke-ReleaseKit prepare $out $date }
    & node scripts/verify-desktop-interactions.mjs "$out/VivianAgent/VivianAgent.exe" --tasks
    if ($LASTEXITCODE) { throw 'Desktop QA failed' }
    & .\scripts\verify-entries.ps1 -Candidate $out
    New-Item -ItemType Directory -Path "$out/Rollback" | Out-Null
    [IO.File]::Move("$stage/before.zip","$out/Rollback/source-before-build.zip")
    Invoke-ReleaseKit seal $out $date
    $assets = Join-Path $out 'dist/releases'
    & $python -B scripts/portable.py $out --output $assets
    if ($LASTEXITCODE) { throw 'Portable asset failed' }
    $source = Join-Path $assets "$name-source.zip"
    & $python -B scripts/github_source.py --output $source
    if ($LASTEXITCODE) { throw 'Source asset failed' }
    $hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $source).Hash.ToLowerInvariant()
    "$hash  $name-source.zip" | Set-Content -LiteralPath "$source.sha256" -Encoding ascii -NoNewline
    if ($StageOnly) { Write-Output "Verified staging $out" }
    else { [IO.Directory]::Move($out,(Join-Path $root $name)) }
} finally { Pop-Location }
