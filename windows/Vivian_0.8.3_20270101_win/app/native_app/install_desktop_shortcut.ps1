# M11/M12: install or update the desktop shortcut for VivianAgent.
# Run this once outside the DSH sandbox (double-click install-desktop-shortcut.cmd).
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$shell = New-Object -ComObject WScript.Shell
$path = Join-Path ([Environment]::GetFolderPath('Desktop')) 'VivianAgent 工作台.lnk'
$link = $shell.CreateShortcut($path)
$link.TargetPath = Join-Path $env:SystemRoot 'System32\wscript.exe'
$link.Arguments = '"' + (Join-Path $root 'native_app\run-silent.vbs') + '"'
$link.WorkingDirectory = $root
$link.IconLocation = (Join-Path $root 'src\vivian_agent\ui\vivian-agent.ico') + ',0'
$link.Description = 'VivianAgent 工作台 M11/M12（静默启动）'
$link.WindowStyle = 7
$link.Save()
Write-Host ('created: ' + $path)
Write-Host ('target : ' + $link.TargetPath)
Write-Host ('args   : ' + $link.Arguments)
