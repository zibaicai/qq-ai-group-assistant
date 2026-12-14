' Hidden launcher for the persistent watcher (no window).
Set sh = CreateObject("WScript.Shell")
base = "D:\Program\Agent\qq-assistant"
sh.CurrentDirectory = base
sh.Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & base & "\watch.ps1""", 0, False
