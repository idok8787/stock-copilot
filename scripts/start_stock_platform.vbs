' Silent background launcher for Stock Platform (Dashboard Server + Discord Bot)
' Double-click to start immediately, or pass "--boot" from Windows Startup for an 8s network grace delay.

Option Explicit

Dim fso, shell, scriptDir, projectRoot, supervisorScript
Dim pythonwPath, candidate1, candidate2, delayArg, i, cmd

Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
projectRoot = fso.GetParentFolderName(scriptDir)
supervisorScript = fso.BuildPath(scriptDir, "run_platform_services.py")

Dim localAppData
localAppData = shell.ExpandEnvironmentStrings("%LOCALAPPDATA%")
candidate1 = localAppData & "\Python\bin\pythonw.exe"
candidate2 = localAppData & "\Python\pythoncore-3.14-64\pythonw.exe"

If fso.FileExists(candidate1) Then
    pythonwPath = candidate1
ElseIf fso.FileExists(candidate2) Then
    pythonwPath = candidate2
Else
    pythonwPath = "pythonw.exe"
End If

delayArg = "--delay 0"
For i = 0 To WScript.Arguments.Count - 1
    If LCase(WScript.Arguments(i)) = "--boot" Then
        delayArg = "--delay 8"
    End If
Next

shell.CurrentDirectory = projectRoot
cmd = """" & pythonwPath & """ """ & supervisorScript & """ " & delayArg

' Window style 0 = completely hidden, False = do not block caller
shell.Run cmd, 0, False
