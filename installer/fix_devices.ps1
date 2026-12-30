# The microphone and the missing drivers of this computer (30 Dec 2026). Runs as administrator, from install_drivers.bat or its own shortcut.
#   1. Windows' sound services on, sound devices that were switched off back on.
#   2. No working microphone on a Lenovo: the maker's own sound driver for this exact model, from Lenovo's official list, checked by its fingerprint.
#   3. Any other device without a driver: Microsoft's own driver for it, through Windows Update.
# Nothing is ever removed, and a computer whose microphone works is left as it is. Log: C:\ProgramData\GamalAlmshrqi\devices.log
param([switch]$Quiet, [switch]$Force, [string]$Model = "", [switch]$NoWindow)
$ErrorActionPreference = "Continue"
$ProgressPreference = "SilentlyContinue"
$dir = Join-Path $env:ProgramData "GamalAlmshrqi"
New-Item -ItemType Directory -Force $dir | Out-Null
$logf = Join-Path $dir "devices.log"
$work = Join-Path $dir "drivers"
$roots = @("$PSScriptRoot\_internal\assets\roots.pem", "$PSScriptRoot\..\assets\roots.pem") | Where-Object { Test-Path $_ } | Select-Object -First 1
$win = $null; $lab = $null
function Log($t) { $l = "{0:yyyy-MM-dd HH:mm:ss} {1}" -f (Get-Date), $t; Add-Content $logf $l -Encoding UTF8; Write-Host $l }
function Say($t) {
  if ($NoWindow) { return }
  if (!$script:win) {
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    $w = New-Object Windows.Forms.Form -Property @{ Text = "جمال المشرقي"; Width = 520; Height = 170; StartPosition = "CenterScreen"; RightToLeft = "Yes"; RightToLeftLayout = $true; MaximizeBox = $false; FormBorderStyle = "FixedDialog"; ControlBox = $false; BackColor = "#fbf6ea" }
    $script:lab = New-Object Windows.Forms.Label -Property @{ Dock = "Fill"; TextAlign = "MiddleCenter"; Font = (New-Object Drawing.Font("Segoe UI", 13)) }
    $w.Controls.Add($script:lab); $w.Show(); $script:win = $w
  }
  $script:lab.Text = $t; [Windows.Forms.Application]::DoEvents()
}
function Done($t) {
  if ($script:win) { $script:win.Close() }
  if (!$NoWindow) { Add-Type -AssemblyName System.Windows.Forms; $o = [Windows.Forms.MessageBoxOptions]"RightAlign, RtlReading"; [void][Windows.Forms.MessageBox]::Show($t, "جمال المشرقي", "OK", "Information", "Button1", $o) }
}
function Fetch($url, $to, $size = 0) {           # small list or big driver: goes on from where a cut line stopped
  for ($i = 1; $i -le 40; $i++) {
    $a = @("-sSL", "--fail", "--connect-timeout", "20", "--speed-limit", "200", "--speed-time", "40", "-o", $to)
    if ($size -and (Test-Path $to)) { if ((Get-Item $to).Length -ge $size) { return $true }; $a += @("-C", "-") }
    if ($roots -and ($i % 2 -eq 0)) { $a += @("--cacert", $roots) }          # a Windows without certificate authorities: the program's own list
    $p = Start-Process curl.exe -ArgumentList (($a + $url | ForEach-Object { '"' + $_ + '"' }) -join " ") -PassThru -WindowStyle Hidden -RedirectStandardError "$to.err"
    $null = $p.Handle
    while (!$p.WaitForExit(500)) { if ($size) { $n = if (Test-Path $to) { (Get-Item $to).Length } else { 0 }; Say ("ننزّل تعريف الصوت من لينوفو: {0}%`nلا تقفل الجهاز" -f [int](100 * $n / $size)) } }
    if ($p.ExitCode -eq 0) { Remove-Item "$to.err" -ErrorAction SilentlyContinue; return $true }
    if ($i -le 4 -or $i % 10 -eq 0) { Log "download $i code $($p.ExitCode): $((Get-Content "$to.err" -Raw -ErrorAction SilentlyContinue) -replace '\s+', ' ')" }
    Start-Sleep ([Math]::Min(2 * $i, 15))
  }
  return $false
}
function Mics {                                  # the microphones Windows can record from now
  @(Get-ChildItem "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\Capture" -ErrorAction SilentlyContinue | Where-Object { (($_ | Get-ItemProperty -ErrorAction SilentlyContinue).DeviceState -band 0xF) -eq 1 }).Count
}
function Devices { @(Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue) }
function Broken { @(Devices | Where-Object { [int]$_.ConfigManagerErrorCode -in 1, 10, 18, 28, 31, 32, 37, 39, 40 -and $_.InstanceId -notlike "SWD*" }) }
function LenovoSound($mt) {
  $os = if ([Environment]::OSVersion.Version.Build -ge 22000) { "Win11", "Win10" } else { "Win10", "Win11" }
  foreach ($v in $os) {
    $x = Join-Path $work "list.xml"
    if (!(Fetch "https://download.lenovo.com/catalog/${mt}_$v.xml" $x)) { continue }
    $c = New-Object Xml; try { $c.Load($x) } catch { continue }
    foreach ($p in @($c.packages.package) | Where-Object { $_.category -eq "Audio" }) {
      $d = Join-Path $work "package.xml"
      if ($p.location -notmatch "^https://download\.lenovo\.com/" -or !(Fetch $p.location $d)) { continue }
      if ((Get-FileHash $d -Algorithm SHA256).Hash -ne $p.checksum.'#text') { Log "list entry with a wrong fingerprint: $($p.location)"; continue }
      $q = New-Object Xml; $q.Load($d); $g = $q.Package
      $t = @($g.Title.Desc)[0].'#text'
      if ($t -match "Dock|USB" -or $t -notmatch "Audio") { continue }        # the laptop's own sound, not a docking station's
      $f = @($g.Files.Installer.File)[0]
      Log "Lenovo $mt ($v): $t version $($g.version), $($f.Name)"
      return [pscustomobject]@{ Url = ($p.location -replace '[^/]+$', '') + $f.Name; Name = $f.Name; Size = [int64]$f.Size; Sha = $f.CRC; Title = $t; Version = $g.version }
    }
  }
}
function InstallSound($s) {
  $exe = Join-Path $work $s.Name
  if ((Get-PSDrive $dir.Substring(0, 1)).Free -lt 3GB) { Log "not enough room"; return "room" }
  if (!(Fetch $s.Url $exe $s.Size)) { return "net" }
  if ((Get-FileHash $exe -Algorithm SHA256).Hash -ne $s.Sha) { Log "the driver's fingerprint is wrong: thrown away"; Remove-Item $exe -Force; return "net" }
  $sg = Get-AuthenticodeSignature $exe
  Log "fingerprint right; signed: $($sg.Status) $($sg.SignerCertificate.Subject -replace ',.*')"
  if ($sg.Status -in "HashMismatch", "NotSigned" -or $sg.SignerCertificate.Subject -notmatch "Lenovo") { Remove-Item $exe -Force; return "net" }
  Say "نركّب تعريف الصوت`nممكن ياخذ كم دقيقة"
  $out = Join-Path $work "files"
  Remove-Item $out -Recurse -Force -ErrorAction SilentlyContinue
  $p = Start-Process $exe -ArgumentList "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR=`"$out`" /EXTRACT=`"YES`"" -PassThru; $null = $p.Handle
  if (!$p.WaitForExit(600000)) { $p.Kill(); return "unpack" }
  $n = @(Get-ChildItem $out -Recurse -Filter *.inf -ErrorAction SilentlyContinue).Count
  if (!$n) { Log "nothing came out of the package (code $($p.ExitCode))"; return "unpack" }
  $r = & pnputil.exe /add-driver "$out\*.inf" /subdirs /install 2>&1
  Log "drivers in the package: $n ; pnputil $LASTEXITCODE ; $(($r | Select-Object -Last 3) -join ' / ')"
  & pnputil.exe /scan-devices | Out-Null
  Remove-Item $out, $exe -Recurse -Force -ErrorAction SilentlyContinue
  return "ok"
}
function FromMicrosoft($devs) {                  # each device without a driver, by its own number; never BIOS or firmware
  $ids = @($devs | ForEach-Object { $_.HardwareID; $_.CompatibleID } | Where-Object { $_ })
  if (!$ids) { return 0 }
  try {
    $s = New-Object -ComObject Microsoft.Update.Session; $q = $s.CreateUpdateSearcher()
    $q.ServiceID = "7971f918-a847-4430-9279-4a52d1efe18d"; $q.SearchScope = 1; $q.ServerSelection = 3
    $r = $q.Search("IsInstalled=0 and Type='Driver'")
    $pick = New-Object -ComObject Microsoft.Update.UpdateColl
    foreach ($u in $r.Updates) { if ($u.DriverClass -notmatch "Firmware" -and $u.DriverHardwareID -and ($ids -contains $u.DriverHardwareID)) { [void]$pick.Add($u); Log "Microsoft: $($u.Title)" } }
    Log "Windows Update: $($r.Updates.Count) offered, $($pick.Count) wanted"
    if (!$pick.Count) { return 0 }
    Say "نركّب التعريفات الناقصة من مايكروسوفت`nممكن ياخذ كم دقيقة"
    $d = $s.CreateUpdateDownloader(); $d.Updates = $pick; [void]$d.Download()
    $i = $s.CreateUpdateInstaller(); $i.Updates = $pick; [void]$i.Install()
    return $pick.Count
  } catch { Log "Windows Update: $($_.Exception.Message)"; return 0 }
}

