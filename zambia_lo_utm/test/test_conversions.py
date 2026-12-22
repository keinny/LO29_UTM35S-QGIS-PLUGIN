#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kenneth Nondo
# SPDX-License-Identifier: GPL-2.0-or-later
"""Headless tests for the Zambia Lo (Lo23-Lo33) <-> UTM plugin.

Run with the Python that QGIS uses, from any folder:

    QT_QPA_PLATFORM=offscreen python3 /path/to/zambia_lo_utm/test/test_conversions.py

The reference points are synthetic: Lo29 values were made from round
longitude/latitude values, and the UTM 35S values were computed independently
with PROJ (pyproj) from the Lo29 definition. Exit code 0 = all checks passed.
"""

import csv
import math
import os
import sys
import tempfile

PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(PLUGIN_DIR))

from qgis.core import QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsVectorLayer  # noqa: E402

TOL = 0.01  # 1 cm

# Synthetic points: Lo29 Y (westing), X (southing) -> Arc 1950 UTM 35S E, N
CONTROL = [
    ("P1", 80572.102, 1686641.607, 634239.035, 8313786.501),  # 28.25E 15.25S
    ("P2", 80553.022, 1692174.140, 634207.239, 8308255.451),  # 28.25E 15.30S
    ("P3", 75182.580, 1692156.207, 639576.313, 8308223.919),  # 28.30E 15.30S
    ("P4", 75200.389, 1686623.728, 639609.380, 8313755.061),  # 28.30E 15.25S
    ("P5", 27121.819, 1437595.477, 689802.952, 8562340.674),  # 28.75E 13.00S
    ("P6", -43788.225, 1161082.403, 762694.473, 8838406.803),  # 29.40E 10.50S
    ("P7", -95943.751, 1858228.477, 809128.472, 8140469.996),  # 29.90E 16.80S
    ("P8", 97945.191, 1349250.495, 619665.133, 8651208.942),  # 28.10E 12.20S
]

failures = []


def check(cond, msg):
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    if not cond:
        failures.append(msg)


