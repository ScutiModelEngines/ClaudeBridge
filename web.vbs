' Double-click for the web UI with no terminal window at all. A .bat file always opens a console, even for a moment;
' this script has none. It runs web.bat hidden (window style 0).
' Windows uses its script icon for this file. Use ClaudeBridge Web.lnk for a branded launcher.
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
' Arguments ("start <port>", from the claudebridge:// link) go on to web.bat.
extra = ""
For Each argument In WScript.Arguments
    extra = extra & " " & argument
Next
shell.Run "cmd /c call " & Chr(34) & here & "\web.bat" & Chr(34) & extra, 0, False
