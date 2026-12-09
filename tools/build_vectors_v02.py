"""Build handoff/v0.2/test_vectors/golden_bbls.json: every v0.1 vector re-derived by the v0.2 oracle, plus mf_boundary
vectors for the multifamily rules. Run from repo root:  python tools/build_vectors_v02.py"""
import copy, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import derive_expected_v02 as oracle  # noqa: E402

V1 = ROOT / "handoff" / "v0.1" / "test_vectors" / "golden_bbls.json"
V2 = ROOT / "handoff" / "v0.2" / "test_vectors" / "golden_bbls.json"
src = json.loads(V1.read_text(encoding="utf-8"))
out = copy.deepcopy(src)
out["schema_version"] = "v0.2"
out["generated_by"] = "tools/build_vectors_v02.py (v0.1 vectors re-derived + mf_boundary)"
out["oracle"] = "tools/derive_expected_v02.py"

base = next(v for v in src["vectors"] if v["id"] == "R-1006370081")  # 75 units, one building (PLUTO)

MF = dict(min_units_per_building=None, affordable_proxy_documented=None, hdfc_coop=None,
          rent_roll_share_units_le_80ami=None, heating_fuel=None, applying_program=None)


def mk(vid, desc, mf=None, units_res=40, num_buildings=1, new_construction=False, tags=()):
    v = {"id": vid, "kind": "mf_boundary", "description": desc, "fixture": None, "zone_evidence": None,
         "tags": ["mf", *tags], "building_state": copy.deepcopy(base["building_state"]), "provenance": "synthetic (v0.2 multifamily boundary)"}
    bs = v["building_state"]
    bs["public"]["pluto"]["units_res"] = units_res
    bs["public"]["pluto"]["num_buildings"] = num_buildings
    bs["private"]["building"]["new_construction"] = new_construction
    m = dict(MF); m.update(mf or {})
    bs["private"]["multifamily"] = m
    return v


new = [
    mk("MF-B01", "rent roll exactly 25% (equality point qualifies), no proxy, oil, filed as MFEEP: AMEEP yes, AMEEP-E no, routing trap",
       dict(rent_roll_share_units_le_80ami="0.25", affordable_proxy_documented=False, hdfc_coop=False, heating_fuel="oil", applying_program="MFEEP")),
    mk("MF-B02", "rent roll 24.99%: not AMEEP", dict(rent_roll_share_units_le_80ami="0.2499", affordable_proxy_documented=False, hdfc_coop=False)),
    mk("MF-B03", "regulatory agreement + oil: AMEEP-E eligible", dict(affordable_proxy_documented=True, heating_fuel="oil", applying_program="AMEEP")),
    mk("MF-B04", "HDFC co-op heating with gas: AMEEP yes, AMEEP-E no", dict(hdfc_coop=True, heating_fuel="gas")),
    mk("MF-B05", "HDFC co-op dual fuel: AMEEP-E no (stricter reading, A-MF-AMEEPE-SCOPE)", dict(hdfc_coop=True, heating_fuel="dual_fuel")),
    mk("MF-B06", "two buildings, smallest has 4 units: not eligible", dict(min_units_per_building=4), num_buildings=2),
    mk("MF-B07", "two buildings, smallest has exactly 5 units: eligible (equality point)", dict(min_units_per_building=5, affordable_proxy_documented=True), num_buildings=2),
    mk("MF-B08", "three buildings on the lot, per-building count unknown: PENDING", None, units_res=60, num_buildings=3),
    mk("MF-B09", "new construction: not eligible", dict(affordable_proxy_documented=True), new_construction=True),
    mk("MF-B10", "everything unknown on a 40-unit building: AMEEP PENDING, asks proxy / HDFC / rent roll", None, new_construction=None),
    mk("MF-B11", "proxy documented, rent roll unknown: AMEEP TRUE (or short-circuits), filed as AMEEP: no trap",
       dict(affordable_proxy_documented=True, applying_program="AMEEP")),
    mk("MF-B12", "rent roll 60%, proxy unknown, track unknown: AMEEP TRUE, trap PENDING on the track",
       dict(rent_roll_share_units_le_80ami="0.60")),
    mk("MF-B13", "lot has 4 units in PLUTO: FALSE before any private field is read", None, units_res=4),
    mk("MF-B14", "rent roll 30% but AMEEP-E: rent roll alone refused even with oil", dict(rent_roll_share_units_le_80ami="0.30",
       affordable_proxy_documented=False, hdfc_coop=False, heating_fuel="oil")),
]

for v in out["vectors"] + new:
    v["expect"] = oracle.jsonable({k: x for k, x in oracle.expected(v["building_state"]).items() if k != "prov"})
out["vectors"] += new
V2.write_text(json.dumps(out, indent=1), encoding="utf-8")
for v in new:
    e = v["expect"]["rules"]
    print(v["id"], {k: e[k] for k in e if k.startswith("MF-")}, [m for m in v["expect"]["missing_inputs"] if "multifamily" in m or "new_construction" in m or "pluto" in m])
print(len(out["vectors"]))
