"""Build handoff/v0.1/test_vectors/golden_bbls.json.

enrich_public(fixture, zones) is the REFERENCE for bbl_enrichment: fixture JSON (recorded PLUTO / LL84 / CBL26 rows)
-> building_state.public, applying POL-LL84-ROW, POL-LL84-FUEL, POL-CBL-ABSENT. gates.py G7 re-runs it and diffs.
Expectations come from tools/derive_expected.py (independent oracle) and are also re-derived by G7.
"""
import copy
import json
import re
import sys
from decimal import Decimal as D, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
H = ROOT / "handoff" / "v0.1"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import derive_expected as oracle  # noqa: E402

NA = {None, "", "Not Available", "Insufficient access", "Not Applicable"}


def num(x):
    if x in NA:
        return None
    try:
        d = D(str(x).replace(",", ""))
    except InvalidOperation:
        return None
    return "0" if d == 0 else format(d.normalize(), "f")


def money(x):
    n = num(x)
    if n is None:
        return None
    return format(D(n).quantize(D("0.01")).normalize(), "f") if "." in n else n


def intval(x):
    n = num(x)
    return None if n is None else int(D(n))


USE = re.compile(r"\s*([^,(][^(]*?)\s*\(([\d.]+)\)")
ENERGY = [("elec_grid_kwh", "electricity_use_grid_purchase_1"), ("natural_gas_kbtu", "natural_gas_use_kbtu"),
          ("fuel_oil_2_kbtu", "fuel_oil_2_use_kbtu"), ("fuel_oil_4_kbtu", "fuel_oil_4_use_kbtu"),
          ("district_steam_kbtu", "district_steam_use_kbtu")]


def ll84_one(r):
    """POL-LL84-FUEL: kWh column; NA -> 0 when any energy field is numeric, else all UNKNOWN."""
    vals = {k: num(r.get(src)) for k, src in ENERGY}
    if any(v is not None for v in vals.values()):
        vals = {k: (v if v is not None else "0") for k, v in vals.items()}
    uses = [{"espm_type": m.group(1).strip(), "gfa_sf": num(m.group(2))} for m in USE.finditer(r.get("list_of_all_property_use") or "")]
    return vals, (uses or None)


def ll84_select(rows, fixture_rel):
    """POL-LL84-ROW"""
    blank = {"report_year": None, "calendar_year": None, "selection_status": "NONE", "primary_property_type": None,
             "property_uses": None, "property_gfa_sf": None, **{k: None for k, _ in ENERGY}, "annual_max_demand_kw": None}
    if not rows:
        return blank
    yr = max(int(r["report_year"]) for r in rows)
    latest = [r for r in rows if int(r["report_year"]) == yr]

    def close(a, b):
        if a is None or b is None:
            return a == b
        a, b = D(a), D(b)
        return abs(a - b) <= D("0.01") * max(abs(a), abs(b), D(1))

    out = dict(blank, report_year=yr)
    if len(latest) == 1:
        status = "SINGLE"
    else:
        e0 = ll84_one(latest[0])[0]
        consistent = all(close(num(r.get("property_gfa_calculated")), num(latest[0].get("property_gfa_calculated")))
                         and all(close(ll84_one(r)[0][k], e0[k]) for k, _ in ENERGY) for r in latest[1:])
        status = "MULTIPLE_CONSISTENT" if consistent else "MULTIPLE_CONFLICT"
    out["selection_status"] = status
    if status == "MULTIPLE_CONFLICT":
        return out  # every LL97 emissions input UNKNOWN -> PEN rules PENDING
    r = latest[0]
    vals, uses = ll84_one(r)
    out.update(vals)
    out.update({"primary_property_type": r.get("primary_property_type") if r.get("primary_property_type") not in NA else None,
                "property_uses": uses, "property_gfa_sf": num(r.get("property_gfa_calculated")),
                "annual_max_demand_kw": num(r.get("annual_maximum_demand_kw"))})
    return out


def enrich_public(fx, zones, fixture_rel):
    s = fx["sources"]
    p = (s["pluto"]["rows"] or [{}])[0]
    cbl = s["cbl26"]["rows"]
    prov = lambda k: {"doc_id": s[k]["doc_id"], "query": s[k].get("query"), "retrieved_at": fx.get("captured_at"), "fixture": fixture_rel}
    y = [r for r in cbl if r.get("On LL97 CBL (Y/N)") == "Y"]
    return {
        "bbl": fx["bbl"],
        "address": p.get("address"),
        "borough": p.get("borough"),
        "zipcode": p.get("zipcode"),
        "pluto": {"bldgclass": p.get("bldgclass"), "landuse": p.get("landuse"), "gsf_total": num(p.get("bldgarea")),
                  "res_area": num(p.get("resarea")), "com_area": num(p.get("comarea")), "office_area": num(p.get("officearea")),
                  "retail_area": num(p.get("retailarea")), "num_buildings": intval(p.get("numbldgs")),
                  "units_res": intval(p.get("unitsres")), "assessed_total_usd": money(p.get("assesstot")),
                  "exempt_total_usd": money(p.get("exempttot")), "year_built": intval(p.get("yearbuilt")),
                  "latitude": num(p.get("latitude")), "longitude": num(p.get("longitude")), "provenance": prov("pluto")},
        "cbl": {"on_ll97_cbl": bool(y), "compliance_pathways": [int(r["LL97 Compliance Pathway"]) for r in y if num(r.get("LL97 Compliance Pathway")) is not None],
                "bins": [r["BIN"] for r in cbl], "dof_gsf": num(cbl[0]["DOF BBL Gross Square Footage (GSF)"]) if cbl else None,
                "dof_building_count": intval(cbl[0]["DOF BBL Building Count"]) if cbl else None, "provenance": prov("cbl26")},
        "ll84": {**ll84_select(s["ll84"]["rows"], fixture_rel), "provenance": prov("ll84")},
        "zones": zones,
    }


def blank_private():
    return {
        "coned_account": {"account_class": None, "directly_metered": None, "rolling12_avg_peak_kw": None, "gas_service_class": None, "sbc_paid": None},
        "building": {"is_multifamily_per_coned": None, "commercial_share_of_mixed_use": None, "in_operation_more_than_1yr": None,
                     "customer_controls_hvac": None, "existing_equipment_fully_operational": None, "gut_renovation": None,
                     "new_construction": None, "rentable_sf_total": None, "rentable_sf_residential": None,
                     "taxable_assessed_value_usd": None, "sector_for_flextech": None, "annual_energy_expenditure_usd": None},
        "study": {"planned": None, "study_cost_usd": None, "service_type": None, "first_time_flextech_participant": None, "entity_flextech_2yr_total_usd": None},
        "project": {"total_project_cost_usd": None, "requires_dob_permit": None, "planned_capex_usd": None, "measures": None},
        "prior_incentives": {"applied_or_received_same_project": None},
        "events": {},
    }


def merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) and k != "events" else v
    return out


def Z(s59=None, s96=None, jam=None, note=""):
    return {"mn_south_of_96th_centerline": s96, "mn_south_of_59th_centerline": s59, "icap_special_commercial_abatement_area": None,
            "coned_jamaica_network": jam, "nys_disadvantaged_community": None}


