"""v0.2 acceptance: the solver on handoff/v0.2 (v0.1 rules + coned_mf.yaml) against every v0.2 golden vector,
whose expect comes from tools/derive_expected_v02.py (the v0.1 oracle + a multifamily transcription from the pages)."""
import json
from pathlib import Path

import pytest

from stackcheck.solve import Solver
from test_acceptance_p3 import diff

V02 = Path(__file__).resolve().parents[2] / "handoff" / "v0.2"
GOLDEN = json.loads((V02 / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))["vectors"]
MF = [v for v in GOLDEN if v["kind"] == "mf_boundary"]


@pytest.fixture(scope="module")
def solver():
    return Solver(V02)


def test_counts(solver):
    assert len(GOLDEN) == 203 and len(MF) == 14
    assert len(solver.rules) == 63


@pytest.mark.parametrize("v", GOLDEN, ids=[v["id"] for v in GOLDEN])
def test_vector(solver, v):
    problems = diff(v, solver.solve(v["building_state"]))
    assert not problems, f"{v['id']}:\n  " + "\n  ".join(problems)


def test_rent_roll_equality_point(solver):
    """manual p10: 'Twenty-five percent of the units ... no more than 80%' -> exactly 0.25 qualifies, 0.2499 does not."""
    by = {v["id"]: v for v in MF}
    assert solver.solve(by["MF-B01"]["building_state"])["rules"]["MF-ELIG-002"] == "TRUE"
    assert solver.solve(by["MF-B02"]["building_state"])["rules"]["MF-ELIG-002"] == "FALSE"


def test_mf_adds_no_dollars(solver):
    """no multifamily payouts until the 2027 tables (2026-12-15): v0.2 totals equal v0.1 totals on every v0.1 vector."""
    v1 = Solver(V02.parent / "v0.1")
    for v in GOLDEN:
        if v["kind"] == "mf_boundary":
            continue
        a, b = v1.solve(v["building_state"])["totals"], solver.solve(v["building_state"])["totals"]
        assert a == b, v["id"]
