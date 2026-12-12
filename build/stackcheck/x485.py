"""`stackcheck x485 prefill`: fill a state's private.residential from the uapcap zoning database (x485-v0.3 option).

Fills only leaves that are null (UNKNOWN); an owner's answer is never overwritten. Writes a sidecar STATE.x485.json
with the provenance of every value. Sources:
  zone_485x             uapcap lots.zone485x: xcliff.zones.statute_zone, RPTL 485-x 1(uu)/(vv), centroid-based
                        (a lot near a zone boundary should be checked against the map; 'none' is the centroid's answer)
  zoned_units_standard  ZR 23-22 standard FAR (wide-street blend) x lot area / 680, ZR 23-52 three-quarter rule
  zoned_units_uap       ZR 23-22 qualifying affordable column (UAP), same; left null inside MIH areas (no UAP there,
                        ZR 27-111) and special districts (not encoded)
Per tax lot, not per zoning lot; height, setback and the 23-52 exemptions are not modelled (uapcap REPORT.md).
"""
from __future__ import annotations

import json
import math
import sqlite3
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parents[3] / "uapcap" / "build" / "db" / "uapcap.sqlite"
DUF = 680


def max_units(fa):
    """ZR 23-52: floor area / 680, a fraction of three-quarters or more counts as one more unit."""
    if fa is None:
        return None
    q = fa / DUF
    n = math.floor(q)
    return n + 1 if q - n >= 0.75 else n


def lookup(bbl: str, db_path: Path = DEFAULT_DB) -> dict:
    db = sqlite3.connect(db_path)
    row = db.execute("""select zone485x, lotarea, std_blend, qah_blend, tier, spdist1, mih_project, equiv, address
                        from lots where bbl = ?""", (str(bbl),)).fetchone()
    if not row:
        return {}
    zone, la, sb, qb, tier, spd, mih, equiv, addr = row
    out = {"zone_485x": (zone or "none", f"uapcap lots.zone485x for BBL {bbl} ({addr}); centroid-based, RPTL 485-x 1(uu)/(vv)")}
    if tier == "R6-12" and la and sb is not None:
        out["zoned_units_standard"] = (max_units(la * sb), f"ZR 23-22 standard FAR {sb:.3f} ({equiv}, wide-street blend) x {la:,.0f} sf / 680")
        if spd:
            out["zoned_units_uap"] = (None, f"special district {spd}: not encoded")
        elif mih:
            out["zoned_units_uap"] = (None, "MIH area: UAP is not available (ZR 27-111)")
        elif qb is not None:
            out["zoned_units_uap"] = (max_units(la * qb), f"ZR 23-22 UAP FAR {qb:.3f} ({equiv}) x {la:,.0f} sf / 680")
    return out


def prefill(state: dict, db_path: Path = DEFAULT_DB) -> tuple[dict, dict]:
    bbl = state.get("public", {}).get("bbl")
    found = lookup(bbl, db_path) if bbl else {}
    res = state.setdefault("private", {}).setdefault("residential", {})
    prov = {}
    for k, (val, why) in found.items():
        if res.get(k) is None and val is not None:
            res[k] = val
            prov[f"private.residential.{k}"] = {"value": val, "source": why}
        elif val is None:
            prov[f"private.residential.{k}"] = {"value": None, "source": why}
    return state, {"bbl": bbl, "db": str(db_path), "filled": prov}
