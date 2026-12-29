$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$bitmap = [Drawing.Bitmap]::new(64,64)
$graphics = [Drawing.Graphics]::FromImage($bitmap)
$graphics.SmoothingMode = [Drawing.Drawing2D.SmoothingMode]::AntiAlias
$brush = [Drawing.SolidBrush]::new([Drawing.Color]::FromArgb(16,109,101))
$graphics.FillEllipse($brush,0,0,64,64)
$pen = [Drawing.Pen]::new([Drawing.Color]::White,5)
$pen.StartCap = $pen.EndCap = [Drawing.Drawing2D.LineCap]::Round
$graphics.DrawLines($pen,[Drawing.Point[]]@([Drawing.Point]::new(14,18),[Drawing.Point]::new(31,48),[Drawing.Point]::new(50,18)))
$graphics.DrawLines($pen,[Drawing.Point[]]@([Drawing.Point]::new(25,18),[Drawing.Point]::new(31,30),[Drawing.Point]::new(38,18)))
$icon = [Drawing.Icon]::FromHandle($bitmap.GetHicon())
$file = [IO.File]::Create((Join-Path $PSScriptRoot 'mark.ico'))
try { $icon.Save($file) }
finally { $file.Dispose(); $icon.Dispose(); $pen.Dispose(); $brush.Dispose(); $graphics.Dispose(); $bitmap.Dispose() }
Push-Location $PSScriptRoot
try {
    & "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe /codepage:65001 /win32icon:mark.ico /reference:System.Windows.Forms.dll /out:Vivian测试台.exe Launcher.cs
    if ($LASTEXITCODE) { throw '编译失败' }
}
finally { Pop-Location }
