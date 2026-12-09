# For the web UI: opens the Windows folder dialog and prints the chosen path (nothing when cancelled).
# The start folder comes in $env:BRIDGE_PICK_START. Run with -STA.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;

public static class FolderPicker {
    [ComImport, Guid("DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7")] class FileOpenDialog {}

    [ComImport, Guid("43826D1E-E718-42EE-BC55-A1E261C37BFE"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IShellItem {
        void BindToHandler(IntPtr pbc, ref Guid bhid, ref Guid riid, out IntPtr ppv);
        void GetParent(out IShellItem parent);
        void GetDisplayName(uint sigdn, [MarshalAs(UnmanagedType.LPWStr)] out string name);
    }

    [ComImport, Guid("42F85136-DB7E-439C-85F1-E4075D135FC8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IFileDialog {
        [PreserveSig] int Show(IntPtr parent);
        void SetFileTypes(uint count, IntPtr types);
        void SetFileTypeIndex(uint index);
        void GetFileTypeIndex(out uint index);
        void Advise(IntPtr events, out uint cookie);
        void Unadvise(uint cookie);
        void SetOptions(uint options);
        void GetOptions(out uint options);
        void SetDefaultFolder(IShellItem item);
        void SetFolder(IShellItem item);
        void GetFolder(out IShellItem item);
        void GetCurrentSelection(out IShellItem item);
        void SetFileName([MarshalAs(UnmanagedType.LPWStr)] string name);
        void GetFileName([MarshalAs(UnmanagedType.LPWStr)] out string name);
        void SetTitle([MarshalAs(UnmanagedType.LPWStr)] string title);
        void SetOkButtonLabel([MarshalAs(UnmanagedType.LPWStr)] string text);
        void SetFileNameLabel([MarshalAs(UnmanagedType.LPWStr)] string text);
        void GetResult(out IShellItem item);
    }

    [DllImport("shell32.dll", CharSet = CharSet.Unicode)]
    static extern int SHCreateItemFromParsingName(string path, IntPtr context, ref Guid iid, out IShellItem item);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();

    // Returns the folder, or null when the user cancels.
    public static string Pick(string start) {
        var dialog = (IFileDialog)new FileOpenDialog();
        uint options;
        dialog.GetOptions(out options);
        dialog.SetOptions(options | 0x20 | 0x40 | 0x8);  // pick folders, file system only, keep the working folder
        dialog.SetTitle("Select folder");
        if (!string.IsNullOrEmpty(start) && System.IO.Directory.Exists(start)) {
            var iid = typeof(IShellItem).GUID;
            IShellItem item;
            if (SHCreateItemFromParsingName(start, IntPtr.Zero, ref iid, out item) == 0) dialog.SetFolder(item);
        }
        int result = dialog.Show(GetForegroundWindow());  // the browser is in front: the dialog opens over it
        if (result == unchecked((int)0x800704C7)) return null;
        Marshal.ThrowExceptionForHR(result);
        IShellItem chosen;
        dialog.GetResult(out chosen);
        string path;
        chosen.GetDisplayName(0x80058000, out path);
        return path;
    }
}
'@
try {
    $path = [FolderPicker]::Pick($env:BRIDGE_PICK_START)
}
catch {
    # The old tree dialog, when the modern one cannot start.
    Add-Type -AssemblyName System.Windows.Forms
    $owner = New-Object Windows.Forms.Form -Property @{ TopMost = $true }
    $dialog = New-Object Windows.Forms.FolderBrowserDialog
    $dialog.SelectedPath = $env:BRIDGE_PICK_START
    $path = if ($dialog.ShowDialog($owner) -eq 'OK') { $dialog.SelectedPath }
}
if ($path) { [Console]::Out.Write($path) }
