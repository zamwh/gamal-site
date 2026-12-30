# The device repair on a real Windows that has no sound driver and does not know the certificate authorities. The machines that build have no sound card, so the
# proof is that the maker's driver enters Windows' own store and names the ThinkPad T15's sound parts. (Hearing
# a voice needs the real laptop.)
$ErrorActionPreference = "Stop"
$b4 = @(Get-WindowsDriver -Online).Driver
Write-Host "drivers in the store before: $($b4.Count)"
$fix = if ($env:FIX) { $env:FIX } else { "installer\fix_devices.ps1" }
& "$PSScriptRoot\forget_authorities.ps1"
$t = Get-Date
powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File $fix -Quiet -NoWindow -Model 20S6CTO1WW
# the building machine itself needs them to go on talking to GitHub
Set-ItemProperty "HKLM:\SOFTWARE\Policies\Microsoft\SystemCertificates\AuthRoot" DisableRootAutoUpdate 0 -Type DWord
$log = Get-Content C:\ProgramData\GamalAlmshrqi\devices.log -Encoding UTF8 -Raw
Write-Host $log
Write-Host "took $([int]((Get-Date) - $t).TotalSeconds) s, code $LASTEXITCODE"
if ($log -notmatch "without a driver: \d+") { throw "the missing drivers were not counted" }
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
