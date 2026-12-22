# SPDX-FileCopyrightText: 2026 Kenneth Nondo
# SPDX-License-Identifier: GPL-2.0-or-later
"""Main dialog: single point, vector layer and CSV conversion."""

import os
import re
from typing import Optional

from qgis.PyQt.QtGui import QColor, QGuiApplication
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from qgis.core import (
    Qgis,
    QgsCoordinateTransform,
    QgsMapLayerProxyModel,
    QgsPointXY,
    QgsProject,
    QgsSettings,
)
from qgis.gui import QgsFileWidget, QgsMapLayerComboBox, QgsMapToolEmitPoint, QgsVertexMarker

from ..core import systems as S
from ..core.batch import convert_csv, convert_layer, csv_points_layer, sniff_csv
from ..core.converter import ConversionError, Converter, match_system

SETTINGS_PREFIX = "zambia_lo_utm/"

# Header names tried, in order, when guessing CSV columns.
_GUESS = {
    S.Kind.LO: (("y", "lo_y", *(f"lo{b}_y" for b in S.LO_BELTS), "westing"),
                ("x", "lo_x", *(f"lo{b}_x" for b in S.LO_BELTS), "southing")),
    S.Kind.UTM: (("e", "east", "easting", "utm_e", "x"), ("n", "north", "northing", "utm_n", "y")),
    S.Kind.GEOGRAPHIC: (("lon", "long", "longitude", "x"), ("lat", "latitude", "y")),
}


def _parse_float(text: str) -> float:
    """Accept '1 686 641.607' or '1686641,607' as typed by users."""
    t = text.strip().replace(" ", "").replace(" ", "")
    if t.count(",") == 1 and "." not in t:
        t = t.replace(",", ".")
    if not t:
        raise ValueError("empty")
    return float(t)


