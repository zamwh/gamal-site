@echo off
chcp 65001 >nul
rem Installs every driver (.inf) found in the "drivers" folder next to this file: printers, QR/barcode readers, NFC readers.
net session >nul 2>nul || (powershell -NoProfile -Command "Start-Process -Verb RunAs -FilePath '%~f0'" & exit /b)
cd /d "%~dp0"
set D=drivers
if not exist "%D%" set D=installer\drivers
if exist "%D%" for /r "%D%" %%f in (*.inf) do pnputil /add-driver "%%f" /install >nul 2>nul
pnputil /scan-devices >nul 2>nul
echo Drivers checked. Plug the printer / readers and they will be recognised by Windows.
timeout /t 4 >nul
