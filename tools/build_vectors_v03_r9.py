"""Build build/tests/vectors_v03_r9.json: a stress-vector suite for frozen handoff/v0.3, beside (never inside) its
golden_bbls.json. Every expectation is derived by the v0.3 oracle (tools/derive_expected_v03.py), which imports
nothing from the handoff, so a mutant of rules/coned_rates.yaml or rules/coned_mf.yaml that changes a dollar is killed
against an independent transcription, not against the rules' own output.

    python -I tools/build_vectors_v03_r9.py            # writes the suite, prints oracle-vs-solver disagreements

Families (ids):
  R9-CI-<row>          one C&I measure, quantity sized so no cap binds (50% of cost, $1M/account) and the rate
                       executes: every coned_rates row with a usd_per_unit.
  R9-MR-<row>, R9-AFF-<row>
                       a multifamily paid row under MFEEP (usd_mr) and under AMEEP non-comprehensive (usd_aff), beside a
                       carrier measure (mf_elevator) so a row whose rate is $0 still moves the total when mutated below 0.
  R9-PC80-<row>        AMEEP comprehensive with exactly 80 points including the row (points_ameep -1 / ->0 drop it
                       to 75-79: Tier A lost). Non-HTE building for ordinary rows, so points_hte_only 0->1 also kills.
  R9-PCX5-<row>        five copies of a row with points <= 25 at 5 below a tier edge: points_ameep +1 crosses it.
                       A test device: the rules sum points per listed measure; "once per end use" (manual Table 4) is
                       not encoded, which V03_R9_MUTATION.md logs.
  R9-HTE-<row>         an asterisked (hard-to-electrify-only) row in a non-HTE building at 80 - p: the row must not
                       count; points_hte_only 1 -> 0 / 2 makes it count and crosses 80.
  R9-PE50-<row>        AMEEP-E comprehensive with exactly 50 AMEEP-E points including the row.
  R9-K3-*, R9-K4-*, R9-WIN-*
                       param and threshold boundaries (AMEEP-E / MFEEP-E per-DU rates uncapped, Tier A small adder,
                       80/100/130 points, 25 DU / 25,000 sf / 1979 HTE edges, 500 DU, the 50-point AMEEP-E cliff, clock
                       day bands, the 5-unit and 25% eligibility edges, MF-TIME 2026-10-30, LL97 2029/2030 report year,
                       and as_of on the 2026-01-01 window start of the multifamily rules).

A vector the solver and the oracle disagree on is kept and marked "disputed" with the differing keys, so the mutation
run's baseline check passes and the disagreement is logged rather than hidden.
"""
from __future__ import annotations

import copy
import json
import sys
from decimal import Decimal as D
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "build"))
import derive_expected_v03 as oracle  # noqa: E402
import yaml  # noqa: E402

V03 = ROOT / "handoff" / "v0.3"
OUT = ROOT / "build" / "tests" / "vectors_v03_r9.json"
GOLD = {v["id"]: v for v in json.loads((V03 / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))["vectors"]}
RATES = yaml.safe_load((V03 / "rules" / "coned_rates.yaml").read_text(encoding="utf-8"))["rates"]

DATED = dict(mf_ntp_issued="2026-01-15", equipment_install_start="2026-02-01", equipment_install_complete="2026-09-30")
QUICK = dict(mf_ntp_issued="2026-03-01", equipment_install_start="2026-03-10", equipment_install_complete="2026-05-20")
CARRIER = {"rate_id": "mf_elevator", "quantity": "50000", "cost_usd": "1000000"}


def M(rid, q=None, c=None):
    return {"rate_id": rid, "quantity": q, "cost_usd": c}


def pts(rid, field):
    return int(D(str(RATES[rid].get(field) or 0)))


