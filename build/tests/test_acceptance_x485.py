"""x485-v0.3 acceptance: the solver on handoff/x485-v0.3 (v0.3 + RPTL 485-x as an opt-in module + its fusion notes)
against every golden vector, whose expect comes from tools/derive_expected_x485.py (the v0.3 oracle + a hand
transcription of 485-x, ZR 27-111, LL97 28-320.3(8)(i) / the Article 320 guide and the ConEd MF manual)."""
import json
from decimal import Decimal as D
from pathlib import Path

import pytest

from stackcheck.dsl import UNKNOWN
from stackcheck.solve import Solver
from test_acceptance_p3 import diff

ROOT = Path(__file__).resolve().parents[2]
HX = ROOT / "handoff" / "x485-v0.3"
GOLDEN = json.loads((HX / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))["vectors"]
X = {v["id"]: v for v in GOLDEN if v["kind"] == "x485_boundary"}


@pytest.fixture(scope="module")
def solver():
    return Solver(HX)


def test_counts(solver):
    assert len(GOLDEN) == 271 and len(X) == 41
    assert len(solver.rules) == 87


@pytest.mark.parametrize("v", GOLDEN, ids=[v["id"] for v in GOLDEN])
def test_vector(solver, v):
    problems = diff(v, solver.solve(v["building_state"]))
    assert not problems, f"{v['id']}:\n  " + "\n  ".join(problems)


def test_v03_unchanged_without_a_485x_project(solver):
    """the module is an option: a state without private.residential evaluates exactly as on v0.3"""
    v3 = Solver(ROOT / "handoff" / "v0.3")
    for v in GOLDEN:
        if v["kind"] == "x485_boundary":
            continue
        a, b = v3.solve(v["building_state"]), solver.solve(v["building_state"])
        assert a["totals"] == b["totals"], v["id"]
        assert a["missing_inputs"] == b["missing_inputs"], v["id"]
        assert {k: s for k, s in b["rules"].items() if k in a["rules"]} == a["rules"], v["id"]
        assert all(s == "FALSE" for k, s in b["rules"].items() if "ANNY" in k), v["id"]


@pytest.mark.parametrize("vid,rid,status", [
    ("X-B02", "ANNY-AFF-001", "TRUE"), ("X-B03", "ANNY-AFF-001", "FALSE"), ("X-B04", "ANNY-AFF-001", "TRUE"),
    ("X-B05", "ANNY-AFF-001", "FALSE"), ("X-B07", "ANNY-AFF-001", "FALSE"), ("X-B18", "ANNY-WIN-001", "FALSE"),
    ("X-B20", "ANNY-WIN-001", "TRUE"), ("X-B21", "ANNY-WIN-001", "FALSE"), ("X-B25", "ANNY-WIN-002", "FALSE"),
    ("X-B26", "ANNY-APP-001", "TRUE"), ("X-B27", "ANNY-APP-001", "FALSE"), ("X-B30", "ANNY-BSW-001", "FALSE"),
    ("X-B31", "ANNY-BSW-001", "TRUE"), ("X-B32", "ANNY-AFF-001", "FALSE"), ("X-B36", "STK-ANNYLL97-001", "FALSE")])
def test_hand_checked_verdicts(solver, vid, rid, status):
    """read off the statute by hand, not from either transcription"""
    assert solver.solve(X[vid]["building_state"])["rules"][rid] == status


@pytest.mark.parametrize("vid,rid", [("X-B07", "ANNY-AFF-001"), ("X-B27", "ANNY-APP-001"), ("X-B32", "ANNY-AFF-001")])
def test_upside_reading_flips(solver, vid, rid):
    assert solver.solve(X[vid]["building_state"])["upside"]["rules"][rid] == "TRUE"


def test_outputs_by_hand(solver):
    o = solver.solve(X["X-B01"]["building_state"])["outputs"]
    assert o["ANNY-FEE-001.max_fee_usd"] == D(396000)
    assert o["ANNY-WAGE-001.base_floor_usd_per_hr"] == D("42.025")    # 40 x 1.025 x 1.025 at 2026-12-10
    assert solver.solve(X["X-B11"]["building_state"])["outputs"]["ANNY-FEE-001.max_fee_usd"] is UNKNOWN   # 11 units: no bracket
    assert solver.solve(X["X-B33"]["building_state"])["outputs"]["STK-ANNYLL97-001.pathway"] == "conflict_at_35pct"
    assert solver.solve(X["X-B34"]["building_state"])["outputs"]["STK-ANNYLL97-001.pathway"] == "article_321"
    assert solver.solve(X["X-B10"]["building_state"])["outputs"]["ANNY-WAGE-001.tier"] == "B"


def test_no_485x_dollars(solver):
    """485-x contributes nothing to the stack total in any mode"""
    for v in X.values():
        t = solver.solve(v["building_state"])["totals"]
        assert t == Solver(ROOT / "handoff" / "v0.3").solve(v["building_state"])["totals"], v["id"]
