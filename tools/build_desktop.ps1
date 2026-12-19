<#
.SYNOPSIS
    一键构建 M8 桌面应用（PyInstaller onedir）。

.DESCRIPTION
    产物：
      dist\VivianAgent\VivianAgent.exe      主程序（Tk 控制窗口 + 内服务 + 工作台 UI）
      dist\VivianAgent\VivianAgentHost.exe  宿主（完整 raven 运行时；可选，缺了应用以宿主离线模式运行）
    产物可直接拷到别的目录运行（E4）：数据根 = exe 所在目录，可用 VIVIAN_AGENT_HOME 覆盖。
    前提：raven\.venv 已安装 pyinstaller（uv pip install pyinstaller）。
    用法：powershell -ExecutionPolicy Bypass -File tools\build_desktop.ps1
#>
$ErrorActionPreference = 'Stop'

$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$runtime = Join-Path $Root 'raven'
$marker = Join-Path $Root '.fusion-dev\raven.txt'
if (Test-Path -LiteralPath $marker) {
    $runtime = (Get-Content -LiteralPath $marker -Raw).Trim()
}
$Python = Join-Path $runtime '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $Python)) { throw "venv 解释器不存在：$Python" }

$Dist = Join-Path $Root 'dist'
$Work = Join-Path $Root 'build\pyinstaller'
$Spec = Join-Path $Root 'build\spec'
$env:TEMP = Join-Path $Root '.test-tmp\pi-temp'
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Force -Path $env:TEMP, $Dist, $Work, $Spec | Out-Null

Push-Location $Root
try {
    Write-Host '[build] 主程序 VivianAgent.exe ...'
    $mainArgs = @(
        '-m', 'PyInstaller', '--noconfirm', '--clean', '--onedir', '--console', '--name', 'VivianAgent',
        '--icon', (Join-Path $Root 'src\vivian_agent\ui\vivian-agent.ico'),
        '--distpath', $Dist, '--workpath', $Work, '--specpath', $Spec,
        '--paths', $Root, '--paths', (Join-Path $Root 'raven'),
        '--add-data', ((Join-Path $Root 'src\vivian_agent\ui') + ';vivian_agent/ui'),
        '--collect-submodules', 'vivian_agent',
        '--exclude-module', 'raven',
        'src\vivian_agent\desktop.py'
    )
    & $Python @mainArgs
    if ($LASTEXITCODE -ne 0) { throw "主程序构建失败（exit $LASTEXITCODE）" }

    $appDir = Join-Path $Dist 'VivianAgent'
    Write-Host '[build] 宿主 VivianAgentHost.exe（raven 运行时，体积较大）...'
    $hostArgs = @(
        '-m', 'PyInstaller', '--noconfirm', '--onedir', '--console', '--name', 'VivianAgentHost',
        '--distpath', $Dist, '--workpath', (Join-Path $Work 'host'), '--specpath', $Spec,
        '--paths', $Root, '--paths', (Join-Path $Root 'raven'),
        '--collect-all', 'raven',
        '--collect-submodules', 'raven',
        '--collect-submodules', 'vivian_agent',
        'src\vivian_agent\host_entry.py'
    )
    & $Python @hostArgs
    if ($LASTEXITCODE -ne 0) {
        Write-Warning '宿主构建失败：应用仍可使用，但真实宿主回合不可用（报告里要写未实现）。'
    } else {
        Write-Host '[build] 宿主目录：' (Join-Path $Dist 'VivianAgentHost')
        Write-Host '[build] 说明：主程序会自动在 dist\VivianAgentHost\ 找到宿主；拷走整个 dist 才能带宿主。'
    }

    $shortcut = Join-Path $Dist 'VivianAgent 工作台.lnk'
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut($shortcut)
    $link.TargetPath = Join-Path $appDir 'VivianAgent.exe'
    $link.WorkingDirectory = $appDir
    $link.Description = 'VivianAgent 工作台 M8'
    $link.IconLocation = (Join-Path $appDir 'VivianAgent.exe') + ',0'
    $link.Save()
    # 免安装启动器（双击即用；不依赖快捷方式）
    $launcher = Join-Path $Dist '启动 VivianAgent.cmd'
    Set-Content -LiteralPath $launcher -Encoding ascii -Value '@echo off', 'start "" "%~dp0VivianAgent\VivianAgent.exe"'
    Write-Host ('[build] 启动器：' + $launcher)
    Write-Host ('[build] 完成：' + (Join-Path $appDir 'VivianAgent.exe'))
    Write-Host ('[build] 快捷方式：' + $shortcut)
}
finally {
    Pop-Location
}