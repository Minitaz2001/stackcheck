"""Build handoff/v0.3/test_vectors/golden_bbls.json: every v0.2 vector re-derived by the v0.3 oracle, plus mf_payout
vectors for the multifamily payouts and clocks. Run from repo root:  python tools/build_vectors_v03.py"""
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import derive_expected_v03 as oracle  # noqa: E402

V2 = ROOT / "handoff" / "v0.2" / "test_vectors" / "golden_bbls.json"
V3 = ROOT / "handoff" / "v0.3" / "test_vectors" / "golden_bbls.json"
src = json.loads(V2.read_text(encoding="utf-8"))
out = copy.deepcopy(src)
out["schema_version"] = "v0.3"
out["generated_by"] = "tools/build_vectors_v03.py (v0.2 vectors re-derived + mf_payout)"
out["oracle"] = "tools/derive_expected_v03.py"
base = next(v for v in src["vectors"] if v["id"] == "MF-B03")  # 40 units, regulatory agreement, oil, AMEEP

NEW_MF = dict(dwelling_units_in_project=None, measures=None, ameep_pathway=None, ee_approach=None, steam_distribution=None,
              electrification_scope=None, be_approach=None, ameepe_pathway=None, attic_insulation_present=None,
              attic_insulation_installed=None, attic_insulation_sqft=None, fossil_measures_included=None,
              common_area_only=None, received_redi_or_ira_funding=None)
AMEEPE_OK = dict(dwelling_units_in_project=40, electrification_scope="both", be_approach="prescriptive",
                 ameepe_pathway="non_comprehensive", attic_insulation_present=True, attic_insulation_installed=False,
                 fossil_measures_included=False, common_area_only=False, received_redi_or_ira_funding=False, measures=[])
DATED = dict(mf_ntp_issued="2026-01-15", equipment_install_start="2026-02-01", equipment_install_complete="2026-09-30")
MARKET = dict(affordable_proxy_documented=False, hdfc_coop=False, rent_roll_share_units_le_80ami="0.10", heating_fuel="gas",
              applying_program="MFEEP")
ROLLED = dict(affordable_proxy_documented=False, hdfc_coop=False, rent_roll_share_units_le_80ami="0.50", heating_fuel="gas")


def M(rid, q=None, c=None):
    return {"rate_id": rid, "quantity": q, "cost_usd": c}


EE = [M("mf_elevator", "50000", "15000"), M("mf_window", "100", "25000")]  # 36,500 MFEEP / 41,500 AMEEP on $40k cost


def mk(vid, desc, mf=None, events=None, cost=None, as_of="2026-06-01", pluto=None, tags=()):
    v = {"id": vid, "kind": "mf_payout", "description": desc, "fixture": None, "zone_evidence": None, "tags": ["mf", "payout", *tags],
         "building_state": copy.deepcopy(base["building_state"]), "provenance": "synthetic (v0.3 multifamily payout)"}
    bs = v["building_state"]
    bs["as_of"] = as_of
    m = bs["private"]["multifamily"]
    m.update(NEW_MF)
    m.update(mf or {})
    bs["private"]["events"] = dict(events or {})
    bs["private"]["project"]["total_project_cost_usd"] = cost
    bs["public"]["pluto"].update(pluto or {})
    return v


def X(**kw):
    d = dict(AMEEPE_OK)
    d.update(kw)
    return d


