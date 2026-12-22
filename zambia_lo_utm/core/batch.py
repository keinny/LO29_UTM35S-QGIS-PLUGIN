# SPDX-FileCopyrightText: 2026 Kenneth Nondo
# SPDX-License-Identifier: GPL-2.0-or-later
"""Converting whole vector layers and CSV files."""

import csv
import math
import os
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence

from qgis.PyQt.QtCore import QVariant
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsFeature,
    QgsField,
    QgsFields,
    QgsProject,
    QgsVectorFileWriter,
    QgsVectorLayer,
    QgsWkbTypes,
)

from .converter import ConversionError, Converter
from .systems import lo_belt_for_lon

#: Called with a percentage 0-100; return True to cancel.
ProgressCallback = Callable[[float], bool]

WARNING_FIELD = "CONV_WARN"
MAX_REPORTED_ERRORS = 20


@dataclass
class BatchStats:
    total: int = 0
    converted: int = 0
    failed: int = 0
    with_warnings: int = 0
    cancelled: bool = False
    errors: List[str] = field(default_factory=list)
    #: How many converted points fall in each Lo belt (by longitude).
    belts: Dict[int, int] = field(default_factory=dict)

    def add_belt(self, lon: float) -> None:
        belt = lo_belt_for_lon(lon)
        self.belts[belt] = self.belts.get(belt, 0) + 1

    @property
    def suggested_belt(self) -> Optional[int]:
        """The Lo belt most of the converted points fall in."""
        if not self.belts:
            return None
        return max(self.belts.items(), key=lambda kv: kv[1])[0]

    def belt_summary(self) -> str:
        if not self.belts:
            return ""
        parts = ", ".join(f"Lo{b}: {n}" for b, n in sorted(self.belts.items()))
        return f"Points by Lo belt (from longitude): {parts}. Suggested belt: Lo{self.suggested_belt}."

    def add_error(self, message: str) -> None:
        self.failed += 1
        if len(self.errors) < MAX_REPORTED_ERRORS:
            self.errors.append(message)

    def summary(self) -> str:
        text = (f"{self.converted} of {self.total} converted, {self.failed} failed, "
                f"{self.with_warnings} with warnings.")
        if self.cancelled:
            text += " Cancelled by user."
        return text


def unique_name(name: str, existing: Sequence[str]) -> str:
    """``name`` or ``name_1``, ``name_2``... so it does not clash (case-insensitive)."""
    taken = {n.lower() for n in existing}
    if name.lower() not in taken:
        return name
    i = 1
    while f"{name}_{i}".lower() in taken:
        i += 1
    return f"{name}_{i}"


def _round(v: float, decimals: int) -> float:
    return round(v, decimals)