def main():
    from zambia_lo_utm.core import systems as S
    from zambia_lo_utm.core.converter import Converter, ConversionError
    from zambia_lo_utm.core.batch import convert_csv, convert_layer

    lo, u34, u35, u36 = (S.system(k) for k in ("lo29", "arc_utm34s", "arc_utm35s", "arc_utm36s"))
    w35 = S.system("wgs_utm35s")

    print("\n1. Lo29 -> Arc 1950 UTM 35S against the synthetic reference points (tolerance 1 cm)")
    c = Converter(lo, u35)
    print(f"  {'ID':4} {'E calc':>13} {'E ref':>13} {'dE mm':>7} {'N calc':>14} {'N ref':>14} {'dN mm':>7}")
    for pid, y, x, e, n in CONTROL:
        r = c.convert_point(y, x)
        de, dn = (r.x - e) * 1000, (r.y - n) * 1000
        print(f"  {pid:4} {r.x:13.3f} {e:13.3f} {de:7.1f} {r.y:14.3f} {n:14.3f} {dn:7.1f}")
        check(abs(de) <= TOL * 1000 and abs(dn) <= TOL * 1000, f"{pid} within 1 cm")
        check(not r.warnings, f"{pid} has no range warnings")

    print("\n2. UTM 35S -> Lo29 (reverse) on the reference points")
    rc = Converter(u35, lo)
    for pid, y, x, e, n in CONTROL:
        r = rc.convert_point(e, n)
        check(abs(r.x - y) <= TOL and abs(r.y - x) <= TOL,
              f"{pid}: Y {r.x:.3f} (ref {y:.3f})  X {r.y:.3f} (ref {x:.3f})")

    print("\n4. Round trips Lo29 -> UTM 34S / 35S / 36S -> Lo29 (must close within 1 mm)")
    for z in (u34, u35, u36):
        fwd, back = Converter(lo, z), Converter(z, lo)
        for pid, y, x, _e, _n in CONTROL[:2] + CONTROL[-1:]:
            r = fwd.convert_point(y, x)
            b = back.convert_point(r.x, r.y)
            check(abs(b.x - y) < 0.001 and abs(b.y - x) < 0.001,
                  f"{z.key} {pid}: E {r.x:.3f} N {r.y:.3f}, warnings={len(r.warnings)}")
    r34 = Converter(lo, u34).convert_point(*CONTROL[0][1:3])
    check(any("zone" in w for w in r34.warnings), "zone-range warning raised for 28.25E in UTM 34S")

    print("\n5. Range / input checks")
    r = c.convert_point(CONTROL[0][2], CONTROL[0][1])  # Y and X swapped
    check(any("swapped" in w for w in r.warnings), "swapped Y/X is flagged")
    check(any("outside Zambia" in w for w in r.warnings), "swapped Y/X point is outside Zambia")
    try:
        c.convert_point(float("nan"), 1.0)
        check(False, "NaN rejected")
    except ConversionError:
        check(True, "NaN rejected")

    print("\n6. Lo29 -> WGS 84 UTM 35S uses the Zambia datum shift")
    cw = Converter(lo, w35)
    r = cw.convert_point(CONTROL[0][1], CONTROL[0][2])
    print(f"  P1 on WGS 84 UTM 35S: E {r.x:.3f}  N {r.y:.3f}  ({cw.datum_shift_used})")
    back = Converter(w35, lo).convert_point(r.x, r.y)
    check(abs(back.x - CONTROL[0][1]) < 0.01 and abs(back.y - CONTROL[0][2]) < 0.01,
          "WGS 84 round trip closes within 1 cm")
    check(100 < math.hypot(r.x - CONTROL[0][3], r.y - CONTROL[0][4]) < 400,
          f"datum shift applied ({math.hypot(r.x - CONTROL[0][3], r.y - CONTROL[0][4]):.1f} m from Arc 1950)")

    print("\n7. Layer conversion (positive Lo points in a memory layer)")
    layer = QgsVectorLayer("Point?field=id:string", "lo_points", "memory")
    feats = []
    for pid, y, x, _e, _n in CONTROL:
        f = QgsFeature(layer.fields())
        f.setAttributes([pid])
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(y, x)))  # x=Y, y=X (positive)
        feats.append(f)
    layer.dataProvider().addFeatures(feats)
    out, stats = convert_layer(layer, Converter(lo, u35, S.LoSign.POSITIVE))
    print("  " + stats.summary())
    check(stats.converted == len(CONTROL) and stats.failed == 0, "all features converted")
    for f in out.getFeatures():
        ref = next(cp for cp in CONTROL if cp[0] == f["id"])
        p = f.geometry().asPoint()
        check(abs(p.x() - ref[3]) < TOL and abs(p.y() - ref[4]) < TOL
              and abs(f["UTM35S_E"] - ref[3]) < TOL and abs(f["LO29_Y"] - ref[1]) < TOL,
              f"layer {ref[0]} geometry/attributes match")

    print("\n8. Polygon layer (signed Lo storage) -> UTM 35S")
    poly = QgsVectorLayer("Polygon?field=n:int", "lo_poly", "memory")
    ring = [QgsPointXY(-cp[1], -cp[2]) for cp in CONTROL[:4]]
    pf = QgsFeature(poly.fields())
    pf.setAttributes([1])
    pf.setGeometry(QgsGeometry.fromPolygonXY([ring + [ring[0]]]))
    poly.dataProvider().addFeatures([pf])
    pout, pstats = convert_layer(poly, Converter(lo, u35, S.LoSign.SIGNED))
    v = next(pout.getFeatures()).geometry().vertexAt(0)
    check(pstats.converted == 1 and abs(v.x() - CONTROL[0][3]) < TOL and abs(v.y() - CONTROL[0][4]) < TOL,
          f"polygon first vertex E {v.x():.3f} N {v.y():.3f}")

    print("\n9. CSV conversion")
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "in.csv")
        dst = os.path.join(tmp, "out.csv")
        with open(src, "w", newline="") as fh:
            w = csv.writer(fh, delimiter=";")
            w.writerow(["ID", "Y", "X"])
            for pid, y, x, _e, _n in CONTROL:
                w.writerow([pid, y, x])
            w.writerow(["bad", "abc", "1"])
        st = convert_csv(src, dst, "Y", "X", Converter(lo, u35))
        print("  " + st.summary())
        with open(dst, newline="") as fh:
            rows = list(csv.DictReader(fh, delimiter=";"))
        ok = all(abs(float(r["UTM35S_E"]) - cp[3]) < TOL and abs(float(r["UTM35S_N"]) - cp[4]) < TOL
                 for r, cp in zip(rows, CONTROL))
        check(ok and st.converted == 8 and st.failed == 1 and rows[-1]["CONV_WARN"].startswith("ERROR"),
              "CSV values match and the bad row is reported")


    belts_and_zones(S, Converter, convert_csv, convert_layer)
    wgs84_operation(S, Converter)


