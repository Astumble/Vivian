<#
重启 vivian-agent 桌面外壳（P0-C 配套）。
流程：列出匹配的 python 进程（runtime_host / native_app main.py / launch.py）→ 确认 → 停 → 用 run-silent.vbs 重启。
-Force 跳过确认（自动化用）。
#>
param([switch]$Force, [switch]$ListOnly)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
# 18700 的 shell --serve-only 必须一起停，否则新外壳会复用它（旧代码）。
$pattern = 'vivian_agent[\\/\.](ui[\\/\.]shell|runtime_host)|native_app[\\/](main\.py|launch\.py|launch_silent\.pyw)'
$apps = Get-CimInstance Win32_Process -Filter "Name = 'python.exe' OR Name = 'pythonw.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -and $_.CommandLine -match $pattern }
if (-not $apps) {
    Write-Host '没有发现正在运行的 vivian-agent 进程（可能已经停了）。'
    exit 0
}
$apps | Select-Object ProcessId, Name, CreationDate, @{n='Command';e={ $_.CommandLine.Substring(0, [Math]::Min(140, $_.CommandLine.Length)) }} | Format-Table -AutoSize
if ($ListOnly) { Write-Host '（-ListOnly：只列出，不停进程）'; exit 0 }
if (-not $Force) {
    $answer = Read-Host '停掉上面这些进程并重启？(y/N)'
    if ($answer -notmatch '^[Yy]') { Write-Host '已取消。'; exit 0 }
}
foreach ($app in $apps) {
    try { Stop-Process -Id $app.ProcessId -Force -ErrorAction Stop; Write-Host ('已停止 ' + $app.ProcessId) }
    catch { Write-Host ('跳过 ' + $app.ProcessId + '：' + $_.Exception.Message) }
}
Start-Sleep -Milliseconds 800
$vbs = Join-Path $root 'native_app\run-silent.vbs'
if (Test-Path $vbs) {
    Start-Process -FilePath 'wscript.exe' -ArgumentList ('"' + $vbs + '"')
    Write-Host '已用 native_app\run-silent.vbs 重新拉起桌面外壳。'
} else {
    Write-Host ('没找到 ' + $vbs + '，请手动启动。')
}
