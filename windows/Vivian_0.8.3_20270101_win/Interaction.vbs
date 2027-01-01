Option Explicit
Dim fs, shell, base, exe, code
Set fs = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
base = fs.GetParentFolderName(WScript.ScriptFullName)
exe = fs.BuildPath(base, ".venv\Scripts\pythonw.exe")
shell.CurrentDirectory = base
code = shell.Run("""" & exe & """ -I -B -X utf8 scripts\interaction_preview.py", 0, True)
If code = 20 Then
    MsgBox "The isolated demo is already open.", 64, "Vivian"
ElseIf code <> 0 Then
    MsgBox "See reports\interaction\README.md for local diagnostics.", 48, "Vivian"
End If
