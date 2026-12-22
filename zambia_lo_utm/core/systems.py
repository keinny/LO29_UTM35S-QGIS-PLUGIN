# SPDX-FileCopyrightText: 2026 Kenneth Nondo
# SPDX-License-Identifier: GPL-2.0-or-later
"""Coordinate systems supported by the plugin (Zambia only).

Every system the user can pick is described by a :class:`CoordSystem`. The
Lo definitions are rigorous Transverse Mercator projections on the Arc 1950
datum, so Lo <-> Arc 1950 UTM needs no fitted transformation. They were checked
against surveyed control points to within 1 mm.

Lo belts Lo23, Lo25, Lo27, Lo29, Lo31, Lo33 (Gauss conform, as used on Zambian
title deeds) all share the parameters below; only the central meridian
changes (23, 25, ... 33 deg E). Each belt is normally used within +/-1 deg of
its central meridian. Lo29 shown:

    Ellipsoid       Clarke 1880 (Arc)  a = 6378249.145 m, 1/f = 293.4663077
    Datum           Arc 1950 (EPSG:6209)
    Projection      Transverse Mercator
    Central merid.  29 deg E, latitude of origin 0 (equator)
    Scale factor    1.0
    False E / N     0 / 0
    Axes            Y = westing (positive west of 29 E),
                    X = southing (positive south of the equator)

In a GIS, Lo coordinates are normally stored *signed* (x = -Y, y = -X) so that
maps are not mirrored. The plugin supports both that convention and the
"title deed" convention (positive Y/X); see :class:`LoSign`.

UTM 34S / 35S / 36S
    On Arc 1950 (EPSG:20934/20935/20936) - same datum as Lo29, so Lo <-> UTM
    is an exact map-projection change, no datum shift.
    On WGS 84 (EPSG:32734/32735/32736) - needs a datum shift, see
    ``ARC1950_TO_WGS84_PIPELINE``.
"""

import math
from dataclasses import dataclass
from enum import Enum
from typing import Dict, List, Optional, Tuple

from qgis.core import QgsCoordinateReferenceSystem

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

#: Geographic Arc 1950 (Clarke 1880 Arc ellipsoid).
ARC1950_GEOG_AUTHID = "EPSG:4209"
#: Geographic WGS 84.
WGS84_GEOG_AUTHID = "EPSG:4326"

#: EPSG:1120 "Arc 1950 to WGS 84 (8)" - the Zambia-specific 3-parameter shift
#: (dX=-147, dY=-74, dZ=-283 m; EPSG accuracy 41 m). On 2026-12-15 ``projinfo
#: -s EPSG:4209 -t EPSG:4326 --area Zambia`` listed only this operation for
#: Zambia, and no Arc 1950 grid file is installed. Over the Zambia bounding box
#: PROJ also offers the regional EPSG:1113 "(1)" (44 m), which QGIS could
#: otherwise pick, so the pipeline below (identical to EPSG:1120) is forced.
ARC1950_TO_WGS84_EPSG = "EPSG:1120"
ARC1950_TO_WGS84_ACCURACY_M = 41
ARC1950_TO_WGS84_NAME = "Arc 1950 to WGS 84 (8) - Zambia, EPSG:1120"
ARC1950_TO_WGS84_PIPELINE = (
    "+proj=pipeline "
    "+step +proj=unitconvert +xy_in=deg +xy_out=rad "
    "+step +inv +proj=longlat +a=6378249.145 +rf=293.4663077 "
    "+step +proj=push +v_3 "
    "+step +proj=cart +a=6378249.145 +rf=293.4663077 "
    "+step +proj=helmert +x=-147 +y=-74 +z=-283 "
    "+step +inv +proj=cart +ellps=WGS84 "
    "+step +proj=pop +v_3 "
    "+step +proj=unitconvert +xy_in=rad +xy_out=deg"
)

