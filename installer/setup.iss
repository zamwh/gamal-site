; Gamal Almshrqi POS installer (built by GitHub Actions)
#define AppName "Gamal Almshrqi Gold"
#define AppVer GetEnv("APP_VERSION")
[Setup]
AppId={{6E2B8F3A-1C4D-4E8B-9A21-GAMALPOS0001}
AppName={#AppName}
AppVersion={#AppVer}
AppPublisher=Gamal Almshrqi Gold & Jewelry
DefaultDirName={autopf}\GamalAlmshrqi
DefaultGroupName=Gamal Almshrqi
OutputDir=..\Output
OutputBaseFilename=GamalAlmshrqi_Setup
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\GamalAlmshrqi.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "drivers"; Flags: checkedonce; Description: "Install missing drivers (microphone, printer, QR and NFC readers)"; GroupDescription: "Devices:"

; Copies of the program downloaded before are older than this installer, and the launcher would go on starting them (29 Dec 2026: a reinstall kept the
; fault). Only the program's copies go: the shop's book, pictures and backups are in the folder above and are never touched.
[InstallDelete]
Type: filesandordirs; Name: "{localappdata}\GamalAlmshrqi\code\r*"

[Files]
Source: "..\dist\GamalAlmshrqi\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

Source: "drivers\*"; DestDir: "{app}\drivers"; Flags: ignoreversion recursesubdirs createallsubdirs skipifsourcedoesntexist; Tasks: drivers
Source: "install_drivers.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "fix_devices.ps1"; DestDir: "{app}"; Flags: ignoreversion
; Microsoft's WebView2 draws the screens. The small installer stays beside the program (engine.py repairs with it, needs internet);
; the whole one is inside ours, so a new computer needs no internet. Taken out only where it is missing, and deleted afterwards.
Source: "webview2setup.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "webview2full.exe"; DestDir: "{tmp}"; Flags: ignoreversion nocompression deleteafterinstall; Check: NoWebView2

[Icons]
Name: "{group}\Gamal Almshrqi"; Filename: "{app}\GamalAlmshrqi.exe"
Name: "{group}\Fix microphone"; Filename: "powershell.exe"; Parameters: "-NoProfile -WindowStyle Hidden -Command ""Start-Process powershell -Verb RunAs -WindowStyle Hidden -ArgumentList '-NoProfile -STA -ExecutionPolicy Bypass -File \""{app}\fix_devices.ps1\""'"""; IconFilename: "{app}\GamalAlmshrqi.exe"
Name: "{autodesktop}\Gamal Almshrqi"; Filename: "{app}\GamalAlmshrqi.exe"; Tasks: desktopicon

[Run]
Filename: "{tmp}\webview2full.exe"; Parameters: "/silent /install"; StatusMsg: "Installing Microsoft WebView2 (a few minutes)..."; Flags: waituntilterminated skipifdoesntexist; Check: NoWebView2
; only when that did not work
Filename: "{app}\webview2setup.exe"; Parameters: "/silent /install"; StatusMsg: "Installing Microsoft WebView2 (needs internet, a few minutes)..."; Flags: waituntilterminated; Check: NoWebView2
Filename: "powershell.exe"; Parameters: "-NoProfile -Command ""Start-Process -Verb RunAs -Wait -WindowStyle Hidden -FilePath '{app}\install_drivers.bat'"""; StatusMsg: "Installing device drivers..."; Flags: runhidden waituntilterminated; Tasks: drivers; Check: not WizardSilent
Filename: "{app}\GamalAlmshrqi.exe"; Description: "Run Gamal Almshrqi"; Flags: nowait postinstall skipifsilent
; an update sent by the server installs silently and starts the program again by itself
Filename: "{app}\GamalAlmshrqi.exe"; Flags: nowait; Check: WizardSilent

[Code]
function Has(Root: Integer; Path: String): Boolean;
var V: String;
begin
  Result := RegQueryStringValue(Root, Path + 'Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', V) and (V <> '') and (V <> '0.0.0.0');
end;

function NoWebView2: Boolean;
begin
  Result := not (Has(HKLM, 'SOFTWARE\WOW6432Node\') or Has(HKLM, 'SOFTWARE\') or Has(HKCU, 'SOFTWARE\'));
end;