def from_gold(gid, vid, desc, mf=None, events=None, cost="__keep__", as_of=None, pluto=None, extra=None, tags=()):
    src = GOLD[gid]
    v = {"id": vid, "kind": "r9_stress", "description": desc, "fixture": None, "zone_evidence": None,
         "tags": ["r9", *tags], "provenance": f"synthetic (r9 stress, from {gid})",
         "building_state": copy.deepcopy(src["building_state"])}
    bs = v["building_state"]
    if as_of:
        bs["as_of"] = as_of
    if mf:
        bs["private"]["multifamily"].update(copy.deepcopy(mf))
    if events is not None:
        bs["private"]["events"] = dict(events)
    if cost != "__keep__":
        bs["private"]["project"]["total_project_cost_usd"] = cost
    if pluto:
        bs["public"]["pluto"].update(pluto)
    if extra:
        extra(bs)
    return v


# ---------------------------------------------------------------------------------------------------------------------
# padding: distinct non-asterisked rows whose points sum to a target (subset-sum over a fixed pool, deterministic)
# ---------------------------------------------------------------------------------------------------------------------

def pad(target: int, field: str, exclude: set) -> list[str] | None:
    """Distinct non-asterisked rows, one per Table 4 end use and none sharing an end use with `exclude`, whose points
    sum to target (so intake's MF_MEASURE_SAME_END_USE stays quiet on every non-repetition vector)."""
    from stackcheck.intake import MF_GROUP_OF
    bad_groups = {MF_GROUP_OF.get(r) for r in exclude} - {None}
    pool = sorted((r for r, x in RATES.items() if x.get("commodity") in ("mf", "mf_points") and r not in exclude
                   and MF_GROUP_OF.get(r) not in bad_groups and pts(r, "points_hte_only") == 0 and pts(r, field) > 0),
                  key=lambda r: (-pts(r, field), r))
    best = {0: ([], frozenset())}
    for r in pool:
        p, g = pts(r, field), MF_GROUP_OF.get(r)
        for s, (used, gs) in sorted(best.items(), reverse=True):
            if s + p <= target and s + p not in best and g not in gs:
                best[s + p] = (used + [r], gs | {g})
    return best[target][0] if target in best else None


def ci_rows():
    return [r for r, x in RATES.items() if "usd_per_unit" in x]


def mf_rows():
    return [r for r, x in RATES.items() if x.get("commodity") in ("mf", "mf_points")]


