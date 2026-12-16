@echo off
chcp 65001 >nul
cd /d "%~dp0.."
echo [*] 停止旧实例...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0_stop.ps1"
timeout /t 1 >nul
echo [*] 在新窗口启动...
start "" "%~dp0start.bat"
timeout /t 2 >nul
echo [√] 已发起启动，2 秒后检查健康状态
powershell -NoProfile -Command "$ProgressPreference='SilentlyContinue'; try { (Invoke-WebRequest -Uri 'http://127.0.0.1:18080/health' -UseBasicParsing -TimeoutSec 3).Content } catch { '服务尚未就绪，稍等几秒再运行 scripts\status.bat' }"
echo.
pause