# --------------------------------------------------------------------- layers
def convert_layer(
    layer: QgsVectorLayer,
    converter: Converter,
    selected_only: bool = False,
    output_path: Optional[str] = None,
    output_name: Optional[str] = None,
    progress: Optional[ProgressCallback] = None,
) -> (QgsVectorLayer, BatchStats):
    """Convert every feature of ``layer`` into a new layer in the target CRS.

    For point layers the converted coordinates (and the source coordinates)
    are added as attribute fields. A ``CONV_WARN`` field holds range warnings.
    If ``output_path`` is given (``.gpkg`` or ``.shp``) the result is written
    there and the saved layer is returned; otherwise a memory layer.
    """
    if layer is None or not layer.isValid():
        raise ValueError("Choose a valid vector layer.")
    if layer.geometryType() in (QgsWkbTypes.NullGeometry, QgsWkbTypes.UnknownGeometry):
        raise ValueError(f"Layer '{layer.name()}' has no geometry to convert.")

    target = converter.target
    src_names = (converter.source.field_names if converter.source else ("SRC_X", "SRC_Y"))
    is_point = QgsWkbTypes.flatType(layer.wkbType()) == QgsWkbTypes.Point

    fields = QgsFields(layer.fields())
    existing = [f.name() for f in fields]
    added = {}
    extra = [WARNING_FIELD]
    if is_point:
        extra = [src_names[0], src_names[1], target.field_names[0], target.field_names[1], WARNING_FIELD]
    for name in extra:
        new = unique_name(name, existing)
        existing.append(new)
        added[name] = new
        if name == WARNING_FIELD:
            fields.append(QgsField(new, QVariant.String, len=254))
        else:
            fields.append(QgsField(new, QVariant.Double, len=20, prec=8))

    name = output_name or f"{layer.name()} [{target.label.split(' - ')[0]}]"
    mem = QgsVectorLayer(QgsWkbTypes.displayString(layer.wkbType()), name, "memory")
    mem.setCrs(converter.target_crs)
    provider = mem.dataProvider()
    provider.addAttributes(fields.toList())
    mem.updateFields()

    stats = BatchStats()
    features = layer.getSelectedFeatures() if selected_only else layer.getFeatures()
    total = layer.selectedFeatureCount() if selected_only else layer.featureCount()
    stats.total = total
    out_features = []

    for i, feat in enumerate(features):
        if progress and total and progress(100.0 * i / total):
            stats.cancelled = True
            break
        geom = feat.geometry()
        out = QgsFeature(mem.fields())
        attrs = list(feat.attributes()) + [None] * len(extra)
        if geom is None or geom.isNull() or geom.isEmpty():
            out.setAttributes(attrs)
            out_features.append(out)
            stats.add_error(f"Feature {feat.id()}: no geometry (copied without geometry).")
            continue
        try:
            new_geom = converter.convert_geometry(geom)
            src_geom = converter.source_crs_geometry(geom)
            ref = src_geom.asPoint() if is_point else src_geom.centroid().asPoint()
            lon, lat = converter.lonlat_of_source(ref.x(), ref.y())
            warnings = converter.range_warnings(lon, lat)
        except ConversionError as exc:
            stats.add_error(f"Feature {feat.id()}: {exc}")
            continue
        except Exception as exc:  # QgsCsException and friends
            stats.add_error(f"Feature {feat.id()}: transformation failed ({exc}).")
            continue

        base = len(feat.attributes())
        if is_point:
            sp = geom.asPoint()  # raw input values, as the user stored them
            tp = new_geom.asPoint()
            tx, ty = converter.from_crs_xy(tp.x(), tp.y())
            d_src = converter.source.decimals if converter.source else 3
            attrs[base:base + 4] = [_round(sp.x(), d_src), _round(sp.y(), d_src),
                                    _round(tx, target.decimals), _round(ty, target.decimals)]
        stats.add_belt(lon)
        attrs[-1] = " | ".join(warnings) if warnings else None
        if warnings:
            stats.with_warnings += 1
        out.setAttributes(attrs)
        out.setGeometry(new_geom)
        out_features.append(out)
        stats.converted += 1

    provider.addFeatures(out_features)
    mem.updateExtents()
    if progress:
        progress(100.0)

    if not output_path:
        return mem, stats
    return _save_layer(mem, output_path, name), stats


def _save_layer(mem: QgsVectorLayer, path: str, name: str) -> QgsVectorLayer:
    ext = os.path.splitext(path)[1].lower()
    drivers = {".gpkg": "GPKG", ".shp": "ESRI Shapefile", ".geojson": "GeoJSON"}
    if ext not in drivers:
        raise ValueError("Output file must end in .gpkg, .shp or .geojson.")
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = drivers[ext]
    options.fileEncoding = "UTF-8"
    if ext == ".gpkg":
        options.layerName = name
    err, msg, new_file, _new_layer = QgsVectorFileWriter.writeAsVectorFormatV3(
        mem, path, QgsProject.instance().transformContext(), options)
    if err != QgsVectorFileWriter.NoError:
        raise IOError(f"Could not write '{path}': {msg}")
    uri = new_file or path
    if ext == ".gpkg":
        uri = f"{uri}|layername={name}"
    saved = QgsVectorLayer(uri, name, "ogr")
    if not saved.isValid():
        raise IOError(f"Wrote '{path}' but could not open it again.")
    return saved


