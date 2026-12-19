' M11: silent launcher for the VivianAgent desktop shell.
' Daily use: double-click this file (or the desktop shortcut).
' Debug use: native_app\run.cmd (console + full launcher output).
Option Explicit

Dim fso, shell, env, root, workspace, pythonw, scriptPath, command
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
root = fso.GetParentFolderName(WScript.ScriptFullName)
workspace = fso.GetParentFolderName(root)
Dim raven, marker, file
raven = workspace & "\raven"
marker = workspace & "\.fusion-dev\raven.txt"
If fso.FileExists(marker) Then
    Set file = fso.OpenTextFile(marker, 1)
    raven = Trim(file.ReadLine)
    file.Close
End If
pythonw = raven & "\.venv\Scripts\pythonw.exe"
scriptPath = root & "\launch_silent.pyw"
Set env = shell.Environment("PROCESS")
env("PYTHONPATH") = workspace
env("PYTHONUTF8") = "1"
shell.CurrentDirectory = workspace
command = """" & pythonw & """ """ & scriptPath & """"
' 1 = normal show (pythonw has no console); 0 would start the window minimized.
shell.Run command, 1, False
