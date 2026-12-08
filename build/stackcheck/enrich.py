"""P2 bbl_enrichment: a recorded fixture (raw PLUTO, LL84 and CBL rows for one lot) -> building_state.public.

Every judgement call follows a policy in handoff/v0.1/rules/policy.yaml; the policy id is named where it applies.
Output is schema-shaped JSON: decimals and money as normalised strings, ints, booleans, lists, None for UNKNOWN.
Typed conversion (Decimal, date) is the solver's job (rule_dsl §3a "Typed leaves"), not this module's.
"""
from __future__ import annotations

import copy
import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

# LL84 / PLUTO spellings of "no value"
NA = {None, "", "Not Available", "Insufficient access", "Not Applicable"}

# POL-LL84-FUEL: schema field -> LL84 column. Electricity is the kWh column, never the kBtu one.
ENERGY = (
    ("elec_grid_kwh", "electricity_use_grid_purchase_1"),
    ("natural_gas_kbtu", "natural_gas_use_kbtu"),
    ("fuel_oil_2_kbtu", "fuel_oil_2_use_kbtu"),
    ("fuel_oil_4_kbtu", "fuel_oil_4_use_kbtu"),
    ("district_steam_kbtu", "district_steam_use_kbtu"),
)

# "Office (301128.0), Retail Store (1200.0)" -> [(Office, 301128.0), (Retail Store, 1200.0)]
_USE = re.compile(r"\s*([^,(][^(]*?)\s*\(([\d.]+)\)")


def load_fixture(path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _num(x) -> str | None:
    """Decimal string, normalised, no exponent, "0" for zero; None for NA or unparseable."""
    if x in NA:
        return None
    try:
        d = Decimal(str(x).replace(",", ""))
    except InvalidOperation:
        return None
    if not d.is_finite():
        return None
    return "0" if d == 0 else format(d.normalize(), "f")


def _money(x) -> str | None:
    n = _num(x)
    if n is None:
        return None
    return format(Decimal(n).quantize(Decimal("0.01")).normalize(), "f") if "." in n else n


def _int(x) -> int | None:
    n = _num(x)
    return None if n is None else int(Decimal(n))


def _ll84_one(row: dict):
    """POL-LL84-FUEL: NA reads as "0" when at least one energy field on the row is numeric; else all stay UNKNOWN."""
    vals = {k: _num(row.get(src)) for k, src in ENERGY}
    if any(v is not None for v in vals.values()):
        vals = {k: ("0" if v is None else v) for k, v in vals.items()}
    uses = [{"espm_type": m.group(1).strip(), "gfa_sf": _num(m.group(2))}
            for m in _USE.finditer(row.get("list_of_all_property_use") or "")]
    return vals, (uses or None)


def _close(a, b) -> bool:
    """Equal within 1% (relative, floor 1): used to call duplicate LL84 rows consistent."""
    if a is None or b is None:
        return a == b
    a, b = Decimal(a), Decimal(b)
    return abs(a - b) <= Decimal("0.01") * max(abs(a), abs(b), Decimal(1))


def _ll84_select(rows: list) -> dict:
    """POL-LL84-ROW: latest report year; one row = SINGLE; several rows agreeing within 1% on GFA and every energy
    field = MULTIPLE_CONSISTENT (first row used); otherwise MULTIPLE_CONFLICT with every emissions input UNKNOWN."""
    out = {"report_year": None, "calendar_year": None, "selection_status": "NONE", "primary_property_type": None,
           "property_uses": None, "property_gfa_sf": None, **{k: None for k, _ in ENERGY}, "annual_max_demand_kw": None}
    if not rows:
        return out
    year = max(int(r["report_year"]) for r in rows)
    latest = [r for r in rows if int(r["report_year"]) == year]
    out["report_year"] = year
    if len(latest) == 1:
        status = "SINGLE"
    else:
        first = _ll84_one(latest[0])[0]
        gfa0 = _num(latest[0].get("property_gfa_calculated"))
        consistent = all(
            _close(_num(r.get("property_gfa_calculated")), gfa0)
            and all(_close(_ll84_one(r)[0][k], first[k]) for k, _ in ENERGY)
            for r in latest[1:]
        )
        status = "MULTIPLE_CONSISTENT" if consistent else "MULTIPLE_CONFLICT"
    out["selection_status"] = status
    if status == "MULTIPLE_CONFLICT":
        return out
    row = latest[0]
    vals, uses = _ll84_one(row)
    out.update(vals)
    ptype = row.get("primary_property_type")
    out.update({
        "primary_property_type": None if ptype in NA else ptype,
        "property_uses": uses,                                            # POL-LL84-GFA: ESPM per-use GFA as reported
        "property_gfa_sf": _num(row.get("property_gfa_calculated")),
        "annual_max_demand_kw": _num(row.get("annual_maximum_demand_kw")),  # POL-PEAK-HINT reads this downstream
    })
    return out


def enrich(fixture: dict, zones: dict, fixture_rel: str) -> dict:
    src = fixture["sources"]
    pluto = (src["pluto"]["rows"] or [{}])[0]
    cbl_rows = src["cbl26"]["rows"]

    def prov(key):
        return {"doc_id": src[key]["doc_id"], "query": src[key].get("query"),
                "retrieved_at": fixture.get("captured_at"), "fixture": fixture_rel}

    # POL-CBL-ABSENT: not on the list = on_ll97_cbl false (the CBL is operative, A-LL97-CBL-VS-PLUTO)
    on_list = [r for r in cbl_rows if r.get("On LL97 CBL (Y/N)") == "Y"]
    first = cbl_rows[0] if cbl_rows else {}
    return {
        "bbl": fixture["bbl"],
        "address": pluto.get("address"),
        "borough": pluto.get("borough"),
        "zipcode": pluto.get("zipcode"),
        "pluto": {
            "bldgclass": pluto.get("bldgclass"), "landuse": pluto.get("landuse"),
            "gsf_total": _num(pluto.get("bldgarea")), "res_area": _num(pluto.get("resarea")),
            "com_area": _num(pluto.get("comarea")), "office_area": _num(pluto.get("officearea")),
            "retail_area": _num(pluto.get("retailarea")), "num_buildings": _int(pluto.get("numbldgs")),
            "units_res": _int(pluto.get("unitsres")), "assessed_total_usd": _money(pluto.get("assesstot")),
            "exempt_total_usd": _money(pluto.get("exempttot")), "year_built": _int(pluto.get("yearbuilt")),
            "latitude": _num(pluto.get("latitude")), "longitude": _num(pluto.get("longitude")),
            "provenance": prov("pluto"),
        },
        "cbl": {
            "on_ll97_cbl": bool(on_list),
            "compliance_pathways": [int(r["LL97 Compliance Pathway"]) for r in on_list
                                    if _num(r.get("LL97 Compliance Pathway")) is not None],
            "bins": [r["BIN"] for r in cbl_rows],
            "dof_gsf": _num(first.get("DOF BBL Gross Square Footage (GSF)")) if cbl_rows else None,
            "dof_building_count": _int(first.get("DOF BBL Building Count")) if cbl_rows else None,
            "provenance": prov("cbl26"),
        },
        "ll84": {**_ll84_select(src["ll84"]["rows"]), "provenance": prov("ll84")},
        "zones": copy.deepcopy(zones),  # POL-ZONES: hand-set, copied through, never derived here
    }
