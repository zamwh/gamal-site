# Makes this Windows forget the certificate authorities behind the shop's site, like a new Windows that never met them. Fails when it still knows one.
$pol = "HKLM:\SOFTWARE\Policies\Microsoft\SystemCertificates\AuthRoot"
New-Item $pol -Force | Out-Null
Set-ItemProperty $pol DisableRootAutoUpdate 1 -Type DWord
$rx = "ISRG|Internet Security Research|Let's Encrypt|DST Root|Google Trust|GTS|GlobalSign|SSL\.com|SSL Corp"
$thumbs = foreach ($l in "LocalMachine", "CurrentUser") { foreach ($s in "Root", "AuthRoot", "CA") {
  Get-ChildItem "Cert:\$l\$s" -ErrorAction SilentlyContinue | Where-Object { "$($_.Subject) $($_.Issuer)" -match $rx } | ForEach-Object { $_.Thumbprint } } }
$thumbs = @($thumbs | Sort-Object -Unique)
$n = 0
foreach ($b in "HKLM:\SOFTWARE\Microsoft\SystemCertificates", "HKLM:\SOFTWARE\Policies\Microsoft\SystemCertificates", "HKLM:\SOFTWARE\Microsoft\EnterpriseCertificates", "HKCU:\SOFTWARE\Microsoft\SystemCertificates") {
  foreach ($s in "Root", "AuthRoot", "CA") { foreach ($t in $thumbs) {
    $k = "$b\$s\Certificates\$t"
    if (Test-Path $k) { Remove-Item $k -Recurse -Force -ErrorAction SilentlyContinue; if (!(Test-Path $k)) { $n++ } else { Write-Host "  stays: $k" } } } } }
Set-Content "$env:TEMP\plain.py" @'
import ssl, os, urllib.request as u
c = ssl.create_default_context()
print("SSL_CERT_FILE", os.environ.get("SSL_CERT_FILE"), "left:", [x["subject"][-1][0][1] for x in c.get_ca_certs() if any(w in str(x) for w in ("ISRG", "Internet Security", "Let's", "GTS", "Google", "GlobalSign", "SSL"))])
try:
    r = u.urlopen(u.Request("https://almshrqigold.com/c", headers={"User-Agent": "GamalAlmshrqi/1.0"}), timeout=30); print("OPENED")
    import socket
    s = c.wrap_socket(socket.create_connection(("almshrqigold.com", 443)), server_hostname="almshrqigold.com")
    f = getattr(s, "get_verified_chain", None) or s._sslobj.get_verified_chain
    print("chain:", [x if isinstance(x, bytes) else x.get_info()["issuer"] for x in f()])
except Exception as e: print(e)
'@
$plain = (python "$env:TEMP\plain.py") -join " | "
Write-Host "authorities found $($thumbs.Count), removed $n ; plain Python here says: $plain"
if ($plain -notmatch "CERTIFICATE_VERIFY_FAILED") { throw "this Windows still knows the authority: the test would prove nothing" }