def _grid_points(cm):
    """Arc 1950 lon/lat test points across a Lo belt (+/-0.9 deg) and Zambia's latitudes."""
    return [(cm + dl, lat) for dl in (-0.9, -0.35, 0.0, 0.5, 0.9) for lat in (-8.5, -12.0, -15.5, -17.9)]


def belts_and_zones(S, Converter, convert_csv, convert_layer):
    from zambia_lo_utm.core.converter import match_system
    try:
        import pyproj
    except ImportError:
        pyproj = None
        print("\n  (pyproj not installed: the independent pyproj checks are skipped)")

    arc = S.system("arc_geo")
    utms = [S.system(k) for k in ("arc_utm34s", "arc_utm35s", "arc_utm36s")]

    print("\n10. Lo belt definitions (independent check with pyproj, 1 mm)")
    for cm in S.LO_BELTS:
        lo = S.lo_system(cm)
        check(lo.key == f"lo{cm}" and lo.central_meridian == cm and lo.field_names == (f"LO{cm}_Y", f"LO{cm}_X"),
              f"Lo{cm}: key/central meridian/field names")
        check(match_system(lo.crs()) is lo, f"Lo{cm}: CRS is recognised again from a layer")
        if pyproj is None:
            continue
        tm = pyproj.Transformer.from_crs(
            "EPSG:4209",
            f"+proj=tmerc +lat_0=0 +lon_0={cm} +k=1 +x_0=0 +y_0=0 +a=6378249.145 +rf=293.4663077 +units=m +no_defs",
            always_xy=True)
        to_lo = Converter(arc, lo)
        worst = 0.0
        for lon, lat in _grid_points(cm):
            r = to_lo.convert_point(lon, lat)
            ex, ey = tm.transform(lon, lat)  # easting/northing; Lo Y = -E, X = -N
            worst = max(worst, abs(r.x + ex), abs(r.y + ey))
        check(worst < 0.001, f"Lo{cm}: geographic -> Lo matches pyproj tmerc (worst {worst * 1000:.3f} mm)")
        on_cm = to_lo.convert_point(cm, -13.0)
        west = to_lo.convert_point(cm - 0.5, -13.0)
        check(abs(on_cm.x) < 0.001 and on_cm.y > 1_400_000 and west.x > 0,
              f"Lo{cm}: Y=0 on {cm}E, X southing positive, Y westing positive west of CM")

    print("\n11. Round trips for every belt x Arc 1950 UTM 34S/35S/36S, and cross-check via lon/lat")
    for cm in S.LO_BELTS:
        lo = S.lo_system(cm)
        to_lo, lo_to_geo = Converter(arc, lo), Converter(lo, arc)
        pts = [to_lo.convert_point(lon, lat) for lon, lat in _grid_points(cm)]
        for z in utms:
            fwd, back = Converter(lo, z), Converter(z, lo)
            geo_to_z = Converter(arc, z)
            rt = cross = 0.0
            for p in pts:
                r = fwd.convert_point(p.x, p.y)
                b = back.convert_point(r.x, r.y)
                rt = max(rt, abs(b.x - p.x), abs(b.y - p.y))
                g = lo_to_geo.convert_point(p.x, p.y)
                v = geo_to_z.convert_point(g.x, g.y)
                cross = max(cross, abs(v.x - r.x), abs(v.y - r.y))
            check(rt < 0.001, f"Lo{cm} -> {z.key} -> Lo{cm}: {len(pts)} points close (worst {rt * 1000:.3f} mm)")
            check(cross < 0.001, f"Lo{cm} -> {z.key} direct = via lon/lat (worst {cross * 1000:.3f} mm)")
        # geographic round trip through the belt
        worst = max(max(abs(g.x - lon), abs(g.y - lat)) for (lon, lat), g in
                    zip(_grid_points(cm), (lo_to_geo.convert_point(p.x, p.y) for p in pts)))
        check(worst < 1e-9, f"Lo{cm} -> lon/lat -> Lo{cm} closes ({worst:.1e} deg)")

    print("\n12. Belt to belt: the same ground point in neighbouring belts gives the same UTM")
    u35 = S.system("arc_utm35s")
    for a_cm, b_cm in zip(S.LO_BELTS, S.LO_BELTS[1:]):
        edge = (a_cm + b_cm) / 2.0
        la, lb = S.lo_system(a_cm), S.lo_system(b_cm)
        pa = Converter(arc, la).convert_point(edge, -14.0)
        pb = Converter(la, lb).convert_point(pa.x, pa.y)
        ua = Converter(la, u35).convert_point(pa.x, pa.y)
        ub = Converter(lb, u35).convert_point(pb.x, pb.y)
        check(abs(ua.x - ub.x) < 0.001 and abs(ua.y - ub.y) < 0.001 and abs(pa.x + pb.x) < 0.01,
              f"Lo{a_cm} / Lo{b_cm} at {edge:.0f}E: same UTM 35S, Y mirrored ({pa.x:.3f} / {pb.x:.3f})")

    print("\n13. Belt suggestion and out-of-belt warnings")
    for lon, belt in ((22.0, 23), (23.5, 23), (23.99, 23), (24.0, 25), (24.99, 25), (27.3, 27), (28.0, 29),
                      (29.9, 29), (30.0, 31), (31.6, 31), (33.5, 33), (34.5, 33)):
        check(S.lo_belt_for_lon(lon) == belt, f"lon {lon} -> Lo{belt}")
    lo29, lo31 = S.lo_system(29), S.lo_system(31)
    p = Converter(arc, lo29).convert_point(31.2, -13.0)
    check(p.suggested_belt == 31 and any("outside the target Lo29 belt" in w and "Lo31 would normally" in w
                                         for w in p.warnings), "lon 31.2 into Lo29: warns and suggests Lo31")
    p2 = Converter(lo29, u35).convert_point(p.x, p.y)
    check(any("outside the source Lo29 belt" in w for w in p2.warnings), "Lo29 source point at 31.2E warns")
    p3 = Converter(arc, lo31).convert_point(31.2, -13.0)
    check(not any("belt" in w for w in p3.warnings), "lon 31.2 into Lo31: no belt warning")
    p4 = Converter(arc, lo29).convert_point(30.0, -13.0)
    check(not any("belt" in w for w in p4.warnings), "exactly on the belt edge (30E) is inside Lo29")
    p5 = Converter(arc, S.lo_system(33)).convert_point(32.5, -9.0)
    check(not any("belt" in w for w in p5.warnings) and p5.suggested_belt == 33, "Lo33 point at 32.5E is fine")

    print("\n14. Layer and CSV conversion for every belt")
    import tempfile
    for cm in S.LO_BELTS:
        lo = S.lo_system(cm)
        pts = [Converter(arc, lo).convert_point(cm + dl, -13.0 + dl) for dl in (-0.6, 0.0, 0.6)]
        z = min(utms, key=lambda u: abs(u.central_meridian - cm))
        expect = [Converter(lo, z).convert_point(p.x, p.y) for p in pts]
        layer = QgsVectorLayer("Point?field=id:integer", f"lo{cm}", "memory")
        feats = []
        for i, p in enumerate(pts):
            f = QgsFeature(layer.fields())
            f.setAttributes([i])
            f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(-p.x, -p.y)))  # signed storage
            feats.append(f)
        layer.dataProvider().addFeatures(feats)
        out, st = convert_layer(layer, Converter(lo, z, S.LoSign.SIGNED))
        ok = st.converted == 3 and st.failed == 0 and st.suggested_belt == cm
        for f in out.getFeatures():
            e, g = expect[f["id"]], f.geometry().asPoint()
            ok &= abs(g.x() - e.x) < TOL and abs(g.y() - e.y) < TOL
            ok &= abs(f[z.field_names[0]] - e.x) < TOL
            ok &= abs(f[f"LO{cm}_Y"] + pts[f["id"]].x) < TOL  # raw signed input is kept
        check(ok, f"Lo{cm} layer -> {z.key}: geometry, fields and belt tally ({st.belt_summary()})")

        # reverse: UTM layer -> Lo; it already has LO..._Y/X, so the new fields get _1
        back, bst = convert_layer(out, Converter(z, lo, S.LoSign.SIGNED, S.LoSign.POSITIVE))
        ok = bst.converted == 3
        for f in back.getFeatures():
            g = f.geometry().asPoint()
            ok &= abs(f[f"LO{cm}_Y_1"] - pts[f["id"]].x) < TOL and abs(f[f"LO{cm}_X_1"] - pts[f["id"]].y) < TOL
            ok &= abs(g.x() + pts[f["id"]].x) < TOL and abs(g.y() + pts[f["id"]].y) < TOL  # geometry signed
        check(ok, f"{z.key} layer -> Lo{cm}: positive Y/X attributes")

        with tempfile.TemporaryDirectory() as tmp:
            src, dst, dst2 = (os.path.join(tmp, n) for n in ("in.csv", "out.csv", "back.csv"))
            with open(src, "w", newline="") as fh:
                w = csv.writer(fh)
                w.writerow(["ID", f"LO{cm}_Y", f"LO{cm}_X"])
                for i, p in enumerate(pts):
                    w.writerow([i, f"{p.x:.3f}", f"{p.y:.3f}"])
            st = convert_csv(src, dst, f"LO{cm}_Y", f"LO{cm}_X", Converter(lo, z))
            with open(dst, newline="") as fh:
                rows = list(csv.DictReader(fh))
            ok = st.converted == 3 and all(
                abs(float(r[z.field_names[0]]) - e.x) < TOL and abs(float(r[z.field_names[1]]) - e.y) < TOL
                for r, e in zip(rows, expect))
            st2 = convert_csv(dst, dst2, z.field_names[0], z.field_names[1], Converter(z, lo))
            with open(dst2, newline="") as fh:
                rows2 = list(csv.DictReader(fh))
            ok &= st2.converted == 3 and all(
                abs(float(r[f"LO{cm}_Y_1"]) - p.x) < TOL and abs(float(r[f"LO{cm}_X_1"]) - p.y) < TOL
                for r, p in zip(rows2, pts))
            check(ok, f"Lo{cm} CSV -> {z.key} -> Lo{cm} CSV")

    # a CSV in the wrong belt is reported
    with tempfile.TemporaryDirectory() as tmp:
        src, dst = os.path.join(tmp, "in.csv"), os.path.join(tmp, "out.csv")
        p = Converter(arc, lo29).convert_point(31.4, -12.0)
        with open(src, "w", newline="") as fh:
            csv.writer(fh).writerows([["Y", "X"], [f"{p.x:.3f}", f"{p.y:.3f}"]])
        st = convert_csv(src, dst, "Y", "X", Converter(lo29, u35))
        with open(dst, newline="") as fh:
            row = next(csv.DictReader(fh))
        check(st.suggested_belt == 31 and "Lo31 would normally" in row["CONV_WARN"],
              "CSV point at 31.4E given as Lo29 is flagged, Lo31 suggested")


