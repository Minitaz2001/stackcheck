"""Apply the v0.4 staging edits to a SCRATCH copy of handoff/v0.3 (never to v0.3 itself).

    python -I build/v04_staging/apply.py OUT_DIR       # writes OUT_DIR as a v0.3 copy with the staged edits

Edits (spec: build/audit/V04_STAGING_SPEC.md):
  S1  A6  CE-PAYE-001 pays nothing for hvac_fuel_switch measures in an NWS area (manual p20 §2.2.2 item 4). NWS area =
          the workbook's List_NWSTerritory (BQDM, Jamaica, Newtown), read from three zone leaves.
  S2      schema: public.zones.coned_bqdm_network, public.zones.coned_newtown_network (tri), answerable offline by
          stackcheck.geo.NWS (ConEd CE_NWS_Networks_Prod, sha256-pinned).
  S3  floor_assumptions for the four entries whose applied reading paid more than the alternative in FLOOR:
          A-MF-RATE-YEAR (MF-PAYC-001, MF-PAYE-001),
          A-MF-MFEEPE-COLUMN (MF-PAYM-001), A-MF-HTE-PROXY (MF-PAYC-001); planning and upside are unchanged.
          New leaves the strict floor asks for: private.multifamily.existing_air_source_heat_pumps (tri),
          private.multifamily.conditioned_area_sf (decimal).
  S5      A-MF-CAP-BASE retired by MF manual v1.1 p6 (under Table 1): project cost = sum of approved measure costs.
          MF-PAYC-001 caps on sum_over(measures, cost_usd) in every mode (was total_project_cost_usd); S3a and the
          PAYC cap-base floor assumption are dropped. The sentence sits over Table 1's electrification column too, so
          MF-PAYE-001 / MF-PAYM-001 cap on the approved cost of the electrification application's measures. No mf_*
          rate record carries a heat pump, so that figure gets its own leaf: private.multifamily.electrification_cost_usd
          (schema, S5). Until it is stated both lines are PENDING in every mode.
  S4      MF-PAYC-001 requires applying_program == 'AMEEP'. v0.3 pays the AMEEP comprehensive tiers to a building filed
          under market-rate MFEEP (only MF-ELIG-002 is checked), contradicting MF-TRAP-001's own title ("filed under
          market-rate MFEEP gives up ... comprehensive pathway") and MF-PAYP-001, which does read the program.
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
V03 = ROOT / "handoff" / "v0.3"
NWS_AREA = ("(public.zones.coned_jamaica_network == true or public.zones.coned_bqdm_network == true "
            "or public.zones.coned_newtown_network == true)")
CAP_BASE_CITE = {"doc_id": "coned_mf_manual_2026", "page": 6, "section": "Table 1: Incentive Caps",
                 "quote": "Project costs are calculated as the sum of approved costs for all measures included in the "
                          "approved project scope, as determined by the applicable Utility in its sole discretion."}
ELECTRIFICATION_COST = "private.multifamily.electrification_cost_usd"


def _measure_cost_cap(r):
    """S5 on an electrification line: its share cap reads the approved cost of the measures in the electrification
    application's scope (heat pumps, distribution, and any measure filed under it), not the whole project."""
    caps = [dict(c) for c in r["caps"]]
    hit = [c for c in caps if "private.project.total_project_cost_usd" in c["expr"]]
    assert len(hit) == 1, r["rule_id"]
    hit[0]["expr"] = hit[0]["expr"].replace("private.project.total_project_cost_usd", ELECTRIFICATION_COST)
    r["caps"] = caps
    r["citation"] = list(r["citation"]) + [CAP_BASE_CITE]


HTE_INLINE = ("(private.multifamily.dwelling_units_in_project >= 25 or public.pluto.res_area >= 25000)")


def _rule(doc, rid):
    return next(r for r in doc["rules"] if r["rule_id"] == rid)


def edit_ci(doc):
    r = _rule(doc, "CE-PAYE-001")
    r["let"] = {"nws_area": NWS_AREA, **r["let"]}  # lets evaluate in order: before raw / cost, which read it
    for k in ("raw", "cost"):
        e = r["let"][k]
        head = "sum_over(private.project.measures, m, "
        assert e.startswith(head) and e.endswith(")"), k
        r["let"][k] = head + "if(m.rate_id == 'hvac_fuel_switch' and nws_area, 0, " + e[len(head):-1] + "))"
    r.setdefault("ambiguity_refs", [])
    r["notes"] = (str(r.get("notes") or "") + " v0.4 (A6): HVAC fuel switching pays nothing in an NWS area (manual p20 "
                  "§2.2.2 item 4; the Fuel Switch workbook's List_NWSTerritory: BQDM, Jamaica, Newtown). An unanswered "
                  "zone leaves a fuel-switch measure PENDING.").strip()
    return doc


