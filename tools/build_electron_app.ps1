<#
.SYNOPSIS
    一键构建 Electron 版 M8 应用（真正的应用窗口，不是浏览器标签页）。

.DESCRIPTION
    复用本机 DeepSeek Harness 自带的 Electron 运行时（不下载 / 不装 npm），
    把 electron_app/ 里的 main.js 作为 app，后端复用 dist/VivianAgent 的
    VivianAgent.exe --service-only（内服务+宿主）。
    产物：dist\VivianAgentWorkbench\VivianAgentWorkbench.exe
          dist\VivianAgent 工作台（窗口）.lnk
    前提：先跑过 tools/build_desktop.ps1（生成 dist\VivianAgent 与 VivianAgentHost）。
#>
$ErrorActionPreference = 'Stop'

$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Dist = Join-Path $Root 'dist'
$AppDir = Join-Path $Dist 'VivianAgentWorkbench'
$EcoDir = Join-Path $Dist 'VivianAgent'
$HostDir = Join-Path $Dist 'VivianAgentHost'
$Dsh = 'D:\软件\DeepSeekHarnessDesktop'
$ElectronSrc = Join-Path $Dsh 'DeepSeek Harness.exe'
$Ui = Join-Path $Root 'src\vivian_agent\ui'

foreach ($need in @($EcoDir, $HostDir)) { if (-not (Test-Path -LiteralPath $need)) { throw "缺少 $need；先运行 tools\build_desktop.ps1" } }
if (-not (Test-Path -LiteralPath $ElectronSrc)) { throw "找不到 Electron 运行时：$ElectronSrc" }

Write-Host '[electron] 清理旧目录 ...'
if (Test-Path -LiteralPath $AppDir) { Remove-Item -LiteralPath $AppDir -Recurse -Force }
New-Item -ItemType Directory -Force -Path $AppDir | Out-Null

Write-Host '[electron] 复制 Electron 运行时（排除 DSH 的 app.asar / 安装器）...'
$rc = @(
    $Dsh, $AppDir, '/E', '/NFL', '/NDL', '/NJH', '/NJS', '/R:1', '/W:1',
    '/XD', (Join-Path $Dsh 'resources\app.asar.unpacked'), (Join-Path $Dsh 'resources\runtime'),
    '/XF', (Join-Path $Dsh 'resources\app.asar'), (Join-Path $Dsh 'resources\app-update.yml'), (Join-Path $Dsh 'Uninstall DeepSeek Harness.exe')
)
robocopy @rc | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy 复制运行时失败（exit $LASTEXITCODE）" }

Write-Host '[electron] 替换应用入口 resources\app ...'
$appRes = Join-Path $AppDir 'resources\app'
New-Item -ItemType Directory -Force -Path $appRes | Out-Null
Copy-Item (Join-Path $Root 'electron_app\package.json') (Join-Path $appRes 'package.json') -Force
Copy-Item (Join-Path $Root 'electron_app\main.js') (Join-Path $appRes 'main.js') -Force
Copy-Item (Join-Path $Ui 'vivian-agent.ico') (Join-Path $appRes 'icon.ico') -Force

Write-Host '[electron] 拷入 Python 后端（内服务 + 宿主）...'
$serviceDir = Join-Path $AppDir 'resources\service'
New-Item -ItemType Directory -Force -Path $serviceDir | Out-Null
$rc2 = @($EcoDir, (Join-Path $serviceDir 'VivianAgent'), '/E', '/NFL', '/NDL', '/NJH', '/NJS', '/R:1', '/W:1', '/XD', '.fusion-workbench', '.m8-desktop', '__pycache__')
robocopy @rc2 | Out-Null
$rc3 = @($HostDir, (Join-Path $serviceDir 'VivianAgentHost'), '/E', '/NFL', '/NDL', '/NJH', '/NJS', '/R:1', '/W:1')
robocopy @rc3 | Out-Null

Write-Host '[electron] 重命名入口 exe ...'
$targetExe = Join-Path $AppDir 'VivianAgentWorkbench.exe'
Move-Item -LiteralPath (Join-Path $AppDir 'DeepSeek Harness.exe') -Destination $targetExe -Force

Write-Host '[electron] 生成主快捷方式/启动器（旧 Tk+浏览器入口改名备用）...'
$oldShortcut = Join-Path $Dist 'VivianAgent 工作台.lnk'
$backupShortcut = Join-Path $Dist 'VivianAgent 工作台（备用-浏览器）.lnk'
if (Test-Path -LiteralPath $oldShortcut) { Move-Item -LiteralPath $oldShortcut -Destination $backupShortcut -Force }
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut($oldShortcut)
$link.TargetPath = (Join-Path $Dist '启动 VivianAgent.cmd')
$link.WorkingDirectory = $Dist
$link.IconLocation = (Join-Path $Ui 'vivian-agent.ico') + ',0'
$link.Description = 'VivianAgent 工作台 M8（Electron 应用窗口）'
$link.Save()
$cmdLauncher = @(
  '@echo off',
  'setlocal',
  'rem Clear ELECTRON_RUN_AS_NODE in case launched from a DSH-linked shell',
  'set ELECTRON_RUN_AS_NODE=',
  'cd /d "%~dp0VivianAgentWorkbench"',
  'start "" "%~dp0VivianAgentWorkbench\\VivianAgentWorkbench.exe" --enable-logging',
  'ping -n 4 127.0.0.1 >nul 2>nul',
  'tasklist /FI "IMAGENAME eq VivianAgentWorkbench.exe" 2>nul | find /I "VivianAgentWorkbench" >nul',
  'if errorlevel 1 (',
  '  echo [%date% %time%] VivianAgentWorkbench.exe exited immediately.>> "%~dp0launch.log"',
  '  echo.',
  '  echo VivianAgent failed to start.',
  '  echo Logs: %~dp0VivianAgentWorkbench\\userdata\\',
  '  pause',
  ')'
)
Set-Content -LiteralPath (Join-Path $Dist '启动 VivianAgent.cmd') -Encoding ascii -Value $cmdLauncher
Set-Content -LiteralPath (Join-Path $Dist '启动 VivianAgent（备用-浏览器）.cmd') -Encoding ascii -Value '@echo off', 'start "" "%~dp0VivianAgent\\VivianAgent.exe"'

$size = [math]::Round((Get-ChildItem $AppDir -Recurse -File | Measure-Object Length -Sum).Sum / 1MB, 1)
Write-Host ('[electron] 完成：' + $targetExe)
Write-Host ('[electron] 主快捷方式：' + $oldShortcut)
Write-Host ('[electron] 备用入口：' + $backupShortcut)
Write-Host ('[electron] 体积：' + $size + ' MB')