def wgs84_operation(S, Converter):
    print("\n15. WGS 84: the forced shift equals PROJ's EPSG:1120 (Zambia)")
    check(S.ARC1950_TO_WGS84_EPSG == "EPSG:1120" and S.ARC1950_TO_WGS84_ACCURACY_M == 41,
          "constants name EPSG:1120, accuracy 41 m")
    conv = Converter(S.system("arc_geo"), S.system("wgs_geo"))
    check("EPSG:1120" in (conv.datum_shift_used or ""), f"converter reports {conv.datum_shift_used}")
    try:
        import pyproj
    except ImportError:
        pyproj = None
    if pyproj is not None:
        op = pyproj.Transformer.from_pipeline("urn:ogc:def:coordinateOperation:EPSG::1120")
        worst = 0.0
        for lon, lat in ((23.1, -15.2), (28.3, -15.4), (31.5, -10.2), (33.2, -11.0)):
            r = conv.convert_point(lon, lat)
            plat, plon = op.transform(lat, lon)  # EPSG axis order lat, lon
            worst = max(worst, abs(r.x - plon), abs(r.y - plat))
        check(worst < 1e-9, f"same result as pyproj EPSG:1120 (worst {worst:.1e} deg)")
    for cm in S.LO_BELTS:
        lo = S.lo_system(cm)
        p = Converter(S.system("arc_geo"), lo).convert_point(cm + 0.3, -13.0)
        w = Converter(lo, S.system("wgs_utm35s")).convert_point(p.x, p.y)
        b = Converter(S.system("wgs_utm35s"), lo).convert_point(w.x, w.y)
        check(abs(b.x - p.x) < 0.01 and abs(b.y - p.y) < 0.01, f"Lo{cm} -> WGS 84 UTM 35S -> Lo{cm} closes")


if __name__ == "__main__":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QgsApplication([], False)
    app.initQgis()
    try:
        main()
    finally:
        print(f"\n{'ALL CHECKS PASSED' if not failures else f'{len(failures)} CHECK(S) FAILED'}")
        app.exitQgis()
    sys.exit(1 if failures else 0)
