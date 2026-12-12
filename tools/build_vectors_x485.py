"""Build handoff/x485-v0.3/test_vectors/golden_bbls.json: every v0.3 vector re-derived by the x485 oracle (their
ANNY rules are all FALSE: no 485-x project), plus x485_boundary vectors at the 485-x equality points.
Run from repo root:  python tools/build_vectors_x485.py"""
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import derive_expected_x485 as oracle  # noqa: E402

V3 = ROOT / "handoff" / "v0.3" / "test_vectors" / "golden_bbls.json"
VX = ROOT / "handoff" / "x485-v0.3" / "test_vectors" / "golden_bbls.json"
src = json.loads(V3.read_text(encoding="utf-8"))
out = copy.deepcopy(src)
out["schema_version"] = "x485-v0.3"
out["generated_by"] = "tools/build_vectors_x485.py (v0.3 vectors re-derived + x485_boundary)"
out["oracle"] = "tools/derive_expected_x485.py"
base = next(v for v in src["vectors"] if v["id"] == "R-1012750050")  # a real public-only lot; private facts added below

RES = dict(x485_project=True, all_rental=True, dwelling_units=99, largest_building_units=99, zone_485x="none",
           elects_option_c=False, affordable_units=20, uap_units=0, weighted_ami="0.80", income_bands=3,
           max_income_band="1.00", regulated_units=20, planned_gsf="85000", zoned_units_standard=None, zoned_units_uap=None)
DATED = dict(x485_commencement="2026-06-01", x485_completion="2028-09-01", x485_application_filed="2029-01-15")


def mk(vid, desc, res=None, events=None, as_of="2026-12-10", tags=()):
    v = {"id": vid, "kind": "x485_boundary", "description": desc, "fixture": None, "zone_evidence": None,
         "tags": ["x485", *tags], "building_state": copy.deepcopy(base["building_state"]),
         "provenance": "synthetic (x485-v0.3: a real public lot with a declared 485-x project)"}
    bs = v["building_state"]
    bs["as_of"] = as_of
    r = dict(RES)
    r.update(res or {})
    bs["private"]["residential"] = r
    ev = dict(DATED)
    ev.update(events or {})
    bs["private"]["events"] = {k: x for k, x in ev.items() if x is not None}
    return v