def build():
    V = []
    # --- C&I rows ------------------------------------------------------------------------------------------------
    ci_t = GOLD["O1-295madison-stack"]
    tm = ci_t["building_state"]["private"]["project"]["measures"][0]
    for r in ci_rows():
        rate = D(RATES[r]["usd_per_unit"])
        q = (D(40000) / rate).to_integral_value()
        cost = str((rate * q * 4).quantize(D(1)))

        def ex(bs, r=r, q=q, cost=cost):
            m = dict(tm, measure_id="m1", rate_id=r, quantity=str(q), cost_usd=cost)
            bs["private"]["project"].update(measures=[m], total_project_cost_usd=cost, planned_capex_usd=cost)
        V.append(from_gold("O1-295madison-stack", f"R9-CI-{r}", f"C&I single measure {r}: {q} {RATES[r]['unit']} at "
                           f"{rate}, cost {cost} (no cap binds)", extra=ex, tags=("rate", "ci")))
    # --- multifamily paid rows, both columns -----------------------------------------------------------------------
    for r in mf_rows():
        x = RATES[r]
        if x["commodity"] == "mf":
            q = "1" if x["unit"] in ("project",) else "100"
            carrier = dict(CARRIER) if r != "mf_elevator" else {"rate_id": "mf_window", "quantity": "100", "cost_usd": "1000000"}
            ms = [M(r, q, "1000000"), carrier]
            V.append(from_gold("MF-P14", f"R9-MR-{r}", f"MFEEP (usd_mr) {r} x {q} + carrier, uncapped",
                               mf=dict(measures=ms), events=QUICK, tags=("rate", "mf", "mr")))
            V.append(from_gold("MF-P15", f"R9-AFF-{r}", f"AMEEP non-comprehensive (usd_aff) {r} x {q} + carrier, uncapped",
                               mf=dict(measures=ms), events=QUICK, tags=("rate", "mf", "aff")))
        pa, pe, hte = pts(r, "points_ameep"), pts(r, "points_ameepe"), pts(r, "points_hte_only")
        comp = dict(heating_fuel="gas", applying_program="AMEEP", ameep_pathway="comprehensive", dwelling_units_in_project=40)
        if x["commodity"] in ("mf", "mf_points"):
            rest = pad(80 - pa, "points_ameep", {r})
            if rest is not None:
                hte_b = dict(steam_distribution=True) if hte else dict(steam_distribution=False)
                V.append(from_gold("MF-P19", f"R9-PC80-{r}", f"AMEEP comprehensive at exactly 80 points incl. {r} ({pa})"
                                   f"{', HTE building' if hte else ', not HTE'}",
                                   mf=dict(comp, measures=[M(r)] + [M(p) for p in rest], **hte_b), events=DATED,
                                   pluto={"year_built": 1925} if hte else {"year_built": 1990}, tags=("points", "mf")))
            edge = next((b for b in (80, 100, 130) if 5 * pa <= b - 5), None)
            if edge and not hte and pa > 0:
                rest = pad(edge - 5 - 5 * pa, "points_ameep", {r})
                if rest is not None:
                    V.append(from_gold("MF-P19", f"R9-PCX5-{r}", f"five {r} ({pa} each) at {edge - 5} points, 5 below the "
                                       f"{edge} edge (repetition device)",
                                       mf=dict(comp, steam_distribution=False, measures=[M(r)] * 5 + [M(p) for p in rest]),
                                       events=DATED, pluto={"year_built": 1990}, tags=("points", "mf", "repetition")))
            if hte and pa > 0:
                rest = pad(80 - pa, "points_ameep", {r})
                if rest is not None:
                    V.append(from_gold("MF-P19", f"R9-HTE-{r}", f"asterisked {r} in a non-HTE building (no steam): "
                                       f"{80 - pa} points without it, must not count",
                                       mf=dict(comp, steam_distribution=False, measures=[M(r)] + [M(p) for p in rest]),
                                       events=DATED, pluto={"year_built": 1925}, tags=("points", "mf", "hte")))
        if pa == 0 and not hte:  # +1 on a 0-point row: five copies at 75 (repetition device)
            rest = pad(75, "points_ameep", {r})
            if rest is not None:
                V.append(from_gold("MF-P19", f"R9-PCX5-{r}", f"five {r} (0 points each) at 75 points (repetition device)",
                                   mf=dict(comp, steam_distribution=False, measures=[M(r)] * 5 + [M(p) for p in rest]),
                                   events=DATED, pluto={"year_built": 1990}, tags=("points", "mf", "repetition")))
        if pe == 0:  # AMEEP-E +1 on a 0-point row: five copies at 45 (repetition device)
            rest = pad(45, "points_ameepe", {r})
            if rest is not None:
                V.append(from_gold("MF-P02", f"R9-PEX5-{r}", f"five {r} (0 AMEEP-E points each) at 45 (repetition device)",
                                   mf=dict(measures=[M(r)] * 5 + [M(p) for p in rest]), tags=("points", "mf", "ameepe", "repetition")))
        if x["commodity"] in ("mf", "mf_points"):
            rest = pad(50 - pe, "points_ameepe", {r})
            if rest is not None:
                V.append(from_gold("MF-P02", f"R9-PE50-{r}", f"AMEEP-E comprehensive at exactly 50 AMEEP-E points incl. {r} ({pe})",
                                   mf=dict(measures=[M(r)] + [M(p) for p in rest]), tags=("points", "mf", "ameepe")))
    V += boundaries()
    # repetition-device vectors last: a mutant whose first killer is one of them is killed by no intake-valid vector
    return [v for v in V if "repetition" not in v["tags"]] + [v for v in V if "repetition" in v["tags"]]