# zones set by hand (POL-ZONES); evidence in ZONE_NOTE
ZONES = {
    "1012750050": (Z(True, True, jam=False), "295 Madison Ave at E 41st St: south of 59th"),
    "1011660020": (Z(False, True, jam=False), "2121 Broadway at W 74th-75th: between 59th and 96th (ICAP exclusion area)"),
    "1014840014": (Z(False, True, jam=False), "521 E 72nd St: between 59th and 96th"),
    "1006370081": (Z(True, True, jam=False), "167 Perry St, West Village: south of 59th"),
    "1002030002": (Z(True, True, jam=False), "38 Elizabeth St, Chinatown: south of 59th"),
    "4097580041": (Z(False, False), "Queens: not Manhattan; Jamaica network UNKNOWN until ConEd confirms"),
    "4101150045": (Z(False, False), "Queens: not Manhattan"),
    "4003310008": (Z(False, False), "Queens: not Manhattan"),
    "3059510008": (Z(False, False, jam=False), "Brooklyn: not Manhattan"),
    "3011370019": (Z(False, False, jam=False), "Brooklyn: not Manhattan"),
    "2027740152": (Z(False, False, jam=False), "Bronx: not Manhattan"),
    "2033530005": (Z(False, False, jam=False), "Bronx: not Manhattan"),
}
REAL_NOTES = {
    "1012750050": "295 Madison: large CP0 office, LL84 SINGLE; no 2024-29 or 2030-34 penalty on reported use (limit >> emissions).",
    "1011660020": "2121 Broadway: two conflicting 2025 LL84 records (MULTIPLE_CONFLICT) -> LL97 PENDING; ICAP exclusion area.",
    "1014840014": "521 E 72: 27.6% residential (PLUTO gross) -> ICAP residential bar (proxy); LL84 conflict.",
    "1006370081": "167 Perry: CP0 multifamily; small 2030 excess (penalty from 2030 limits).",
    "1002030002": "38 Elizabeth: 30,000 sf, 2 buildings, OFF the CBL; statutory test UNKNOWN (pair with 3119 Webster).",
    "2033530005": "3119 Webster: 30,000 sf, PLUTO 2 buildings but CBL DOF count 1 -> covered; mixed uses; 2030 excess.",
    "3011370019": "594 Dean: 25,012 sf (just over 25k), on CBL, LL84 only 2023, tiny load (avg ~13 kW).",
    "3059510008": "7601 4th Ave: 24,000 sf -> not covered either way; no LL84.",
    "4003310008": "3541-49 11 St: 40,000 sf single building OFF the CBL -> LL97-COV-003 disagreement flag.",
    "4097580041": "89-30 161 St: fully tax-exempt office in Jamaica (ICAP moot); 2030 excess; ESPM GFA 34,974 vs DOF 30,000.",
    "4101150045": "156-25 Liberty: CP4 (city-owned) -> no Article 320 penalty; fully exempt.",
    "2027740152": "310 Tiffany: non-refrigerated warehouse; 2030 excess.",
}

ELIGIBLE = {  # synthetic owner answers that pass every ConEd/FlexTech gate
    "coned_account": {"account_class": "commercial", "directly_metered": True, "rolling12_avg_peak_kw": "500", "gas_service_class": "SC-2", "sbc_paid": True},
    "building": {"is_multifamily_per_coned": False, "existing_equipment_fully_operational": True, "gut_renovation": False,
                 "new_construction": False, "in_operation_more_than_1yr": True, "customer_controls_hvac": True},
    "prior_incentives": {"applied_or_received_same_project": []},
}


def M(mid, rate_id, qty, cost, kw=None, scope=None):
    m = {"measure_id": mid, "rate_id": rate_id, "quantity": qty, "cost_usd": cost, "peak_kw_saved": kw, "replaces": "operational"}
    if scope is not None:
        m["scope_share"] = scope
    return m


def synthetic_public(over=None):
    pub = {"bbl": "3999990001", "address": "SYNTHETIC (Brooklyn block 99999 does not exist)", "borough": "BK", "zipcode": None,
           "pluto": {"bldgclass": "O5", "landuse": "5", "gsf_total": "40000", "res_area": "0", "com_area": "40000", "office_area": "40000",
                     "retail_area": "0", "num_buildings": 1, "units_res": 0, "assessed_total_usd": "5000000", "exempt_total_usd": "0",
                     "year_built": 1960, "latitude": None, "longitude": None, "provenance": {"doc_id": "synthetic"}},
           "cbl": {"on_ll97_cbl": False, "compliance_pathways": [], "bins": [], "dof_gsf": None, "dof_building_count": None, "provenance": {"doc_id": "synthetic"}},
           "ll84": {**ll84_select([], None), "provenance": {"doc_id": "synthetic"}},
           "zones": Z(False, False, jam=False)}
    return merge(pub, over or {})


def vec(vid, kind, desc, as_of, public, private, fixture=None, zone_note=None, tags=()):
    bs = {"schema_version": "0.1", "as_of": as_of, "public": public, "private": private}
    exp = oracle.jsonable(oracle.expected(bs))
    v = {"id": vid, "kind": kind, "description": desc, "fixture": fixture, "zone_evidence": zone_note, "tags": list(tags),
         "building_state": bs, "expect": {k: exp[k] for k in ("rules", "floor_rules", "outputs", "payouts", "edges", "totals", "missing_inputs")},
         "provenance": exp["prov"]}
    # missing_inputs is oracle-derived (travis 2026-12-08, Q2); the hand-set missing_includes list (source of D1) is gone.
    return v


