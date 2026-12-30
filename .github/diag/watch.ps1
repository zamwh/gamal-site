$p = Start-Process pwsh -ArgumentList "-NoProfile -File .github\try_devices.ps1" -PassThru -NoNewWindow; $null = $p.Handle
$l = "C:\ProgramData\GamalAlmshrqi\devices.log"; $n = 0
for ($i = 0; $i -lt 48 -and !$p.HasExited; $i++) {
  Start-Sleep 10
  $a = @(Get-Content $l -Encoding UTF8 -ErrorAction SilentlyContinue); if ($a.Count -gt $n) { $a[$n..($a.Count - 1)] | ForEach-Object { Write-Host "LOG $_" }; $n = $a.Count }
  if ($i % 3 -eq 0) { $w = @(Get-ChildItem C:\ProgramData\GamalAlmshrqi\drivers -Recurse -File -ErrorAction SilentlyContinue); Write-Host "WATCH $($i*10)s files $($w.Count) MB $([int](($w | Measure-Object Length -Sum).Sum/1MB)) procs $((Get-Process | Where-Object { $_.ProcessName -match 'curl|n2ya|pnputil|drvinst|TiWorker|setup|powershell' }).ProcessName -join ',')" }
}
if (!$p.HasExited) { Write-Host "STUCK"; taskkill /T /F /PID $p.Id; exit 1 }
exit $p.ExitCode
