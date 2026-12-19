param([Parameter(Mandatory)][string]$OutputDirectory)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$out = [IO.Path]::GetFullPath($OutputDirectory)
New-Item -ItemType Directory -Force -Path $out | Out-Null
$lib = Join-Path $root '_archive/csharp-shell/native_app/lib'
Copy-Item -LiteralPath "$lib/Microsoft.Web.WebView2.Core.dll","$lib/Microsoft.Web.WebView2.WinForms.dll","$lib/WebView2Loader.dll" -Destination $out
$csc = "$env:WINDIR/Microsoft.NET/Framework64/v4.0.30319/csc.exe"
& $csc /nologo /optimize+ /platform:x64 "/out:$out/Probe.exe" /reference:System.Windows.Forms.dll /reference:System.Drawing.dll "/reference:$out/Microsoft.Web.WebView2.Core.dll" "/reference:$out/Microsoft.Web.WebView2.WinForms.dll" (Join-Path $PSScriptRoot "WebViewProbe.cs")
if ($LASTEXITCODE) { throw 'Prototype compilation failed' }
& "$out/Probe.exe" $out
exit $LASTEXITCODE

