@echo off
chcp 65001 >nul
cd /d "%~dp0.."
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0_stop.ps1"
echo.
echo 按任意键关闭...
pause >nul