def boundaries():
    V = []
    W = lambda pts_rows: [M(p) for p in pts_rows]  # noqa: E731
    comp = dict(heating_fuel="gas", applying_program="AMEEP", ameep_pathway="comprehensive", steam_distribution=False)
    # K3: AMEEP-E per-DU rates on every scope, uncapped (cost 5M, 20 DU keeps every figure under $1M)
    for scope in ("space_heat", "dhw", "both"):
        V.append(from_gold("MF-P01", f"R9-K3-ameepe-{scope}-noncomp", f"AMEEP-E non-comprehensive {scope}, 20 DU, uncapped",
                           mf=dict(electrification_scope=scope, dwelling_units_in_project=20), cost="5000000", tags=("k3",)))
        V.append(from_gold("MF-P02", f"R9-K3-ameepe-{scope}-comp", f"AMEEP-E comprehensive {scope}, 20 DU, uncapped",
                           mf=dict(electrification_scope=scope, dwelling_units_in_project=20), cost="5000000", tags=("k3",)))
        V.append(from_gold("MF-P12", f"R9-K3-mfeepe-{scope}", f"MFEEP-E prescriptive {scope}, 60 DU, uncapped (cost 5M)",
                           mf=dict(electrification_scope=scope), cost="5000000", tags=("k3",)))
    # K3: comprehensive tiers with and without the 5-25 DU adder; K4: 80/100/130 edges and 5 below each
    tiers = {80: ["mf_window", "mf_wall_cavity"], 100: ["mf_window", "mf_wall_cavity", "mf_elevator"],
             130: ["mf_window", "mf_wall_cavity", "mf_attic_gas_none", "mf_elevator", "mf_air_sealing"],
             75: ["mf_window", "mf_roof_rigid", "mf_pipe_lt2"][:0] or ["mf_window", "mf_attic_gas_none", "mf_ecm"][:0]}
    tiers = {}
    for t in (75, 80, 95, 100, 125, 130):
        rows = pad(t, "points_ameep", set())
        assert rows, t
        tiers[t] = rows
    for t, rows in tiers.items():
        for du in (20, 25, 26, 40):
            V.append(from_gold("MF-P19", f"R9-K4-pc{t}-du{du}", f"AMEEP comprehensive {t} points, {du} DU",
                               mf=dict(comp, dwelling_units_in_project=du, measures=W(rows)), cost="5000000",
                               pluto={"year_built": 1990, "units_res": max(du, 5)}, tags=("k4", "k3")))
    for du in (500, 501):
        V.append(from_gold("MF-P19", f"R9-K4-pc-du{du}", f"AMEEP comprehensive 80 points, {du} DU (case-by-case edge)",
                           mf=dict(comp, dwelling_units_in_project=du, measures=W(tiers[80])), cost="50000000",
                           pluto={"units_res": du, "year_built": 1990}, tags=("k4",)))
    # K4: HTE proxy edges: steam boiler (asterisked, 30 points) on 50 other points; counts only if HTE
    base50 = pad(50, "points_ameep", set())
    for yb in (1978, 1979):
        for du, ra in ((25, 1000), (24, 25000), (24, 24999)):
            V.append(from_gold("MF-P19", f"R9-K4-hte-yb{yb}-du{du}-ra{ra}", f"HTE edge: built {yb}, {du} DU, res_area {ra}, "
                               "steam; boiler counts only if HTE (80 vs 50 points)",
                               mf=dict(comp, steam_distribution=True, dwelling_units_in_project=du,
                                       measures=[M("mf_steam_boiler")] + W(base50)), cost="5000000",
                               pluto={"year_built": yb, "units_res": max(du, 5), "res_area": ra}, tags=("k4", "hte")))
    # K4: AMEEP-E 50-point cliff (and 45 below it)
    for t in (45, 50):
        rows = pad(t, "points_ameepe", set())
        V.append(from_gold("MF-P02", f"R9-K4-pe{t}", f"AMEEP-E comprehensive with {t} AMEEP-E points",
                           mf=dict(measures=W(rows)), tags=("k4",)))
    # K4: clock day bands. CLK-001 (3 / 6 months), CLK-002 (718 days, 2030-12-31), CLK-003 (12 / 24 months)
    from datetime import date, timedelta

    def ev(ntp, d):
        n = date.fromisoformat(ntp)
        return dict(mf_ntp_issued=ntp, equipment_install_start=(n + timedelta(days=5)).isoformat(),
                    equipment_install_complete=(n + timedelta(days=d)).isoformat())
    for months, appr in ((3, "prescriptive"), (6, "custom")):
        for d in (30 * months - 2, 30 * months - 1, 31 * months, 31 * months + 1):
            V.append(from_gold("MF-P14", f"R9-K4-clk1-{appr}-d{d}", f"MFEEP {appr} clock, {d} days NTP to completion",
                               mf=dict(ee_approach=appr), events=ev("2026-01-02", d), as_of="2026-12-01", tags=("k4", "clock")))
    for d in (718, 719):
        V.append(from_gold("MF-P19", f"R9-K4-clk2-d{d}", f"AMEEP comprehensive clock, {d} days",
                           events=ev("2026-01-15", d), as_of="2028-06-01", tags=("k4", "clock")))
    for comp_end in ("2030-12-31", "2031-01-01"):
        V.append(from_gold("MF-P19", f"R9-K4-clk2-end{comp_end}", f"AMEEP comprehensive completed {comp_end}",
                           events=dict(mf_ntp_issued="2029-06-01", equipment_install_start="2029-06-10",
                                       equipment_install_complete=comp_end), as_of="2031-02-01", tags=("k4", "clock")))
    for months, appr in ((12, "prescriptive"), (24, "custom")):
        for d in (30 * months - 2, 30 * months - 1, 31 * months, 31 * months + 1):
            V.append(from_gold("MF-P02", f"R9-K4-clk3-{appr}-d{d}", f"AMEEP-E {appr} BE clock, {d} days",
                               mf=dict(be_approach=appr), events=ev("2026-01-02", d), as_of="2028-06-01", tags=("k4", "clock")))
    # K4: MF-TIME-001 2026-10-30 completion deadline
    for end in ("2026-10-30", "2026-10-31"):
        V.append(from_gold("MF-P14", f"R9-K4-time-{end}", f"MFEEP prescriptive completed {end}",
                           events=dict(mf_ntp_issued="2026-08-10", equipment_install_start="2026-08-12", equipment_install_complete=end),
                           as_of="2026-12-01", tags=("k4",)))
    # K4: MF-ELIG-001 5-unit edge (one building: PLUTO; two buildings: owner's smallest building)
    for u in (4, 5):
        V.append(from_gold("MF-P14", f"R9-K4-elig-units{u}", f"one building, {u} units", mf=dict(dwelling_units_in_project=u),
                           pluto={"units_res": u, "num_buildings": 1}, tags=("k4",)))
        V.append(from_gold("MF-P14", f"R9-K4-elig-minbldg{u}", f"two buildings, smallest has {u} units",
                           mf=dict(min_units_per_building=u, dwelling_units_in_project=u * 2),
                           pluto={"units_res": max(u * 2, 10), "num_buildings": 2}, tags=("k4",)))
    # K4: MF-ELIG-002 rent-roll 25% edge
    for s in ("0.24", "0.25"):
        V.append(from_gold("MF-P15", f"R9-K4-rentroll-{s}", f"AMEEP non-comprehensive on a rent roll at {s}",
                           mf=dict(rent_roll_share_units_le_80ami=s), tags=("k4",)))
    # K4: MFEEP-E 5..100 DU
    for du in (4, 5, 100, 101):
        V.append(from_gold("MF-P12", f"R9-K4-mfeepe-du{du}", f"MFEEP-E prescriptive, {du} DU", mf=dict(dwelling_units_in_project=du),
                           cost="5000000", pluto={"units_res": du}, tags=("k4",)))
    # window starts: every multifamily rule starts 2026-01-01; as_of on either side with all events before it
    pre = dict(mf_ntp_issued="2025-09-01", equipment_install_start="2025-09-05", equipment_install_complete="2025-11-20")
    for a in ("2025-12-31", "2026-01-01"):
        for gid in ("MF-P14", "MF-P15", "MF-P19", "MF-P02", "MF-P12"):
            V.append(from_gold(gid, f"R9-WIN-{gid}-{a}", f"{gid} scope evaluated on {a} (window start 2026-01-01)",
                               events=pre, as_of=a, tags=("window",)))
    # PAYP edge shapes: one paid measure (n_paid > 0 vs > 1), points rows only (n_paid / raw / cost count only 'mf'),
    # a $0-rate row alone (max(0, raw)), a points row beside paid rows, and a binding cap with a points row present
    V.append(from_gold("MF-P14", "R9-PAYP-single", "MFEEP, one paid measure", mf=dict(measures=[M("mf_elevator", "50000", "1000000")]),
                       events=QUICK, tags=("payp",)))
    V.append(from_gold("MF-P14", "R9-PAYP-points-only", "MFEEP, points-only rows listed: nothing to pay",
                       mf=dict(measures=[M("mf_pts_chiller", "1", "1000"), M("mf_pts_bms", "1", "1000")]), events=QUICK, tags=("payp",)))
    V.append(from_gold("MF-P14", "R9-PAYP-zero-rate", "MFEEP, a $0 market-rate row alone (pays $0, TRUE)",
                       mf=dict(measures=[M("mf_attic_prewar_degraded", "100", "1000000")]), events=QUICK, tags=("payp",)))
    V.append(from_gold("MF-P14", "R9-PAYP-with-points-row", "MFEEP, paid rows plus a points row (quantity and cost given)",
                       mf=dict(measures=[M("mf_window", "100", "1000000"), dict(CARRIER), M("mf_pts_chiller", "7", "1000")]),
                       events=QUICK, tags=("payp",)))
    V.append(from_gold("MF-P14", "R9-PAYP-cap-binds-points-row", "MFEEP, 70% cap binds, a points row's cost must not enter it",
                       mf=dict(measures=[M("mf_window", "100", "10000"), M("mf_pts_chiller", "1", "5000")]), events=QUICK, tags=("payp",)))
    # deadline (MF-TIME-001) on AMEEP-E non-comprehensive and MFEEP-E: completed after 2026-10-30, inside the BE clock
    late = dict(mf_ntp_issued="2026-06-01", equipment_install_start="2026-06-10", equipment_install_complete="2026-11-20")
    V.append(from_gold("MF-P01", "R9-TIME-ameepe-noncomp-late", "AMEEP-E non-comprehensive completed 2026-11-20: PENDING",
                       events=late, as_of="2026-12-01", tags=("k4", "time")))
    V.append(from_gold("MF-P12", "R9-TIME-mfeepe-late", "MFEEP-E completed 2026-11-20: PENDING", events=late,
                       as_of="2026-12-01", cost="5000000", tags=("k4", "time")))
    # AMEEP-E comprehensive with attic installed: the attic $/sf is a non-comprehensive payment (comp branch pays 0)
    V.append(from_gold("MF-P02", "R9-PAYE-comp-attic", "AMEEP-E comprehensive, attic installed 2,000 sf: no attic $",
                       mf=dict(dwelling_units_in_project=20, attic_insulation_installed=True, attic_insulation_sqft="2000"),
                       cost="5000000", tags=("paye",)))
    # remaining coned_mf.yaml survivors after the second r9 pass
    V.append(from_gold("MF-P19", "R9-PAYC-cap-binds", "AMEEP comprehensive Tier A 40 DU ($40,000) on a $40,000 project: 85% cap",
                       cost="40000", tags=("payc",)))
    two = {"units_res": 20, "num_buildings": 2}
    V.append(from_gold("MF-P19", "R9-PAYC-du0", "AMEEP comprehensive, 0 DU entered on a two-building lot (intake accepts it)",
                       mf=dict(dwelling_units_in_project=0, min_units_per_building=10), pluto=two, tags=("payc", "degenerate")))
    V.append(from_gold("MF-P01", "R9-PAYE-du0", "AMEEP-E, 0 DU entered on a two-building lot (intake accepts it)",
                       mf=dict(dwelling_units_in_project=0, min_units_per_building=10), pluto=two, cost="5000000",
                       tags=("paye", "degenerate")))
    V.append(from_gold("MF-P12", "R9-PAYM-custom", "MFEEP-E custom approach: the prescriptive rates do not apply",
                       mf=dict(be_approach="custom"), cost="5000000", tags=("paym",)))
    V.append(from_gold("MF-P12", "R9-PAYM-clk-late", "MFEEP-E prescriptive, 373 days NTP to completion (12-month clock out)",
                       events=dict(mf_ntp_issued="2026-01-02", equipment_install_start="2026-01-07", equipment_install_complete="2027-01-10"),
                       as_of="2027-02-01", cost="5000000", tags=("paym", "clock")))
    # five distinct asterisked rows in a non-HTE building at 75 (their else-branch 0 must stay 0): repetition class,
    # since they share end uses (intake MF_MEASURE_SAME_END_USE)
    ast = [r for r in mf_rows() if pts(r, "points_hte_only") == 1]
    rest = pad(75, "points_ameep", set())
    V.append(from_gold("MF-P19", "R9-PCX5-asterisked-nonhte", f"{len(ast)} asterisked rows, not HTE, 75 other points "
                       "(repetition device)", mf=dict(comp, measures=W(ast) + W(rest)), events=DATED, pluto={"year_built": 1990},
                       tags=("points", "repetition")))
    # K4: LL97-PEN-001 report year 2029 / 2030
    ll = next((g for g, v in GOLD.items() if v["expect"]["rules"].get("LL97-PEN-001") == "TRUE"), None)
    if ll:
        for y in (2029, 2030):
            V.append(from_gold(ll, f"R9-K4-ll97-ry{y}", f"{ll} with LL84 report year {y}",
                               extra=lambda bs, y=y: bs["public"]["ll84"].update(report_year=y), tags=("k4", "ll97")))
    return V