# ------------------------------------------------------------------------ CSV
def sniff_csv(path: str, encoding: str = "utf-8-sig"):
    """Return ``(dialect, header)`` for a CSV/TXT file."""
    if not os.path.isfile(path):
        raise FileNotFoundError(f"File not found: {path}")
    with open(path, newline="", encoding=encoding) as fh:
        sample = fh.read(64 * 1024)
    if not sample.strip():
        raise ValueError("The CSV file is empty.")
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    header = next(csv.reader(sample.splitlines(), dialect))
    header = [h.strip() for h in header]
    if len(header) < 2:
        raise ValueError("The CSV needs a header row with at least two columns.")
    return dialect, header


def _parse_number(text: str) -> float:
    t = (text or "").strip().replace(" ", "")
    if not t:
        raise ValueError("empty value")
    v = float(t)
    if not math.isfinite(v):
        raise ValueError("not a finite number")
    return v


def convert_csv(
    in_path: str,
    out_path: str,
    x_column: str,
    y_column: str,
    converter: Converter,
    encoding: str = "utf-8-sig",
    progress: Optional[ProgressCallback] = None,
) -> BatchStats:
    """Convert the coordinates in ``x_column``/``y_column`` of a CSV.

    For a Lo source ``x_column`` is Y (westing) and ``y_column`` is X
    (southing). All input columns are copied and the target coordinates plus
    a warning column are appended. Rows that cannot be read are kept with the
    reason in the warning column.
    """
    if os.path.abspath(in_path) == os.path.abspath(out_path):
        raise ValueError("Choose a different output file; the input would be overwritten.")
    dialect, header = sniff_csv(in_path, encoding)
    for col in (x_column, y_column):
        if col not in header:
            raise ValueError(f"Column '{col}' not found in the CSV header.")
    if x_column == y_column:
        raise ValueError("The two coordinate columns must be different.")
    xi, yi = header.index(x_column), header.index(y_column)

    target = converter.target
    out_cols = [unique_name(target.field_names[0], header)]
    out_cols.append(unique_name(target.field_names[1], header + out_cols))
    out_cols.append(unique_name(WARNING_FIELD, header + out_cols))

    with open(in_path, newline="", encoding=encoding) as fh:
        rows = list(csv.reader(fh, dialect))[1:]

    stats = BatchStats(total=sum(1 for r in rows if any(c.strip() for c in r)))
    fmt = f"{{:.{target.decimals}f}}"
    with open(out_path, "w", newline="", encoding="utf-8") as out:
        writer = csv.writer(out, delimiter=dialect.delimiter)
        writer.writerow(header + out_cols)
        for n, row in enumerate(rows, start=2):
            if not any(c.strip() for c in row):
                continue
            if progress and stats.total and progress(100.0 * n / (len(rows) + 1)):
                stats.cancelled = True
                break
            row = row + [""] * (len(header) - len(row))
            try:
                a, b = _parse_number(row[xi]), _parse_number(row[yi])
                res = converter.convert_point(a, b)
            except (ValueError, ConversionError) as exc:
                stats.add_error(f"Line {n}: {exc}")
                writer.writerow(row + ["", "", f"ERROR: {exc}"])
                continue
            stats.add_belt(res.lon)
            if res.warnings:
                stats.with_warnings += 1
            writer.writerow(row + [fmt.format(res.x), fmt.format(res.y), " | ".join(res.warnings)])
            stats.converted += 1
    if progress:
        progress(100.0)
    return stats


def csv_points_layer(path: str, x_column: str, y_column: str,
                     crs: QgsCoordinateReferenceSystem, name: str) -> QgsVectorLayer:
    """Load a converted CSV as a delimited-text point layer."""
    from qgis.PyQt.QtCore import QUrl, QUrlQuery
    dialect, _ = sniff_csv(path, "utf-8")
    url = QUrl.fromLocalFile(path)
    query = QUrlQuery()
    for key, value in (("type", "csv"),
                       ("delimiter", "\\t" if dialect.delimiter == "\t" else dialect.delimiter),
                       ("xField", x_column), ("yField", y_column),
                       ("detectTypes", "yes"), ("geomType", "point")):
        query.addQueryItem(key, value)
    url.setQuery(query)
    uri = url.toString()
    layer = QgsVectorLayer(uri, name, "delimitedtext")
    if not layer.isValid():
        raise IOError("Could not load the converted CSV as a point layer.")
    layer.setCrs(crs)
    return layer