#: Approximate extent of Zambia in geographic degrees (lon/lat).
ZAMBIA_EXTENT = (21.9, -18.1, 33.8, -8.2)  # (min_lon, min_lat, max_lon, max_lat)


def lo_wkt(central_meridian: int = 29) -> str:
    """WKT for an Arc 1950 Lo belt with standard (east/north) axes."""
    return (
        f'PROJCS["Arc 1950 / Zambia Lo{central_meridian}",'
        'GEOGCS["Arc 1950",DATUM["Arc_1950",'
        'SPHEROID["Clarke 1880 (Arc)",6378249.145,293.4663077,AUTHORITY["EPSG","7013"]],'
        'AUTHORITY["EPSG","6209"]],'
        'PRIMEM["Greenwich",0,AUTHORITY["EPSG","8901"]],'
        'UNIT["degree",0.0174532925199433,AUTHORITY["EPSG","9122"]],'
        'AUTHORITY["EPSG","4209"]],'
        'PROJECTION["Transverse_Mercator"],'
        'PARAMETER["latitude_of_origin",0],'
        f'PARAMETER["central_meridian",{central_meridian}],'
        'PARAMETER["scale_factor",1],'
        'PARAMETER["false_easting",0],'
        'PARAMETER["false_northing",0],'
        'UNIT["metre",1,AUTHORITY["EPSG","9001"]],'
        'AXIS["Easting",EAST],AXIS["Northing",NORTH]]'
    )


class Datum(Enum):
    ARC1950 = "Arc 1950"
    WGS84 = "WGS 84"


class Kind(Enum):
    LO = "lo"          # Gauss conform westing/southing
    UTM = "utm"        # easting/northing (south hemisphere)
    GEOGRAPHIC = "geo"  # longitude/latitude in degrees


class LoSign(Enum):
    """How Lo coordinates are written in the input or output data."""

    #: Y and X positive (westing/southing), as on title deeds and survey
    #: diagrams.
    POSITIVE = "positive"
    #: Signed GIS convention: x = -Y, y = -X (map not mirrored).
    SIGNED = "signed"


@dataclass(frozen=True)
class CoordSystem:
    key: str
    label: str
    kind: Kind
    datum: Datum
    #: authid (``EPSG:xxxx``) or None when ``wkt`` is used.
    authid: Optional[str] = None
    wkt: Optional[str] = None
    #: UTM zone central meridian / Lo central meridian, degrees.
    central_meridian: Optional[float] = None
    #: Labels for the first and second coordinate as shown to the user.
    axis_labels: Tuple[str, str] = ("X", "Y")
    #: Field names written to output layers / CSV.
    field_names: Tuple[str, str] = ("X", "Y")
    decimals: int = 3

    def crs(self) -> QgsCoordinateReferenceSystem:
        if self.wkt:
            crs = QgsCoordinateReferenceSystem.fromWkt(self.wkt)
        else:
            crs = QgsCoordinateReferenceSystem(self.authid)
        if not crs.isValid():
            raise RuntimeError(f"QGIS could not build the CRS for {self.label}.")
        return crs

    @property
    def geographic_authid(self) -> str:
        return ARC1950_GEOG_AUTHID if self.datum is Datum.ARC1950 else WGS84_GEOG_AUTHID

    @property
    def zone_lon_range(self) -> Optional[Tuple[float, float]]:
        """Normal longitude range of a UTM zone (CM +/- 3 deg)."""
        if self.kind is Kind.UTM and self.central_meridian is not None:
            return self.central_meridian - 3.0, self.central_meridian + 3.0
        return None