def main():
    from stackcheck.mutate import mismatches
    from stackcheck.solve import Solver
    S = Solver(V03)
    V = build()
    seen = set()
    for v in V:
        assert v["id"] not in seen, v["id"]
        seen.add(v["id"])
    out, disputed = [], []
    for v in V:
        try:
            v["expect"] = oracle.jsonable({k: x for k, x in oracle.expected(v["building_state"]).items() if k != "prov"})
        except Exception as e:  # noqa: BLE001
            disputed.append((v["id"], f"oracle error: {type(e).__name__}: {e}"))
            continue
        mm = sorted(mismatches(v, S.solve(v["building_state"])))
        if mm:
            v["disputed"] = True
            v["dispute"] = [list(k) for k in mm]
            disputed.append((v["id"], mm))
        out.append(v)
    OUT.write_text(json.dumps({"schema_version": "v0.3", "generated_by": "tools/build_vectors_v03_r9.py",
                               "oracle": "tools/derive_expected_v03.py", "note": "stress suite beside golden_bbls.json; "
                               "golden_bbls.json is untouched", "vectors": out}, indent=1), encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}: {len(out)} vectors, {len(disputed)} disputed / dropped")
    for d in disputed:
        print("  ", d[0], str(d[1])[:300])


if __name__ == "__main__":
    main()
