@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0.."
title Start All - QQ Assistant

if exist "data\PAUSE" (
    echo [i] paused by data\PAUSE, skip start
    exit /b 0
)

echo ============================================================
echo   [1/4] start protocol side (LuckyLillia)
echo ============================================================
powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort 7080 -State Listen -ErrorAction SilentlyContinue) { Write-Host '      already running, skip' } else { Start-Process -FilePath 'D:\Program\LuckyLillia\启动LuckyLillia.bat' -WindowStyle Hidden; Write-Host '      launched' }"

echo.
echo ============================================================
echo   [2/4] wait for OneBot 7001 (up to 180s)
echo ============================================================
powershell -NoProfile -Command "$ProgressPreference='SilentlyContinue'; for ($i=0; $i -lt 60; $i++) { try { $r = Invoke-WebRequest 'http://127.0.0.1:7001/get_login_info' -UseBasicParsing -TimeoutSec 3; if ($r.StatusCode -eq 200) { Write-Host ('      7001 ready after ' + (($i+1)*3) + 's'); exit 0 } } catch { }; Start-Sleep -Seconds 3 }; Write-Host '      timeout, continue anyway'; exit 0"

echo.
echo ============================================================
echo   [3/4] start business side (qq-assistant)
echo ============================================================
powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort 18080 -State Listen -ErrorAction SilentlyContinue) { Write-Host '      already running, skip' } else { Start-Process -FilePath '%~dp0start.bat' -WindowStyle Hidden; Write-Host '      launched' }"

echo.
echo ============================================================
echo   [4/4] start host service (18081)
echo ============================================================
powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort 18081 -State Listen -ErrorAction SilentlyContinue) { Write-Host '      already running, skip' } else { Start-Process -FilePath '%~dp0start_host.bat' -WindowStyle Hidden; Write-Host '      launched' }"

echo.
echo ============================================================
echo   done.  health: http://127.0.0.1:18080/health
echo          host  : http://127.0.0.1:18081/host/v1/status
echo          webui : http://127.0.0.1:7080
echo ============================================================
