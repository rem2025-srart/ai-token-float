# 生成开始菜单、桌面和项目目录里的快捷方式。双击图标即可打开，不经过 run.bat。
$ErrorActionPreference = "Stop"

$code = @"
using System;
using System.Runtime.InteropServices;
using System.Text;

public static class FloatShortcut {
  [StructLayout(LayoutKind.Sequential, Pack = 4)]
  public struct PropertyKey {
    public Guid fmtid;
    public uint pid;
  }
  [StructLayout(LayoutKind.Explicit)]
  public struct PropVariant {
    [FieldOffset(0)] public ushort vt;
    [FieldOffset(8)] public IntPtr pointer;
  }
  [ComImport, Guid("00021401-0000-0000-C000-000000000046")]
  class ShellLink {}
  [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("000214F9-0000-0000-C000-000000000046")]
  interface IShellLinkW {
    void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszFile, int cch, IntPtr pfd, uint flags);
    void GetIDList(out IntPtr ppidl);
    void SetIDList(IntPtr pidl);
    void GetDescription([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszName, int cch);
    void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string pszName);
    void GetWorkingDirectory([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszDir, int cch);
    void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string pszDir);
    void GetArguments([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszArgs, int cch);
    void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string pszArgs);
    void GetHotkey(out short hotkey);
    void SetHotkey(short hotkey);
    void GetShowCmd(out int showCmd);
    void SetShowCmd(int showCmd);
    void GetIconLocation([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszIcon, int cch, out int index);
    void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string pszIcon, int index);
    void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string pszPathRel, uint reserved);
    void Resolve(IntPtr hwnd, uint flags);
    void SetPath([MarshalAs(UnmanagedType.LPWStr)] string pszFile);
  }
  [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99")]
  interface IPropertyStore {
    void GetCount(out uint count);
    void GetAt(uint index, out PropertyKey key);
    void GetValue(ref PropertyKey key, out PropVariant value);
    void SetValue(ref PropertyKey key, ref PropVariant value);
    void Commit();
  }
  [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("0000010B-0000-0000-C000-000000000046")]
  interface IPersistFile {
    void GetClassID(out Guid classId);
    [PreserveSig] int IsDirty();
    void Load([MarshalAs(UnmanagedType.LPWStr)] string filename, uint mode);
    void Save([MarshalAs(UnmanagedType.LPWStr)] string filename, bool remember);
    void SaveCompleted([MarshalAs(UnmanagedType.LPWStr)] string filename);
    void GetCurFile([MarshalAs(UnmanagedType.LPWStr)] out string filename);
  }
  [DllImport("ole32.dll")]
  static extern int PropVariantClear(ref PropVariant value);

  public static void Create(string path, string target, string arguments, string workDir, string icon, string appId) {
    var link = (IShellLinkW)new ShellLink();
    link.SetPath(target);
    link.SetArguments(arguments);
    link.SetWorkingDirectory(workDir);
    link.SetDescription("AI Token 浮窗");
    link.SetShowCmd(1);
    link.SetIconLocation(icon, 0);
    var store = (IPropertyStore)link;
    var key = new PropertyKey { fmtid = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), pid = 5 };
    var value = new PropVariant { vt = 31, pointer = Marshal.StringToCoTaskMemUni(appId) };
    try {
      store.SetValue(ref key, ref value);
      store.Commit();
    } finally {
      PropVariantClear(ref value);
    }
    ((IPersistFile)link).Save(path, true);
  }
}
"@
Add-Type -TypeDefinition $code

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$py = Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\pythonw.exe"
if (-not (Test-Path -LiteralPath $py)) {
  $fallback = Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"
  if (Test-Path -LiteralPath $fallback) { $py = $fallback } else { throw "找不到 pythonw.exe" }
}
$icon = Join-Path $root "assets\app.ico"
$app = Join-Path $root "app.py"
$desktop = [Environment]::GetFolderPath("Desktop")
$start = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
$targets = @(
  (Join-Path $root "AI Token 浮窗.lnk"),
  (Join-Path $desktop "AI Token 浮窗.lnk"),
  (Join-Path $start "AI Token 浮窗.lnk")
)
foreach ($path in $targets) {
  [FloatShortcut]::Create($path, $py, "`"$app`"", $root, $icon, "Srart.AITokenFloat")
  Write-Output $path
}
