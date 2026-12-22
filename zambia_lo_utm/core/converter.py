# SPDX-FileCopyrightText: 2026 Kenneth Nondo
# SPDX-License-Identifier: GPL-2.0-or-later
"""Point and geometry conversion between the systems in :mod:`.systems`.

The conversion always runs as an explicit chain so it is clear which datum
shift (if any) is used::

    source CRS -> source geographic -> [datum shift] -> target geographic -> target CRS

Lo (any belt) <-> Arc 1950 UTM never needs a datum shift (same datum and
ellipsoid), so it is exact. A shift is only applied when one side is on WGS 84;
then the Zambia-specific EPSG:1120 "Arc 1950 to WGS 84 (8)" is forced.
"""

import math
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from qgis.PyQt.QtGui import QTransform
from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsCoordinateTransformContext,
    QgsCsException,
    QgsGeometry,
    QgsPointXY,
)

from .systems import (
    ARC1950_GEOG_AUTHID,
    ARC1950_TO_WGS84_NAME,
    ARC1950_TO_WGS84_PIPELINE,
    LO_BELT_HALF_WIDTH,
    WGS84_GEOG_AUTHID,
    ZAMBIA_EXTENT,
    CoordSystem,
    Datum,
    Kind,
    LoSign,
    SYSTEMS,
    lo_belt_for_lon,
)


class ConversionError(Exception):
    """Raised when a coordinate cannot be converted (bad input or PROJ error)."""


@dataclass
class PointResult:
    #: Output coordinates in the target's data convention (Lo: see LoSign).
    x: float
    y: float
    #: Arc 1950 longitude/latitude of the point (used for the range checks).
    lon: float
    lat: float
    warnings: List[str] = field(default_factory=list)

    @property
    def suggested_belt(self) -> int:
        """Lo belt normally used at this point's longitude."""
        return lo_belt_for_lon(self.lon)


def utm_zone_for_lon(lon: float) -> int:
    return int(math.floor((lon + 180.0) / 6.0)) + 1


def match_system(crs: QgsCoordinateReferenceSystem) -> Optional[CoordSystem]:
    """Return the plugin system equal to ``crs``, if any."""
    if not crs.isValid():
        return None
    for s in SYSTEMS:
        if s.authid and crs.authid() == s.authid:
            return s
        if s.kind is Kind.LO and crs == s.crs():
            return s
    return None


def _flip_geometry(geom: QgsGeometry) -> None:
    """Swap the sign of x and y in place (positive Lo <-> signed Lo)."""
    geom.transform(QTransform(-1, 0, 0, -1, 0, 0))


