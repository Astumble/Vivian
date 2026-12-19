param([Parameter(Mandatory)][string]$ApplicationDirectory)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$app = (Resolve-Path -LiteralPath $ApplicationDirectory).Path
$source = Join-Path $root 'desktop_ui/RhineLabUI'
Push-Location $source
try {
    if (!(Test-Path 'node_modules/.bin/vite.cmd')) {
        & npm.cmd ci --ignore-scripts --no-audit --no-fund --replace-registry-host=always --registry=https://registry.npmjs.org
        if ($LASTEXITCODE) { throw 'RhineLabUI dependency installation failed.' }
    }
    $oldTemp = $env:TEMP
    $oldTmp = $env:TMP
    $tempRoot = Join-Path $root (".handoff-tmp/vite-" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $tempRoot | Out-Null
    try {
        $env:TEMP = $tempRoot
        $env:TMP = $tempRoot
        & npm.cmd run build
    } finally { $env:TEMP = $oldTemp; $env:TMP = $oldTmp }
    if ($LASTEXITCODE) { throw 'RhineLabUI build failed.' }
    $ui = Join-Path $app 'ProjectUI'
    New-Item -ItemType Directory -Force $ui | Out-Null
    Copy-Item -Path 'dist/*' -Destination $ui -Recurse -Force
    $notices = Join-Path $app 'ThirdPartyNotices/RhineLabUI'
    New-Item -ItemType Directory -Force $notices | Out-Null
    Copy-Item -LiteralPath 'LICENSE','README.md' -Destination $notices
    Copy-Item -LiteralPath 'node_modules/three/LICENSE' -Destination (Join-Path $notices 'THREE-LICENSE.txt')
} finally { Pop-Location }
$lib = Join-Path $root '_archive/csharp-shell/native_app/lib'
Copy-Item -LiteralPath "$lib/Microsoft.Web.WebView2.Core.dll","$lib/Microsoft.Web.WebView2.WinForms.dll","$lib/WebView2Loader.dll" -Destination $app
$compiler = "$env:WINDIR/Microsoft.NET/Framework64/v4.0.30319/csc.exe"
& $compiler /nologo /target:winexe /platform:x64 /optimize+ "/out:$app/VivianAgent Launcher.exe" "/win32icon:$root/src/vivian_agent/ui/vivian-agent.ico" /reference:System.Drawing.dll /reference:System.Windows.Forms.dll /reference:System.Web.Extensions.dll "/reference:$lib/Microsoft.Web.WebView2.Core.dll" "/reference:$lib/Microsoft.Web.WebView2.WinForms.dll" (Resolve-Path -LiteralPath (Join-Path $root 'scripts/DesktopLauncher.cs')).Path (Resolve-Path -LiteralPath (Join-Path $root 'scripts/ProjectLibrary.cs')).Path
if ($LASTEXITCODE) { throw 'Desktop launcher compilation failed.' }