NEW = [
    mk("X-B01", "99 units, 20 affordable (20.2%): modest, option B met; no wage, BSW applies, fee $4,000/unit"),
    mk("X-B02", "90 units, 18 affordable: exactly 20% qualifies ('not less than')", dict(dwelling_units=90, affordable_units=18)),
    mk("X-B03", "90 units, 17 affordable: 18.9% fails option B", dict(dwelling_units=90, affordable_units=17)),
    mk("X-B04", "100 units, 25 affordable: exactly 25%, large, wage and cliff apply, fee $5,000/unit", dict(dwelling_units=100, largest_building_units=100, affordable_units=25, regulated_units=25)),
    mk("X-B05", "100 units, 24 affordable: 24% fails option A", dict(dwelling_units=100, largest_building_units=100, affordable_units=24)),
    mk("X-B06", "150 units Zone A, 38 affordable at 0.60 weighted AMI: very large terms met", dict(dwelling_units=150, largest_building_units=150, zone_485x="A", affordable_units=38, weighted_ami="0.60", regulated_units=38)),
    mk("X-B07", "150 units Zone A at 0.61: fails very-large 60% in planning, meets large 80% in upside (A-X485-S1)", dict(dwelling_units=150, largest_building_units=150, zone_485x="A", affordable_units=38, weighted_ami="0.61", regulated_units=38)),
    mk("X-B08", "150 units outside Zones A/B at 0.80: large only", dict(dwelling_units=150, largest_building_units=150, affordable_units=38, regulated_units=38)),
    mk("X-B09", "149 units Zone A at 0.80: large, not very large", dict(dwelling_units=149, largest_building_units=149, zone_485x="A", affordable_units=38, regulated_units=38)),
    mk("X-B10", "150 units Zone B: wage tier B", dict(dwelling_units=150, largest_building_units=150, zone_485x="B", affordable_units=38, weighted_ami="0.60", regulated_units=38)),
    mk("X-B11", "11 units: no filing-fee bracket (A-X485-FEE11)", dict(dwelling_units=11, largest_building_units=11, affordable_units=3, regulated_units=3)),
    mk("X-B12", "12 units: $4,000/unit", dict(dwelling_units=12, largest_building_units=12, affordable_units=3, regulated_units=3)),
    mk("X-B13", "10 units: $3,000/unit", dict(dwelling_units=10, largest_building_units=10, affordable_units=2, regulated_units=2)),
    mk("X-B14", "5 units: below 'more than five'", dict(dwelling_units=5, largest_building_units=5, affordable_units=1, regulated_units=1)),
    mk("X-B15", "four income bands fails", dict(income_bands=4)),
    mk("X-B16", "top band 1.01 fails", dict(max_income_band="1.01")),
    mk("X-B17", "weighted AMI 0.81 fails option B", dict(weighted_ami="0.81")),
    mk("X-B18", "commenced 2022-06-15: not 'after' June 15, 2022", events=dict(x485_commencement="2022-06-15")),
    mk("X-B19", "commenced 2022-06-16", events=dict(x485_commencement="2022-06-16")),
    mk("X-B20", "commenced 2034-06-15: on or before", events=dict(x485_commencement="2034-06-15", x485_completion="2036-01-01", x485_application_filed="2036-06-01"), as_of="2036-07-01"),
    mk("X-B21", "commenced 2034-06-16: too late", events=dict(x485_commencement="2034-06-16", x485_completion="2036-01-01", x485_application_filed="2036-06-01"), as_of="2036-07-01"),
    mk("X-B22", "commencement undated, as_of 2034-06-16: PENDING", events=dict(x485_commencement=None, x485_completion=None, x485_application_filed=None), as_of="2034-06-16"),
    mk("X-B23", "commencement undated, as_of 2026: planning TRUE, floor PENDING", events=dict(x485_commencement=None, x485_completion=None, x485_application_filed=None)),
    mk("X-B24", "completion 2038-06-15: in time", events=dict(x485_commencement="2034-01-01", x485_completion="2038-06-15", x485_application_filed="2038-07-01"), as_of="2038-08-01"),
    mk("X-B25", "completion 2038-06-16: too late", events=dict(x485_commencement="2034-01-01", x485_completion="2038-06-16", x485_application_filed="2038-07-01"), as_of="2038-08-01"),
    mk("X-B26", "application 365 days after completion: in time", events=dict(x485_completion="2028-09-01", x485_application_filed="2029-09-01")),
    mk("X-B27", "application 366 days after completion (2028 is a leap year): late in planning, in time in upside (A-X485-YEAR)", events=dict(x485_completion="2027-09-01", x485_application_filed="2028-09-01"), as_of="2028-10-01"),
    mk("X-B28", "application undated, deadline ahead: planning TRUE, floor PENDING", events=dict(x485_application_filed=None), as_of="2029-01-01"),
    mk("X-B29", "application before completion: RISK edge violated", events=dict(x485_completion="2028-09-01", x485_application_filed="2028-08-01")),
    mk("X-B30", "largest building 29 units: no building-service wage", dict(largest_building_units=29)),
    mk("X-B31", "largest building 30 units: building-service wage", dict(largest_building_units=30)),
    mk("X-B32", "120 units with 52 affordable, 27 of them UAP: fails option A counted once (20.8%), meets it counted twice", dict(dwelling_units=120, largest_building_units=120, affordable_units=52, uap_units=27, weighted_ami="0.60", max_income_band="0.80", regulated_units=52, zoned_units_standard=68, zoned_units_uap=121)),
    mk("X-B33", "regulated exactly 35 of 100: LL97 law and DOB guide conflict", dict(dwelling_units=100, largest_building_units=100, affordable_units=25, regulated_units=35)),
    mk("X-B34", "regulated 36 of 100: Article 321", dict(dwelling_units=100, largest_building_units=100, affordable_units=25, regulated_units=36)),
    mk("X-B35", "regulated 34 of 100: Article 320 from 2026", dict(dwelling_units=100, largest_building_units=100, affordable_units=25, regulated_units=34)),
    mk("X-B36", "planned 25,000 gsf: not 'exceeds 25,000'", dict(planned_gsf="25000")),
    mk("X-B37", "zoned 68 standard / 99 UAP: zoning stays under 100", dict(zoned_units_standard=68, zoned_units_uap=99)),
    mk("X-B38", "elects option C: not encoded, affordability FALSE", dict(dwelling_units=8, largest_building_units=8, affordable_units=0, elects_option_c=True)),
    mk("X-B39", "485-x project declared, every fact unknown: PENDING with the questions", {k: None for k in RES if k != "x485_project"},
       events=dict(x485_commencement=None, x485_completion=None, x485_application_filed=None)),
    mk("X-B40", "not all rental: class FALSE", dict(all_rental=False)),
    mk("X-B41", "AMEEP rent roll: 25 of 100 at bands <= 0.80 may clear", dict(dwelling_units=100, largest_building_units=100, affordable_units=25, max_income_band="0.80", regulated_units=25)),
]

for v in out["vectors"]:
    v["expect"] = oracle.jsonable(oracle.expected(v["building_state"]))
for v in NEW:
    v["expect"] = oracle.jsonable(oracle.expected(v["building_state"]))
out["vectors"] += NEW
VX.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
print(len(out["vectors"]), "vectors;", len(NEW), "x485_boundary")
