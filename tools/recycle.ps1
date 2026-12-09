# Moves a conversation to the Recycle Bin, for cli.bat's list and the web UI. -Transcript is the .jsonl file; the
# folder of the same name (subagents, long tool results) goes first, then the transcript, so a conversation that
# could not be removed whole stays listed.
param([Parameter(Mandatory)][string]$Transcript)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName Microsoft.VisualBasic
$beside = $Transcript -replace '\.jsonl$', ''
if (Test-Path -LiteralPath $beside -PathType Container) {
    [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory($beside, 'OnlyErrorDialogs', 'SendToRecycleBin')
}
[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile($Transcript, 'OnlyErrorDialogs', 'SendToRecycleBin')
