' Arx Clips Local launcher: starts the app with no console window.
' Double-click: start if needed and open the browser. With /background: start only.
Dim fso, sh, here, ps, args
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
here = fso.GetParentFolderName(WScript.ScriptFullName)
ps = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & here & "\start.ps1"""
args = ""
If WScript.Arguments.Count > 0 Then
  If LCase(WScript.Arguments(0)) = "/background" Then args = " -NoBrowser"
End If
sh.Run ps & args, 0, False
