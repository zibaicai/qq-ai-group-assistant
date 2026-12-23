# QQ 助手常驻守护（单进程，内部循环，无窗口）。
# 由 watch.vbs 在登录时隐藏启动；每 120 秒检查一次 7080 / 7001 / 18080 / 18081。
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$root = Split-Path -Parent $PSScriptRoot
$logDir = Join-Path $root 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir 'supervisor.log'
$stamp = Join-Path $logDir '.last-restart'
$heartbeat = Join-Path $logDir '.watch-heartbeat'

# 单实例：用命名互斥体，避免误判其它命令行里含 watch.ps1 的进程
$mutex = New-Object System.Threading.Mutex($false, 'Global\qq-assistant-watch')
if (-not $mutex.WaitOne(0)) { exit 0 }

function Write-Log([string]$msg) {
    "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')  $msg" | Add-Content -Path $log -Encoding UTF8
}

function Test-Port([int]$p) {
    $c = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue
    return [bool]$c
}

function Rotate-Log {
    if ((Test-Path $log) -and ((Get-Item $log).Length -gt 5MB)) {
        Remove-Item "$log.3" -Force -ErrorAction SilentlyContinue
        Move-Item "$log.2" "$log.3" -Force -ErrorAction SilentlyContinue
        Move-Item "$log.1" "$log.2" -Force -ErrorAction SilentlyContinue
        Move-Item $log "$log.1" -Force -ErrorAction SilentlyContinue
    }
}

$watchStart = Get-Date
Write-Log "守护进程启动 pid=$PID"

while ($true) {
    try {
        Rotate-Log
        Set-Content -Path $heartbeat -Value (Get-Date -Format o) -Encoding UTF8

        # 开机保护：不足 6 分钟交给 autostart，避免双开
        $boot = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime
        if (((Get-Date) - $boot).TotalMinutes -lt 6) {
            Start-Sleep -Seconds 120
            continue
        }
        # 登录保护：守护启动后前 3 分钟不检查，等 start_all 把协议端拉起来
        if (((Get-Date) - $watchStart).TotalMinutes -lt 3) {
            Start-Sleep -Seconds 60
            continue
        }

        $p7080 = Test-Port 7080
        $p7001 = Test-Port 7001
        $p18080 = Test-Port 18080
        $p18081 = Test-Port 18081

        $canRestart = $true
        if (Test-Path $stamp) {
            if (((Get-Date) - (Get-Item $stamp).LastWriteTime).TotalMinutes -lt 5) { $canRestart = $false }
        }

        if (-not ($p7080 -and $p7001)) {
            Write-Log "协议端异常 7080=$p7080 7001=$p7001"
            if ($canRestart) {
                Get-CimInstance Win32_Process -Filter "Name='node.exe'" |
                    Where-Object { $_.CommandLine -match 'llbot' } |
                    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
                Get-Process -Name 'c3c85867a' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
                Start-Sleep -Seconds 3
                Start-Process -FilePath 'D:\Program\LuckyLillia\启动LuckyLillia.bat' -WindowStyle Hidden
                Set-Content -Path $stamp -Value (Get-Date -Format o) -Encoding UTF8
                Write-Log "已重启 LuckyLillia（5 分钟内不再重复）"
            } else {
                Write-Log "处于冷却窗口，跳过协议端重启"
            }
        }

        if (-not $p18080) {
            Write-Log "业务端未监听 18080，拉起 qq-assistant"
            Start-Process -FilePath (Join-Path $root 'scripts\start.bat') -WindowStyle Hidden
            Write-Log "已发起业务端启动"
        }
        if (-not $p18081) {
            $hostLoop = Get-CimInstance Win32_Process -Filter "Name='cmd.exe'" |
                Where-Object { $_.CommandLine -match 'start_host\.bat' }
            if (-not $hostLoop) {
                Write-Log "主机服务未监听 18081，拉起 start_host.bat"
                Start-Process -FilePath (Join-Path $root 'scripts\start_host.bat') -WindowStyle Hidden
                Write-Log "已发起主机服务启动"
            }
        }
    } catch {
        Write-Log ("循环异常：" + $_.Exception.Message)
    }
    Start-Sleep -Seconds 120
}
