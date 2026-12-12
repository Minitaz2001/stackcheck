"""S3 certification contract for stackcheck.opt: every CP-SAT candidate, run through solve.py (3 modes) and
intake.py, matches opt's predicted per-rule dollars within $0.01. A mismatch fails here; it is never patched in opt.

The measure costs below are TEST INPUTS for the cost-aware objectives (they exercise the 85% cap and the budget);
they are not estimates of real installed costs and appear in no report."""
from decimal import Decimal as D
from itertools import product
from pathlib import Path

import pytest

pytest.importorskip("ortools")
from stackcheck.opt import Building, Costs, Menu, certify, cliffs, search
from stackcheck.solve import Solver

V03 = Path(__file__).resolve().parents[2] / "handoff" / "v0.3"
DUS = [6, 15, 25, 40, 75, 120, 250, 400]
SWEEP = [Building(du, track, 1925 if hte else 1990, None, hte, label=f"{du}-{track}-{'hte' if hte else 'nohte'}")
         for du, hte, track in product(DUS, (True, False), ("ameep", "ameepe"))]
TEST_COSTS = Costs({"mf_window": D("180000"), "mf_wall_cavity": D("150000"), "mf_elevator": D("90000"),
                    "mf_pts_ventilation_overhaul": D("120000"), "mf_air_sealing": D("8000.50"),
                    "mf_pts_trv": D("6000"), "mf_pts_steam_traps": D("4000"), "mf_steam_boiler": D("250000"),
                    "mf_pts_chiller": D("400000"), "mf_pts_cooling_tower": D("200000")}, base=D("50000"))


@pytest.fixture(scope="module")
def menu():
    return Menu(V03)


@pytest.fixture(scope="module")
def solver():
    return Solver(V03)


def _assert(cert):
    assert cert.ok, "\n".join(cert.mismatches)
    assert not [f for f in cert.intake if f["severity"] == "error"], cert.intake


@pytest.mark.parametrize("b", SWEEP, ids=[b.label for b in SWEEP])
def test_max_bundle_certifies(menu, solver, b):
    c = search(menu, b)
    assert c is not None
    _assert(certify(menu, c, solver))


@pytest.mark.parametrize("b", SWEEP[::3], ids=[b.label for b in SWEEP[::3]])
def test_every_cliff_side_certifies(menu, solver, b):
    for step in cliffs(menu, b, solver):
        if step["feasible"]:
            _assert(step["certified"])


@pytest.mark.parametrize("b,obj", [(Building(40, "ameep", 1925, None, True), "net"),
                                   (Building(40, "ameep", 1925, None, True), "ratio"),
                                   (Building(120, "ameepe", 1925, None, True), "net"),
                                   (Building(120, "ameepe", 1960, None, False), "ratio"),
                                   (Building(20, "ameepe", 1960, None, False), "net"),
                                   (Building(250, "ameep", 1960, None, False), "net")])
def test_cost_objectives_certify(menu, solver, b, obj):
    c = search(menu, b, obj, costs=TEST_COSTS)
    assert c is not None
    _assert(certify(menu, c, solver, costs=TEST_COSTS))


def test_ratio_respects_plant_and_excluded_bundles(menu):
    b = Building(40)
    costs = Costs(base=D("100000"))
    c = search(menu, b, "ratio", costs, allowed=set())
    assert c.measures == [] and c.total == 0
    assert search(menu, b, "ratio", costs, allowed=set(), exclude_bundles=[[]]) is None


def test_ratio_matches_exhaustive_restricted_plant(menu):
    from fractions import Fraction
    b = Building(40)
    measures = ["mf_window", "mf_wall_cavity", "mf_elevator", "mf_pts_ventilation_overhaul", "mf_pts_chiller"]
    prices = {rid: D(20001 + i * 20000) for i, rid in enumerate(measures)}
    costs = Costs(prices, base=D("131111.11"))
    expected = Fraction(0)
    for flags in product((False, True), repeat=len(measures)):
        selected = [r for r, flag in zip(measures, flags) if flag]
        points = sum(m.pts_ameep for m in menu.measures if m.rid in selected)
        cost = costs.base + sum(prices[r] for r in selected)
        tier = "C" if points >= 130 else "B" if points >= 100 else "A" if points >= 80 else None
        pay = min(menu.tier_rate(tier, b.du) * b.du, cost * D("0.85")) if tier else D(0)
        expected = max(expected, Fraction(pay) / Fraction(cost))
    c = search(menu, b, "ratio", costs, allowed=set(measures))
    assert expected > 0 and Fraction(c.total) / Fraction(c.project_cost) == expected


def test_cap_binding_certifies(menu, solver):
    """a project cost small enough that 85% binds: opt's capped dollars must still equal the engine's"""
    tight = Costs(TEST_COSTS.per_measure, base=D("1000.01"), budget=D("400000"))
    c = search(menu, Building(250, "ameep", 1925, None, True), "max", costs=tight)
    assert c.predicted["MF-PAYC-001"] < 250 * D(2200)
    _assert(certify(menu, c, solver, costs=tight))


def test_large_oil_building_prefers_payc_over_ameepe_comprehensive(menu, solver):
    """above ~69 units the $1M AMEEP-E cap absorbs the 50-point bonus; non-comprehensive AMEEP-E + AMEEP Tier C wins"""
    c = search(menu, Building(120, "ameepe", 1925, None, True))
    assert c.paths == {"ameep_pathway": "comprehensive", "ameepe_pathway": "non_comprehensive"}
    cert = certify(menu, c, solver)
    _assert(cert)
    assert cert.totals["floor"] == D(1264000)


def test_stuffed_list_engine_pays_intake_flags(menu, solver):
    """without the one-per-end-use reading the rules pay for duplicates; intake must flag every such list"""
    b = Building(40, "ameep", 1990, None, False)
    strict = search(menu, b, "min_measures", force={"tier": "C"})
    stuffed = search(menu, b, "min_measures", force={"tier": "C"}, end_use_groups=False)
    cert = certify(menu, stuffed, solver)
    assert not cert.mismatches  # the counterfactual can match the engine and still be invalid at intake
    assert cert.ok == (not any(f["severity"] == "error" for f in cert.intake))
    codes = {f["code"] for f in cert.intake}
    if len(stuffed.measures) < len(strict.measures):
        assert "MF_MEASURE_SAME_END_USE" in codes


def test_cert_count_at_least_50(menu, solver):
    """the contract asks for 50+ diverse certified cases; count them"""
    n = len(SWEEP) + sum(len([s for s in cliffs(menu, b, solver) if s["feasible"]]) for b in SWEEP[::3]) + 6 + 1 + 1
    assert n >= 50, n