def _utm(zone: int, datum: Datum) -> CoordSystem:
    base = 20900 if datum is Datum.ARC1950 else 32700
    cm = zone * 6 - 183
    tag = "arc" if datum is Datum.ARC1950 else "wgs"
    return CoordSystem(
        key=f"{tag}_utm{zone}s",
        label=f"UTM {zone}S ({datum.value}) - EPSG:{base + zone}",
        kind=Kind.UTM,
        datum=datum,
        authid=f"EPSG:{base + zone}",
        central_meridian=cm,
        axis_labels=("Easting (E)", "Northing (N)"),
        field_names=(f"UTM{zone}S_E", f"UTM{zone}S_N"),
    )


#: Central meridians of the Zambian Lo (Gauss conform) belts, west to east.
LO_BELTS: Tuple[int, ...] = (23, 25, 27, 29, 31, 33)
DEFAULT_LO_BELT = 29
#: Half-width of a Lo belt in degrees of longitude.
LO_BELT_HALF_WIDTH = 1.0


def _lo(cm: int) -> CoordSystem:
    return CoordSystem(
        key=f"lo{cm}",
        label=f"Zambia Lo{cm} (Arc 1950) - Y westing / X southing",
        kind=Kind.LO,
        datum=Datum.ARC1950,
        wkt=lo_wkt(cm),
        central_meridian=cm,
        axis_labels=("Y (westing)", "X (southing)"),
        field_names=(f"LO{cm}_Y", f"LO{cm}_X"),
    )


LO_SYSTEMS: Dict[int, CoordSystem] = {cm: _lo(cm) for cm in LO_BELTS}
LO29 = LO_SYSTEMS[29]


def lo_belt_for_lon(lon: float) -> int:
    """The Lo belt normally used at ``lon``: the odd meridian within 1 deg.

    Points exactly on an even meridian (a belt edge) go to the eastern belt.
    Outside 22-34 E the nearest of Lo23/Lo33 is returned.
    """
    belt = 2 * math.floor(lon / 2.0) + 1
    return int(min(max(belt, LO_BELTS[0]), LO_BELTS[-1]))


def lo_system(cm: int) -> CoordSystem:
    try:
        return LO_SYSTEMS[int(cm)]
    except (KeyError, ValueError, TypeError):
        raise ValueError(f"Unknown Lo belt '{cm}'. Use one of "
                         f"{', '.join(f'Lo{b}' for b in LO_BELTS)}.") from None


ARC1950_GEO = CoordSystem(
    key="arc_geo",
    label="Arc 1950 longitude/latitude - EPSG:4209",
    kind=Kind.GEOGRAPHIC,
    datum=Datum.ARC1950,
    authid=ARC1950_GEOG_AUTHID,
    axis_labels=("Longitude", "Latitude"),
    field_names=("ARC_LON", "ARC_LAT"),
    decimals=8,
)

WGS84_GEO = CoordSystem(
    key="wgs_geo",
    label="WGS 84 longitude/latitude - EPSG:4326",
    kind=Kind.GEOGRAPHIC,
    datum=Datum.WGS84,
    authid=WGS84_GEOG_AUTHID,
    axis_labels=("Longitude", "Latitude"),
    field_names=("WGS_LON", "WGS_LAT"),
    decimals=8,
)

#: All systems, in the order they appear in the dialog.
SYSTEMS: List[CoordSystem] = [
    *LO_SYSTEMS.values(),
    _utm(34, Datum.ARC1950),
    _utm(35, Datum.ARC1950),
    _utm(36, Datum.ARC1950),
    _utm(34, Datum.WGS84),
    _utm(35, Datum.WGS84),
    _utm(36, Datum.WGS84),
    ARC1950_GEO,
    WGS84_GEO,
]

SYSTEMS_BY_KEY: Dict[str, CoordSystem] = {s.key: s for s in SYSTEMS}

DEFAULT_SOURCE_KEY = "lo29"
DEFAULT_TARGET_KEY = "arc_utm35s"


def system(key: str) -> CoordSystem:
    try:
        return SYSTEMS_BY_KEY[key]
    except KeyError:
        raise ValueError(f"Unknown coordinate system '{key}'.") from None
