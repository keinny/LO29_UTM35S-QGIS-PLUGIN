# Zambia Lo UTM Converter (QGIS)

A free QGIS tool that converts coordinates **in Zambia** between the Zambian
**Lo belts** (Lo23, Lo25, Lo27, Lo29, Lo31, Lo33) and **UTM zones 34S, 35S and
36S**. It works on single points, whole vector layers and CSV files.

It is made for Zambia only. Outside Zambia it still computes, but it warns you.

## Install

From QGIS (once it is published):

1. *Plugins → Manage and Install Plugins → All*.
2. Search for **Zambia Lo UTM Converter** and click *Install Plugin*.

From a ZIP file:

1. *Plugins → Manage and Install Plugins → Install from ZIP*.
2. Choose `zambia_lo_utm-1.2.0.zip` and click *Install Plugin*.

QGIS 3.22 or newer is needed. No extra Python packages are needed.

## Usage

Open it with its toolbar button or from *Vector → Zambia Lo / UTM →
Zambia Lo ↔ UTM converter*. Choose the **From** and **To** systems at the top.
The Lo belts are in the same lists, and Lo29 is the default.

* **Single point:** type Y/X (or E/N, or longitude/latitude) and press
  *Convert*. *Pick on map* fills the input from a click, *Show on map* marks the
  result and *Copy result* copies it. The dialog suggests the Lo belt for the
  point's longitude. If the To belt is a different one, a *Use LoNN* button
  switches to it.
* **Vector layer:** points, lines and polygons are written to a new layer in
  the target system. It can be a temporary layer or a .gpkg, .shp or .geojson
  file. Point layers also get the source and converted coordinates as fields.
  A `CONV_WARN` field lists any warnings. You can convert only the selected
  features.
* **CSV file:** pick the two coordinate columns, which are guessed from the
  header. The output keeps every input column and adds the converted columns
  and `CONV_WARN`. Rows that cannot be read are kept and marked `ERROR: …`. The
  result can be added to the map.

After a layer or CSV run, the log shows how many points fall in each Lo belt.
It warns if most of them are outside the belt you chose.

### Lo sign convention

Title deeds and survey diagrams write Lo coordinates as **positive** Y
(westing) and X (southing). GIS layers in a Lo CRS usually store them
**signed** (x = −Y, y = −X), so that the map is not mirrored. The *Vector
layer* and *CSV file* tabs ask which convention your data uses. Converted
geometries are always written signed. Single-point entry always uses positive
Y/X.

## Systems and parameters

| System | Definition |
|---|---|
| Lo23 … Lo33 | Transverse Mercator. Central meridian = belt longitude (23, 25, 27, 29, 31 or 33°E), latitude of origin 0°, scale factor 1.0, false easting and northing 0. Arc 1950 datum, Clarke 1880 (Arc) ellipsoid a = 6378249.145 m, 1/f = 293.4663077. **Y = westing, X = southing.** Each belt is used within ±1° of its central meridian. |
| UTM 34S/35S/36S (Arc 1950) | EPSG:20934 / 20935 / 20936. Same datum as the Lo belts. |
| UTM 34S/35S/36S (WGS 84) | EPSG:32734 / 32735 / 32736, through EPSG:1120 (see below). |
| Longitude/latitude | Arc 1950 (EPSG:4209) and WGS 84 (EPSG:4326). |

## Accuracy

* **Lo ↔ Arc 1950 UTM, and between Lo belts:** exact. These are map-projection
  changes on the same datum, with no datum shift. Round trips close to well
  under 1 mm. Use these for title deeds, cadastral and survey work.
* **Anything ↔ WGS 84:** this uses EPSG:1120 "Arc 1950 to WGS 84 (8)", the
  Zambia-specific 3-parameter shift (dX −147 m, dY −74 m, dZ −283 m). Its stated
  accuracy is only **about ±41 m**. It is fine for GPS or web-map overlays, but
  **not suitable for title deeds, cadastral or survey work**. The plugin always
  uses this operation, so QGIS does not pick the regional EPSG:1113 instead.
* **Warnings** are shown for a point outside Zambia (21.9–33.8°E, 8.2–18.1°S),
  outside the chosen Lo belt or UTM zone, or where the Y/X or E/N columns look
  swapped.

Always check results against known control points before using them for
legal or survey purposes. The software comes with no warranty (see LICENSE).

## Tests

The tests run without a QGIS window, using the Python that QGIS uses. The
reference points are synthetic.

```bash
QT_QPA_PLATFORM=offscreen python3 zambia_lo_utm/test/test_conversions.py
QT_QPA_PLATFORM=offscreen python3 zambia_lo_utm/test/test_dialog.py
```

`test_conversions.py` also uses `pyproj` for an independent check.

## Author and contact

**Kenneth Nondo**, Zambia

* Email: kennethnondo@gmail.com
* Phone: +260 978 848 337
* Issues and suggestions: https://github.com/keinny/LO29_UTM35S-QGIS-PLUGIN/issues

## License

Copyright © 2026 Kenneth Nondo. This program is free software. You can
redistribute it and/or modify it under the terms of the GNU General Public
License as published by the Free Software Foundation, either version 2 of the
License or (at your option) any later version. See `LICENSE`.
