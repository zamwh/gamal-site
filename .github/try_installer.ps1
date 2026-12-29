# Installs the finished installer on a clean Windows, opens the program and looks at its screens. Fails the build when it does not open.
# (On 25 Dec 2026 three installers were published with a program that opened on an empty window.)
$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force shots | Out-Null
$root = Join-Path $env:LOCALAPPDATA "GamalAlmshrqi"
$p = Start-Process -PassThru "Output\GamalAlmshrqi_Setup.exe" -ArgumentList "/VERYSILENT","/SUPPRESSMSGBOXES","/NORESTART","/CURRENTUSER","/MERGETASKS=`"!drivers`"","/LOG=shots\install.log"
$null = $p.Handle
if (!$p.WaitForExit(240000)) { throw "the installer did not finish" }      # not -Wait: that also waits for the program it opens
if ($p.ExitCode -ne 0) { Get-Content shots\install.log -Tail 40; throw "installer exit $($p.ExitCode)" }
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
try {
  Add-Type -AssemblyName System.Windows.Forms, System.Drawing
  $r = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
  $bmp = New-Object System.Drawing.Bitmap $r.Width, $r.Height
  [System.Drawing.Graphics]::FromImage($bmp).CopyFromScreen(0, 0, 0, 0, $bmp.Size)
  $bmp.Save("$pwd\shots\screen.png")
} catch { Write-Host "no picture: $($_.Exception.Message)" }
Get-ChildItem $root -Recurse -Depth 2 -ErrorAction SilentlyContinue | Select-Object -First 30 | ForEach-Object { Write-Host "  $($_.FullName)" }
if (Test-Path "$root\code\launcher.log") { $l = Get-Content "$root\code\launcher.log"; $l | Write-Host; if ($l -match "crash") { throw "the program crashed" } }
if (!$ok) { throw "the screens did not answer" }
if (!$g) { throw "the program closed by itself" }
if (@($kids).Count -eq 0) { throw "no window was drawn" }
Write-Host "INSTALLED PROGRAM OPENS"
Stop-Process -Name GamalAlmshrqi -Force
