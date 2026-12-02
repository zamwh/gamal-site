The driver library on the server. Every branch program downloads from here when a device needs a driver.
Put one zip per device family, named exactly like the folder names in devices.py:
  xprinter.zip  epson_tm.zip  pos_generic.zip  bixolon.zip  zebra.zip  tsc.zip  godex.zip  acs_nfc.zip
Each zip holds the vendor's driver files (.inf + .sys + .cat ...), any folder layout.
