# Windows offline speech fixtures for isolated technical checks. No loudspeaker or microphone.
[CmdletBinding()]
param([string]$Target = (Join-Path $PSScriptRoot '..\..\reports\gsv_training'))
$ErrorActionPreference = 'Stop'
$root = [System.IO.Path]::GetFullPath($Target)
$wavDir = Join-Path $root 'samples'
if (Test-Path -LiteralPath (Join-Path $root 'clips.json')) { throw '已有清单。复用现有清单，或指定新的输出目录。' }
$lines = @(
    '你好，这是一段离线测试语音。今天我们一起检查声音和画面。',
    '请先打开测试窗口，再把这段文字复制到下一个方框。',
    '如果你还没有说完，我可以等你想好以后再继续。',
    '刚才的内容已经取消。下一步会在确认以后开始。',
    '这里有三种模式，可以随时调整音量，也可以保持安静。',
    '收到，我正在检查刚才生成的声音，稍后会显示结果。',
    '请稍等一下，等绿色的指示灯亮起，我们再开始测试。',
    '这一轮演示到这里就结束了。你可以随时重新打开。'
)
$speaker = New-Object -ComObject SAPI.SpVoice
$zh = @($speaker.GetVoices() | Where-Object { $_.GetAttribute('Language') -match '(^|;)0?804($|;)' })[0]
if ($null -eq $zh) { throw '未检测到本机离线简体中文语音。' }
$speaker.Voice = $zh
$speaker.Rate = 0
[void][IO.Directory]::CreateDirectory($wavDir)
$entries = for ($i = 0; $i -lt $lines.Count; $i++) {
    $file = Join-Path $wavDir ('fixture-{0:D2}.wav' -f ($i+1))
    if (Test-Path -LiteralPath $file) { throw "文件已存在 $file" }
    $stream = New-Object -ComObject SAPI.SpFileStream
    $stream.Format.Type = 22
    $stream.Open($file,3,$false)
    try {
        $speaker.AudioOutputStream = $stream
        if ($null -eq $speaker.AudioOutputStream) { throw '文件输出未就绪。' }
        [void]$speaker.Speak($lines[$i],16)
    } finally { $stream.Close() }
    if ((Get-Item -LiteralPath $file).Length -lt 1024) { throw '未生成测试波形。' }
    [PSCustomObject]@{path=('samples/' + [IO.Path]::GetFileName($file)); text=$lines[$i]; lang='zh'}
}
[IO.File]::WriteAllText((Join-Path $root 'clips.json'),(ConvertTo-Json -InputObject $entries -Depth 3),[Text.UTF8Encoding]::new($false))
Write-Output "已生成 $($entries.Count) 条离线合成测试音频，供隔离的训练链路验证。"
