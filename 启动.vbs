' 双击启动（无命令窗口）。优先用便携版内置的 runtime\python，开发包退回 ..\.venv
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
pyw = dir & "..\runtime\python\pythonw.exe"
If Not fso.FileExists(pyw) Then pyw = dir & "..\.venv\Scripts\pythonw.exe"
If Not fso.FileExists(pyw) Then
  MsgBox "找不到 Python 环境：" & pyw, 16, "东岳游隼-Basalt-快速启动器"
  WScript.Quit 1
End If
sh.CurrentDirectory = dir
sh.Run """" & pyw & """ """ & dir & "launcher.py""", 0, False