class Converter:
    """Convert coordinates from ``source`` to ``target``.

    :param source: source system, or ``None`` together with ``source_crs`` for
        an arbitrary layer CRS (then QGIS picks the transformation).
    :param source_lo_sign: how Lo values are written in the input data.
    :param target_lo_sign: how Lo values should be written in the output
        attributes / single-point result. Output *geometries* are always signed
        so maps are not mirrored.
    """

    def __init__(
        self,
        source: Optional[CoordSystem],
        target: CoordSystem,
        source_lo_sign: LoSign = LoSign.POSITIVE,
        target_lo_sign: LoSign = LoSign.POSITIVE,
        source_crs: Optional[QgsCoordinateReferenceSystem] = None,
    ):
        if source is None and (source_crs is None or not source_crs.isValid()):
            raise ValueError("Either a source system or a valid source CRS is required.")
        self.source = source
        self.target = target
        self.source_lo_sign = source_lo_sign
        self.target_lo_sign = target_lo_sign
        self.source_crs = source.crs() if source else source_crs
        self.target_crs = target.crs()
        self._steps: List[Tuple[QgsCoordinateTransform, bool]] = []
        self.datum_shift_used: Optional[str] = None
        self._build_chain()
        self._check_steps: List[Tuple[QgsCoordinateTransform, bool]] = []
        self._build_check_chain()

    # ------------------------------------------------------------------ chain
    def _build_chain(self) -> None:
        empty = QgsCoordinateTransformContext()
        if self.source is None:
            # Unknown layer CRS: let QGIS choose the operation.
            self._steps.append((QgsCoordinateTransform(self.source_crs, self.target_crs, empty), False))
            self.datum_shift_used = "QGIS default (layer CRS not recognised)"
            return

        src_geo = QgsCoordinateReferenceSystem(self.source.geographic_authid)
        dst_geo = QgsCoordinateReferenceSystem(self.target.geographic_authid)

        if self.source.kind is not Kind.GEOGRAPHIC:
            self._steps.append((QgsCoordinateTransform(self.source_crs, src_geo, empty), False))

        if self.source.datum is not self.target.datum:
            reverse = self.source.datum is Datum.WGS84
            self._steps.append((self._zambia_shift(), reverse))
            self.datum_shift_used = ARC1950_TO_WGS84_NAME

        if self.target.kind is not Kind.GEOGRAPHIC:
            self._steps.append((QgsCoordinateTransform(dst_geo, self.target_crs, empty), False))

    @staticmethod
    def _zambia_shift() -> QgsCoordinateTransform:
        arc = QgsCoordinateReferenceSystem(ARC1950_GEOG_AUTHID)
        wgs = QgsCoordinateReferenceSystem(WGS84_GEOG_AUTHID)
        ctx = QgsCoordinateTransformContext()
        ctx.addCoordinateOperation(arc, wgs, ARC1950_TO_WGS84_PIPELINE)
        shift = QgsCoordinateTransform(arc, wgs, ctx)
        shift.setAllowFallbackTransforms(False)
        return shift

    def _build_check_chain(self) -> None:
        """Steps from the source CRS to Arc 1950 lon/lat (for range checks)."""
        arc = QgsCoordinateReferenceSystem(ARC1950_GEOG_AUTHID)
        empty = QgsCoordinateTransformContext()
        if self.source is not None and self.source.datum is Datum.WGS84:
            wgs = QgsCoordinateReferenceSystem(WGS84_GEOG_AUTHID)
            if self.source.kind is not Kind.GEOGRAPHIC:
                self._check_steps.append((QgsCoordinateTransform(self.source_crs, wgs, empty), False))
            self._check_steps.append((self._zambia_shift(), True))
        else:
            self._check_steps.append((QgsCoordinateTransform(self.source_crs, arc, empty), False))

    @staticmethod
    def _run_point(steps, p: QgsPointXY) -> QgsPointXY:
        for ct, reverse in steps:
            direction = Qgis.TransformDirection.Reverse if reverse else Qgis.TransformDirection.Forward
            p = ct.transform(p, direction)
        return p

    # ------------------------------------------------------------ sign helpers
    def _source_is_positive_lo(self) -> bool:
        return (self.source is not None and self.source.kind is Kind.LO
                and self.source_lo_sign is LoSign.POSITIVE)

    def _target_is_positive_lo(self) -> bool:
        return self.target.kind is Kind.LO and self.target_lo_sign is LoSign.POSITIVE

    def to_crs_xy(self, a: float, b: float) -> Tuple[float, float]:
        """Input data values -> x/y in the source CRS."""
        return (-a, -b) if self._source_is_positive_lo() else (a, b)

    def from_crs_xy(self, x: float, y: float) -> Tuple[float, float]:
        """x/y in the target CRS -> output data values."""
        return (-x, -y) if self._target_is_positive_lo() else (x, y)

    # ------------------------------------------------------------------ checks
    def lonlat_of_source(self, x: float, y: float) -> Tuple[float, float]:
        """Arc 1950 lon/lat for a point already in source-CRS x/y."""
        g = self._run_point(self._check_steps, QgsPointXY(x, y))
        return g.x(), g.y()

    def range_warnings(self, lon: float, lat: float) -> List[str]:
        warnings = []
        min_lon, min_lat, max_lon, max_lat = ZAMBIA_EXTENT
        if not (min_lon <= lon <= max_lon and min_lat <= lat <= max_lat):
            warnings.append(
                f"Point is outside Zambia ({lon:.4f}E, {lat:.4f}); check the "
                "input values, the column order and the coordinate system."
            )
        for role, sys_ in (("source", self.source), ("target", self.target)):
            if sys_ is None:
                continue
            rng = sys_.zone_lon_range
            if rng and not (rng[0] <= lon <= rng[1]):
                warnings.append(
                    f"Longitude {lon:.4f} is outside the normal range of the {role} "
                    f"zone ({rng[0]:.0f}E-{rng[1]:.0f}E); UTM zone "
                    f"{utm_zone_for_lon(lon)}S would normally be used here."
                )
            if (sys_.kind is Kind.LO
                    and abs(lon - sys_.central_meridian) > LO_BELT_HALF_WIDTH + 1e-9):
                cm = sys_.central_meridian
                belt = lo_belt_for_lon(lon)
                hint = (f" Lo{belt} would normally be used here." if belt != cm else "")
                warnings.append(
                    f"Longitude {lon:.4f} is outside the {role} Lo{cm} belt "
                    f"({cm - 1:.0f}E-{cm + 1:.0f}E); scale distortion grows away from "
                    f"the belt.{hint}"
                )
        return warnings

    def plausibility_hints(self, a: float, b: float) -> List[str]:
        """Cheap checks on raw input that point to swapped columns."""
        if self.source is None:
            return []
        if self.source.kind is Kind.LO and abs(a) > abs(b):
            return ["Y (westing) is larger than X (southing) - are Y and X swapped?"]
        if self.source.kind is Kind.UTM and abs(a) > 1_000_000 > abs(b):
            return ["Easting is larger than northing - are E and N swapped?"]
        return []

    # --------------------------------------------------------------- converting
    def convert_point(self, a: float, b: float) -> PointResult:
        """Convert one point given in the source data convention."""
        for v in (a, b):
            if v is None or not math.isfinite(v):
                raise ConversionError("Coordinates must be finite numbers.")
        x, y = self.to_crs_xy(a, b)
        try:
            out = self._run_point(self._steps, QgsPointXY(x, y))
            lon, lat = self.lonlat_of_source(x, y)
        except QgsCsException as exc:
            raise ConversionError(f"Coordinate transformation failed: {exc}") from exc
        if not (math.isfinite(out.x()) and math.isfinite(out.y())):
            raise ConversionError("Transformation returned an invalid result.")
        ox, oy = self.from_crs_xy(out.x(), out.y())
        warnings = self.plausibility_hints(a, b) + self.range_warnings(lon, lat)
        return PointResult(ox, oy, lon, lat, warnings)

    def convert_geometry(self, geom: QgsGeometry) -> QgsGeometry:
        """Return a converted copy of ``geom`` (output always signed)."""
        g = QgsGeometry(geom)
        if self._source_is_positive_lo():
            _flip_geometry(g)
        for ct, reverse in self._steps:
            direction = Qgis.TransformDirection.Reverse if reverse else Qgis.TransformDirection.Forward
            if g.transform(ct, direction) != Qgis.GeometryOperationResult.Success:
                raise ConversionError("Geometry transformation failed.")
        return g

    def source_crs_geometry(self, geom: QgsGeometry) -> QgsGeometry:
        """``geom`` expressed in proper source-CRS x/y (undo positive Lo)."""
        g = QgsGeometry(geom)
        if self._source_is_positive_lo():
            _flip_geometry(g)
        return g