new = [
    mk("MF-P01", "AMEEP-E non-comprehensive, space + water, 40 units: 40 x $14,400 = $576,000", X(), DATED, "900000"),
    mk("MF-P02", "AMEEP-E comprehensive (window + wall = 80 AMEEP-E points, no fossil): 40 x $18,400 = $736,000",
       X(ameepe_pathway="comprehensive", measures=[M("mf_window"), M("mf_wall_cavity")]), DATED, "900000"),
    mk("MF-P03", "AMEEP-E comprehensive, 80 units: $1,472,000 capped at $1M", X(dwelling_units_in_project=80, ameepe_pathway="comprehensive",
       measures=[M("mf_window"), M("mf_wall_cavity")]), DATED, "2000000"),
    mk("MF-P04", "AMEEP-E 85% cap binds: $576,000 vs 0.85 x $600,000 = $510,000", X(), DATED, "600000"),
    mk("MF-P05", "AMEEP-E DHW only + attic installed 2,000 sq ft: 30 x $2,400 + $10,000 = $82,000",
       X(dwelling_units_in_project=30, electrification_scope="dhw", attic_insulation_present=False, attic_insulation_installed=True,
         attic_insulation_sqft="2000"), DATED, "200000"),
    mk("MF-P06", "AMEEP-E comprehensive with 40 AMEEP-E points (window only): falls to non-comprehensive rates",
       X(ameepe_pathway="comprehensive", measures=[M("mf_window")]), DATED, "900000"),
    mk("MF-P07", "AMEEP-E comprehensive with a fossil measure: non-comprehensive rates",
       X(ameepe_pathway="comprehensive", fossil_measures_included=True, measures=[M("mf_window"), M("mf_wall_cavity")]), DATED, "900000"),
    mk("MF-P08", "AMEEP-E common-area only: FALSE", X(common_area_only=True), DATED, "900000"),
    mk("MF-P09", "AMEEP-E, no dates yet (as_of 2026-12-09): PENDING, asks NTP and completion", X(), None, "900000", as_of="2026-12-09"),
    mk("MF-P10", "AMEEP-E installed before NTP: FATAL edge violated, FALSE", X(),
       dict(mf_ntp_issued="2026-02-10", equipment_install_start="2026-02-01", equipment_install_complete="2026-09-30"), "900000"),
    mk("MF-P11", "AMEEP-E, install start undated: planning counts it, strict floor holds it", X(),
       dict(mf_ntp_issued="2026-01-15", equipment_install_complete="2026-09-30"), "900000"),
    mk("MF-P12", "MFEEP-E prescriptive, market rate, 60 units space heat: $300,000 capped at 0.5 x $500,000 = $250,000",
       dict(MARKET, dwelling_units_in_project=60, electrification_scope="space_heat", be_approach="prescriptive"), DATED, "500000"),
    mk("MF-P13", "MFEEP-E prescriptive needs 5-100 units: 120 units FALSE",
       dict(MARKET, dwelling_units_in_project=120, electrification_scope="space_heat", be_approach="prescriptive"), DATED, "900000",
       pluto={"units_res": 120}),
    mk("MF-P14", "MFEEP measures filed by a rent-roll building: $36,500 capped to $28,000; trap forfeits $6,000",
       dict(ROLLED, applying_program="MFEEP", ee_approach="prescriptive", measures=EE),
       dict(mf_ntp_issued="2026-03-01", equipment_install_start="2026-03-10", equipment_install_complete="2026-05-20"), None),
    mk("MF-P15", "same measures under AMEEP non-comprehensive: $41,500 capped to $34,000",
       dict(ROLLED, applying_program="AMEEP", ameep_pathway="non_comprehensive", ee_approach="prescriptive", measures=EE),
       dict(mf_ntp_issued="2026-03-01", equipment_install_start="2026-03-10", equipment_install_complete="2026-05-20"), None),
    mk("MF-P16", "prescriptive clock, 89 days: inside the month band (88 sure, 93 max): PENDING",
       dict(MARKET, ee_approach="prescriptive", measures=EE),
       dict(mf_ntp_issued="2026-03-01", equipment_install_start="2026-03-10", equipment_install_complete="2026-05-29"), None),
    mk("MF-P17", "prescriptive clock, 100 days: cancelled, FALSE",
       dict(MARKET, ee_approach="prescriptive", measures=EE),
       dict(mf_ntp_issued="2026-03-01", equipment_install_start="2026-03-10", equipment_install_complete="2026-06-09"), None),
    mk("MF-P18", "custom EE completed 2026-11-15, after the 2026-10-30 deadline: PENDING (reduced rates)",
       dict(MARKET, ee_approach="custom", measures=EE),
       dict(mf_ntp_issued="2026-07-01", equipment_install_start="2026-07-10", equipment_install_complete="2026-11-15"), None,
       as_of="2026-12-01"),
    mk("MF-P19", "AMEEP comprehensive, window + wall = 80 points: Tier A, 40 x $1,000 = $40,000",
       dict(heating_fuel="gas", applying_program="AMEEP", ameep_pathway="comprehensive", dwelling_units_in_project=40,
            measures=[M("mf_window"), M("mf_wall_cavity")]), DATED, "500000"),
    mk("MF-P20", "AMEEP comprehensive, 20 units, pre-1979 steam: 140 points (boiler counts) Tier C + small adder, 20 x $2,600",
       dict(heating_fuel="gas", applying_program="AMEEP", ameep_pathway="comprehensive", dwelling_units_in_project=20, steam_distribution=True,
            measures=[M("mf_window"), M("mf_wall_cavity"), M("mf_attic_oil_none"), M("mf_steam_boiler")]), DATED, "500000",
       pluto={"year_built": 1925, "units_res": 20}),
    mk("MF-P21", "same scope, no steam distribution: boiler earns no points, 110 Tier B, 20 x $2,000",
       dict(heating_fuel="gas", applying_program="AMEEP", ameep_pathway="comprehensive", dwelling_units_in_project=20, steam_distribution=False,
            measures=[M("mf_window"), M("mf_wall_cavity"), M("mf_attic_oil_none"), M("mf_steam_boiler")]), DATED, "500000",
       pluto={"year_built": 1925, "units_res": 20}),
    mk("MF-P22", "AMEEP comprehensive with 70 points: FALSE",
       dict(heating_fuel="gas", applying_program="AMEEP", ameep_pathway="comprehensive", dwelling_units_in_project=40,
            measures=[M("mf_window"), M("mf_pts_chiller")]), DATED, "500000"),
    mk("MF-P23", "AMEEP comprehensive over 500 units: case by case, PENDING",
       dict(heating_fuel="gas", applying_program="AMEEP", ameep_pathway="comprehensive", dwelling_units_in_project=600,
            measures=[M("mf_window"), M("mf_wall_cavity")]), DATED, "5000000", pluto={"units_res": 600}),
    mk("MF-P24", "AMEEP comprehensive alongside AMEEP-E comprehensive: the efficiency points go to AMEEP-E, PAYC FALSE",
       X(applying_program="AMEEP", ameep_pathway="comprehensive", ameepe_pathway="comprehensive",
         measures=[M("mf_window"), M("mf_wall_cavity")]), DATED, "900000"),
    mk("MF-P25", "AMEEP comprehensive completed 30 months after NTP: needs an approved plan, PENDING",
       dict(heating_fuel="gas", applying_program="AMEEP", ameep_pathway="comprehensive", dwelling_units_in_project=40,
            measures=[M("mf_window"), M("mf_wall_cavity")]),
       dict(mf_ntp_issued="2026-01-15", equipment_install_start="2026-02-01", equipment_install_complete="2028-07-15"), "500000",
       as_of="2028-08-01"),
    mk("MF-P27", "AMEEP comprehensive in an oil-heated regulated building, AMEEP-E pathway unanswered: PENDING on that question",
       dict(applying_program="AMEEP", ameep_pathway="comprehensive", dwelling_units_in_project=40,
            measures=[M("mf_window"), M("mf_wall_cavity")]), DATED, "500000"),
    mk("MF-P26", "measures listed, nothing dated, as_of 2026-12-09: every payout PENDING, asks the dates and approaches",
       dict(ROLLED, applying_program="MFEEP", measures=EE), None, None, as_of="2026-12-09"),
]

for v in out["vectors"] + new:
    v["expect"] = oracle.jsonable({k: x for k, x in oracle.expected(v["building_state"]).items() if k != "prov"})
out["vectors"] += new
V3.write_text(json.dumps(out, indent=1), encoding="utf-8")
for v in new:
    e = v["expect"]
    print(v["id"], {k[3:]: s for k, s in e["rules"].items() if k.startswith("MF-P") or k in ("MF-TRAP-001",)},
          {k[3:]: p for k, p in e["payouts"].items() if k.startswith("MF")}, "tot", e["totals"],
          "fwd", e["outputs"].get("MF-TRAP-001.forfeited_usd"))
print(len(out["vectors"]))