def build():
    out = []
    fx = {}
    for bbl, (zones, note) in ZONES.items():
        rel = f"fixtures/{bbl}.json"
        fx[bbl] = json.loads((H / "test_vectors" / rel).read_text(encoding="utf-8"))
        pub = enrich_public(fx[bbl], zones, rel)
        out.append(vec(f"R-{bbl}", "real_public", REAL_NOTES[bbl], "2026-03-01", pub, blank_private(), rel, note, ["public_only"]))

    def real(bbl):
        z, note = ZONES[bbl]
        rel = f"fixtures/{bbl}.json"
        return enrich_public(fx[bbl], z, rel), rel, note

    # O1: 295 Madison full stack; 50% cap binds; FlexTech + ConEd same-project exclusion
    pub, rel, note = real("1012750050")
    o1 = merge(merge(blank_private(), ELIGIBLE), {
        "coned_account": {"rolling12_avg_peak_kw": "650"},
        "building": {"sector_for_flextech": "commercial", "annual_energy_expenditure_usd": "900000"},
        "study": {"planned": True, "study_cost_usd": "80000", "service_type": "ll97_decarbonization_plan"},
        "project": {"total_project_cost_usd": "610000", "requires_dob_permit": True, "planned_capex_usd": "610000",
                    "measures": [M("bas", "bas_electric", "400000", "250000"), M("env", "envelope_steam", "900", "300000"), M("gas", "custom_gas", "20000", "60000")]},
        "events": {"coned_application_submitted": "2026-02-15", "coned_piol_signed": "2026-04-01", "coned_pre_inspection_complete": "2026-04-10",
                   "coned_ntp_issued": "2026-04-20", "equipment_install_start": "2026-05-01",
                   "equipment_install_complete": "2026-09-15", "coned_completion_submitted": "2026-09-30",
                   "flextech_application_complete": "2026-03-15", "flextech_po_issued": "2026-03-25", "flextech_study_work_start": "2026-04-01"}})
    out.append(vec("O1-295madison-stack", "real_owner", "295 Madison + synthetic owner answers: ConEd electric+steam+gas measures (50% cap binds), FlexTech study, same-project warning (distinct projects per gate decision); ICAP min-expenditure trap armed, prelim not yet filed (OPEN PNR).",
                   "2026-03-01", pub, o1, rel, note, ["cap_50pct", "stack_warning", "icap_open_pnr"]))
    # O4: same owner, evaluated today (2026-12-08): completion-guarantee window closed, app not yet submitted
    o4 = copy.deepcopy(o1)
    o4["events"] = {}
    out.append(vec("O4-295madison-asof-today", "expiry", "O1 inputs evaluated at as_of 2026-12-08 with no application filed: CE-TIME-001 window closed (rates 'may be reduced'), NWS application window still open to 12-31.",
                   "2026-12-08", pub, o4, rel, note, ["expiry"]))
    # O2: 89-30 161 St Jamaica: NWS bonus (custom >=15 kW + prescriptive); ICAP moot (exempt)
    pub, rel, note = real("4097580041")
    pub = merge(pub, {"zones": {"coned_jamaica_network": True}})
    o2 = merge(merge(blank_private(), ELIGIBLE), {
        "coned_account": {"rolling12_avg_peak_kw": "140"},
        "project": {"total_project_cost_usd": "150000", "requires_dob_permit": False, "planned_capex_usd": "150000",
                    "measures": [M("cust", "custom_electric", "150000", "120000", kw="20"), M("refr", "refrig_case_replace", "40000", "30000", kw="6")]},
        "events": {"coned_application_submitted": "2026-02-20", "coned_piol_signed": "2026-03-10", "coned_pre_inspection_complete": "2026-03-20",
                   "coned_nws_pre_mv_complete": "2026-04-01", "coned_ntp_issued": "2026-04-05", "equipment_install_start": "2026-04-15",
                   "equipment_install_complete": "2026-08-01", "coned_completion_submitted": "2026-08-15"}})
    out.append(vec("O2-8930-161st-jamaica-nws", "real_owner", "89-30 161 St with Jamaica network CONFIRMED (synthetic): NWS custom + prescriptive bonus; fully exempt so ICAP moot.",
                   "2026-03-01", pub, o2, rel, note + "; coned_jamaica_network set TRUE as if ConEd confirmed (synthetic)", ["nws"]))
    # O5: O2 evaluated today, nothing filed: CE-PAY-001 PENDING (after 10-15) -> NWS PENDING; upside reads CE-PAY-001's upside payout
    o5 = copy.deepcopy(o2)
    o5["events"] = {}
    out.append(vec("O5-8930-161st-jamaica-asof-today", "expiry", "O2 inputs evaluated at as_of 2026-12-08 with nothing filed: base incentive PENDING (completion after 10-15), so the NWS bonus is PENDING too; upside counts both, with the NWS cap reading the upside base payout.",
                   "2026-12-08", pub, o5, rel, note + "; coned_jamaica_network set TRUE as if ConEd confirmed (synthetic)", ["expiry", "nws"]))
    # O3: 310 Tiffany: electric gate unknown -> only gas pays; FlexTech 20% cap binds; ICAP same-day prelim
    pub, rel, note = real("2027740152")
    o3 = merge(merge(blank_private(), ELIGIBLE), {
        "coned_account": {"account_class": "industrial", "rolling12_avg_peak_kw": None},
        "building": {"sector_for_flextech": "industrial", "annual_energy_expenditure_usd": "120000"},
        "study": {"planned": True, "study_cost_usd": "60000", "service_type": "energy_study"},
        "project": {"total_project_cost_usd": "298000", "requires_dob_permit": True, "planned_capex_usd": "298000",
                    "measures": [M("g1", "custom_gas", "30000", "200000"), M("g2", "boiler_oar", "10000", "8000"), M("e1", "bas_electric", "100000", "90000")]},
        "events": {"flextech_application_complete": "2026-03-10", "flextech_study_work_start": "2026-03-10", "flextech_po_issued": "2026-03-20",
                   "icap_preliminary_filed": "2026-04-01", "dob_first_permit_issued": "2026-04-01", "coned_completion_submitted": "2026-09-30"}})
    out.append(vec("O3-310tiffany-gas-only", "real_owner", "310 Tiffany: peak kW unknown -> electric measures PENDING ($0), gas measures pay; FlexTech 20%-of-spend cap binds; FlexTech app same day as study start (<= satisfied) but PO after start (RISK); ICAP prelim same day as permit (FATAL <= satisfied, RISK < violated).",
                   "2026-03-01", pub, o3, rel, note, ["pending_gate", "cap_ft_20pct", "same_day"]))

    # ---- boundary + cap vectors on a synthetic lot ----
    A = "2026-03-01"
    # D11 (2026-12-08): the 2026-10-15 completion guarantee is an outcome deadline, PENDING until a completion is dated.
    # The synthetic owner plans to complete 2026-09-30; a vector that passes its own "events" replaces this.
    elig = merge(merge(blank_private(), ELIGIBLE), {"events": {"coned_completion_submitted": "2026-09-30"}})
    def B(vid, desc, pub_over=None, priv_over=None, tags=(), as_of=A, disputed=None):
        out.append(vec(vid, "boundary", desc, as_of, synthetic_public(pub_over), merge(elig, priv_over or {}), tags=tags))
        if disputed:  # solver and oracle disagree; logged in build/DISAGREEMENTS.md, awaiting the human gate
            out[-1]["disputed"] = disputed
    one = {"project": {"total_project_cost_usd": "100000", "measures": [M("m", "custom_electric", "100000", "100000")]}}
    B("B01-gsf-25000", "GSF exactly 25,000, one building: 'exceeds 25,000' -> not covered", {"pluto": {"gsf_total": "25000"}}, tags=["equality"])
    B("B02-gsf-25001", "GSF 25,001, one building -> covered (statutory)", {"pluto": {"gsf_total": "25001"}})
    B("B03-gsf-50000-2bldg", "Two buildings, lot 50,000 -> statutory UNKNOWN (one might exceed 25k)", {"pluto": {"gsf_total": "50000", "num_buildings": 2}}, tags=["equality"])
    B("B04-gsf-50001-2bldg", "Two buildings, lot 50,001 -> covered", {"pluto": {"gsf_total": "50001", "num_buildings": 2}})
    B("B05-peak-100", "Peak exactly 100 kW: 'over 100 kW' -> electric gate FALSE", None, merge(one, {"coned_account": {"rolling12_avg_peak_kw": "100"}}), tags=["equality"])
    B("B06-peak-100.01", "Peak 100.01 kW -> electric gate TRUE", None, merge(one, {"coned_account": {"rolling12_avg_peak_kw": "100.01"}}))
    B("B07-res-20.0pct", "Rentable residential exactly 20.0% -> ICAP barred ('twenty percent or more')", None, {"building": {"rentable_sf_total": "10000", "rentable_sf_residential": "2000"}}, tags=["equality"])
    B("B08-res-19.99pct", "Rentable residential 19.99% -> not barred", None, {"building": {"rentable_sf_total": "10000", "rentable_sf_residential": "1999"}})
    nws = {"zones": {"coned_jamaica_network": True}}
    B("B09-nws-custom-15kw", "Custom NWS measure exactly 15 kW -> NWS-002 TRUE ('15 kW or greater')", nws,
      {"project": {"total_project_cost_usd": "100000", "measures": [M("m", "custom_electric", "100000", "100000", kw="15")]}}, tags=["equality"])
    B("B10-nws-custom-14.99kw", "Custom NWS measure 14.99 kW -> NWS-002 FALSE, custom bonus 0", nws,
      {"project": {"total_project_cost_usd": "100000", "measures": [M("m", "custom_electric", "100000", "100000", kw="14.99")]}})
    B("B11-icap-prelim-day-after", "ICAP prelim filed the day AFTER the first permit -> FATAL violated, trap SPRUNG", None,
      {"project": {"requires_dob_permit": True}, "events": {"icap_preliminary_filed": "2026-05-02", "dob_first_permit_issued": "2026-05-01"}})
    B("B12-icap-prelim-day-before", "ICAP prelim the day before the permit -> both edges satisfied", None,
      {"project": {"requires_dob_permit": True}, "events": {"icap_preliminary_filed": "2026-04-30", "dob_first_permit_issued": "2026-05-01"}})
    B("B13-coned-install-on-ntp-day", "Install starts the same day as NTP: 'installed after' -> FATAL violated, CE-PAY-001 FALSE", None,
      merge(one, {"events": {"coned_piol_signed": "2026-04-01", "coned_pre_inspection_complete": "2026-04-10", "coned_ntp_issued": "2026-05-01", "equipment_install_start": "2026-05-01"}}), tags=["equality"])
    B("B14-cap-1M", "$1M per account-year cap binds", None,
      {"project": {"total_project_cost_usd": "3000000", "measures": [M("m", "custom_electric", "4000000", "3000000")]}}, tags=["cap"])
    B("B15-cap-measure-cost", "Per-measure 100%-of-cost cap binds (envelope $0.85/kWh x 100k = $85k > $50k cost)", None,
      {"project": {"total_project_cost_usd": "150000", "measures": [M("a", "envelope_electric", "100000", "50000"), M("b", "bas_electric", "10000", "100000")]}}, tags=["cap"])
    B("B16-cap-ft-500k", "FlexTech $500k cap binds (study $1.2M commercial, 20% of $10M spend = $2M)", None,
      {"building": {"sector_for_flextech": "commercial", "annual_energy_expenditure_usd": "10000000"}, "study": {"study_cost_usd": "1200000", "service_type": "energy_study"}}, tags=["cap"])
    B("B17-cap-nws-project-cost", "NWS bonus capped by 100% of total project cost incl. the C&I incentive", nws,
      {"project": {"total_project_cost_usd": "40000", "measures": [M("m", "custom_electric", "50000", "40000", kw="30")]}}, tags=["cap"])
    B("B18-mixed-use-scope", "Mixed-use lot: measure scope_share 0.6 applied before the 50% cap", {"pluto": {"res_area": "10000"}},
      {"project": {"total_project_cost_usd": "60000", "measures": [M("m", "custom_electric", "100000", "60000", scope="0.6")]}})
    B("B19-windows-closed-2031", "as_of 2031-01-15, nothing dated: every application deadline (ConEd 2026-12-31, ICAP 2029-03-01, FlexTech 2030-12-31) has passed, so each window is PENDING (did you file in time?), not FALSE (D9/D11)", None,
      merge(one, {"building": {"sector_for_flextech": "commercial", "annual_energy_expenditure_usd": "500000"}, "study": {"study_cost_usd": "50000", "service_type": "energy_study"}, "project": {"requires_dob_permit": True}, "events": {}}),
      as_of="2031-01-15")
    l84 = {"ll84": {"report_year": 2025, "selection_status": "SINGLE", "property_uses": [{"espm_type": "Office", "gfa_sf": "40000"}],
                    "property_gfa_sf": "40000", "elec_grid_kwh": "600000", "natural_gas_kbtu": "1000000", "fuel_oil_2_kbtu": "0",
                    "fuel_oil_4_kbtu": "0", "district_steam_kbtu": "0"}}
    B("B20-cp1-lot", "On CBL, pathway CP1 (first year 2026): 2024-29 penalty rule applies (0 here), 2030 excess priced",
      merge({"cbl": {"on_ll97_cbl": True, "compliance_pathways": [1], "bins": ["3999999"], "dof_gsf": "40000", "dof_building_count": 1}}, l84))
    B("B21-cp2-lot", "On CBL, pathway CP2 (first year 2035): no 2024-29 or 2030-34 exposure",
      merge({"cbl": {"on_ll97_cbl": True, "compliance_pathways": [2], "bins": ["3999999"], "dof_gsf": "40000", "dof_building_count": 1}}, l84))
    B("B22-gsf-60000-count-unknown", "Lot 60,000 sf, building count unknown -> covered either way (statute (i) or (ii))",
      {"pluto": {"gsf_total": "60000", "num_buildings": None}})
    B("B23-excl-multifamily", "Owner says multifamily per ConEd -> CE-EXCL-001 fires, no C&I incentive", None,
      merge(one, {"building": {"is_multifamily_per_coned": True}}))
    B("B24-excl-prior-nyserda", "Another NYSERDA incentive already applied for on this project -> CE-EXCL-002 fires", None,
      merge(one, {"prior_incentives": {"applied_or_received_same_project": ["NYSERDA_OTHER"]}}))
    study = {"building": {"sector_for_flextech": "commercial", "annual_energy_expenditure_usd": "500000"}, "study": {"study_cost_usd": "50000", "service_type": "energy_study"}}
    B("B25-ft-tenant-no-hvac", "Applicant cannot retrofit HVAC (tenant) -> FT-EXCL-001 fires, FlexTech FALSE", None,
      merge(study, {"building": {"customer_controls_hvac": False}}))
    B("B26-ft-lighting-only", "Lighting-only study -> FT-EXCL-002 fires", None, merge(study, {"study": {"service_type": "lighting_only"}}))
    B("B27-ft-study-before-application", "Study work starts before NYSERDA has the complete application -> FATAL violated, FlexTech FALSE", None,
      merge(study, {"events": {"flextech_study_work_start": "2026-03-01", "flextech_application_complete": "2026-03-05"}}))
    B("B28-app-2026-12-31", "ConEd application on the last day of program year 2026 -> 2026 terms apply", None,
      merge(one, {"events": {"coned_application_submitted": "2026-12-31"}}), as_of="2027-01-10")
    B("B29-app-2027-01-01", "ConEd application on 2027-01-01 -> 2026 terms no longer govern (CE-WIN-001 FALSE)", None,
      merge(one, {"events": {"coned_application_submitted": "2027-01-01"}}), as_of="2027-01-10")
    B("B30-ntp-day-install-jamaica", "B13 in the Jamaica network: base incentive forfeited by the NTP edge, so the NWS bonus dies with it", nws,
      {"project": {"total_project_cost_usd": "100000", "measures": [M("m", "custom_electric", "100000", "100000", kw="20")]},
       "events": {"coned_piol_signed": "2026-04-01", "coned_pre_inspection_complete": "2026-04-10", "coned_ntp_issued": "2026-05-01", "equipment_install_start": "2026-05-01"}})
    # ---- B31+ (2026-12-08, P4 step 0): one boundary per surviving mutant family (build/MUTATION.md) ----
    two = {"project": {"total_project_cost_usd": "120000", "measures": [M("e", "custom_electric", "100000", "100000"), M("g", "custom_gas", "1000", "20000")]}}
    B("B31-completion-on-oct15", "ConEd completion submitted on 2026-10-15 ('by October 15'), run at 2026-12-08 -> CE-TIME-001 TRUE, base incentive TRUE", None,
      merge(one, {"events": {"coned_application_submitted": "2026-05-01", "coned_completion_submitted": "2026-10-15"}}), tags=["equality"], as_of="2026-12-08")
    B("B32-completion-oct16", "Completion 2026-10-16 -> CE-TIME-001 FALSE, base incentive PENDING (may be reduced)", None,
      merge(one, {"events": {"coned_application_submitted": "2026-05-01", "coned_completion_submitted": "2026-10-16"}}), as_of="2026-12-08")
    B("B33-app-2026-01-01", "ConEd application on the first day of program year 2026 -> 2026 terms apply", None,
      merge(one, {"events": {"coned_application_submitted": "2026-01-01", "coned_completion_submitted": "2026-09-30"}}), tags=["equality"])
    B("B34-app-2025-12-31", "ConEd application 2025-12-31 -> 2026 terms do not govern (CE-WIN-001 FALSE)", None,
      merge(one, {"events": {"coned_application_submitted": "2025-12-31", "coned_completion_submitted": "2026-09-30"}}))
    B("B35-ft-last-day-2030-12-31", "FlexTech on the last day of the PON (until December 31, 2030) -> window open", None, study, tags=["equality"], as_of="2030-12-31")
    B("B36-icap-permit-2029-04-01", "ICAP at as_of 2029-03-01 (last preliminary day), permit 2029-04-01 (last permitted date) -> window TRUE", None,
      {"project": {"requires_dob_permit": True}, "events": {"icap_preliminary_filed": "2029-02-01", "dob_first_permit_issued": "2029-04-01"}}, tags=["equality"], as_of="2029-03-01")
    B("B37-icap-permit-2029-04-02", "Permit issued 2029-04-02 -> ICAP-WIN-001 FALSE ('issued after April first')", None,
      {"project": {"requires_dob_permit": True}, "events": {"icap_preliminary_filed": "2029-02-01", "dob_first_permit_issued": "2029-04-02"}}, as_of="2029-03-01")
    B("B38-smb-peak-300", "Commercial account at exactly 300 kW -> Small Biz alternative note applies (100-300 kW)", None,
      merge(one, {"coned_account": {"rolling12_avg_peak_kw": "300"}}), tags=["equality"])
    B("B39-smb-peak-300.5", "300.5 kW -> above the Small Biz band", None, merge(one, {"coned_account": {"rolling12_avg_peak_kw": "300.5"}}))
    B("B40-smb-peak-99.99", "99.99 kW -> below the Small Biz band and under the C&I electric gate", None, merge(one, {"coned_account": {"rolling12_avg_peak_kw": "99.99"}}))
    B("B41-ft-entity-exactly-1M", "Entity 2-yr FlexTech total $975k + this study's $25k = exactly $1M -> soft cap not exceeded", None,
      merge(study, {"study": {"entity_flextech_2yr_total_usd": "975000"}}), tags=["equality"])
    B("B42-ft-entity-1M-plus-1", "Entity total $975,001 + $25k -> soft-cap warning fires", None, merge(study, {"study": {"entity_flextech_2yr_total_usd": "975001"}}))
    B("B43-ft-industrial", "Industrial study $50k: 50% conservative, 75% upside (electrification)", None, merge(study, {"building": {"sector_for_flextech": "industrial"}}))
    B("B44-ft-mf-market", "Multifamily market-rate study $50k: 50%", None, merge(study, {"building": {"sector_for_flextech": "multifamily_market_rate"}}))
    B("B45-ft-mf-affordable", "Multifamily affordable study $50k: 75% conservative, 100% upside", None, merge(study, {"building": {"sector_for_flextech": "multifamily_affordable"}}))
    B("B46-ft-safety-net-400k", "First-time safety-net hospital, study $400k, spend $5M: footnote 6 read as a cost-share cap (gate D3): 75% until $250,000 paid, then 50% -> $283,333.33", None,
      merge(study, {"building": {"sector_for_flextech": "safety_net_hospital", "annual_energy_expenditure_usd": "5000000"}, "study": {"study_cost_usd": "400000", "first_time_flextech_participant": True}}))
    B("B47-ft-hospital-400k", "Hospital (not safety-net, DAC unknown), study $400k -> commercial 50%", None,
      merge(study, {"building": {"sector_for_flextech": "hospital", "annual_energy_expenditure_usd": "5000000"}, "study": {"study_cost_usd": "400000"}}))
    B("B48-ft-safety-net-200k", "First-time safety-net hospital, study $200k: entirely inside the 75% tier", None,
      merge(study, {"building": {"sector_for_flextech": "safety_net_hospital", "annual_energy_expenditure_usd": "5000000"}, "study": {"study_cost_usd": "200000", "first_time_flextech_participant": True}}))
    B("B49-ft-no-sbc", "Site does not pay the System Benefits Charge -> FlexTech FALSE", None, merge(study, {"coned_account": {"sbc_paid": False}}))
    B("B50-ft-under-1yr", "Facility in operation one year or less -> FlexTech FALSE", None, merge(study, {"building": {"in_operation_more_than_1yr": False}}))
    oil = merge({"cbl": {"on_ll97_cbl": True, "compliance_pathways": [0], "bins": ["3999999"], "dof_gsf": "40000", "dof_building_count": 1}}, l84)
    oil["ll84"].update({"fuel_oil_2_kbtu": "100000", "fuel_oil_4_kbtu": "50000"})
    B("B51-ll97-oil", "CP0 lot burning #2 and #4 oil: every emissions coefficient carries weight", oil)
    B("B52-pathways-0-3", "Pathways [0, 3] -> mixed pathways TRUE", merge({"cbl": {"on_ll97_cbl": True, "compliance_pathways": [0, 3], "bins": ["3999999"], "dof_gsf": "40000", "dof_building_count": 1}}, l84))
    B("B53-pathways-2-4", "Pathways [2, 4] -> mixed pathways TRUE", merge({"cbl": {"on_ll97_cbl": True, "compliance_pathways": [2, 4], "bins": ["3999999"], "dof_gsf": "40000", "dof_building_count": 1}}, l84))
    B("B54-gsf-unknown", "No DOF or PLUTO floor area -> statutory test cannot run", {"pluto": {"gsf_total": None}})
    B("B55-cbl-unknown", "CBL membership unknown -> coverage PENDING, no disagreement flag", {"cbl": {"on_ll97_cbl": None}})
    full = merge(one, merge(study, {"project": {"requires_dob_permit": True}}))
    B("B56-asof-2025-12-31", "Everything eligible, run on 2025-12-31: 2026 program rules not yet in force", None, full, as_of="2025-12-31")
    B("B57-asof-2026-01-01", "Same lot run on 2026-01-01: 2026 program rules in force", None, full, tags=["equality"], as_of="2026-01-01")
    B("B59-mixed-1sf", "Residential 1 sf and commercial 1 sf -> mixed-use rule applies ('> 0')", {"pluto": {"res_area": "1", "com_area": "1"}}, tags=["equality"])
    B("B60-gut-renovation", "Gut renovation, existing equipment not operational -> replacement rule still satisfied", None,
      merge(one, {"building": {"gut_renovation": True, "existing_equipment_fully_operational": False}}))
    B("B61-prior-coned-other", "Another ConEd incentive on the same project -> CE-EXCL-002 fires", None, merge(one, {"prior_incentives": {"applied_or_received_same_project": ["CONED_OTHER"]}}))
    B("B62-not-directly-metered", "Not directly metered -> no C&I incentive (electric or gas)", None, merge(two, {"coned_account": {"directly_metered": False}}))
    B("B63-new-construction", "New construction -> no C&I incentive", None, merge(two, {"building": {"new_construction": True}}))
    B("B64-no-replacement", "Not a gut renovation and existing equipment not operational -> no C&I incentive", None,
      merge(two, {"building": {"gut_renovation": False, "existing_equipment_fully_operational": False}}))
    B("B65-gas-sc14", "Gas service class SC-14 -> gas measures ineligible, electric pays", None, merge(two, {"coned_account": {"gas_service_class": "SC-14"}}))
    B("B66-mixed-measures-uncapped", "Electric + gas measures, 50% cap not binding: per-commodity sums visible", None, two)
    B("B67-gas-only-uncapped", "Peak 50 kW (electric gate FALSE), gas measure pays, cap not binding", None, merge(two, {"coned_account": {"rolling12_avg_peak_kw": "50"}}))
    B("B68-jamaica-gas-only", "Jamaica network, electric gate FALSE, gas pays: NWS bonus needs an electric-account measure", nws,
      merge(two, {"coned_account": {"rolling12_avg_peak_kw": "50"}}))
    B("B69-jamaica-mixed-nws", "Jamaica: custom NWS measure (20 kW) + a non-NWS gas measure, caps not binding", nws,
      {"project": {"total_project_cost_usd": "500000", "measures": [M("c", "custom_electric", "100000", "100000", kw="20"), M("g", "envelope_gas", "100", "5000")]}})
    B("B70-jamaica-custom-14.5-plus-prescriptive", "Custom NWS 14.5 kW plus a prescriptive NWS measure: only custom kW count toward 15", nws,
      {"project": {"total_project_cost_usd": "500000", "measures": [M("c", "custom_electric", "100000", "100000", kw="14.5"), M("r", "refrig_case_replace", "10000", "20000", kw="1")]}})
    B("B71-icap-capex-equals-30pct", "Planned capex exactly 30% of AV ($1.5M of $5M) -> minimum met, no warning", None,
      {"project": {"requires_dob_permit": True, "planned_capex_usd": "1500000"}}, tags=["equality"])
    B("B72-icap-capex-above-30pct", "Capex $2M > $1.5M minimum -> no warning, zero shortfall", None, {"project": {"requires_dob_permit": True, "planned_capex_usd": "2000000"}})
    B("B73-av-zero", "Assessed and exempt values both 0 -> not a fully exempt lot ('> 0')", {"pluto": {"assessed_total_usd": "0", "exempt_total_usd": "0"}}, tags=["equality"])
    B("B74-av-one-exempt", "Assessed $1, exempt $1 -> fully exempt", {"pluto": {"assessed_total_usd": "1", "exempt_total_usd": "1"}})
    B("B75-res-5.0pct", "Rentable residential exactly 5.0% -> not de minimis ('less than five percent')", None,
      {"building": {"rentable_sf_total": "10000", "rentable_sf_residential": "500"}}, tags=["equality"])
    B("B76-res-5.5pct", "Rentable residential 5.5% -> not de minimis", None, {"building": {"rentable_sf_total": "10000", "rentable_sf_residential": "550"}})
    B("B77-mn-north-of-96th", "Manhattan north of the 96th St centerline -> outside the commercial exclusion area", {"borough": "MN", "zones": {"mn_south_of_96th_centerline": False, "mn_south_of_59th_centerline": False}})
    B("B78-icap-no-permit-letter", "No permit needed, construction starts 2026-04-01 -> architect letter due in 30 days", None,
      {"project": {"requires_dob_permit": False}, "events": {"construction_start": "2026-04-01"}})
    B("B79-residential-account", "Residential ConEd account class -> not a C&I account", None, merge(one, {"coned_account": {"account_class": "residential"}}))
    B("B80-pathways-1-4", "Pathways [1, 4] -> mixed pathways TRUE (the only vector where pathway 1 decides it)",
      merge({"cbl": {"on_ll97_cbl": True, "compliance_pathways": [1, 4], "bins": ["3999999"], "dof_gsf": "40000", "dof_building_count": 1}}, l84))
    B("B81-mixed-1sf-scoped", "Residential 1 sf with electric + gas measures at scope_share 0.6: '> 0' scopes both commodities",
      {"pluto": {"res_area": "1", "com_area": "1"}},
      {"project": {"total_project_cost_usd": "120000", "measures": [M("e", "custom_electric", "100000", "100000", scope="0.6"), M("g", "custom_gas", "1000", "20000", scope="0.6")]}}, tags=["equality"])
    # ---- B82+ (2026-12-08, gate D3): footnote 6 as a cost-share cap, DAC hospitals, unknown first-time answer ----
    hosp = merge(study, {"building": {"annual_energy_expenditure_usd": "5000000"}})
    B("B82-ft-dac-hospital-400k", "First-time hospital in a Disadvantaged Community, study $400k -> footnote-6 tier, $283,333.33",
      {"zones": {"nys_disadvantaged_community": True}},
      merge(hosp, {"building": {"sector_for_flextech": "hospital"}, "study": {"study_cost_usd": "400000", "first_time_flextech_participant": True}}))
    B("B83-ft-safety-net-first-time-unknown", "Safety-net hospital, first-time participation unknown, study $400k -> commercial 50% ($200,000), not PENDING", None,
      merge(hosp, {"building": {"sector_for_flextech": "safety_net_hospital"}, "study": {"study_cost_usd": "400000"}}))
    B("B84-ft-safety-net-kink-333334", "First-time safety-net hospital, study $333,334: just past the $250,000 cost-share point -> $250,000.33...", None,
      merge(hosp, {"building": {"sector_for_flextech": "safety_net_hospital"}, "study": {"study_cost_usd": "333334", "first_time_flextech_participant": True}}), tags=["equality"])
    # ---- B85+ (2026-12-08, gate D12): per-measure replacement gate; D8: NWS bonus on its own clock ----
    dead = M("dead", "custom_electric", "50000", "40000")
    dead["replaces"] = "failed"
    pair = {"project": {"total_project_cost_usd": "140000", "measures": [M("e", "custom_electric", "100000", "100000"), dead]}}
    B("B85-measure-replaces-failed-equipment", "Building equipment operational, but one measure replaces a failed chiller -> that measure gets no C&I incentive", None, pair)
    B("B86-failed-equipment-gut-renovation", "B85 in a gut renovation -> the failed-equipment measure is paid", None,
      merge(pair, {"building": {"gut_renovation": True}}))
    addon = M("bas", "bas_electric", "100000", "40000")
    addon["replaces"] = "nothing"
    B("B87-addon-measure-replaces-nothing", "Add-on measure (replaces: nothing) falls back to the building answer -> paid", None,
      {"project": {"total_project_cost_usd": "140000", "measures": [M("e", "custom_electric", "100000", "100000"), addon]}})
    deadkw = M("dead", "custom_electric", "100000", "100000", kw="10")
    deadkw["replaces"] = "failed"
    B("B88-jamaica-failed-custom-kw", "Jamaica: custom 10 kW on failed equipment + custom 10 kW replacing operational equipment -> only 10 kW counts, under 15", nws,
      {"project": {"total_project_cost_usd": "500000", "measures": [M("c", "custom_electric", "100000", "100000", kw="10"), deadkw]}})
    B("B89-jamaica-completion-after-oct15", "Jamaica, completion 2026-11-15: C&I rate no longer guaranteed (PENDING), NWS bonus on its own clock still TRUE (gate D8)", nws,
      {"project": {"total_project_cost_usd": "500000", "measures": [M("c", "custom_electric", "100000", "100000", kw="20")]},
       "events": {"coned_application_submitted": "2026-05-01", "coned_completion_submitted": "2026-11-15"}}, as_of="2026-12-08")
    # ---- B90+ (2026-12-08, gates D9/D11): deadlines on their events; undated action windows vs outcome deadlines ----
    B("B90-probe-ft-applied-in-time-run-later", "D9 probe: FlexTech application 2030-11-01, PO 2030-12-01, run 2031-02-01 -> window TRUE, $25,000 study cost-share", None,
      merge(study, {"events": {"flextech_application_complete": "2030-11-01", "flextech_po_issued": "2030-12-01"}}), as_of="2031-02-01")
    B("B91-probe-icap-filed-in-time-run-later", "D9 probe: ICAP prelim 2029-02-01, permit 2029-02-15, run 2029-06-01 -> window TRUE, trap armed with both edges satisfied", None,
      {"project": {"requires_dob_permit": True}, "events": {"icap_preliminary_filed": "2029-02-01", "dob_first_permit_issued": "2029-02-15"}}, as_of="2029-06-01")
    B("B92-probe-jamaica-ready-in-time-run-later", "D9 probe: Jamaica, application 2026-11-01, ready 2027-04-15, run 2027-06-01 -> NWS deadlines met, bonus TRUE; C&I rate not guaranteed (PENDING)", nws,
      {"project": {"total_project_cost_usd": "100000", "measures": [M("m", "custom_electric", "100000", "100000", kw="20")]},
       "events": {"coned_application_submitted": "2026-11-01", "coned_completion_submitted": "2027-04-15"}}, as_of="2027-06-01")
    B("B93-probe-ll84-2025-run-2030", "D9 probe: LL84 report year 2025, run 2030-03-01 -> 2024-2029 limits still judge that report (PEN-001 TRUE)", oil, as_of="2030-03-01")
    B("B94-install-after-oct15-no-completion", "Install complete dated 2026-10-20, completion undated, run 2026-09-01: the guarantee is already missed -> CE-TIME-001 FALSE (lower bound, D11)", None,
      merge(one, {"events": {"coned_application_submitted": "2026-05-01", "equipment_install_complete": "2026-10-20"}}), as_of="2026-09-01")
    B("B95-applied-undated-after-pyend", "Completion dated 2026-09-30, application undated, run 2027-02-01 -> CE-WIN-001 PENDING (did you apply in 2026?), not FALSE (D11)", None,
      merge(one, {"events": {"coned_completion_submitted": "2026-09-30"}}), as_of="2027-02-01")
    B("B96-completion-undated-before-oct15", "Nothing dated, run 2026-03-01: application window open (TRUE), completion guarantee PENDING -> C&I $0 conservative, full upside (D11)", None,
      merge(one, {"events": {}}))
    l84y30 = merge(oil, {"ll84": {"report_year": 2030}})
    B("B97-ll84-2030-run-2031", "LL84 report year 2030, run 2031-06-01 -> the 2024-2029 penalty does not apply to that report, the 2030-2034 one does", l84y30, as_of="2031-06-01")
    B("B98-icap-permit-undated-after-cutoff", "ICAP prelim dated 2029-02-01, permit needed but undated, run 2029-04-02 -> permit leg PENDING (was it issued by 04-01?)", None,
      {"project": {"requires_dob_permit": True}, "events": {"icap_preliminary_filed": "2029-02-01"}}, as_of="2029-04-02")
    B("B99-icap-no-permit-after-cutoff", "No permit needed, prelim dated 2029-02-01, run 2029-06-01 -> the permit cutoff cannot fail", None,
      {"project": {"requires_dob_permit": False}, "events": {"icap_preliminary_filed": "2029-02-01", "construction_start": "2029-02-10"}}, as_of="2029-06-01")
    # ---- B100+ (2026-12-08, mutation r5): deadline-day event dates, per-measure gate on gas / NWS, LL84 year edges ----
    B("B100-ft-applied-on-deadline", "FlexTech application dated 2030-12-31 (the last day), run 2031-02-01 -> window TRUE", None,
      merge(study, {"events": {"flextech_application_complete": "2030-12-31", "flextech_po_issued": "2031-01-10"}}), tags=["equality"], as_of="2031-02-01")
    B("B101-ft-applied-day-after", "FlexTech application dated 2031-01-01, run 2031-02-01 -> window FALSE, no study cost-share", None,
      merge(study, {"events": {"flextech_application_complete": "2031-01-01", "flextech_po_issued": "2031-01-10"}}), as_of="2031-02-01")
    B("B102-icap-prelim-and-permit-on-deadlines", "ICAP prelim dated 2029-03-01, first permit dated 2029-04-01 (both last days), run 2029-06-01 -> window TRUE", None,
      {"project": {"requires_dob_permit": True}, "events": {"icap_preliminary_filed": "2029-03-01", "dob_first_permit_issued": "2029-04-01"}}, tags=["equality"], as_of="2029-06-01")
    B("B103-icap-prelim-day-after-no-permit", "ICAP prelim dated 2029-03-02, no permit needed, run 2029-06-01 -> window FALSE, so the no-permit letter rule is moot", None,
      {"project": {"requires_dob_permit": False}, "events": {"icap_preliminary_filed": "2029-03-02", "construction_start": "2029-03-10"}}, as_of="2029-06-01")
    B("B104-icap-permit-undated-on-cutoff", "ICAP prelim dated 2029-02-01, permit needed but undated, run on 2029-04-01 (the cutoff) -> permit leg still TRUE", None,
      {"project": {"requires_dob_permit": True}, "events": {"icap_preliminary_filed": "2029-02-01"}}, tags=["equality"], as_of="2029-04-01")
    B("B105-ce-install-and-completion-oct15", "Install and completion both dated 2026-10-15 -> guarantee met (install is not after the deadline)", None,
      merge(one, {"events": {"coned_application_submitted": "2026-05-01", "equipment_install_complete": "2026-10-15", "coned_completion_submitted": "2026-10-15"}}),
      tags=["equality"], as_of="2026-12-08")
    B("B106-ce-install-oct16-no-completion", "Install dated 2026-10-16, completion undated, run 2026-09-01 -> guarantee already missed (FALSE)", None,
      merge(one, {"events": {"coned_application_submitted": "2026-05-01", "equipment_install_complete": "2026-10-16"}}), as_of="2026-09-01")
    jam20 = {"project": {"total_project_cost_usd": "100000", "measures": [M("m", "custom_electric", "100000", "100000", kw="20")]}}
    B("B107-jamaica-ready-on-2027-05-01", "Jamaica: application 2026-11-01, install and completion both 2027-05-01, run 2027-06-01 -> NWS ready in time, bonus TRUE", nws,
      merge(jam20, {"events": {"coned_application_submitted": "2026-11-01", "equipment_install_complete": "2027-05-01", "coned_completion_submitted": "2027-05-01"}}),
      tags=["equality"], as_of="2027-06-01")
    B("B108-jamaica-install-2027-05-02-undated-completion", "Jamaica: application 2026-11-01, install 2027-05-02, completion undated, run 2027-03-01 -> NWS ready-by already missed (FALSE)", nws,
      merge(jam20, {"events": {"coned_application_submitted": "2026-11-01", "equipment_install_complete": "2027-05-02"}}), as_of="2027-03-01")
    B("B109-jamaica-completion-2027-05-02", "Jamaica: application 2026-11-01, completion 2027-05-02, run 2027-06-01 -> NWS ready-by missed, no bonus", nws,
      merge(jam20, {"events": {"coned_application_submitted": "2026-11-01", "coned_completion_submitted": "2027-05-02"}}), as_of="2027-06-01")
    deadg = M("deadg", "custom_gas", "1000", "20000")
    deadg["replaces"] = "failed"
    B("B110-gas-measure-replaces-failed-equipment", "A gas measure replacing failed equipment (not gut renovation) beside a paid electric one -> gas pays $0 (D12)", None,
      {"project": {"total_project_cost_usd": "120000", "measures": [M("e", "custom_electric", "100000", "100000"), deadg]}})
    deadr = M("deadr", "refrig_case_replace", "10000", "20000", kw="5")
    deadr["replaces"] = "failed"
    deadc = M("deadc", "custom_electric", "100000", "100000", kw="10")
    deadc["replaces"] = "failed"
    B("B111-jamaica-failed-nws-measures", "Jamaica: custom 14.5 kW replacing operational equipment + custom 10 kW and a prescriptive 5 kW measure on failed equipment -> 14.5 kW < 15, no custom bonus, failed prescriptive gets none", nws,
      {"project": {"total_project_cost_usd": "500000", "measures": [M("c", "custom_electric", "100000", "100000", kw="14.5"), deadc, deadr]}})
    B("B112-ll84-2029-run-2030", "LL84 report year 2029 (last year of the first period), run 2030-03-01 -> 2024-2029 limits and penalty apply", merge(oil, {"ll84": {"report_year": 2029}}),
      tags=["equality"], as_of="2030-03-01")
    B("B113-ll84-2034-run-2035", "LL84 report year 2034, run 2035-03-01 -> 2030-2034 limits and penalty apply", merge(oil, {"ll84": {"report_year": 2034}}),
      tags=["equality"], as_of="2035-03-01")
    B("B114-ll84-2035-run-2036", "LL84 report year 2035, run 2036-03-01 -> past both encoded periods: no limit, no emissions penalty", merge(oil, {"ll84": {"report_year": 2035}}),
      as_of="2036-03-01")
    B("B115-jamaica-nws-cap-binds-no-gas", "Jamaica, gas SC-14 (no gas program), custom 40 kW on a $100k project: NWS bonus $80k capped at project cost less C&I -> $65,000", nws,
      {"coned_account": {"gas_service_class": "SC-14"}, "project": {"total_project_cost_usd": "100000", "measures": [M("m", "custom_electric", "100000", "100000", kw="40")]}})
    # ---- B116+ (2026-12-08, three-way replaces field + strict floor) ----
    unans = M("u", "custom_electric", "50000", "40000")
    unans["replaces"] = None
    B("B116-measure-replaces-unanswered", "One measure's replacement answer missing beside a paid one: C&I PENDING in planning and floor ($0), upside assumes operational", None,
      {"project": {"total_project_cost_usd": "140000", "measures": [M("e", "custom_electric", "100000", "100000"), unans]}})
    addon_bad = M("bas", "bas_electric", "100000", "40000")
    addon_bad["replaces"] = "nothing"
    B("B117-addon-building-not-operational", "Add-on measure (replaces nothing) on a building whose equipment is not fully operational, not gut renovation -> no C&I at all (CE-ELIG-006 FALSE)", None,
      {"building": {"existing_equipment_fully_operational": False, "gut_renovation": False},
       "project": {"total_project_cost_usd": "40000", "measures": [addon_bad]}})
    B("B118-floor-undated-coned-application", "Run 2026-03-01, completion dated 2026-09-30, application undated: planning counts C&I (still time to apply), the strict floor does not", None,
      merge(one, {"events": {"coned_completion_submitted": "2026-09-30"}}))
    B("B119-floor-nws-base-pending", "Jamaica, completion 2026-11-15 (C&I rate not guaranteed, PENDING): planning keeps the NWS bonus on its own clock (D8), the floor needs C&I TRUE", nws,
      {"project": {"total_project_cost_usd": "500000", "measures": [M("c", "custom_electric", "100000", "100000", kw="20")]},
       "events": {"coned_application_submitted": "2026-05-01", "coned_completion_submitted": "2026-11-15"}}, as_of="2026-12-08")
    B("B120-floor-nws-gas-pending", "Jamaica, electric paid, gas measure but gas service class unknown (PAYG PENDING): planning caps NWS without gas, the floor holds NWS until gas is decided", nws,
      {"coned_account": {"gas_service_class": None}, "events": {"coned_application_submitted": "2026-05-01"},
       "project": {"total_project_cost_usd": "200000", "measures": [M("c", "custom_electric", "100000", "100000", kw="40"), M("g", "custom_gas", "1000", "20000")]}})
    B("B122-floor-nws-cap-waits-for-gas", "Jamaica, application, completion and FATAL sequence dated in time, electric paid, gas class unknown: planning pays NWS capped without gas; the floor pays C&I electric but holds NWS (a gas payout would shrink the cap)", nws,
      {"coned_account": {"gas_service_class": None}, "events": {"coned_application_submitted": "2026-02-15", "coned_completion_submitted": "2026-09-30",
       "coned_piol_signed": "2026-03-01", "coned_pre_inspection_complete": "2026-03-05", "coned_ntp_issued": "2026-03-10",
       "coned_nws_pre_mv_complete": "2026-03-10", "equipment_install_start": "2026-03-15"},
       "project": {"total_project_cost_usd": "100000", "measures": [M("c", "custom_electric", "100000", "80000", kw="40"), M("g", "custom_gas", "1000", "20000")]}})
    B("B121-floor-ft-undated-application", "FlexTech study, application undated, run 2026-03-01: planning counts the cost-share, the floor waits for a dated application", None, study)
    seq = {"coned_application_submitted": "2026-02-15", "coned_piol_signed": "2026-03-01", "coned_pre_inspection_complete": "2026-03-05",
           "equipment_install_start": "2026-03-15", "coned_completion_submitted": "2026-09-30"}
    B("B123-floor-held-ntp-not-recorded", "Application, PIOL, pre-inspection and install dated, Notice to Proceed not recorded: planning pays C&I, the strict floor holds it (an NTP dated after install would void it)", None,
      merge(one, {"events": seq}))
    B("B124-floor-held-ft-work-start-unknown", "FlexTech application dated, study start not recorded: planning counts the cost-share, the floor holds it (work before the application voids it)", None,
      merge(study, {"events": {"flextech_application_complete": "2026-02-20"}}))
    B("B125-floor-ft-sequence-recorded", "FlexTech application dated, study started after it: the floor counts the cost-share", None,
      merge(study, {"events": {"flextech_application_complete": "2026-02-20", "flextech_study_work_start": "2026-03-01"}}))
    B("B126-floor-sequence-recorded-application-undated", "ConEd FATAL sequence recorded and completion dated in time, application undated, run 2026-03-01: planning pays C&I (still time to apply), the floor's CE-WIN-001 reads only a dated application (mutation r7: the undated-application floor assumption was otherwise masked by the edge hold)", None,
      merge(one, {"events": {k: v for k, v in seq.items() if k != "coned_application_submitted"} | {"coned_ntp_issued": "2026-03-10"}}))
    # mutation r7 survivors on the mode assumptions (2026-12-08)
    fseq = {"coned_application_submitted": "2026-02-15", "coned_piol_signed": "2026-03-01", "coned_pre_inspection_complete": "2026-03-05",
            "coned_ntp_issued": "2026-03-10", "coned_nws_pre_mv_complete": "2026-03-10", "equipment_install_start": "2026-03-15"}
    ugas = M("g", "custom_gas", "1000", "20000")
    ugas["replaces"] = None
    B("B127-unanswered-gas-measure", "Paid electric measure beside a gas measure whose replacement answer is missing: gas PENDING in planning and floor, upside assumes operational and pays it", None,
      {"project": {"total_project_cost_usd": "120000", "measures": [M("e", "custom_electric", "100000", "100000"), ugas]}})
    unws = M("c", "custom_electric", "100000", "100000", kw="40")
    unws["replaces"] = None
    B("B128-jamaica-unanswered-nws-measure", "Jamaica, gas SC-14, the custom NWS measure's replacement answer missing: no C&I or NWS in planning, upside pays both on the operational assumption", nws,
      {"coned_account": {"gas_service_class": "SC-14"}, "project": {"total_project_cost_usd": "100000", "measures": [unws]}})
    B("B129-floor-nws-cost-cap-binds", "Jamaica, gas SC-14, sequence recorded: C&I capped at 50% of eligible cost ($20,000) and the NWS bonus capped at project cost less C&I ($30,000); pins the floor's cap terms", nws,
      {"coned_account": {"gas_service_class": "SC-14"}, "events": dict(fseq, coned_completion_submitted="2026-09-30"),
       "project": {"total_project_cost_usd": "50000", "measures": [M("c", "custom_electric", "100000", "40000", kw="40")]}})
    def Mr(id_, rate, q, c, rep, kw=None):
        m = M(id_, rate, q, c, kw=kw) if kw else M(id_, rate, q, c)
        m["replaces"] = rep
        return m
    op = {"existing_equipment_fully_operational": True, "gut_renovation": False}
    B("B130-gas-addon-operational-building", "Gas add-on measure (replaces nothing) on a fully operational building: falls back to the building answer and pays", None,
      {"building": op, "project": {"total_project_cost_usd": "120000", "measures": [M("e", "custom_electric", "100000", "100000"), Mr("g", "custom_gas", "1000", "20000", "nothing")]}})
    B("B131-gas-failed-operational-building", "Gas measure on failed equipment, building otherwise fully operational, no gut renovation: the gas measure is excluded, electric pays", None,
      {"building": op, "project": {"total_project_cost_usd": "120000", "measures": [M("e", "custom_electric", "100000", "100000"), Mr("g", "custom_gas", "1000", "20000", "failed")]}})
    B("B132-jamaica-nws-addon-operational-building", "Jamaica, gas SC-14, custom NWS measure that replaces nothing on a fully operational building: C&I and the NWS bonus both pay", nws,
      {"building": op, "coned_account": {"gas_service_class": "SC-14"}, "project": {"total_project_cost_usd": "200000", "measures": [Mr("c", "custom_electric", "100000", "100000", "nothing", kw="40")]}})
    B("B133-jamaica-nws-failed-beside-operational", "Jamaica, gas SC-14, building fully operational: one paid NWS measure and one on failed equipment; the failed one adds neither C&I nor bonus kW", nws,
      {"building": op, "coned_account": {"gas_service_class": "SC-14"}, "project": {"total_project_cost_usd": "300000", "measures": [
          M("c", "custom_electric", "100000", "100000", kw="20"), Mr("f", "custom_electric", "100000", "100000", "failed", kw="30")]}})
    # floor twins (2026-12-08): the synthetic owner never dates its applications, so its planning stack counts "you can
    # still apply" and its strict floor is $0. Each twin dates both applications, so the floor arithmetic is pinned.
    twins = ["B14", "B15", "B16", "B17", "B18", "B66", "B67", "B69", "B70", "B81", "B82", "B84", "B85", "B86", "B87",
             "B88", "B110", "B111", "B115", "B116", "B119"]
    for v in [v for v in list(out) if v["id"].split("-")[0] in twins]:
        bs = copy.deepcopy(v["building_state"])
        ev = dict(bs["private"].get("events") or {})
        ev.setdefault("coned_application_submitted", "2026-02-15")
        ev.setdefault("flextech_application_complete", "2026-02-20")
        # strict floor: every FATAL edge must be discharged (both dates recorded, order kept) or the rule is held
        for k, d in (("coned_piol_signed", "2026-03-01"), ("coned_pre_inspection_complete", "2026-03-05"),
                     ("coned_ntp_issued", "2026-03-10"), ("coned_nws_pre_mv_complete", "2026-03-10"),
                     ("equipment_install_start", "2026-03-15"), ("flextech_study_work_start", "2026-03-01")):
            ev.setdefault(k, d)
        bs["private"]["events"] = ev
        out.append(vec("F" + v["id"][1:], "floor_twin", v["description"] + " [floor twin: applications dated, FATAL sequence recorded]",
                       bs["as_of"], bs["public"], bs["private"], tags=["floor"]))
    # window boundaries: one lot where every program is live, run on the day before / of each effective_window start
    # and the day of / after each end (mutation r2: 114 of 148 survivors were window +-1d mutants)
    wpub = merge(merge({"cbl": {"on_ll97_cbl": True, "compliance_pathways": [0], "bins": ["3999999"], "dof_gsf": "40000", "dof_building_count": 1}}, l84), nws)
    wpriv = merge(merge(study, {"project": {"requires_dob_permit": True}}),
                  {"project": {"total_project_cost_usd": "100000", "measures": [M("m", "custom_electric", "100000", "100000", kw="20")]}})
    for n, d in enumerate(["2023-12-31", "2024-01-01", "2025-04-30", "2025-05-01", "2025-12-31", "2026-01-01", "2026-02-28",
                           "2026-12-31", "2027-01-01", "2027-05-01", "2027-05-02", "2029-03-01", "2029-03-02", "2029-12-31",
                           "2030-01-01", "2030-12-31", "2031-01-01", "2034-12-31", "2035-01-01"]):
        B(f"W{n + 1:02d}-asof-{d}", f"Window boundary: every program live, run on {d}", wpub, wpriv, tags=["window"], as_of=d)
    return {"schema_version": "0.1", "generated_by": "tools/build_vectors.py", "oracle": "tools/derive_expected.py",
            "comparison": "rules/edges: exact string; outputs/payouts/totals: Decimal equality (exact, no rounding); null = UNKNOWN",
            "vectors": out}


if __name__ == "__main__":
    doc = build()
    p = H / "test_vectors" / "golden_bbls.json"
    p.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    print(len(doc["vectors"]), "vectors ->", p)
