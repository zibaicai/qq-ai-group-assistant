' Hidden launcher for start_all.bat; output goes to logs\start.log
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
base = fso.GetParentFolderName(scriptDir)
If Not fso.FolderExists(base & "\logs") Then fso.CreateFolder(base & "\logs")
sh.CurrentDirectory = base
sh.Run "cmd /c " & scriptDir & "\start_all.bat >> " & base & "\logs\start.log 2>&1", 0, False