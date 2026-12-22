#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kenneth Nondo
# SPDX-License-Identifier: GPL-2.0-or-later
"""Headless smoke test of the dialog with a minimal stand-in for QGIS's iface.

    QT_QPA_PLATFORM=offscreen python3 /path/to/zambia_lo_utm/test/test_dialog.py
"""

import csv
import os
import sys
import tempfile

PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(PLUGIN_DIR))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsPointXY,  # noqa: E402
                       QgsProject, QgsVectorLayer)
from qgis.gui import QgsMapCanvas  # noqa: E402
from qgis.PyQt.QtWidgets import QMainWindow  # noqa: E402


class _Bar:
    def pushMessage(self, *args):  # noqa: N802
        print("    [message bar]", args[1])


class FakeIface:
    def __init__(self):
        self._win = QMainWindow()
        self._canvas = QgsMapCanvas(self._win)
        self._bar = _Bar()

    def mainWindow(self):  # noqa: N802
        return self._win

    def mapCanvas(self):  # noqa: N802
        return self._canvas

    def messageBar(self):  # noqa: N802
        return self._bar

    def addToolBarIcon(self, a): pass  # noqa: E704,N802
    def removeToolBarIcon(self, a): pass  # noqa: E704,N802
    def addPluginToVectorMenu(self, m, a): pass  # noqa: E704,N802
    def removePluginVectorMenu(self, m, a): pass  # noqa: E704,N802


def main():
    import zambia_lo_utm
    from qgis.core import QgsSettings
    QgsSettings().remove("zambia_lo_utm")  # start from the defaults (Lo29 -> Arc 1950 UTM 35S)
    iface = FakeIface()
    plugin = zambia_lo_utm.classFactory(iface)
    plugin.initGui()
    plugin.run()
    dlg = plugin.dialog
    ok = True

    dlg.in_a.setText("80 572.102")
    dlg.in_b.setText("1686641,607")
    dlg._convert_point()
    print("  single point ->", dlg.out_a.text(), dlg.out_b.text(), "| warn:", dlg.lbl_point_warn.text() or "-")
    ok &= (dlg.out_a.text(), dlg.out_b.text()) == ("634239.035", "8313786.501")

    dlg._swap()
    dlg.in_a.setText("634239.035")
    dlg.in_b.setText("8313786.501")
    dlg._convert_point()
    print("  reverse      ->", dlg.out_a.text(), dlg.out_b.text())
    ok &= (dlg.out_a.text(), dlg.out_b.text()) == ("80572.102", "1686641.607")
    dlg._swap()
    dlg._show_point()

    lyr = QgsVectorLayer("Point?field=id:string", "lo_pts", "memory")
    f = QgsFeature(lyr.fields())
    f.setAttributes(["P1"])
    f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(-80572.102, -1686641.607)))
    lyr.dataProvider().addFeatures([f])
    QgsProject.instance().addMapLayer(lyr)
    dlg.cmb_layer.setLayer(lyr)
    with tempfile.TemporaryDirectory() as tmp:
        dlg.fw_layer_out.setFilePath(os.path.join(tmp, "out.gpkg"))
        dlg._convert_layer()
        out = [l for l in QgsProject.instance().mapLayers().values() if l.name().startswith("lo_pts [")]
        feat = next(out[0].getFeatures())
        print("  layer        ->", feat["UTM35S_E"], feat["UTM35S_N"], out[0].source())
        ok &= abs(feat["UTM35S_E"] - 634239.035) < 0.01

        src = os.path.join(tmp, "pts.csv")
        with open(src, "w", newline="") as fh:
            csv.writer(fh).writerows([["name", "Y", "X"], ["P1", "80572.102", "1686641.607"]])
        dlg.fw_csv_in.setFilePath(src)
        dlg._load_csv_header(src)
        print("  csv columns  ->", dlg.cmb_col_a.currentText(), dlg.cmb_col_b.currentText(),
              "out:", os.path.basename(dlg.fw_csv_out.filePath()))
        dlg._convert_csv()
        with open(dlg.fw_csv_out.filePath()) as fh:
            print("  csv output   ->", fh.read().strip().replace("\n", " | "))
        ok &= any(l.name() == "pts_arc_utm35s" for l in QgsProject.instance().mapLayers().values())
        QgsProject.instance().removeAllMapLayers()

    # --- Lo belts: picking, suggestion, "Use LoNN"
    items = [dlg.cmb_from.itemData(i) for i in range(dlg.cmb_from.count())]
    print("  Lo belts     ->", [k for k in items if k.startswith("lo")])
    ok &= all(f"lo{b}" in items for b in (23, 25, 27, 29, 31, 33))
    dlg.cmb_from.setCurrentIndex(dlg.cmb_from.findData("arc_geo"))
    dlg.cmb_to.setCurrentIndex(dlg.cmb_to.findData("lo29"))
    dlg.in_a.setText("31.2")
    dlg.in_b.setText("-13.0")
    dlg._convert_point()
    print("  31.2E->Lo29  ->", dlg.out_a.text(), dlg.out_b.text(), "|", dlg.lbl_belt.text(),
          "| button:", dlg.btn_use_belt.text(), not dlg.btn_use_belt.isHidden())
    ok &= "Lo31" in dlg.lbl_belt.text() and not dlg.btn_use_belt.isHidden()
    ok &= "Lo31 would normally" in dlg.lbl_point_warn.text()
    dlg.btn_use_belt.click()
    print("  after Use    ->", dlg.cmb_to.currentData(), dlg.out_a.text(), dlg.out_b.text(),
          "| warn:", dlg.lbl_point_warn.text() or "-")
    ok &= dlg.cmb_to.currentData() == "lo31" and dlg.btn_use_belt.isHidden()
    ok &= "belt" not in dlg.lbl_point_warn.text() and abs(float(dlg.out_a.text()) + 21_700) < 200

    dlg.cmb_from.setCurrentIndex(dlg.cmb_from.findData("lo29"))
    dlg.cmb_to.setCurrentIndex(dlg.cmb_to.findData("wgs_utm35s"))
    print("  WGS 84 note  ->", dlg.lbl_method.text())
    ok &= "EPSG:1120" in dlg.lbl_method.text() and "±41 m" in dlg.lbl_method.text()
    ok &= "Not suitable for title deeds" in dlg.lbl_method.text()
    dlg.cmb_to.setCurrentIndex(dlg.cmb_to.findData("arc_utm35s"))

    plugin.unload()
    print("DIALOG SMOKE TEST", "PASSED" if ok else "FAILED")
    return ok


if __name__ == "__main__":
    app = QgsApplication([], True)
    app.initQgis()
    result = main()
    app.exitQgis()
    sys.exit(0 if result else 1)
