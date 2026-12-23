# 停止 qq-assistant（PID 文件优先，端口兜底），并写停止信号让 start.bat 不再拉起
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$dataDir = Join-Path $root 'data'
$pidFile = Join-Path $dataDir 'agent.pid'
$stopFlag = Join-Path $dataDir '.stop'

# 告诉 start.bat 的循环：这次是主动停止，不要重启
New-Item -ItemType Directory -Force -Path $dataDir | Out-Null
Set-Content -Path $stopFlag -Value 'stop' -Encoding UTF8

$killed = $false

if (Test-Path $pidFile) {
    $raw = (Get-Content $pidFile -Raw).Trim()
    if ($raw -match '^\d+$') {
        $proc = Get-Process -Id ([int]$raw) -ErrorAction SilentlyContinue
        if ($proc) {
            Stop-Process -Id $proc.Id -Force
            Write-Output "[√] 已停止进程 $($proc.Id)"
            $killed = $true
        }
    }
    Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
}

if (-not $killed) {
    $owning = (Get-NetTCPConnection -LocalPort 18080 -State Listen -ErrorAction SilentlyContinue |
               Select-Object -First 1).OwningProcess
    if ($owning) {
        Stop-Process -Id $owning -Force
        Write-Output "[√] 按端口 18080 停止进程 $owning"
        $killed = $true
    }
}

if (-not $killed) { Write-Output "[i] 没有运行中的实例" }
Write-Output "[i] 已写入停止标记，start.bat 的自动重启不会再生效"

# 同时停止独立的主机服务（PID 文件优先，18081 端口兜底）
$hostPidFile = Join-Path $dataDir 'host_service.pid'
$hostStopFlag = Join-Path $dataDir '.stop_host'
Set-Content -Path $hostStopFlag -Value 'stop' -Encoding UTF8
$hostKilled = $false

if (Test-Path $hostPidFile) {
    $raw = (Get-Content $hostPidFile -Raw).Trim()
    if ($raw -match '^\d+$') {
        $proc = Get-Process -Id ([int]$raw) -ErrorAction SilentlyContinue
        if ($proc) {
            Stop-Process -Id $proc.Id -Force
            Write-Output "[√] 已停止主机服务进程 $($proc.Id)"
            $hostKilled = $true
        }
    }
    Remove-Item $hostPidFile -Force -ErrorAction SilentlyContinue
}

if (-not $hostKilled) {
    $owning = (Get-NetTCPConnection -LocalPort 18081 -State Listen -ErrorAction SilentlyContinue |
               Select-Object -First 1).OwningProcess
    if ($owning) {
        Stop-Process -Id $owning -Force
        Write-Output "[√] 按端口 18081 停止主机服务进程 $owning"
        $hostKilled = $true
    }
}

if (-not $hostKilled) { Write-Output "[i] 没有运行中的主机服务实例" }
