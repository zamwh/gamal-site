@echo off
chcp 65001 >nul
rem Installs every driver (.inf) found in the "drivers" folder next to this file: printers, QR/barcode readers, NFC readers.
net session >nul 2>nul || (powershell -NoProfile -Command "Start-Process -Verb RunAs -FilePath '%~f0'" & exit /b)
cd /d "%~dp0"
set D=drivers
if not exist "%D%" set D=installer\drivers
if exist "%D%" for /r "%D%" %%f in (*.inf) do pnputil /add-driver "%%f" /install >nul 2>nul
pnputil /scan-devices >nul 2>nul
rem The microphone and anything else without a driver: goes on by itself after the installer closes (it may download 200 MB). Silent when all is well.
if exist "%~dp0fix_devices.ps1" start "" /min powershell -NoProfile -STA -ExecutionPolicy Bypass -WindowStyle Hidden -File "%~dp0fix_devices.ps1" -Quiet
echo Drivers checked. Plug the printer / readers and they will be recognised by Windows.
timeout /t 4 >nul
