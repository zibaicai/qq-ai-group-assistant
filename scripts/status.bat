@echo off
chcp 65001 >nul
cd /d "%~dp0.."
powershell -NoProfile -Command "$ProgressPreference='SilentlyContinue'; try { (Invoke-WebRequest -Uri 'http://127.0.0.1:18080/health' -UseBasicParsing -TimeoutSec 3).Content } catch { '服务未响应：可能没启动，或端口不是 18080（见 .env）' }"
echo.
pause
