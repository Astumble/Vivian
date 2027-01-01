# Build from the checked-in artwork. Do not depend on an absolute path to the original attachment.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$root = Split-Path -Parent $PSScriptRoot
$ui = Join-Path $root 'app/src/vivian_agent/ui'
$icon = Join-Path $ui 'vivian-agent.ico'
$source = [Drawing.Image]::FromFile((Join-Path $ui 'vivian.png'))
$sizes = @(16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
$images = [Collections.Generic.List[byte[]]]::new()
try {
    if ($source.Width -ne $source.Height) { throw 'Vivian artwork must be square' }
    foreach ($size in $sizes) {
        $frame = [Drawing.Bitmap]::new($size, $size)
        $graphics = [Drawing.Graphics]::FromImage($frame)
        $stream = [IO.MemoryStream]::new()
        try {
            $graphics.InterpolationMode = [Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
            $graphics.PixelOffsetMode = [Drawing.Drawing2D.PixelOffsetMode]::HighQuality
            $graphics.DrawImage($source, 0, 0, $size, $size)
            $frame.Save($stream, [Drawing.Imaging.ImageFormat]::Png)
            $images.Add($stream.ToArray())
            if ($size -eq 256) {
                $frame.Save((Join-Path $ui 'vivian.jpg'), [Drawing.Imaging.ImageFormat]::Jpeg)
            }
        } finally {
            $stream.Dispose()
            $graphics.Dispose()
            $frame.Dispose()
        }
    }
} finally {
    $source.Dispose()
}
$output = [IO.MemoryStream]::new()
$writer = [IO.BinaryWriter]::new($output)
try {
    $writer.Write([uint16]0)
    $writer.Write([uint16]1)
    $writer.Write([uint16]$sizes.Count)
    $offset = 6 + 16 * $sizes.Count
    for ($index = 0; $index -lt $sizes.Count; $index++) {
        $side = $sizes[$index] % 256
        $writer.Write([byte[]]@($side, $side, 0, 0))
        $writer.Write([uint16]1)
        $writer.Write([uint16]32)
        $writer.Write([uint32]$images[$index].Length)
        $writer.Write([uint32]$offset)
        $offset += $images[$index].Length
    }
    foreach ($image in $images) { $writer.Write([byte[]]$image) }
    [IO.File]::WriteAllBytes($icon, $output.ToArray())
} finally {
    $writer.Dispose()
    $output.Dispose()
}
$compiler = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
$exe = Join-Path $root 'Vivian.exe'
& $compiler /nologo /target:winexe /optimize+ /codepage:65001 /reference:System.Windows.Forms.dll "/win32icon:$icon" "/out:$exe" (Join-Path $PSScriptRoot 'Vivian.cs')
if ($LASTEXITCODE) { throw "Launcher build failed ($LASTEXITCODE)" }
