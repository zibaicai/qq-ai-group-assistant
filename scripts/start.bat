@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0.."
title qq-assistant

del /q data\.stop >nul 2>&1
if not exist data mkdir data >nul 2>&1
if not exist logs mkdir logs >nul 2>&1

if not exist .env (
    echo [!] 未找到 .env，正在从 .env.example 复制...
    copy /y .env.example .env >nul
    echo [!] 请在弹出的记事本里填写 DEEPSEEK_API_KEY 后保存关闭
    notepad .env
)

powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort 18080 -State Listen -ErrorAction SilentlyContinue) { exit 1 } else { exit 0 }"
if errorlevel 1 (
    echo [!] 端口 18080 已被占用，服务可能已在运行。
    echo     查看状态: scripts\status.bat
    echo     重新启动: scripts\restart.bat
    echo.
    pause
    exit /b 1
)

:loop
if exist data\.stop (
    del /q data\.stop >nul 2>&1
    echo [i] 收到停止信号，服务不会自动重启。
    exit /b 0
)
rem 日志轮转：runtime.log 超过 10MB 归档到 logs\，最多保留 5 份
powershell -NoProfile -Command "$ErrorActionPreference='SilentlyContinue'; $f='logs/runtime.log'; if ((Test-Path $f) -and ((Get-Item $f).Length -gt 10MB)) { New-Item -ItemType Directory -Force logs | Out-Null; $d=Get-Date -Format 'yyyyMMdd-HHmmss'; Move-Item $f (\"logs\\runtime-$d.log\") -Force; Get-ChildItem logs -Filter 'runtime-*.log' | Sort-Object LastWriteTime -Descending | Select-Object -Skip 5 | Remove-Item -Force }"
echo.
echo ============================================================
echo   qq-assistant  %date% %time%
echo   健康检查: http://127.0.0.1:18080/health
echo   停止服务: 运行 scripts\stop.bat，或本窗口按两次 Ctrl+C
echo ============================================================
python -u main.py >> logs\runtime.log 2>&1
echo.
echo [服务已退出] 5 秒后自动重启；要彻底停止请运行 stop.bat
timeout /t 5 >nul
goto loop
