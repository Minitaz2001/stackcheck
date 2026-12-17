"""Intake checks on a BuildingState before it is solved (gate D14, 2026-12-08).

The solver evaluates the rules as written on whatever it is given. Some inputs are inconsistent in a way no rule can
see, because two leaves that describe one fact are read by different rules. These checks name them, so the dossier
can refuse to present a number whose bound depends on the inputs agreeing. They never change a rule outcome.

D14: CE-PAY-001 is capped by measure costs and CE-NWS-001 by total project cost. "CE-PAY-001 + CE-NWS-001 <= total
project cost" (T2-NWS, T8-1) holds only when the measure costs fit inside the total project cost; the theorem suite
states that as a named antecedent, and this check is where the antecedent is enforced.

D11 x D14 (post-gate): the outcome deadlines CE-TIME-001 and CE-NWS-004 read a completion date with the install date
as a lower bound. A completion dated before its own install is impossible, and on that pair alone the deadline can flip
TRUE -> FALSE when the install date arrives (T5a). COMPLETION_BEFORE_INSTALL names it.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation


def _dec(x):
    if x is None or isinstance(x, bool):
        return None
    try:
        return Decimal(str(x))
    except InvalidOperation:
        return None


# Manual Table 4 (p16): one row per end use, scored once ("each measure counted once per end use"). Several v0.3 rate
# records are variants of one row; the rules sum points over every listed measure, so listing two variants (or the
# same measure twice) would double-count. Reading of which records share a row: build/audit/INCENTIVE_TIER_CLIFFS.md.
MF_END_USE = {
    "wall": ["mf_wall_cavity"], "window": ["mf_window"],
    "attic_roof": ["mf_attic_gas_none", "mf_attic_prewar_degraded", "mf_attic_oil_none", "mf_roof_spf", "mf_roof_rigid"],
    "boiler_furnace": ["mf_steam_boiler", "mf_furnace"], "chiller": ["mf_pts_chiller"],
    "ventilation": ["mf_pts_ventilation_overhaul"], "dhw_heater": ["mf_storage_wh", "mf_instant_wh"],
    "cooling_tower": ["mf_pts_cooling_tower"], "elevator": ["mf_elevator"], "smart_tre": ["mf_pts_smart_tre"],
    "hrv_erv": ["mf_pts_hrv_erv"], "bms": ["mf_pts_bms", "mf_bas_secondary_steam", "mf_bas_secondary_oil"],
    "ems": ["mf_pts_ems", "mf_ems_10_19", "mf_ems_20_40", "mf_ems_41_99", "mf_ems_100_249", "mf_ems_therm"],
    "hydronic_pumps": ["mf_pts_hydronic_pumps"], "dhw_pumps": ["mf_pts_dhw_pumps"], "air_handlers": ["mf_pts_air_handlers"],
    "vfd": ["mf_vfd_prescriptive", "mf_vfd_custom", "mf_vfd_booster"], "ec_motors": ["mf_ecm"],
    "exhaust_fans": ["mf_pts_exhaust_fans", "mf_exhaust_fan_motor"], "steam_traps": ["mf_pts_steam_traps"],
    "air_sealing": ["mf_air_sealing"], "orifice_plates": ["mf_pts_orifice_plates"], "boiler_burner": ["mf_pts_boiler_burner"],
    "low_flow": ["mf_pts_low_flow"], "master_venting": ["mf_pts_master_venting"], "trv": ["mf_pts_trv"],
    "dhw_controls": ["mf_pts_dhw_controls"], "smart_thermostats": ["mf_adv_thermostat"],
    "equipment_insulation": ["mf_pts_equipment_insulation", "mf_pipe_lt2", "mf_pipe_ge2"],
    "refrigerators": ["mf_pts_refrigerators"],
}
MF_GROUP_OF = {rid: g for g, rids in MF_END_USE.items() for rid in rids}


# Quantities used as nonnegative inputs to eligibility, costs, and emissions. Coordinates
# intentionally stay signed. AMI bands can exceed 100% and do not use the unit-share upper bound.
_UNIT_SHARES = {"commercial_share_of_mixed_use", "scope_share", "rent_roll_share_units_le_80ami"}
_NONNEGATIVE = {
    "quantity", "peak_kw_saved", "rolling12_avg_peak_kw", "annual_max_demand_kw", "num_buildings",
    "units_res", "dof_building_count", "min_units_per_building", "dwelling_units_in_project", "gsf_total",
    "res_area", "com_area", "office_area", "retail_area", "dof_gsf", "gfa_sf", "property_gfa_sf",
    "rentable_sf_total", "rentable_sf_residential", "attic_insulation_sqft", "elec_grid_kwh",
    "dwelling_units", "largest_building_units", "affordable_units", "uap_units", "regulated_units",
    "weighted_ami", "income_bands", "max_income_band", "planned_gsf", "zoned_units_standard", "zoned_units_uap",
}


def _numeric_findings(node, path=""):
    if isinstance(node, list):
        for i, item in enumerate(node):
            yield from _numeric_findings(item, f"{path}[{i}]")
    elif isinstance(node, dict):
        for key, value in node.items():
            field = f"{path}.{key}" if path else key
            if isinstance(value, (list, dict)):
                yield from _numeric_findings(value, field)
            elif key in _UNIT_SHARES or key in _NONNEGATIVE or key.endswith(("_usd", "_kbtu")):
                n = _dec(value)
                if n is not None and (not n.is_finite() or n < 0 or (key in _UNIT_SHARES and n > 1)):
                    bounds = "between 0 and 1" if key in _UNIT_SHARES else "finite and nonnegative"
                    yield {"code": "NUMERIC_INPUT_OUT_OF_RANGE", "severity": "error",
                           "message": f"{field} must be {bounds} (supplied {value}).", "paths": [field]}


def check(building_state: dict) -> list[dict]:
    """Findings, each {"code", "severity", "message", "paths"}. Empty when nothing is inconsistent."""
    out = list(_numeric_findings(building_state))
    pr = ((building_state.get("private") or {}).get("project") or {})
    tpc = _dec(pr.get("total_project_cost_usd"))
    ms = pr.get("measures") or []
    costs = [(i, _dec(m.get("cost_usd"))) for i, m in enumerate(ms) if isinstance(m, dict)]
    known = [(i, c) for i, c in costs if c is not None]
    if tpc is not None and known:
        s = sum((c for _, c in known), Decimal(0))
        if s > tpc:
            out.append({
                "code": "MEASURE_COST_EXCEEDS_PROJECT_COST", "severity": "error",
                "message": (f"Known measure costs sum to {s} but total project cost is {tpc}. The project cost must "
                            "include every measure; ConEd's C&I incentive and NWS bonus are capped by different "
                            "ones of these two figures, so their combined bound does not hold until they agree."),
                "paths": ["private.project.total_project_cost_usd"]
                         + [f"private.project.measures[{i}].cost_usd" for i, _ in known],
            })
    # v0.4 staging (2026-12-10): D14 mirrored onto the multifamily measures. MF-PAYP-001 caps on its measures' costs and
    # MF-PAYC/PAYE/PAYM-001 on total project cost in v0.3 (v0.4 S5 moves all three to measure costs), so the same antecedent is
    # needed: every known measure cost (C&I and multifamily) fits inside the total project cost. Reported only when
    # multifamily costs are part of the excess (the C&I-only case above already names itself).
    mms = ((building_state.get("private") or {}).get("multifamily") or {}).get("measures") or []
    mknown = [(i, _dec(m.get("cost_usd"))) for i, m in enumerate(mms) if isinstance(m, dict)]
    mknown = [(i, c) for i, c in mknown if c is not None]
    if tpc is not None and mknown and not any(f["code"] == "MEASURE_COST_EXCEEDS_PROJECT_COST" for f in out):
        s = sum((c for _, c in known), Decimal(0)) + sum((c for _, c in mknown), Decimal(0))
        if s > tpc:
            out.append({
                "code": "MEASURE_COST_EXCEEDS_PROJECT_COST", "severity": "error",
                "message": (f"Known measure costs (multifamily included) sum to {s} but total project cost is {tpc}. "
                            "The project cost must include every measure; the multifamily measures line is capped on "
                            "its measures' costs and the comprehensive / electrification lines on the project cost, so "
                            "their combined bound does not hold until the two figures agree."),
                "paths": ["private.project.total_project_cost_usd"]
                         + [f"private.project.measures[{i}].cost_usd" for i, _ in known]
                         + [f"private.multifamily.measures[{i}].cost_usd" for i, _ in mknown],
            })
    # v0.4 staging S5: the AMEEP-E / MFEEP-E share caps read the electrification scope's approved cost, which is part
    # of the project, so it cannot exceed the total project cost.
    ec = _dec(((building_state.get("private") or {}).get("multifamily") or {}).get("electrification_cost_usd"))
    if ec is not None and tpc is not None and ec > tpc:
        out.append({
            "code": "ELECTRIFICATION_COST_EXCEEDS_PROJECT_COST", "severity": "error",
            "message": (f"The electrification scope's cost ({ec}) is more than the total project cost ({tpc}). The "
                        "electrification measures are part of the project; the AMEEP-E / MFEEP-E caps read the "
                        "first figure, so they do not hold until the two agree."),
            "paths": ["private.multifamily.electrification_cost_usd", "private.project.total_project_cost_usd"],
        })
    ev = ((building_state.get("private") or {}).get("events") or {})
    comp, inst = ev.get("coned_completion_submitted"), ev.get("equipment_install_complete")
    if isinstance(comp, str) and isinstance(inst, str) and comp < inst:  # ISO dates compare as strings
        out.append({
            "code": "COMPLETION_BEFORE_INSTALL", "severity": "error",
            "message": (f"The ConEd completion is dated {comp}, before the equipment install ({inst}). A completion "
                        "follows its install; the 2026-10-15 guarantee and the NWS ready-by date read the install as a "
                        "lower bound, so their verdicts are not stable until the dates agree."),
            "paths": ["private.events.coned_completion_submitted", "private.events.equipment_install_complete"],
        })
    # v0.3: MF-ELIG-001 reads PLUTO's unit count on a one-building lot and never lets an owner figure override it (that
    # keeps T5a). A legal conversion PLUTO hasn't caught up with would be masked, so the disagreement is surfaced here.
    pl = ((building_state.get("public") or {}).get("pluto") or {})
    mf = ((building_state.get("private") or {}).get("multifamily") or {})
    pu = _dec(pl.get("units_res"))
    if pl.get("num_buildings") == 1 and pu is not None:
        for leaf in ("min_units_per_building", "dwelling_units_in_project"):
            ou = _dec(mf.get(leaf))
            if ou is not None and (ou >= 5) != (pu >= 5):
                out.append({
                    "code": "UNIT_COUNT_CONFLICTS_WITH_PLUTO", "severity": "error",
                    "message": (f"The owner reports {ou} dwelling units ({leaf}) but PLUTO has {pu} on this one-building "
                                "lot, on the other side of the five-unit multifamily line. The engine follows PLUTO; "
                                "confirm the count (a recent conversion, or a PLUTO lag) before relying on the "
                                "multifamily verdicts."),
                    "paths": ["public.pluto.units_res", f"private.multifamily.{leaf}"],
                })
    # v0.4 staging (r9 discrepancy 4c): on a multi-building lot MF-ELIG-001 reads the smallest building's count, and the
    # one-building check above never runs, so dwelling_units_in_project = 0 (or 3) was intake-valid and MF-PAYC-001 /
    # MF-PAYE-001 went TRUE at $0. The program is for 5+ dwelling units (MF manual), so a multifamily filing with fewer
    # in the project is refused here, whatever PLUTO says (MF manual p9: "five (5) or more residential dwelling units in
    # each participating building").
    du = _dec(mf.get("dwelling_units_in_project"))
    files_mf = mf.get("applying_program") is not None or bool(mf.get("measures"))
    if files_mf and du is not None and du < 5 and not any(
            f["code"] == "UNIT_COUNT_CONFLICTS_WITH_PLUTO" and "private.multifamily.dwelling_units_in_project" in f["paths"]
            for f in out):
        out.append({
            "code": "MF_PROJECT_UNDER_FIVE_UNITS", "severity": "error",
            "message": (f"This multifamily filing has {du} dwelling units in the project. The multifamily programs are "
                        "for buildings with five or more units, and the per-unit lines pay on this count, so a figure "
                        "under five makes them pay $0 or nothing at all. Enter the project's unit count."),
            "paths": ["private.multifamily.dwelling_units_in_project"],
        })
    ms = mf.get("measures") or []
    seen: dict[str, list[int]] = {}
    for i, m in enumerate(ms):
        rid = m.get("rate_id") if isinstance(m, dict) else None
        g = MF_GROUP_OF.get(rid) if rid else None
        if g:
            seen.setdefault(g, []).append(i)
    for g, idx in seen.items():
        if len(idx) > 1:
            out.append({
                "code": "MF_MEASURE_SAME_END_USE", "severity": "error",
                "message": (f"{len(idx)} multifamily measures are the same end use ({g}: "
                            + ", ".join(str(ms[i].get('rate_id')) for i in idx) + "). ConEd scores each end use once "
                            "(manual Table 4), but the comprehensive and AMEEP-E points rules add every listed measure, "
                            "so the points and the tier are overstated until the duplicates are merged."),
                "paths": [f"private.multifamily.measures[{i}].rate_id" for i in idx],
            })
    return out
