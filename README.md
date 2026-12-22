# Zambia Lo UTM Converter

A free QGIS plugin that converts coordinates in Zambia between the Lo belts
Lo23–Lo33 (Arc 1950, Y westing / X southing) and UTM zones 34S, 35S and 36S.

The plugin is in [`zambia_lo_utm/`](zambia_lo_utm/). Its
[README](zambia_lo_utm/README.md) covers installation, usage and accuracy.

## Build the release ZIP

```bash
./make_zip.sh
```

This writes `zambia_lo_utm-<version>.zip`, with the plugin folder at the zip
root, ready to upload to https://plugins.qgis.org.

## Tests

```bash
QT_QPA_PLATFORM=offscreen python3 zambia_lo_utm/test/test_conversions.py
QT_QPA_PLATFORM=offscreen python3 zambia_lo_utm/test/test_dialog.py
```

## Author

Kenneth Nondo (kennethnondo@gmail.com, +260 978 848 337).
Licensed under GPL-2.0-or-later; see [LICENSE](LICENSE).
