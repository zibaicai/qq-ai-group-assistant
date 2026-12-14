' Hidden launcher for start_all.bat; output goes to logs\start.log
Set sh = CreateObject("WScript.Shell")
base = "D:\Program\Agent\qq-assistant"
sh.CurrentDirectory = base
sh.Run "cmd /c " & base & "\start_all.bat >> " & base & "\logs\start.log 2>&1", 0, False
