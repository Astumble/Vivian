<#
.SYNOPSIS
    vivian-agent 的统一入口：跑一次真实 Raven agent turn（或只做环境/路由自检）。

.DESCRIPTION
    这个脚本把「必须做对、否则跑不起来」的四件事固定下来，避免每次手敲：
      1. PYTHONUTF8=1        —— 本机 locale 是 cp936，Raven 的测试与会话强制 UTF-8；
      2. RAVEN_HOME          —— 指向工作副本自己的 .raven-home，绝不碰 C:\Users\<user>\.raven
                               （否则会和原件抢 everos-server.lock，并触发上游的 NoticeKind 缺陷）；
      3. 工作目录            —— 固定为工作副本 D:\WarehouseProject\VivianAgent\raven；
      4. 解释器              —— .venv\Scripts\python.exe 的绝对路径（不用 PATH 上的 python，
                               那是 WindowsApps 商店别名，spawn 会 ENOENT）。
    模型/provider 默认取 <RAVEN_HOME>\config.json 里的 agents.defaults；需要改钉住值时用
    -Model / -Provider 显式重设（内部调用 raven provider use）。

.PARAMETER Message
    要发给 agent 的一句话。与 -MessageFile 二选一。

.PARAMETER MessageFile
    从文件读取消息。**无人值守时优先用它**：-m 会把提示词留在本进程 argv 里，沙箱内其它进程可读；
    --message-file 不经过 argv。

.PARAMETER PermissionMode
    ask | smart | full。一次性 turn 没有人可以应答审批，所以走审批的调用会 fail-closed 并以 exit 3
    结束；full 是「无人值守驱动明确接受这一点」的写法。默认 smart（与 doctor 显示的当前配置一致）。

.PARAMETER Model / Provider
    同时给出时，先把默认路由改钉到这对值（raven provider use <Model> --provider <Provider>），
    再跑这一轮。

.PARAMETER Check
    只打印 doctor 与生效路径，不调用模型。

.EXAMPLE
    .\run.ps1 -Check
.EXAMPLE
    .\run.ps1 "用一句话说明你是什么"
.EXAMPLE
    .\run.ps1 -MessageFile .\prompt.txt -PermissionMode full
#>
[CmdletBinding(DefaultParameterSetName = 'Message')]
param(
    [Parameter(ParameterSetName = 'Message', Position = 0)]
    [string]$Message,

    [Parameter(ParameterSetName = 'File', Mandatory = $true)]
    [string]$MessageFile,

    [ValidateSet('ask', 'smart', 'full')]
    [string]$PermissionMode = 'smart',

    [string]$Model,
    [string]$Provider,

    [switch]$Check,

    # 启动桌面外壳（M6）：不传 -Message / -MessageFile 时也默认走这条。
    [switch]$Ui
)

$ErrorActionPreference = 'Stop'

$Root      = Split-Path -Parent $MyInvocation.MyCommand.Path
$RavenDir  = Join-Path $Root 'raven'
$localPath = Join-Path $Root '.fusion-dev/raven.txt'
if (Test-Path -LiteralPath $localPath) {
    $RavenDir = (Get-Content -LiteralPath $localPath -Raw).Trim()
    if (![IO.Path]::IsPathRooted($RavenDir)) { throw 'Invalid Raven path' }
}
$Python    = Join-Path $RavenDir '.venv\Scripts\python.exe'
$RavenHome = Join-Path $RavenDir '.raven-home'

if (-not (Test-Path -LiteralPath $Python)) {
    throw "venv 解释器不存在：$Python（先在 $RavenDir 跑 uv sync）"
}
New-Item -ItemType Directory -Force -Path $RavenHome | Out-Null

# 1 + 2 + 3：环境固化
$env:PYTHONUTF8 = '1'
$env:RAVEN_HOME = $RavenHome

if ($Model -and -not $Provider) { throw '-Model 必须与 -Provider 同时给出' }
if ($Provider -and -not $Model) { throw '-Provider 必须与 -Model 同时给出' }

# 记录脚本自己生成的临时提示词文件；它含明文内容，必须在 finally 里删掉。
$generatedPrompt = $null

Push-Location $RavenDir
try {
    Write-Host '[vivian-agent] python  :' $Python
    Write-Host '[vivian-agent] cwd     :' $RavenDir
    Write-Host '[vivian-agent] RAVEN_HOME:' $env:RAVEN_HOME

    if ($Model -and $Provider) {
        & $Python -m raven provider use $Model --provider $Provider
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }

    if ($Check) {
        & $Python -m raven doctor
        exit $LASTEXITCODE
    }

    # M6 桌面外壳：显式 -Ui，或没给任何消息（双击 run.cmd 的场景）。
    # 外壳会自己拉起宿主（18893）+ 内服务（18700）+ Edge --app 窗口；关窗即全部退出。
    $wantsUi = $Ui -or ([string]::IsNullOrWhiteSpace($Message) -and [string]::IsNullOrWhiteSpace($MessageFile))
    if ($wantsUi) {
        if ($env:PYTHONPATH) { $env:PYTHONPATH = "$Root;$env:PYTHONPATH" } else { $env:PYTHONPATH = $Root }
        Write-Host '[vivian-agent] UI      : desktop shell (close the window to stop)'
        & $Python -m vivian_agent.ui.shell
        exit $LASTEXITCODE
    }

    if ($PSCmdlet.ParameterSetName -eq 'File') {
        $resolved = (Resolve-Path -LiteralPath $MessageFile).Path
    }
    else {
        if ([string]::IsNullOrWhiteSpace($Message)) { throw '必须给出 -Message 或 -MessageFile' }
        $tmpDir = Join-Path $Root '.run-tmp'
        New-Item -ItemType Directory -Force -Path $tmpDir | Out-Null
        $resolved = Join-Path $tmpDir ('prompt-' + [guid]::NewGuid().ToString('N') + '.txt')
        Set-Content -LiteralPath $resolved -Value $Message -Encoding utf8
        $generatedPrompt = $resolved
    }

    Write-Host '[vivian-agent] mode    :' $PermissionMode
    & $Python -m raven agent --message-file $resolved --permission-mode $PermissionMode
    $code = $LASTEXITCODE
    exit $code
}
finally {
    # 提示词是明文：本脚本生成的临时文件用完即删，否则会长久留在 .run-tmp（PROMPT-SPEC 第 3.7 节）。
    if ($generatedPrompt -and (Test-Path -LiteralPath $generatedPrompt)) {
        Remove-Item -LiteralPath $generatedPrompt -Force -ErrorAction SilentlyContinue
    }
    Pop-Location
}
