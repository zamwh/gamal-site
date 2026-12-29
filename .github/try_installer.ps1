# Installs the finished installer on a clean Windows, opens the program and looks at its screens. Fails the build when it does not open.
# (On 25 Dec 2026 three installers were published with a program that opened on an empty window.)
$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force shots | Out-Null
$guid = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
function Wv2 {
  foreach ($k in "HKLM:\SOFTWARE\WOW6432Node", "HKLM:\SOFTWARE", "HKCU:\SOFTWARE") {
    $v = (Get-ItemProperty "$k\Microsoft\EdgeUpdate\Clients\$guid" -ErrorAction SilentlyContinue).pv
    if ($v -and $v -ne "0.0.0.0") { return $v }
  }
}
# A Windows without WebView2, like some Windows 10 computers (29 Dec 2026: the program opened there on a broken screen)
function RemoveWv2 {
  Get-Process msedgewebview2 -ErrorAction SilentlyContinue | Stop-Process -Force
  foreach ($b in "${env:ProgramFiles(x86)}\Microsoft\EdgeWebView\Application", "$env:LOCALAPPDATA\Microsoft\EdgeWebView\Application") {
    foreach ($u in Get-ChildItem "$b\*\Installer\setup.exe" -ErrorAction SilentlyContinue) {
      $lv = if ($b -like "$env:LOCALAPPDATA*") { "--user-level" } else { "--system-level" }
      $q = Start-Process $u.FullName -PassThru -ArgumentList "--uninstall", "--msedgewebview", $lv, "--verbose-logging", "--force-uninstall"
      $null = $q.WaitForExit(120000)
    }
  }
  foreach ($k in "HKLM:\SOFTWARE\WOW6432Node", "HKLM:\SOFTWARE", "HKCU:\SOFTWARE") { Remove-Item "$k\Microsoft\EdgeUpdate\Clients\$guid" -Recurse -Force -ErrorAction SilentlyContinue }
  if (Wv2) { throw "WebView2 could not be removed for the test" }
}
function Shot($n) {
  try {
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    $r = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
    $bmp = New-Object System.Drawing.Bitmap $r.Width, $r.Height
    [System.Drawing.Graphics]::FromImage($bmp).CopyFromScreen(0, 0, 0, 0, $bmp.Size)
    $bmp.Save("$pwd\shots\$n.png")
  } catch { Write-Host "no picture: $($_.Exception.Message)" }
}
# No internet for anything but the build's own runner, like a new computer that is not connected yet
function Net($on) {
  if ($on) { Set-NetFirewallProfile -All -DefaultOutboundAction Allow; Remove-NetFirewallRule -Group "try" -ErrorAction SilentlyContinue; return }
  Get-Process Runner.* | Where-Object Path | Select-Object -ExpandProperty Path -Unique | ForEach-Object { $null = New-NetFirewallRule -DisplayName "try $_" -Group "try" -Direction Outbound -Action Allow -Program $_ }
  Get-NetFirewallRule -Direction Outbound -Action Allow -Enabled True | Where-Object { $_.Group -ne "try" } | Disable-NetFirewallRule
  Set-NetFirewallProfile -All -Enabled True -DefaultOutboundAction Block
  foreach ($u in "https://go.microsoft.com", "https://msedge.api.cdp.microsoft.com", "http://1.1.1.1") {
    curl.exe -s -o NUL --max-time 8 $u
    if ($LASTEXITCODE -eq 0) { throw "the internet is still open: $u" }
  }
  Write-Host "NO INTERNET"
}
Write-Host "WebView2 on this Windows: $(Wv2)"
RemoveWv2
Write-Host "removed: '$(Wv2)'"
Net $false
$root = Join-Path $env:LOCALAPPDATA "GamalAlmshrqi"
$p = Start-Process -PassThru "Output\GamalAlmshrqi_Setup.exe" -ArgumentList "/VERYSILENT","/SUPPRESSMSGBOXES","/NORESTART","/CURRENTUSER","/MERGETASKS=`"!drivers`"","/LOG=shots\install.log"
$null = $p.Handle
if (!$p.WaitForExit(600000)) { throw "the installer did not finish" }      # not -Wait: that also waits for the program it opens
if ($p.ExitCode -ne 0) { Get-Content shots\install.log -Tail 40; throw "installer exit $($p.ExitCode)" }
if (!(Wv2)) { Get-Content shots\install.log -Tail 60; throw "the installer did not bring WebView2" }
Write-Host "the installer brought WebView2 $(Wv2) WITHOUT INTERNET"
$exe = Join-Path $env:LOCALAPPDATA "Programs\GamalAlmshrqi\GamalAlmshrqi.exe"
if (!(Test-Path $exe)) { throw "not installed: $exe" }
if (!(Get-Process GamalAlmshrqi -ErrorAction SilentlyContinue)) { Start-Process $exe }
$ok = $false
foreach ($i in 1..60) {
  Start-Sleep 2
  $g = Get-Process GamalAlmshrqi -ErrorAction SilentlyContinue
  if (!$g) { continue }
  $ports = Get-NetTCPConnection -State Listen -OwningProcess $g.Id -ErrorAction SilentlyContinue | Where-Object { $_.LocalPort -eq 8080 -or ($_.LocalPort -ge 8181 -and $_.LocalPort -le 8199) }
  foreach ($c in $ports) {
    try {
      $u = "http://127.0.0.1:$($c.LocalPort)"
      $a = Invoke-WebRequest "$u/pos/index.html" -UseBasicParsing -TimeoutSec 8
      $b = Invoke-WebRequest "$u/assets/logo_cut.png" -UseBasicParsing -TimeoutSec 8
      if ($a.StatusCode -eq 200 -and $a.RawContentLength -gt 200000 -and $b.StatusCode -eq 200) { $ok = $true; Write-Host "screens answer on $u : $($a.RawContentLength) bytes" }
    } catch { Write-Host "  $u $($_.Exception.Message)" }
  }
  if ($ok) { break }
}
Start-Sleep 25
$g = Get-Process GamalAlmshrqi -ErrorAction SilentlyContinue
$kids = Get-CimInstance Win32_Process -Filter "Name='msedgewebview2.exe'" -ErrorAction SilentlyContinue
Write-Host "program running: $([bool]$g)  window: '$($g.MainWindowTitle)' handle $($g.MainWindowHandle)  webview processes: $(@($kids).Count)"
Shot "screen"
Get-ChildItem $root -Recurse -Depth 2 -ErrorAction SilentlyContinue | Select-Object -First 30 | ForEach-Object { Write-Host "  $($_.FullName)" }
if (Test-Path "$root\code\launcher.log") { $l = Get-Content "$root\code\launcher.log"; $l | Write-Host; if ($l -match "crash") { throw "the program crashed" } }
if (!$ok) { throw "the screens did not answer" }
if (!$g) { throw "the program closed by itself" }
if (@($kids).Count -eq 0) { throw "no window was drawn" }
Write-Host "INSTALLED PROGRAM OPENS"
Stop-Process -Name GamalAlmshrqi -Force
Net $true

# the same computer when it disappears later: one clear message, no broken window
Start-Sleep 3
RemoveWv2
Start-Process $exe
$t = $null
foreach ($i in 1..30) { Start-Sleep 1; $g = Get-Process GamalAlmshrqi -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 }; if ($g) { break } }
Start-Sleep 3
Shot "message"
Add-Type @"
using System; using System.Text; using System.Runtime.InteropServices;
public class W { [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr FindWindow(string c, string t);
  [DllImport("user32.dll")] public static extern IntPtr GetDlgItem(IntPtr h, int id);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l); }
"@
$h = [W]::FindWindow("#32770", "جمال المشرقي للذهب والمجوهرات")
if ($h -eq [IntPtr]::Zero) { throw "no message was shown without WebView2" }
$b = New-Object System.Text.StringBuilder 600; $null = [W]::GetWindowText([W]::GetDlgItem($h, 0xFFFF), $b, 600)
if ("$b" -notmatch "WebView2") { throw "another message: $b" }
Write-Host "MESSAGE SHOWN"
# he presses OK: it installs, and the program opens by itself
$null = [W]::PostMessage($h, 0x0111, [IntPtr]1, [IntPtr]::Zero)
$ok = $false
foreach ($i in 1..100) {
  Start-Sleep 3
  if (!(Wv2)) { continue }
  Get-Process MicrosoftEdgeUpdate -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 } | ForEach-Object { $null = $_.CloseMainWindow() }     # its «done» window
  try { if ((Invoke-WebRequest "http://127.0.0.1:8080/pos/index.html" -UseBasicParsing -TimeoutSec 5).StatusCode -eq 200) { $ok = $true; break } } catch { }
}
Start-Sleep 12
Shot "after"
$n = @(Get-CimInstance Win32_Process -Filter "Name='msedgewebview2.exe'").Count
Write-Host "after OK: WebView2 $(Wv2), screens $ok, webview processes $n"
Get-Content "$root\code\launcher.log" | Write-Host
if (!$ok -or $n -eq 0) { throw "the program did not open by itself after installing WebView2" }
Write-Host "REPAIRED ITSELF AND OPENS"
Get-Process GamalAlmshrqi -ErrorAction SilentlyContinue | Stop-Process -Force

# Updates from the REAL server, on a Windows without the authorities behind the site's certificate (29 Dec 2026: no computer could fetch updates).
$pol = "HKLM:\SOFTWARE\Policies\Microsoft\SystemCertificates\AuthRoot"
New-Item $pol -Force | Out-Null
Set-ItemProperty $pol DisableRootAutoUpdate 1 -Type DWord
$n = 0
foreach ($st in "LocalMachine\Root", "LocalMachine\AuthRoot", "LocalMachine\CA", "CurrentUser\Root", "CurrentUser\AuthRoot", "CurrentUser\CA") {
  Get-ChildItem "Cert:\$st" -ErrorAction SilentlyContinue | Where-Object { $_.Subject -match "ISRG|Internet Security Research|Let's Encrypt|DST Root|Google Trust|GTS|GlobalSign|SSL\.com|SSL Corp" } | ForEach-Object { Remove-Item $_.PSPath -Force -ErrorAction SilentlyContinue; $n++ }
}
$plain = python -c "import urllib.request as u`ntry: u.urlopen(u.Request('https://almshrqigold.com/c',headers={'User-Agent':'GamalAlmshrqi/1.0'}),timeout=30); print('OPENED')`nexcept Exception as e: print(e)"
Write-Host "authorities removed: $n ; plain Python here says: $plain"
if ("$plain" -notmatch "CERTIFICATE_VERIFY_FAILED") { throw "this Windows still knows the authority: the test would prove nothing" }
function Copies { @(Get-ChildItem "$root\code" -Directory -Filter "r*" -ErrorAction SilentlyContinue | Where-Object { Test-Path "$($_.FullName)\release.json" }) }
function FetchesUpdate($secs) {                       # the program asks by itself 90 seconds after it opens
  for ($i = 0; $i -lt $secs; $i += 5) { if ((Copies).Count) { return $true }; Start-Sleep 5 }
  return $false
}
Get-ChildItem "$root\code" -Directory -Filter "r*" -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force
Start-Process $exe
if (!(FetchesUpdate 420)) { throw "the program could not fetch an update from the server" }
$new = (Copies)[-1].Name
Write-Host "UPDATE FETCHED WITHOUT AUTHORITIES: $new"
Stop-Process -Name GamalAlmshrqi -Force; Start-Sleep 3
# the fetched copy starts, and reaches the server too (it writes max_r again only after the server answered)
$sf = "$root\code\state.json"
$j = Get-Content $sf -Raw -Encoding UTF8 | ConvertFrom-Json
$j.PSObject.Properties.Remove("max_r")
[IO.File]::WriteAllText($sf, ($j | ConvertTo-Json -Depth 9))
Start-Process $exe
$again = $false
foreach ($i in 1..60) { Start-Sleep 5; try { if ((Get-Content $sf -Raw -Encoding UTF8 | ConvertFrom-Json).max_r) { $again = $true; break } } catch { } }
Shot "updated"
$started = [bool](Select-String -Path "$root\code\launcher.log" -Pattern "start $new " -Quiet)
Write-Host "the fetched copy $new started: $started ; it reaches the server: $again"
if (!$started) { throw "the fetched copy did not start" }
if (!$again -and !$env:TRY_BRANCH) { throw "the fetched copy cannot reach the server" }
Stop-Process -Name GamalAlmshrqi -Force -ErrorAction SilentlyContinue; Start-Sleep 3
# installing over an older copy: the new installer's own program must be the one that starts, and the shop's files stay
New-Item -ItemType Directory -Force "$root\code\r9999" | Out-Null
Set-Content "$root\code\r9999\release.json" '{"r": 9999, "files": []}'
$books = Get-ChildItem $root -File | ForEach-Object { $_.Name }
$p = Start-Process -PassThru "Output\GamalAlmshrqi_Setup.exe" -ArgumentList "/VERYSILENT","/SUPPRESSMSGBOXES","/NORESTART","/CURRENTUSER","/MERGETASKS=`"!drivers`""
$null = $p.Handle
if (!$p.WaitForExit(600000) -or $p.ExitCode -ne 0) { throw "installing over the old one failed" }
if (Test-Path "$root\code\r9999") { throw "the older copy stayed" }
$lost = $books | Where-Object { $_ -like "*.db" -and !(Test-Path "$root\$_") }
if ($lost -or !($books -like "*.db")) { throw "the shop's files: lost '$lost' of '$books'" }
Start-Sleep 20
if (!(Get-Process GamalAlmshrqi -ErrorAction SilentlyContinue)) { throw "the program did not open after installing over the old one" }
Write-Host "INSTALLED OVER THE OLD ONE: older copies gone, books kept ($($books -join ', '))"
Get-Process GamalAlmshrqi -ErrorAction SilentlyContinue | Stop-Process -Force
Set-ItemProperty $pol DisableRootAutoUpdate 0 -Type DWord
exit 0      # every failure above throws; without this the refused curl of Net would be the result
