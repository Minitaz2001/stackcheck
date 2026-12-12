"""Track 2 (cliff_arb): every optimizer figure equals solve.py to the cent (S3 contract), on frozen handoff/v0.3."""
import json
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import pytest

from stackcheck import arb_cash, arb_rent, arb_split
from stackcheck.cliff_arb import TOL, certify_state
from stackcheck.opt import Menu
from stackcheck.cliff_arb import V03

AUDIT = Path(__file__).resolve().parents[1] / "audit"
CENT = Decimal("0.01")


def test_ci_split_milp_equals_solve():
    """HiGHS plan for a $3M C&I scope: each phase's CE-PAY-001 and each year's LL97 penalty, the MILP's own model
    evaluated exactly at the whole-dollar plan, vs solve.py: |opt - solve| <= $0.01, and the split beats one shot."""
    plan = arb_split.solve_ci(3_000_000)
    cert = arb_split.certify_ci(3_000_000, plan, insulation=False)
    assert cert["certified"], cert["failures"]
    assert Decimal(cert["max_model_vs_solve_usd"]) <= CENT
    assert set(cert["penalties"]) == set(range(2026, 2035))          # v0.3 stops at 2034: no 2035 limit exists
    one = arb_split.solve_ci(3_000_000, objective="penalty")
    ref = arb_split.certify_ci(3_000_000, one, insulation=False)
    assert Decimal(cert["net_floor"]) > Decimal(ref["net_floor"])
    assert Decimal(cert["incentive_total_floor"]) == Decimal("1500000")  # two account-years: $1M cap + 50% of $1M


def test_mf_split_cap_reading():
    """H-MF-PHASE (not a logged entry): per-phase $1M (R1) vs aggregated (R2), $2M AMEEP-E scope; phases certify to the cent."""
    r1 = arb_split.certify_mf(arb_split.solve_mf(2_000_000, "R1"), "R1")
    r2 = arb_split.certify_mf(arb_split.solve_mf(2_000_000, "R2"), "R2")
    assert r1["certified"] and r2["certified"], (r1["failures"], r2["failures"])
    assert Decimal(r1["max_model_vs_solve_usd"]) <= CENT
    assert Decimal(r1["incentive_total_floor"]) == Decimal("1472000")
    assert Decimal(r2["incentive_total_floor"]) == Decimal("1000000")


def test_rent_grid_cell_certifies():
    c = arb_rent.certify_cell(Menu(V03), 40, 8, 20)
    assert c.ok, c.mismatches
    assert all(abs(c.delta[m] - c.predicted_delta[m]) <= TOL for m in c.delta)
    assert c.delta["floor"] > 0


@pytest.mark.parametrize("wid", ["a1-bas-gas-envelope", "b1-ameepe-noncomp-60du"])
def test_cash_witness_recertifies(wid):
    """The stored three-year avoided-penalty scenario re-certifies from its own states: solve.py + intake.py, encoder predictions within $0.01."""
    p = AUDIT / "arb" / "cash" / f"{wid}.json"
    if not p.exists():
        pytest.skip("run python -I -m stackcheck.arb_cash_run first")
    rec = json.loads(p.read_text(encoding="utf-8"))
    sy = arb_cash.Synth()
    pc = arb_cash.certify_pair(rec["state"], rec["state_after"], sy)
    assert pc.ok and not pc.mismatches, pc.mismatches
    assert pc.holds("floor", "full")
    rids = {m["rate_id"] for m in rec["state"]["private"]["project"].get("measures") or []}
    assert "hvac_fuel_switch" not in rids     # CONED_XLSX_BUGS A6: v0.3 pays it inside NWS areas; not an arbitrage


def test_problem_memo_survives_id_reuse():
    """Regression: Problem.S keyed on Z3 ids of temporaries returned a stale term (0.5 x GFA for PEN-003)."""
    from stackcheck.arb_cash_run import ci_scenarios
    b, a = arb_cash.ci_states(ci_scenarios()[0])
    sy = arb_cash.Synth()
    pb, pa = sy.predict(b, a)
    c = certify_state(b)
    assert abs(pb["floor"]["LL97-PEN-003"] - c.payouts["floor"]["LL97-PEN-003"]) <= TOL
    assert abs(pb["floor"]["total"] - c.totals["floor"]) <= TOL
