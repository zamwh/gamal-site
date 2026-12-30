$ErrorActionPreference = "Continue"
Write-Host "OS" (Get-CimInstance Win32_OperatingSystem).Caption (Get-CimInstance Win32_OperatingSystem).BuildNumber
Write-Host "AUDIO DEVICES" @(Get-PnpDevice -PresentOnly -Class MEDIA,AudioEndpoint -ErrorAction SilentlyContinue).Count
foreach ($mt in "20S6", "20S7", "20W4", "20W5") {
  $f = "$env:TEMP\$mt.xml"
  curl.exe -sL -o $f -w "%{http_code} %{size_download}`n" "https://download.lenovo.com/catalog/${mt}_Win10.xml"
  try { $x = New-Object Xml; $x.Load($f) } catch { Write-Host "$mt no catalog: $_"; continue }
  $ps = @($x.packages.package); Write-Host "MODEL $mt packages $($ps.Count) categories: $(($ps.category | Sort-Object -Unique) -join ', ')"
  foreach ($p in $ps | Where-Object { $_.category -match "Audio" }) {
    $d = "$env:TEMP\p.xml"; curl.exe -sL -o $d $p.location
    $sha = (Get-FileHash $d -Algorithm SHA256).Hash
    $q = New-Object Xml; $q.Load($d); $g = $q.Package
    Write-Host "  PKG $($g.id) v$($g.version) '$($g.Title.Desc.'#text')' reboot=$($g.Reboot.type) sev=$($g.Severity.type) date=$($g.ReleaseDate)"
    Write-Host "    xmlsha ok: $($sha -eq $p.checksum.'#text')"
    foreach ($i in $g.Files.Installer.File) { Write-Host "    FILE $($i.Name) $($i.Size) crc=$($i.CRC) from $(($p.location -replace '[^/]+$',''))" }
    Write-Host "    EXTRACT $($g.ExtractCommand)"
    Write-Host "    INSTALL $($g.Install.type) rc=$($g.Install.rc) $($g.Install.Cmdline.'#text')$($g.Install.INFCmd.INFfile)"
    Write-Host "    DETECT $(($g.DetectInstall.OuterXml + '').Substring(0, [Math]::Min(700, ($g.DetectInstall.OuterXml + '').Length)))"
  }
}
