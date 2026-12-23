# QQ 助手守护进程：检查 7080 / 7001 / 18080，异常时拉起对应组件。
# 由任务计划每 2 分钟调用一次；对协议端重启带 5 分钟冷却，避免重启风暴。
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$root = Split-Path -Parent $PSScriptRoot
$logDir = Join-Path $root 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir 'supervisor.log'
$stamp = Join-Path $logDir '.last-restart'

function Write-Log([string]$msg) {
    "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')  $msg" | Add-Content -Path $log -Encoding UTF8
}

function Test-Port([int]$p) {
    $c = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue
    return [bool]$c
}

# 日志轮转：超过 5MB 归档，最多保留 3 份
if ((Test-Path $log) -and ((Get-Item $log).Length -gt 5MB)) {
    Remove-Item "$log.3" -Force -ErrorAction SilentlyContinue
    Move-Item "$log.2" "$log.3" -Force -ErrorAction SilentlyContinue
    Move-Item "$log.1" "$log.2" -Force -ErrorAction SilentlyContinue
    Move-Item $log "$log.1" -Force -ErrorAction SilentlyContinue
}

$p7080 = Test-Port 7080
$p7001 = Test-Port 7001
$p18080 = Test-Port 18080
$p18081 = Test-Port 18081

# 开机保护：系统启动不足 6 分钟时跳过，避免与 autostart 任务同时拉起协议端造成双开
$boot = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime
if (((Get-Date) - $boot).TotalMinutes -lt 6) {
    Write-Log "系统启动不足 6 分钟，跳过本轮检查（交由 autostart 负责）"
    return
}

$canRestart = $true
if (Test-Path $stamp) {
    $last = (Get-Item $stamp).LastWriteTime
    if (((Get-Date) - $last).TotalMinutes -lt 5) { $canRestart = $false }
}

# 协议端异常 -> 重启（带冷却）
if (-not ($p7080 -and $p7001)) {
    Write-Log "协议端异常 7080=$p7080 7001=$p7001"
    if ($canRestart) {
        Get-CimInstance Win32_Process -Filter "Name='node.exe'" |
            Where-Object { $_.CommandLine -match 'llbot' } |
            ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
        Get-Process -Name 'c3c85867a' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
        Start-Sleep -Seconds 3
        Start-Process -FilePath 'D:\Program\LuckyLillia\启动LuckyLillia.bat' -WindowStyle Minimized
        Set-Content -Path $stamp -Value (Get-Date -Format o) -Encoding UTF8
        Write-Log "已重启 LuckyLillia（5 分钟内不再重复）"
    } else {
        Write-Log "处于冷却窗口，跳过协议端重启"
    }
}

# 业务端异常 -> 拉起
if (-not $p18080) {
    Write-Log "业务端未监听 18080，拉起 qq-assistant"
    Start-Process -FilePath (Join-Path $root 'scripts\start.bat') -WindowStyle Minimized
    Write-Log "已发起业务端启动"
} else {
    Write-Log "业务端 18080 正常"
}

# 主机服务独立进程异常 -> 拉起（如果 start_host.bat 循环已在，不重复拉）
if (-not $p18081) {
    $hostLoop = Get-CimInstance Win32_Process -Filter "Name='cmd.exe'" |
        Where-Object { $_.CommandLine -match 'start_host\.bat' }
    if (-not $hostLoop) {
        Write-Log "主机服务未监听 18081，拉起 start_host.bat"
        Start-Process -FilePath (Join-Path $root 'scripts\start_host.bat') -WindowStyle Hidden
        Write-Log "已发起主机服务启动"
    }
} else {
    Write-Log "主机服务 18081 正常"
}
