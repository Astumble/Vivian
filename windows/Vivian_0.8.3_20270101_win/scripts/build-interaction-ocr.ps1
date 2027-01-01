$ErrorActionPreference = "Stop"
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $fw='C:\Windows\Microsoft.NET\Framework64\v4.0.30319'
    $meta='C:\Program Files (x86)\Windows Kits\10\UnionMetadata\10.0.26100.0\Windows.winmd'
     & "$fw\csc.exe" /nologo /optimize+ "/r:$fw\System.Runtime.WindowsRuntime.dll" "/r:$fw\System.Runtime.dll" "/r:$meta" /out:app\native_app\interaction\LocalOcr.exe app\native_app\interaction\LocalOcr.cs
    if ($LASTEXITCODE) { throw "Windows OCR compiler error" }
} finally {
    Pop-Location
}
