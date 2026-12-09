' Double-click for the web UI with no terminal window at all. A .bat file always opens a console, even for a moment;
' this script has none. It runs web.bat hidden (window style 0).
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
shell.Run "cmd /c call " & Chr(34) & here & "\web.bat" & Chr(34), 0, False
