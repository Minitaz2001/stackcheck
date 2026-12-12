"""v0.4 staging applied to a SCRATCH copy of handoff/v0.3 (build/v04_staging/apply.py): A6 closes, the new zone leaves
validate, and on all 230 v0.3 vectors planning and upside are unchanged (except the three S5 vectors that now wait for
measure costs) while the floor never rises."""
import copy
import json
import sys
from decimal import Decimal
from pathlib import Path

import pytest

from stackcheck.solve import Solver

ROOT = Path(__file__).resolve().parents[2]
V03 = ROOT / "handoff" / "v0.3"
sys.path.insert(0, str(ROOT / "build" / "v04_staging"))
GOLD = json.loads((V03 / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))["vectors"]
BY = {v["id"]: v for v in GOLD}


@pytest.fixture(scope="module")
def solvers(tmp_path_factory):
    import apply
    out = apply.build(tmp_path_factory.mktemp("v04") / "v0.4-staged")
    return Solver(V03), Solver(out)


@pytest.fixture(scope="module")
def both(solvers):
    a, b = solvers
    return {v["id"]: (a.solve(v["building_state"]), b.solve(v["building_state"])) for v in GOLD}


# S5 (A-MF-CAP-BASE retired, MF manual p6): the comprehensive 85% cap is on the sum of measure costs. These three
# vectors file comprehensive AMEEP with measures but no measure costs, so PAYC waits for them in every mode.
S5_NEEDS_MEASURE_COSTS = {"MF-P19", "MF-P20", "MF-P21"}
# S5 on the electrification lines: AMEEP-E / MFEEP-E cap on private.multifamily.electrification_cost_usd, which no
# v0.3 vector states, so these wait for it in every mode.
S5_NEEDS_ELECTRIFICATION_COST = {"MF-P01", "MF-P02", "MF-P03", "MF-P04", "MF-P05", "MF-P06", "MF-P07", "MF-P11",
                                 "MF-P12", "MF-P24"}


def test_planning_and_upside_unchanged_except_s5(both):
    for vid, (a, b) in both.items():
        if vid in S5_NEEDS_MEASURE_COSTS:
            assert (a["rules"]["MF-PAYC-001"], b["rules"]["MF-PAYC-001"]) == ("TRUE", "PENDING"), vid
            continue
        if vid in S5_NEEDS_ELECTRIFICATION_COST:
            r = "MF-PAYM-001" if a["rules"]["MF-PAYM-001"] == "TRUE" else "MF-PAYE-001"
            assert (a["rules"][r], b["rules"][r]) == ("TRUE", "PENDING"), vid
            continue
        for m in ("conservative", "upside"):
            assert a["totals"][m] == b["totals"][m], (vid, m)


def test_s5_measure_costs_restore_the_comprehensive_payout(solvers):
    a, b = solvers
    for vid in S5_NEEDS_MEASURE_COSTS:
        bs = copy.deepcopy(BY[vid]["building_state"])
        ms = bs["private"]["multifamily"]["measures"]
        tpc = Decimal(bs["private"]["project"]["total_project_cost_usd"])
        for i, m in enumerate(ms):  # measure costs summing to the stated total project cost
            m["cost_usd"] = str(tpc / len(ms) if i < len(ms) - 1 else tpc - (tpc / len(ms)) * (len(ms) - 1))
        x, y = a.solve(bs), b.solve(bs)
        assert y["rules"]["MF-PAYC-001"] == "TRUE", vid
        assert y["totals"]["conservative"] == x["totals"]["conservative"], vid
        # and a cap base below the total project cost now binds where v0.3's whole-project base did not
        for m in ms:
            m["cost_usd"] = "1000"
        y = b.solve(bs)
        assert y["payouts"]["MF-PAYC-001"] == Decimal("0.85") * 1000 * len(ms), vid


def test_floor_never_rises(both):
    for vid, (a, b) in both.items():
        assert b["totals"]["floor"] <= a["totals"]["floor"], vid


def test_floor_drops_only_where_an_entry_bites(both):
    dropped = {vid for vid, (a, b) in both.items() if b["totals"]["floor"] < a["totals"]["floor"]}
    # MF-P14 / MF-P15 dropped under the S3a cap-base floor assumption; S5 retires it (PAYP's base is settled)
    # MF-P11's floor was already $0 in v0.3 (its electrification line waited on the rate-year floor assumption)
    assert dropped == S5_NEEDS_MEASURE_COSTS | (S5_NEEDS_ELECTRIFICATION_COST - {"MF-P11"})


