Put device driver folders here BEFORE building the installer (each driver = its own folder with .inf files):
  printer\   receipt/label printer driver (e.g. XP-365B, thermal 80mm)
  qr\        QR/barcode reader (most are keyboard-type and need nothing)
  nfc\       NFC reader driver (e.g. ACR122U)
The installer installs every .inf found here, then asks Windows to scan for devices.