$one = New-Object Threading.Mutex($false, "Global\GamalFixDevices")
if (!$one.WaitOne(0)) { return }
Remove-Item $work -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force $work | Out-Null
$cs = Get-CimInstance Win32_ComputerSystem; $pr = Get-CimInstance Win32_ComputerSystemProduct
Log "---- $($cs.Manufacturer) $($pr.Name) $($pr.Version) ; Windows $([Environment]::OSVersion.Version.Build)"
foreach ($v in "AudioEndpointBuilder", "Audiosrv") { Set-Service $v -StartupType Automatic -ErrorAction SilentlyContinue; Start-Service $v -ErrorAction SilentlyContinue }
foreach ($d in Devices | Where-Object { $_.Class -in "MEDIA", "AudioEndpoint" -and [int]$_.ConfigManagerErrorCode -eq 22 }) { Log "switched on again: $($d.FriendlyName)"; $d | Enable-PnpDevice -Confirm:$false -ErrorAction SilentlyContinue }
Start-Sleep 2
$had = Mics; $bad = @(Broken)
Log "working microphones: $had ; sound services: $((Get-Service Audiosrv -ErrorAction SilentlyContinue).Status) ; without a driver: $($bad.Count) $(($bad | ForEach-Object { "[" + [int]$_.ConfigManagerErrorCode + " " + $_.FriendlyName + " " + @($_.HardwareID)[0] + "]" }) -join ' ')"
if ($had -and !$bad.Count -and !$Force) { if (!$Quiet) { Done "الميكروفون شغّال على ويندوز، وما فيه جهاز ناقصه تعريف.`n`nإذا البرنامج ما يسمعك: الإعدادات، الخصوصية، الميكروفون، وشغّل السماح لتطبيقات سطح المكتب." }; Log "nothing to do"; return }
$res = ""
$mt = if ($Model) { $Model } elseif ($cs.Manufacturer -match "Lenovo") { "$($pr.Name)".Trim() } else { "" }
if ((!$had -or $Force) -and $mt.Length -ge 4) {
  Say "نبحث عن تعريف الميكروفون لهذا الجهاز"
  $s = LenovoSound $mt.Substring(0, 4).ToUpper()
  $res = if ($s) { InstallSound $s } else { "none" }
  Log "Lenovo's sound driver: $res"
}
$ms = FromMicrosoft @(Broken)
Start-Sleep 5
$now = Mics
Log "working microphones now: $now ; still without a driver: $(@(Broken).Count)"
Remove-Item $work -Recurse -Force -ErrorAction SilentlyContinue
if ($now -and !$had) { Done "رجع الميكروفون. أعد تشغيل الجهاز مرة عشان يثبت التعريف." }
elseif ($res -eq "ok" -or $ms) { Done "انركّبت التعريفات. أعد تشغيل الجهاز، وبعدها جرّب الميكروفون." }
elseif ($res -in "net", "none") { Done "ما اكتمل تنزيل تعريف الميكروفون. تأكد من الإنترنت، وافتح «Fix microphone» من قائمة ابدأ، ويحاول من جديد." }
elseif (!$now) { Done "ويندوز ما لقى ميكروفون في هذا الجهاز. أعد التشغيل، وإذا بقي كذا صوّر هذي الرسالة وأرسلها للدعم." }
