param([Parameter(Mandatory)][string]$Setup, [Parameter(Mandatory)][string]$ExpectedDirectory)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.IO.Compression
$assembly = [Reflection.Assembly]::LoadFile((Resolve-Path -LiteralPath $Setup).Path)
$inputStream = $assembly.GetManifestResourceStream("VivianAgent.zip")
$zip = [IO.Compression.ZipArchive]::new($inputStream)
$dir = (Resolve-Path -LiteralPath $ExpectedDirectory).Path
$hasher = [Security.Cryptography.SHA256]::Create()
try {
    $checked = 0
    foreach ($entry in $zip.Entries) {
        if (!$entry.Name) { continue }
        $expected = [IO.Path]::GetFullPath((Join-Path $dir $entry.FullName))
        if (!$expected.StartsWith($dir + '\', [StringComparison]::OrdinalIgnoreCase)) { throw "Invalid archive path" }
        $stream = $entry.Open()
        try { $actual = [BitConverter]::ToString($hasher.ComputeHash($stream)).Replace('-', '') }
        finally { $stream.Dispose() }
        if ($actual -ne (Get-FileHash -LiteralPath $expected).Hash) { throw "Mismatch in $expected" }
        $checked++
    }
    if ($checked -ne @(Get-ChildItem -LiteralPath $dir -File -Recurse).Count) { throw "Incomplete payload" }
    Write-Output "Verified $checked embedded files"
} finally { $zip.Dispose(); $inputStream.Dispose(); $hasher.Dispose() }