class ConverterDialog(QDialog):
    def __init__(self, iface, parent=None):
        super().__init__(parent or iface.mainWindow())
        self.iface = iface
        self.canvas = iface.mapCanvas()
        self.settings = QgsSettings()
        self._marker: Optional[QgsVertexMarker] = None
        self._map_tool: Optional[QgsMapToolEmitPoint] = None
        self._previous_tool = None
        self._suggested_belt: Optional[int] = None

        self.setWindowTitle("Zambia Lo ↔ UTM converter")
        self.setMinimumWidth(620)
        self._build_ui()
        self._restore_settings()
        self._on_systems_changed()

    # ------------------------------------------------------------------ UI
    def _system_combo(self) -> QComboBox:
        combo = QComboBox()
        for s in S.SYSTEMS:
            combo.addItem(s.label, s.key)
        return combo

    @staticmethod
    def _sign_combo() -> QComboBox:
        combo = QComboBox()
        combo.addItem("Positive Y/X (title-deed style: westing, southing)", S.LoSign.POSITIVE.value)
        combo.addItem("Signed GIS values (x = −Y, y = −X)", S.LoSign.SIGNED.value)
        combo.setToolTip(
            "How Lo coordinates (any belt) are written in this data.\n"
            "Title deeds and survey diagrams use positive westing (Y) and southing (X).\n"
            "GIS layers in a Lo CRS normally store them negative so maps are not mirrored.\n"
            "Converted geometries are always written signed.")
        return combo

    def _build_ui(self) -> None:
        main = QVBoxLayout(self)

        sys_box = QGroupBox("Coordinate systems")
        grid = QGridLayout(sys_box)
        self.cmb_from = self._system_combo()
        self.cmb_to = self._system_combo()
        self.btn_swap = QToolButton()
        self.btn_swap.setText("⇅")
        self.btn_swap.setToolTip("Swap From and To")
        grid.addWidget(QLabel("From"), 0, 0)
        grid.addWidget(self.cmb_from, 0, 1)
        grid.addWidget(self.btn_swap, 0, 2, 2, 1)
        grid.addWidget(QLabel("To"), 1, 0)
        grid.addWidget(self.cmb_to, 1, 1)
        note = QLabel("Lo belts: Lo23, Lo25, Lo27, Lo29, Lo31, Lo33 - each is used within "
                      "±1° of its central meridian (e.g. Lo29 for 28°E-30°E).")
        note.setWordWrap(True)
        grid.addWidget(note, 2, 0, 1, 3)
        self.lbl_method = QLabel()
        self.lbl_method.setWordWrap(True)
        grid.addWidget(self.lbl_method, 3, 0, 1, 3)
        main.addWidget(sys_box)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_point_tab(), "Single point")
        self.tabs.addTab(self._build_layer_tab(), "Vector layer")
        self.tabs.addTab(self._build_csv_tab(), "CSV file")
        main.addWidget(self.tabs)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        main.addWidget(self.progress)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(110)
        self.log.setPlaceholderText("Messages appear here.")
        main.addWidget(self.log)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.close)
        main.addWidget(buttons)

        self.cmb_from.currentIndexChanged.connect(self._on_systems_changed)
        self.cmb_to.currentIndexChanged.connect(self._on_systems_changed)
        self.btn_swap.clicked.connect(self._swap)

    def _build_point_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        form = QFormLayout()
        self.in_a, self.in_b = QLineEdit(), QLineEdit()
        self.lbl_in_a, self.lbl_in_b = QLabel(), QLabel()
        form.addRow(self.lbl_in_a, self.in_a)
        form.addRow(self.lbl_in_b, self.in_b)
        lay.addLayout(form)

        row = QHBoxLayout()
        self.btn_convert = QPushButton("Convert")
        self.btn_convert.setDefault(True)
        self.btn_pick = QPushButton("Pick on map")
        self.btn_pick.setCheckable(True)
        self.btn_pick.setToolTip("Click on the map to fill in the input coordinates")
        row.addWidget(self.btn_convert)
        row.addWidget(self.btn_pick)
        row.addStretch()
        lay.addLayout(row)

        out = QFormLayout()
        self.out_a, self.out_b, self.out_geo = QLineEdit(), QLineEdit(), QLineEdit()
        for e in (self.out_a, self.out_b, self.out_geo):
            e.setReadOnly(True)
        self.lbl_out_a, self.lbl_out_b = QLabel(), QLabel()
        out.addRow(self.lbl_out_a, self.out_a)
        out.addRow(self.lbl_out_b, self.out_b)
        out.addRow("Arc 1950 lon / lat", self.out_geo)
        lay.addLayout(out)

        row2 = QHBoxLayout()
        self.btn_copy = QPushButton("Copy result")
        self.btn_show = QPushButton("Show on map")
        row2.addWidget(self.btn_copy)
        row2.addWidget(self.btn_show)
        row2.addStretch()
        lay.addLayout(row2)

        belt_row = QHBoxLayout()
        self.lbl_belt = QLabel()
        self.lbl_belt.setWordWrap(True)
        self.btn_use_belt = QPushButton()
        self.btn_use_belt.setVisible(False)
        self.btn_use_belt.setToolTip("Change the To system to the Lo belt that covers this point")
        belt_row.addWidget(self.lbl_belt, 1)
        belt_row.addWidget(self.btn_use_belt)
        lay.addLayout(belt_row)

        self.lbl_point_warn = QLabel()
        self.lbl_point_warn.setWordWrap(True)
        self.lbl_point_warn.setStyleSheet("color: #b35c00;")
        lay.addWidget(self.lbl_point_warn)
        lay.addStretch()

        self.btn_convert.clicked.connect(self._convert_point)
        self.in_a.returnPressed.connect(self._convert_point)
        self.in_b.returnPressed.connect(self._convert_point)
        self.btn_copy.clicked.connect(self._copy_point)
        self.btn_show.clicked.connect(self._show_point)
        self.btn_pick.toggled.connect(self._toggle_pick)
        self.btn_use_belt.clicked.connect(self._use_suggested_belt)
        return w

    def _build_layer_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        self.cmb_layer = QgsMapLayerComboBox()
        self.cmb_layer.setFilters(QgsMapLayerProxyModel.VectorLayer)
        self.cmb_layer.setAllowEmptyLayer(False)
        form.addRow("Input layer", self.cmb_layer)
        self.chk_layer_crs = QCheckBox("Use the layer's own CRS instead of the From system")
        self.chk_layer_crs.setToolTip(
            "Leave unticked when the layer holds Lo values but its CRS is not set correctly.")
        form.addRow("", self.chk_layer_crs)
        self.chk_selected = QCheckBox("Selected features only")
        form.addRow("", self.chk_selected)
        self.cmb_layer_sign = self._sign_combo()
        self.cmb_layer_sign.setCurrentIndex(1)
        self.lbl_layer_sign = QLabel("Lo values in layer")
        form.addRow(self.lbl_layer_sign, self.cmb_layer_sign)
        self.cmb_layer_out_sign = self._sign_combo()
        self.lbl_layer_out_sign = QLabel("Lo attribute values")
        form.addRow(self.lbl_layer_out_sign, self.cmb_layer_out_sign)
        self.fw_layer_out = QgsFileWidget()
        self.fw_layer_out.setStorageMode(QgsFileWidget.SaveFile)
        self.fw_layer_out.setFilter("GeoPackage (*.gpkg);;ESRI Shapefile (*.shp);;GeoJSON (*.geojson)")
        self.fw_layer_out.lineEdit().setPlaceholderText("[Temporary layer]")
        form.addRow("Save to (optional)", self.fw_layer_out)
        note = QLabel("Point layers also get the source and converted coordinates as "
                      "fields. A CONV_WARN field lists range warnings.")
        note.setWordWrap(True)
        form.addRow(note)
        self.btn_run_layer = QPushButton("Convert layer")
        form.addRow(self.btn_run_layer)
        self.btn_run_layer.clicked.connect(self._convert_layer)
        self.chk_layer_crs.toggled.connect(self._on_systems_changed)
        return w

    def _build_csv_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        self.fw_csv_in = QgsFileWidget()
        self.fw_csv_in.setFilter("CSV / text (*.csv *.txt);;All files (*)")
        form.addRow("Input CSV", self.fw_csv_in)
        self.cmb_col_a, self.cmb_col_b = QComboBox(), QComboBox()
        self.lbl_col_a, self.lbl_col_b = QLabel(), QLabel()
        form.addRow(self.lbl_col_a, self.cmb_col_a)
        form.addRow(self.lbl_col_b, self.cmb_col_b)
        self.cmb_csv_sign = self._sign_combo()
        self.lbl_csv_sign = QLabel("Lo values in CSV")
        form.addRow(self.lbl_csv_sign, self.cmb_csv_sign)
        self.cmb_csv_out_sign = self._sign_combo()
        self.lbl_csv_out_sign = QLabel("Lo output values")
        form.addRow(self.lbl_csv_out_sign, self.cmb_csv_out_sign)
        self.fw_csv_out = QgsFileWidget()
        self.fw_csv_out.setStorageMode(QgsFileWidget.SaveFile)
        self.fw_csv_out.setFilter("CSV (*.csv)")
        form.addRow("Output CSV", self.fw_csv_out)
        self.chk_csv_load = QCheckBox("Add the result to the map as a point layer")
        self.chk_csv_load.setChecked(True)
        form.addRow("", self.chk_csv_load)
        self.btn_run_csv = QPushButton("Convert CSV")
        form.addRow(self.btn_run_csv)
        self.fw_csv_in.fileChanged.connect(self._load_csv_header)
        self.btn_run_csv.clicked.connect(self._convert_csv)
        return w

    # ----------------------------------------------------------- settings
    def _restore_settings(self) -> None:
        for combo, key, default in ((self.cmb_from, "from", S.DEFAULT_SOURCE_KEY),
                                    (self.cmb_to, "to", S.DEFAULT_TARGET_KEY)):
            value = self.settings.value(SETTINGS_PREFIX + key, default)
            idx = combo.findData(value)
            # No signals: _on_systems_changed would save the other, not yet restored combo.
            combo.blockSignals(True)
            combo.setCurrentIndex(idx if idx >= 0 else combo.findData(default))
            combo.blockSignals(False)

    def _save_settings(self) -> None:
        self.settings.setValue(SETTINGS_PREFIX + "from", self.cmb_from.currentData())
        self.settings.setValue(SETTINGS_PREFIX + "to", self.cmb_to.currentData())

    # ------------------------------------------------------------ helpers
    @property
    def source(self) -> S.CoordSystem:
        return S.system(self.cmb_from.currentData())

    @property
    def target(self) -> S.CoordSystem:
        return S.system(self.cmb_to.currentData())

    def _message(self, text: str, level=Qgis.Info) -> None:
        self.log.appendPlainText(text)
        if level in (Qgis.Warning, Qgis.Critical):
            self.iface.messageBar().pushMessage("Lo/UTM", text.splitlines()[0], level, 6)

    def _swap(self) -> None:
        a, b = self.cmb_from.currentIndex(), self.cmb_to.currentIndex()
        self.cmb_from.blockSignals(True)
        self.cmb_from.setCurrentIndex(b)
        self.cmb_from.blockSignals(False)
        self.cmb_to.setCurrentIndex(a)
        self._on_systems_changed()

    def _on_systems_changed(self) -> None:
        src, dst = self.source, self.target
        self.lbl_in_a.setText(src.axis_labels[0])
        self.lbl_in_b.setText(src.axis_labels[1])
        self.lbl_out_a.setText(dst.axis_labels[0])
        self.lbl_out_b.setText(dst.axis_labels[1])
        self.lbl_col_a.setText(f"{src.axis_labels[0]} column")
        self.lbl_col_b.setText(f"{src.axis_labels[1]} column")
        if src.key == "lo29":
            self.in_a.setPlaceholderText("e.g. 80572.102")
            self.in_b.setPlaceholderText("e.g. 1686641.607")
        else:
            self.in_a.setPlaceholderText("")
            self.in_b.setPlaceholderText("")

        src_lo = src.kind is S.Kind.LO
        dst_lo = dst.kind is S.Kind.LO
        layer_src_lo = src_lo and not self.chk_layer_crs.isChecked()
        for widget, show in ((self.cmb_layer_sign, layer_src_lo), (self.lbl_layer_sign, layer_src_lo),
                             (self.cmb_layer_out_sign, dst_lo), (self.lbl_layer_out_sign, dst_lo),
                             (self.cmb_csv_sign, src_lo), (self.lbl_csv_sign, src_lo),
                             (self.cmb_csv_out_sign, dst_lo), (self.lbl_csv_out_sign, dst_lo)):
            widget.setVisible(show)

        if src.key == dst.key:
            method = "From and To are the same system - nothing to convert."
            style = "color: palette(mid);"
        elif src.datum is dst.datum:
            method = (f"Exact map-projection conversion on the {src.datum.value} datum "
                      "(no datum shift).")
            style = "color: palette(mid);"
        else:
            method = (f"⚠ Includes a datum shift: {S.ARC1950_TO_WGS84_NAME}, accuracy about "
                      f"±{S.ARC1950_TO_WGS84_ACCURACY_M} m. Not suitable for title deeds, "
                      "cadastral or survey work - use Lo or Arc 1950 UTM for those.")
            style = "color: #b35c00;"
        self.lbl_method.setText(method)
        self.lbl_method.setStyleSheet(style)
        self._clear_point_result()
        self._guess_columns()
        self._save_settings()

    def _clear_point_result(self) -> None:
        for e in (self.out_a, self.out_b, self.out_geo):
            e.clear()
        self.lbl_point_warn.clear()
        self.lbl_belt.clear()
        self.btn_use_belt.setVisible(False)
        self._suggested_belt = None

    def _converter(self, source=None, source_sign=S.LoSign.POSITIVE,
                   target_sign=S.LoSign.POSITIVE, source_crs=None) -> Converter:
        src = self.source if source is None and source_crs is None else source
        if src is not None and src.key == self.target.key:
            raise ValueError("From and To are the same system.")
        return Converter(src, self.target, source_sign, target_sign, source_crs)

    @staticmethod
    def _sign(combo: QComboBox) -> S.LoSign:
        return S.LoSign(combo.currentData())

    def _progress(self, pct: float) -> bool:
        self.progress.setValue(int(pct))
        QGuiApplication.processEvents()
        return False

    # -------------------------------------------------------- single point
    def _convert_point(self) -> None:
        self._clear_point_result()
        try:
            a, b = _parse_float(self.in_a.text()), _parse_float(self.in_b.text())
        except ValueError:
            self.lbl_point_warn.setText("Enter both coordinates as numbers.")
            return
        try:
            conv = self._converter()
            res = conv.convert_point(a, b)
        except (ValueError, ConversionError) as exc:
            self.lbl_point_warn.setText(str(exc))
            return
        d = self.target.decimals
        self.out_a.setText(f"{res.x:.{d}f}")
        self.out_b.setText(f"{res.y:.{d}f}")
        self.out_geo.setText(f"{res.lon:.8f}, {res.lat:.8f}")
        self.lbl_point_warn.setText("\n".join("⚠ " + w for w in res.warnings))
        self._show_belt_suggestion(res.suggested_belt)
        self._message(f"{self.source.field_names[0]}={a} {self.source.field_names[1]}={b} -> "
                      f"{self.target.field_names[0]}={res.x:.{d}f} "
                      f"{self.target.field_names[1]}={res.y:.{d}f}")

    def _show_belt_suggestion(self, belt: int) -> None:
        self._suggested_belt = belt
        text = f"Suggested Lo belt for this point: Lo{belt} ({belt - 1}°E-{belt + 1}°E)."
        dst = self.target
        offer = dst.kind is S.Kind.LO and dst.central_meridian != belt
        if offer:
            text += f" The To system is Lo{dst.central_meridian:.0f}."
        self.lbl_belt.setText(text)
        self.btn_use_belt.setText(f"Use Lo{belt}")
        self.btn_use_belt.setVisible(offer)

    def _use_suggested_belt(self) -> None:
        if self._suggested_belt is None:
            return
        idx = self.cmb_to.findData(f"lo{self._suggested_belt}")
        if idx >= 0:
            self.cmb_to.setCurrentIndex(idx)  # clears the result
            self._convert_point()

    def _copy_point(self) -> None:
        if self.out_a.text():
            QGuiApplication.clipboard().setText(f"{self.out_a.text()}\t{self.out_b.text()}")

    def _show_point(self) -> None:
        if not self.out_a.text():
            self._convert_point()
        if not self.out_a.text():
            return
        try:
            conv = Converter(self.target, self.target, S.LoSign.POSITIVE)
            x, y = conv.to_crs_xy(float(self.out_a.text()), float(self.out_b.text()))
            ct = QgsCoordinateTransform(self.target.crs(), self.canvas.mapSettings().destinationCrs(),
                                        QgsProject.instance())
            p = ct.transform(QgsPointXY(x, y))
        except Exception as exc:  # noqa: BLE001 - shown to the user
            self._message(f"Cannot show point on map: {exc}", Qgis.Warning)
            return
        self._remove_marker()
        self._marker = QgsVertexMarker(self.canvas)
        self._marker.setCenter(p)
        self._marker.setColor(QColor(220, 0, 0))
        self._marker.setIconSize(14)
        self._marker.setIconType(QgsVertexMarker.ICON_CROSS)
        self._marker.setPenWidth(3)
        self.canvas.setCenter(p)
        self.canvas.refresh()

    def _remove_marker(self) -> None:
        if self._marker is not None:
            self.canvas.scene().removeItem(self._marker)
            self._marker = None

    def _toggle_pick(self, on: bool) -> None:
        if on:
            self._previous_tool = self.canvas.mapTool()
            self._map_tool = QgsMapToolEmitPoint(self.canvas)
            self._map_tool.canvasClicked.connect(self._picked)
            self._map_tool.deactivated.connect(lambda: self.btn_pick.setChecked(False))
            self.canvas.setMapTool(self._map_tool)
        elif self._map_tool is not None:
            if self.canvas.mapTool() is self._map_tool:
                self.canvas.unsetMapTool(self._map_tool)
                if self._previous_tool is not None:
                    self.canvas.setMapTool(self._previous_tool)
            self._map_tool = None

    def _picked(self, point: QgsPointXY, _button) -> None:
        try:
            ct = QgsCoordinateTransform(self.canvas.mapSettings().destinationCrs(), self.source.crs(),
                                        QgsProject.instance())
            p = ct.transform(point)
        except Exception as exc:  # noqa: BLE001
            self._message(f"Cannot use the clicked point: {exc}", Qgis.Warning)
            return
        conv = Converter(self.source, self.source, S.LoSign.POSITIVE)
        a, b = conv.from_crs_xy(p.x(), p.y()) if self.source.kind is S.Kind.LO else (p.x(), p.y())
        d = self.source.decimals
        self.in_a.setText(f"{a:.{d}f}")
        self.in_b.setText(f"{b:.{d}f}")
        self._convert_point()

    # ---------------------------------------------------------------- layer
    def _convert_layer(self) -> None:
        layer = self.cmb_layer.currentLayer()
        if layer is None:
            QMessageBox.warning(self, "No layer", "Choose a vector layer to convert.")
            return
        try:
            if self.chk_layer_crs.isChecked():
                matched = match_system(layer.crs())
                if matched is None:
                    self._message(f"Layer CRS {layer.crs().authid() or layer.crs().description()} is not "
                                  "one of the Zambia systems; QGIS will choose the transformation.",
                                  Qgis.Warning)
                    conv = self._converter(source=None, source_crs=layer.crs(),
                                           target_sign=self._sign(self.cmb_layer_out_sign))
                else:
                    conv = self._converter(source=matched, source_sign=S.LoSign.SIGNED,
                                           target_sign=self._sign(self.cmb_layer_out_sign))
            else:
                conv = self._converter(source_sign=self._sign(self.cmb_layer_sign),
                                       target_sign=self._sign(self.cmb_layer_out_sign))
            out_path = self.fw_layer_out.filePath().strip() or None
            self.progress.setVisible(True)
            self.btn_run_layer.setEnabled(False)
            result, stats = convert_layer(layer, conv, self.chk_selected.isChecked(), out_path,
                                          progress=self._progress)
        except (ValueError, IOError, ConversionError) as exc:
            self._message(f"Layer conversion failed: {exc}", Qgis.Critical)
            return
        finally:
            self.progress.setVisible(False)
            self.btn_run_layer.setEnabled(True)
        QgsProject.instance().addMapLayer(result)
        self._report(f"Layer '{layer.name()}' -> '{result.name()}'", stats)

    # ------------------------------------------------------------------ CSV
    def _load_csv_header(self, path: str) -> None:
        self.cmb_col_a.clear()
        self.cmb_col_b.clear()
        if not path or not os.path.isfile(path):
            return
        try:
            _dialect, header = sniff_csv(path)
        except (ValueError, OSError, UnicodeDecodeError) as exc:
            self._message(f"Cannot read CSV header: {exc}", Qgis.Warning)
            return
        self.cmb_col_a.addItems(header)
        self.cmb_col_b.addItems(header)
        self._guess_columns()
        if not self.fw_csv_out.filePath():
            base, _ext = os.path.splitext(path)
            self.fw_csv_out.setFilePath(f"{base}_{self.target.key}.csv")

    def _guess_columns(self) -> None:
        if self.cmb_col_a.count() == 0:
            return
        headers = [self.cmb_col_a.itemText(i) for i in range(self.cmb_col_a.count())]
        norm = [re.sub(r"[^a-z0-9_]", "", h.lower()) for h in headers]
        names_a, names_b = _GUESS[self.source.kind]
        for combo, names in ((self.cmb_col_a, names_a), (self.cmb_col_b, names_b)):
            for name in names:
                if name in norm:
                    combo.setCurrentIndex(norm.index(name))
                    break

    def _convert_csv(self) -> None:
        in_path = self.fw_csv_in.filePath().strip()
        out_path = self.fw_csv_out.filePath().strip()
        if not in_path or not out_path:
            QMessageBox.warning(self, "Missing file", "Choose both an input and an output CSV file.")
            return
        if os.path.exists(out_path) and QMessageBox.question(
                self, "Overwrite?", f"{out_path} exists. Overwrite it?") != QMessageBox.Yes:
            return
        try:
            conv = self._converter(source_sign=self._sign(self.cmb_csv_sign),
                                   target_sign=self._sign(self.cmb_csv_out_sign))
            self.progress.setVisible(True)
            self.btn_run_csv.setEnabled(False)
            stats = convert_csv(in_path, out_path, self.cmb_col_a.currentText(),
                                self.cmb_col_b.currentText(), conv, progress=self._progress)
        except (ValueError, OSError, UnicodeDecodeError, ConversionError) as exc:
            self._message(f"CSV conversion failed: {exc}", Qgis.Critical)
            return
        finally:
            self.progress.setVisible(False)
            self.btn_run_csv.setEnabled(True)
        self._report(f"CSV written to {out_path}", stats)

        if self.chk_csv_load.isChecked() and stats.converted:
            if self.target.kind is S.Kind.LO and self._sign(self.cmb_csv_out_sign) is S.LoSign.POSITIVE:
                self._message("Not added to the map: positive Lo values would plot mirrored. "
                              "Choose 'Signed GIS values' as output to map them.", Qgis.Warning)
                return
            try:
                name = os.path.splitext(os.path.basename(out_path))[0]
                col_a, col_b = self._out_columns(out_path)
                lyr = csv_points_layer(out_path, col_a, col_b, crs=self.target.crs(), name=name)
                QgsProject.instance().addMapLayer(lyr)
            except (IOError, ValueError) as exc:
                self._message(str(exc), Qgis.Warning)

    def _out_columns(self, out_path: str):
        """The names actually used for the converted columns (may carry a _1 suffix)."""
        _dialect, header = sniff_csv(out_path, "utf-8")
        fa, fb = self.target.field_names
        cols_a = [h for h in header if h == fa or h.startswith(fa + "_")]
        cols_b = [h for h in header if h == fb or h.startswith(fb + "_")]
        return cols_a[-1], cols_b[-1]

    # -------------------------------------------------------------- report
    def _report(self, title: str, stats) -> None:
        level = Qgis.Success if not stats.failed else Qgis.Warning
        lines = [f"{title}: {stats.summary()}"] + [f"  - {e}" for e in stats.errors]
        if stats.failed > len(stats.errors):
            lines.append(f"  ... and {stats.failed - len(stats.errors)} more")
        if stats.belts:
            lines.append(stats.belt_summary())
            belt = stats.suggested_belt
            for role, sys_ in (("From", self.source), ("To", self.target)):
                if sys_.kind is S.Kind.LO and sys_.central_meridian != belt:
                    lines.append(f"⚠ Most points fall in the Lo{belt} belt, but {role} is "
                                 f"Lo{sys_.central_meridian:.0f}. Check the belt.")
                    level = Qgis.Warning
        self.log.appendPlainText("\n".join(lines))
        self.iface.messageBar().pushMessage("Lo/UTM", lines[0], level, 8)

    # ------------------------------------------------------------ cleanup
    def closeEvent(self, event) -> None:  # noqa: N802 (Qt API)
        self.btn_pick.setChecked(False)
        self._remove_marker()
        super().closeEvent(event)
