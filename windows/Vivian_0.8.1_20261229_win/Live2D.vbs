Option Explicit
Dim fs, shell, base, exe, code
Set fs = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
base = fs.GetParentFolderName(WScript.ScriptFullName)
exe = fs.BuildPath(base, ".venv\Scripts\pythonw.exe")
shell.CurrentDirectory = base
code = shell.Run("""" & exe & """ -I -B -X utf8 scripts\live2d_preview.py", 0, True)
If code = 20 Then
    MsgBox "The Live2D demo workspace is already open.", 64, "Vivian Live2D"
ElseIf code <> 0 Then
    MsgBox "Live2D preview could not start. See reports\live2d\README.md", 48, "Vivian Live2D"
End If
