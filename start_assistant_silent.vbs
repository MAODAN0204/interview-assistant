Option Explicit

Dim fso, shell, baseDir, pythonwPath, scriptPath, cmd
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
pythonwPath = baseDir & "\.venv\Scripts\pythonw.exe"
scriptPath = baseDir & "\interview_assistant.py"

If Not fso.FileExists(pythonwPath) Then
    MsgBox "pythonw.exe not found: " & pythonwPath, vbCritical, "Start Failed"
    WScript.Quit 1
End If

If Not fso.FileExists(scriptPath) Then
    MsgBox "Script not found: " & scriptPath, vbCritical, "Start Failed"
    WScript.Quit 1
End If

shell.CurrentDirectory = baseDir
cmd = Chr(34) & pythonwPath & Chr(34) & " " & Chr(34) & scriptPath & Chr(34)
shell.Run cmd, 0, False