' Windows Startup wrapper for Stock Platform (Dashboard Server + Discord Bot)
' Installed into: %APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\StockPlatformAutoStart.vbs

Option Explicit

Dim fso, shell, targetVbs
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

' Copy this file to Windows Startup and replace targetVbs with your local absolute path to start_stock_platform.vbs
targetVbs = fso.BuildPath(fso.GetParentFolderName(WScript.ScriptFullName), "start_stock_platform.vbs")
If fso.FileExists(targetVbs) Then
    shell.Run "wscript.exe """ & targetVbs & """ --boot", 0, False
End If
