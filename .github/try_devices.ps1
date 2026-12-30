# The device repair on a real Windows that has no sound driver and does not know the certificate authorities. The machines that build have no sound card, so two
# devices with the ThinkPad T15's own numbers are added: Windows must choose the maker's driver for them. (Hearing a voice needs the real laptop.)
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
function Sound { @(Get-CimInstance Win32_PnPSignedDriver | Where-Object { $_.HardWareID -match "VEN_10EC|DEV_02C8|DEV_A0C8" }) }
Write-Host "added codec:" ([Fake]::Add("GMCODEC", @("HDAUDIO\FUNC_01&VEN_10EC&DEV_0257&SUBSYS_17AA22B1&REV_1000", "HDAUDIO\FUNC_01&VEN_10EC&DEV_0257&SUBSYS_17AA22B1"))) "controller:" ([Fake]::Add("GMSST", @("PCI\VEN_8086&DEV_02C8&SUBSYS_22B117AA&CC_0401", "PCI\VEN_8086&DEV_02C8&CC_0401", "PCI\VEN_8086&DEV_02C8")))
pnputil /scan-devices | Out-Null; Start-Sleep 5
$dev = { Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -match "GMCODEC|GMSST" } }
& $dev | ForEach-Object { Write-Host "BEFORE" $_.InstanceId ([int]$_.ConfigManagerErrorCode) $_.FriendlyName }
$b4 = @(Get-WindowsDriver -Online -ErrorAction SilentlyContinue).Count
Write-Host "sound drivers before:" (Sound).Count "; drivers in the store:" $b4
$fix = if ($env:FIX) { $env:FIX } else { "installer\fix_devices.ps1" }
$t = Get-Date
powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File $fix -Quiet -NoWindow -Model 20S6CTO1WW
Write-Host "took" ([int]((Get-Date) - $t).TotalSeconds) "s, code $LASTEXITCODE"
& $dev | ForEach-Object { $i = $_; $v = Get-PnpDeviceProperty -InstanceId $i.InstanceId -KeyName DEVPKEY_Device_DriverInfPath, DEVPKEY_Device_DriverProvider, DEVPKEY_Device_DriverVersion, DEVPKEY_Device_DriverDesc -ErrorAction SilentlyContinue; Write-Host "AFTER" $i.InstanceId ([int]$i.ConfigManagerErrorCode) (($v | ForEach-Object { $_.Data }) -join " | ") }
$new = @(Get-WindowsDriver -Online | Where-Object { $_.ProviderName -match "Realtek|Intel|Lenovo|Dolby" })
$new | ForEach-Object { Write-Host "STORE" $_.Driver $_.ProviderName $_.ClassName $_.Version (Split-Path $_.OriginalFileName -Leaf) }
$codec = & $dev | Where-Object { $_.InstanceId -match "GMCODEC" }
$who = (Get-PnpDeviceProperty -InstanceId $codec.InstanceId -KeyName DEVPKEY_Device_DriverProvider).Data
if ($who -notmatch "Realtek") { throw "Windows did not take the maker's sound driver for the T15's codec: '$who'" }
Write-Host "THE T15'S SOUND DRIVER IS IN PLACE"