def edit_mf(doc):
    # S5 (A-MF-CAP-BASE retired): MF manual v1.1 p6, under Table 1: "Project costs are calculated as the sum of
    # approved costs for all measures included in the approved project scope, as determined by the applicable Utility
    # in its sole discretion." PAYP already caps on its measures' costs (v0.3's reading): only the ambiguity ref goes.
    p = _rule(doc, "MF-PAYP-001")
    p["ambiguity_refs"] = [x for x in p.get("ambiguity_refs", []) if x != "A-MF-CAP-BASE"]
    p["citation"] = list(p["citation"]) + [CAP_BASE_CITE]
    c = _rule(doc, "MF-PAYC-001")
    assert HTE_INLINE.strip("()") in c["let"]["pts"], "pts inline HTE test moved"
    lets = {}
    for k, x in c["let"].items():  # lets evaluate in order: hte_size must precede pts, which reads it
        if k == "pts":
            lets["hte_size"] = HTE_INLINE
            x = x.replace("(" + HTE_INLINE.strip("()") + ")", "hte_size")
        lets[k] = x
    c["let"] = lets
    # S4: the comprehensive pathway is AMEEP's (MF-TRAP-001 title; MF-PAYP-001 reads the program, PAYC did not)
    c["preconditions"] = ["private.multifamily.applying_program == 'AMEEP'"] + list(c["preconditions"])
    c["let"]["cap_base"] = "sum_over(private.multifamily.measures, m, m.cost_usd)"  # S5: manual p6, not the whole project
    c["citation"] = list(c["citation"]) + [CAP_BASE_CITE]
    c["let"]["deadline"] = "true"
    c["preconditions"] = list(c["preconditions"]) + ["deadline"]
    c["caps"][0]["expr"] = "params.cap_share_affordable * cap_base"
    c["floor_assumptions"] = {
        "all_projects_deadline": {
            "replace": "deadline", "with": "if(is_true(outputs.MF-TIME-001.fires), true, null)",
            "basis": "Strict floor (A-MF-RATE-YEAR): the manual's 'All projects' may gate comprehensive projects by the "
                     "2026-10-30 Install Complete date too; the floor waits for it."},
        "hte_conditioned_area": {
            "replace": "hte_size", "with": "private.multifamily.dwelling_units_in_project >= 25 or private.multifamily.conditioned_area_sf >= 25000",
            "basis": "Strict floor (A-MF-HTE-PROXY): PLUTO residential area is not conditioned area; below 25 units the "
                     "floor counts an asterisked measure only on a stated conditioned area."}}
    e = _rule(doc, "MF-PAYE-001")
    _measure_cost_cap(e)
    pre = list(e["preconditions"])
    i = next(k for k, x in enumerate(pre) if "is_true(outputs.MF-TIME-001.fires)" in x)
    e["let"] = dict(e["let"])  # deadline reads only leaves and outputs, so its place among the lets does not matter
    e["let"]["deadline"] = pre[i]
    pre[i] = "deadline"
    e["preconditions"] = pre
    e["floor_assumptions"] = {"all_projects_deadline": {
        "replace": "deadline", "with": "if(is_true(outputs.MF-TIME-001.fires), true, null)",
        "basis": "Strict floor (A-MF-RATE-YEAR): AMEEP-E comprehensive may be under the 2026-10-30 date too."}}
    m = _rule(doc, "MF-PAYM-001")
    _measure_cost_cap(m)
    m["let"] = dict(m["let"])
    m["let"]["column_ok"] = "true"
    m["preconditions"] = list(m["preconditions"]) + ["column_ok"]
    m["floor_assumptions"] = {"literal_column_header": {
        "replace": "column_ok", "with": "private.multifamily.existing_air_source_heat_pumps == true",
        "basis": "Strict floor (A-MF-MFEEPE-COLUMN): the rate column's header names buildings with existing air-source "
                 "heat pumps; the floor counts MFEEP-E only once that is stated."}}
    return doc


def edit_schema(s):
    z = s["properties"]["public"]["properties"]["zones"]["properties"]
    z["coned_bqdm_network"] = {"$ref": "#/$defs/tri", "description": "in a ConEd BQDM NWS network (CE_NWS_Networks_Prod; stackcheck.geo.NWS)"}
    z["coned_newtown_network"] = {"$ref": "#/$defs/tri", "description": "in a ConEd Newtown NWS network (CE_NWS_Networks_Prod; stackcheck.geo.NWS)"}
    mf = s["properties"]["private"]["properties"]["multifamily"]["properties"]
    mf["existing_air_source_heat_pumps"] = {"$ref": "#/$defs/tri", "description": "building already has air-source heat pumps (MFEEP-E column header, A-MF-MFEEPE-COLUMN)"}
    mf["electrification_cost_usd"] = {"$ref": "#/$defs/money", "description": "approved costs of all measures in the "
        "electrification application's scope (heat pumps, distribution, and any measure filed under it); the AMEEP-E / "
        "MFEEP-E share caps read it (MF manual p6, v0.4 staging S5). Part of total_project_cost_usd."}
    mf["conditioned_area_sf"] = {"$ref": "#/$defs/decimal", "description": "conditioned floor area (HTE size test, A-MF-HTE-PROXY)"}
    return s


def build(out: Path) -> Path:
    out = Path(out)
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(V03, out, ignore=shutil.ignore_patterns("__pycache__"))
    for f, fn in (("coned_ci.yaml", edit_ci), ("coned_mf.yaml", edit_mf)):
        p = out / "rules" / f
        p.write_text(yaml.safe_dump(fn(yaml.safe_load(p.read_text(encoding="utf-8"))), sort_keys=False, allow_unicode=True,
                                    width=10_000), encoding="utf-8")
    sp = out / "schema" / "building_state.json"
    sp.write_text(json.dumps(edit_schema(json.loads(sp.read_text(encoding="utf-8"))), indent=2), encoding="utf-8")
    return out


if __name__ == "__main__":
    print(build(Path(sys.argv[1])))
