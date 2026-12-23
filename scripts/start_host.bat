@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0.."
title xiaolanyu-host
del /q data\.stop_host >nul 2>&1
if not exist data mkdir data >nul 2>&1
if not exist logs mkdir logs >nul 2>&1
powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort 18081 -State Listen -ErrorAction SilentlyContinue) { exit 1 } else { exit 0 }"
if errorlevel 1 (
    echo [!] port 18081 already in use; host service may be running.
    exit /b 1
)
:loop
if exist data\.stop_host (
    del /q data\.stop_host >nul 2>&1
    echo [i] stop flag received; host service will not restart.
    exit /b 0
)
echo.
echo ============================================================
echo   xiaolanyu host service  %date% %time%
echo   status: http://127.0.0.1:18081/host/v1/status
echo ============================================================
python -u host_service.py >> logs\host_service.log 2>&1
echo.
echo [host exited] restarting in 5 seconds; run scripts\stop.bat to stop
timeout /t 5 >nul
goto loop