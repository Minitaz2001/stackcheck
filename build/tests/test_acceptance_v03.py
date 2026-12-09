"""v0.3 acceptance: the solver on handoff/v0.3 (v0.2 + multifamily payouts and clocks) against every v0.3 golden
vector, whose expect comes from tools/derive_expected_v03.py (the v0.2 oracle + a hand transcription of the fact sheet
rates, manual Tables 2/4/5 and the AMEEP-E table)."""
import json
from decimal import Decimal as D
from pathlib import Path

import pytest

from stackcheck.solve import Solver
from test_acceptance_p3 import diff

V03 = Path(__file__).resolve().parents[2] / "handoff" / "v0.3"
GOLDEN = json.loads((V03 / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))["vectors"]
PAY = {v["id"]: v for v in GOLDEN if v["kind"] == "mf_payout"}


@pytest.fixture(scope="module")
def solver():
    return Solver(V03)


def test_counts(solver):
    assert len(GOLDEN) == 230 and len(PAY) == 27
    assert len(solver.rules) == 71


@pytest.mark.parametrize("v", GOLDEN, ids=[v["id"] for v in GOLDEN])
def test_vector(solver, v):
    problems = diff(v, solver.solve(v["building_state"]))
    if "floor_rules" in v["expect"]:
        res = solver.solve(v["building_state"])
        problems += [f"edges[{k}]: golden {x}, solver {res['edges'].get(k)}" for k, x in v["expect"]["edges"].items()
                     if res["edges"].get(k) != x and k.startswith("MF-")]
    assert not problems, f"{v['id']}:\n  " + "\n  ".join(problems)


@pytest.mark.parametrize("vid,rid,usd", [("MF-P01", "MF-PAYE-001", 576000), ("MF-P03", "MF-PAYE-001", 1000000),
                                         ("MF-P04", "MF-PAYE-001", 510000), ("MF-P12", "MF-PAYM-001", 250000),
                                         ("MF-P14", "MF-PAYP-001", 28000), ("MF-P15", "MF-PAYP-001", 34000),
                                         ("MF-P19", "MF-PAYC-001", 40000), ("MF-P20", "MF-PAYC-001", 52000)])
def test_hand_checked_dollars(solver, vid, rid, usd):
    """worked by hand from the fact sheet, not from either transcription"""
    assert solver.solve(PAY[vid]["building_state"])["payouts"][rid] == D(usd)


def test_trap_forfeits(solver):
    assert solver.solve(PAY["MF-P14"]["building_state"])["outputs"]["MF-TRAP-001.forfeited_usd"] == D(6000)


def test_open_edge_floor(solver):
    t = solver.solve(PAY["MF-P11"]["building_state"])["totals"]
    assert t["floor"] == 0 and t["conservative"] == D(576000)


def test_v02_vectors_unchanged_in_dollars(solver):
    """multifamily payouts need private.multifamily facts no v0.1/v0.2 vector carries: their totals don't move"""
    v2 = Solver(V03.parent / "v0.2")
    for v in GOLDEN:
        if v["kind"] in ("mf_payout",):
            continue
        assert v2.solve(v["building_state"])["totals"] == solver.solve(v["building_state"])["totals"], v["id"]
