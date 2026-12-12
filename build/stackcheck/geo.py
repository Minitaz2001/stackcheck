"""Offline polygon lookups for the zone leaves: Manhattan 59th / 96th Street centerlines and NYS Disadvantaged
Communities (Final 2023). Lon/lat (WGS84) throughout; no network at lookup time.

POL-ZONES still governs: a zone is answered only where the pinned polygons settle it, otherwise None (UNKNOWN).
- Manhattan centerlines split the main island only. Roosevelt, Randalls/Wards, Governors, Liberty/Ellis islands and
  Marble Hill are separate polygons the street centerlines never cross: None. Outside Manhattan both are False by
  definition (as fetch.zones_for already does).
- Each centerline is the union of NYC Centerline (inkn-q76z) segments for that street, ordered west to east. Two
  gaps are bridged with a straight chord: Columbus Circle on 59th (W 59 St to Central Park S) and Central Park on
  96th (no street through the park). The ends are extended past the shoreline along the end segment's direction.
  A lot within a few metres of a chord is the weakest case; `margin_m` reports the distance so a caller can refuse.
- DAC: point-in-polygon on the data.ny.gov 2e6c-s6fp tract polygons. A point in no tract polygon is None.

Not wired into fetch or the engine: a caller passes the answers as the --mn-zone / --dac flags it already takes.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from shapely import STRtree
from shapely.geometry import LineString, Point, shape
from shapely.ops import split, unary_union

STREETS = {"59": ("W  59 ST", "CENTRAL PARK S", "E  59 ST"), "96": ("W  96 ST", "E  96 ST")}
BATTERY = Point(-74.0155, 40.7033)  # a point surely south of both lines, to pick the southern piece
M_PER_DEG_LAT = 111_132.0


def _metres(p: Point, geom) -> float:
    """Approximate ground distance in metres (equirectangular at the point's latitude; fine at street scale)."""
    q = geom.boundary if geom.geom_type.endswith("Polygon") else geom
    d = p.distance(q)  # degrees, mixed; rescale by the local lon factor via the nearest point
    from shapely.ops import nearest_points
    a, b = nearest_points(p, q)
    dx = (a.x - b.x) * M_PER_DEG_LAT * math.cos(math.radians(p.y))
    dy = (a.y - b.y) * M_PER_DEG_LAT
    return math.hypot(dx, dy) if d else 0.0


def _street_line(features, names, extend_deg=0.03) -> LineString:
    pts = []
    for f in features:
        if f["properties"].get("full_street_name") in names:
            g = shape(f["geometry"])
            for line in getattr(g, "geoms", [g]):
                pts += list(line.coords)
    if len(pts) < 2:
        raise ValueError(f"no centerline segments for {names}")
    pts = sorted(set(pts))  # west to east; Manhattan cross streets are monotone in longitude
    (x0, y0), (x1, y1) = pts[0], pts[min(5, len(pts) - 1)]
    (xa, ya), (xb, yb) = pts[max(-6, -len(pts))], pts[-1]

    def ext(xp, yp, xq, yq):  # from q, away from p
        dx, dy = xq - xp, yq - yp
        n = math.hypot(dx, dy) or 1.0
        return (xq + dx / n * extend_deg, yq + dy / n * extend_deg)
    return LineString([ext(x1, y1, x0, y0)] + pts + [ext(xa, ya, xb, yb)])


class Geo:
    def __init__(self, raw: Path):
        raw = Path(raw)
        boro = json.loads((raw / "borough_boundaries.geojson").read_text(encoding="utf-8"))
        mn = next(shape(f["geometry"]) for f in boro["features"]
                  if str(f["properties"].get("boroname", f["properties"].get("boro_name", ""))).lower() == "manhattan")
        parts = sorted(getattr(mn, "geoms", [mn]), key=lambda g: g.area, reverse=True)
        self.main, self.islands = parts[0], unary_union(parts[1:]) if len(parts) > 1 else None
        self.manhattan = mn
        cl = json.loads((raw / "centerline_59_96.geojson").read_text(encoding="utf-8"))["features"]
        self.lines = {k: _street_line(cl, v) for k, v in STREETS.items()}
        self.south = {}
        for k, line in self.lines.items():
            pieces = list(split(self.main, line).geoms)
            if len(pieces) != 2:
                raise ValueError(f"{k}th St line cuts the main island into {len(pieces)} pieces, expected 2")
            self.south[k] = next(p for p in pieces if p.contains(BATTERY))
        dac = json.loads((raw / "dac_2023_nyc.geojson").read_text(encoding="utf-8"))["features"]
        self._dac_geoms = [shape(f["geometry"]) for f in dac]
        self._dac_props = [f["properties"] for f in dac]
        self._tree = STRtree(self._dac_geoms)
        bor = {}
        for f in boro["features"]:
            p = f["properties"]
            bor[str(p.get("boroname", p.get("boro_name", "")))] = shape(f["geometry"])
        self.boroughs = bor

    def borough(self, lon: float, lat: float) -> str | None:
        pt = Point(lon, lat)
        return next((name for name, g in self.boroughs.items() if g.contains(pt)), None)

    def mn_zones(self, lon: float, lat: float, borough: str | None = None) -> dict:
        """{"south_of_96th", "south_of_59th", "margin_m"}: True/False/None, metres to the nearer line (None off-island)."""
        pt = Point(lon, lat)
        b = borough or self.borough(lon, lat)
        if b is not None and b.lower() != "manhattan":
            return {"south_of_96th": False, "south_of_59th": False, "margin_m": None}
        if not self.main.contains(pt):
            return {"south_of_96th": None, "south_of_59th": None, "margin_m": None}
        s96, s59 = self.south["96"].contains(pt), self.south["59"].contains(pt)
        margin = min(_metres(pt, self.lines["59"]), _metres(pt, self.lines["96"]))
        return {"south_of_96th": s96, "south_of_59th": s59, "margin_m": round(margin, 1)}

    def dac(self, lon: float, lat: float) -> dict:
        """{"dac": True/False/None, "geoid": tract or None}."""
        pt = Point(lon, lat)
        for i in self._tree.query(pt, predicate="intersects"):
            if self._dac_geoms[i].contains(pt):
                p = self._dac_props[i]
                return {"dac": str(p.get("dac_designation", "")).strip().lower().startswith("designated"),
                        "geoid": p.get("geoid")}
        return {"dac": None, "geoid": None}


# ---------------------------------------------------------------------------------------------------------------------
# ConEd non-wires-solution networks (staged for v0.4 A6 / zone leaves; not read by any v0.1-v0.3 rule)
# ---------------------------------------------------------------------------------------------------------------------

NWS_CACHE = Path(__file__).resolve().parents[1] / "audit" / "cache" / "coned_nws_networks.geojson"
NWS_SHA256 = "b4839ab2d376477ead59d32dbedf221703c9c7e61fa5f28efe659ee3bd3d31d2"
# ConEd's Project_Name -> the zone leaf it would answer. Jamaica answers v0.3's public.zones.coned_jamaica_network;
# bqdm / newtown are the v0.4 staged leaves. Projects not listed (Water/Plymouth, Avenue A) map to their own key.
NWS_PROJECT_ZONE = {"Jamaica Substation Project": "jamaica", "Brooklyn Queens Demand Management (BQDM)": "bqdm",
                    "Newtown": "newtown"}


class NWS:
    """Point-in-polygon on ConEd's NWS_IMPACTED_NETWORKS layer (CE_NWS_Networks_Prod FeatureServer, pinned by sha256).

    The polygons are network service areas (the electric network a building is fed from), which is what the NWS bonus
    and the A6 fuel-switch exclusion key on. A point in no polygon is False only inside ConEd territory; the caller
    decides that (this class says None when the borough is unknown). Edges: a lot within `margin_m` of a boundary is
    the weak case, same convention as mn_zones.
    """

    def __init__(self, path: Path = NWS_CACHE, verify: bool = True):
        import hashlib
        b = Path(path).read_bytes()
        if verify and hashlib.sha256(b).hexdigest() != NWS_SHA256:
            raise ValueError(f"{path}: sha256 does not match the pinned NWS layer")
        fs = json.loads(b)["features"]
        self.geoms = [shape(f["geometry"]) for f in fs]
        self.props = [f["properties"] for f in fs]
        self.tree = STRtree(self.geoms)

    def zones(self, lon: float, lat: float, in_coned: bool | None = True) -> dict:
        """{"jamaica", "bqdm", "newtown": True/False/None, "network": name or None, "project", "margin_m"}."""
        pt = Point(lon, lat)
        hit = None
        for i in self.tree.query(pt, predicate="intersects"):
            if self.geoms[i].contains(pt):
                hit = i
                break
        margin = min(_metres(pt, g.boundary) for g in self.geoms)
        if hit is None:
            v = False if in_coned else None
            return {"jamaica": v, "bqdm": v, "newtown": v, "network": None, "project": None, "margin_m": round(margin, 1)}
        p = self.props[hit]
        z = NWS_PROJECT_ZONE.get(p["Project_Name"], p["Project_Name"])
        return {"jamaica": z == "jamaica", "bqdm": z == "bqdm", "newtown": z == "newtown", "network": p["NETWORK"],
                "project": p["Project_Name"], "margin_m": round(margin, 1)}
