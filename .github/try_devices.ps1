# The device repair on a real Windows that has no sound driver and does not know the certificate authorities. The machines that build have no sound card, so the
# proof is that the maker's driver enters Windows' own store and names the ThinkPad T15's sound parts. One made-up device without any driver shows that a missing
# one is seen. (A made-up sound card is not used: a real driver tried to run it and the machine froze. Hearing a voice needs the real laptop.)
$ErrorActionPreference = "Stop"
Add-Type -TypeDefinition @'
using System; using System.Runtime.InteropServices; using System.Text;
public static class Fake {
  [StructLayout(LayoutKind.Sequential)] struct D { public int cb; public Guid g; public int inst; public IntPtr r; }
  [DllImport("setupapi.dll", SetLastError=true)] static extern IntPtr SetupDiCreateDeviceInfoList(ref Guid g, IntPtr w);
  [DllImport("setupapi.dll", SetLastError=true, CharSet=CharSet.Unicode)] static extern bool SetupDiCreateDeviceInfoW(IntPtr s, string n, ref Guid g, string desc, IntPtr w, int f, ref D d);
  [DllImport("setupapi.dll", SetLastError=true, CharSet=CharSet.Unicode)] static extern bool SetupDiSetDeviceRegistryPropertyW(IntPtr s, ref D d, int p, byte[] b, int n);
  [DllImport("setupapi.dll", SetLastError=true)] static extern bool SetupDiCallClassInstaller(int f, IntPtr s, ref D d);
  public static int Add(string name, string[] ids) {
    Guid g = Guid.Empty; IntPtr s = SetupDiCreateDeviceInfoList(ref g, IntPtr.Zero); D d = new D(); d.cb = Marshal.SizeOf(typeof(D));
    if (!SetupDiCreateDeviceInfoW(s, name, ref g, name, IntPtr.Zero, 1, ref d)) return Marshal.GetLastWin32Error();
    byte[] b = Encoding.Unicode.GetBytes(string.Join("\0", ids) + "\0\0");
    if (!SetupDiSetDeviceRegistryPropertyW(s, ref d, 1, b, b.Length)) return Marshal.GetLastWin32Error();
    if (!SetupDiCallClassInstaller(0x19, s, ref d)) return Marshal.GetLastWin32Error();
    return 0; }
}
'@

Write-Host "made-up device:" ([Fake]::Add("GMNONE", @("GAMAL\NO_DRIVER_FOR_THIS")))
$b4 = @(Get-WindowsDriver -Online).Driver
Write-Host "drivers in the store before: $($b4.Count)"
$fix = if ($env:FIX) { $env:FIX } else { "installer\fix_devices.ps1" }
$t = Get-Date
powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File $fix -Quiet -NoWindow -Model 20S6CTO1WW
Write-Host "took $([int]((Get-Date) - $t).TotalSeconds) s, code $LASTEXITCODE"
$log = Get-Content C:\ProgramData\GamalAlmshrqi\devices.log -Encoding UTF8 -Raw
if ($log -notmatch "NO_DRIVER_FOR_THIS") { throw "a device without a driver was not seen" }
if ($log -notmatch "Lenovo's sound driver: ok") { throw "the maker's driver was not installed" }
$new = @(Get-WindowsDriver -Online | Where-Object { $b4 -notcontains $_.Driver })
$codec = 0; $mic = 0
foreach ($d in $new) {
  $ids = @((Get-WindowsDriver -Online -Driver $d.Driver).HardwareId)
  $c = @($ids | Where-Object { $_ -match "VEN_10EC&DEV_0257.*17AA" }).Count; $m = @($ids | Where-Object { $_ -match "DEV_(02C8|06C8)" }).Count
  $codec += $c; $mic += $m
  Write-Host "STORE $($d.Driver) $($d.ProviderName) $($d.ClassName) $($d.Version) $(Split-Path $d.OriginalFileName -Leaf) signed=$($d.DriverSignature) codec=$c mic=$m"
}
Write-Host "names the T15's codec: $codec ; names its microphone controller: $mic"
if (!$codec) { throw "the driver does not know the T15's sound part" }
Write-Host "THE T15'S SOUND DRIVER IS IN WINDOWS"
