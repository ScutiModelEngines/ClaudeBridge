# Runs the notification icon on its own Windows message loop. Standard input closes when the bridge exits.
param([Parameter(Mandatory)][int]$Port)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms, System.Drawing

$url = "http://127.0.0.1:$Port/web/"
$iconPath = Join-Path (Split-Path $PSScriptRoot) 'web\logo.ico'
$tray = [Windows.Forms.NotifyIcon]::new()
$menu = [Windows.Forms.ContextMenuStrip]::new()
$timer = [Windows.Forms.Timer]::new()
$inputStream = [Console]::OpenStandardInput()
$icon = $null

try {
    $openBridge = { Start-Process $url }
    $open = $menu.Items.Add('&Open ClaudeBridge')
    $open.Add_Click($openBridge)
    $stop = $menu.Items.Add('&Stop ClaudeBridge')
    $stop.Add_Click({
        [Console]::WriteLine('stop')
        [Windows.Forms.Application]::Exit()
    })

    $tray.Text = 'ClaudeBridge'
    $tray.ContextMenuStrip = $menu
    $tray.Add_DoubleClick($openBridge)
    if (Test-Path -LiteralPath $iconPath -PathType Leaf) {
        $icon = [Drawing.Icon]::new($iconPath)
        $tray.Icon = $icon
    } else {
        $tray.Icon = [Drawing.SystemIcons]::Application
    }

    $bridgeExit = $inputStream.ReadAsync([byte[]]::new(1), 0, 1)
    $timer.Interval = 500
    $timer.Add_Tick({
        if ($bridgeExit.IsCompleted) { [Windows.Forms.Application]::Exit() }
    })
    $timer.Start()
    $tray.Visible = $true
    [Windows.Forms.Application]::Run()
} finally {
    $tray.Dispose()
    $timer.Dispose()
    $menu.Dispose()
    $inputStream.Dispose()
    if ($icon) { $icon.Dispose() }
}