def _fuel_switch(zone: dict):
    bs = copy.deepcopy(BY["O1-295madison-stack"]["building_state"])
    m = dict(bs["private"]["project"]["measures"][0], measure_id="fs", rate_id="hvac_fuel_switch", quantity="500",
             cost_usd="200000")
    bs["private"]["project"].update(measures=[m], total_project_cost_usd="200000", planned_capex_usd="200000")
    bs["public"]["zones"].update(zone)
    return bs


def test_a6_fuel_switch_in_nws_pays_nothing(solvers):
    a, b = solvers
    for zone in ({"coned_jamaica_network": True}, {"coned_jamaica_network": False, "coned_bqdm_network": True},
                 {"coned_jamaica_network": False, "coned_newtown_network": True}):
        bs = _fuel_switch(zone)
        rb = b.solve(bs)
        assert rb["payouts"].get("CE-PAY-001", Decimal(0)) in (Decimal(0), None) or rb["rules"]["CE-PAY-001"] != "TRUE", zone
    ra = a.solve(_fuel_switch({"coned_jamaica_network": True}))
    assert ra["rules"]["CE-PAY-001"] == "TRUE" and ra["payouts"]["CE-PAY-001"] > 0  # the v0.3 bug A6 is still there


def test_a6_outside_nws_still_pays(solvers):
    _, b = solvers
    rb = b.solve(_fuel_switch({"coned_jamaica_network": False, "coned_bqdm_network": False, "coned_newtown_network": False}))
    assert rb["rules"]["CE-PAY-001"] == "TRUE" and rb["payouts"]["CE-PAY-001"] == Decimal(35000)  # 500 MMBtu x $70


def test_a6_unknown_zone_leaves_fuel_switch_pending(solvers):
    _, b = solvers
    rb = b.solve(_fuel_switch({"coned_jamaica_network": False}))  # bqdm / newtown unanswered
    assert rb["rules"]["CE-PAYE-001"] == "PENDING"
    assert rb["payouts"].get("CE-PAY-001", Decimal(0)) == 0  # CE-PAY-001 counts only a TRUE sub-incentive


def test_s4_comprehensive_tiers_need_ameep(solvers):
    """S4: a rent-roll AMEEP-eligible building filed under market-rate MFEEP is not paid the comprehensive tiers."""
    from stackcheck import opt
    a, b = solvers
    menu = opt.Menu(V03)
    c = opt.search(menu, opt.Building(du=40, track="ameep", steam=None), "max", time_limit=10.0)
    s = opt.to_state(menu, c, as_of="2026-12-10")
    s["private"]["multifamily"].update(rent_roll_share_units_le_80ami="0.25", affordable_proxy_documented=False)
    m = copy.deepcopy(s)
    m["private"]["multifamily"]["applying_program"] = "MFEEP"
    assert a.solve(s)["rules"]["MF-PAYC-001"] == b.solve(s)["rules"]["MF-PAYC-001"] == "TRUE"
    assert a.solve(m)["rules"]["MF-PAYC-001"] == "TRUE"     # v0.3 as written
    assert b.solve(m)["rules"]["MF-PAYC-001"] == "FALSE"    # staged
    assert b.solve(m)["rules"]["MF-TRAP-001"] == "TRUE"


def test_s5_electrification_cost_restores_v03_and_binds_below_it(solvers):
    a, b = solvers
    for vid in S5_NEEDS_ELECTRIFICATION_COST:
        bs = copy.deepcopy(BY[vid]["building_state"])
        tpc = bs["private"]["project"]["total_project_cost_usd"]
        bs["private"]["multifamily"]["electrification_cost_usd"] = tpc
        bs["private"]["multifamily"]["existing_air_source_heat_pumps"] = True  # S3's MFEEPE-COLUMN floor (MF-P12)
        x, y = a.solve(bs), b.solve(bs)
        for m in ("floor", "conservative", "upside"):
            assert y["totals"][m] == x["totals"][m], (vid, m)
        r = "MF-PAYM-001" if x["rules"]["MF-PAYM-001"] == "TRUE" else "MF-PAYE-001"
        bs["private"]["multifamily"]["electrification_cost_usd"] = "10000"  # a cost below the whole project now binds
        share = Decimal("0.5") if r == "MF-PAYM-001" else Decimal("0.85")
        assert b.solve(bs)["payouts"][r] == share * 10000, vid
