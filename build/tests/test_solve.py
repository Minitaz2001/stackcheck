"""Solver invariants beyond the golden subset (HANDOFF T2/T3 as plain property checks over the 47 vectors)."""
import json
from decimal import Decimal as D
from pathlib import Path

import pytest

from stackcheck.dsl import UNKNOWN
from stackcheck.solve import Solver

HANDOFF = Path(__file__).resolve().parents[2] / "handoff" / "v0.1"
GOLDEN = json.loads((HANDOFF / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))["vectors"]


@pytest.fixture(scope="module")
def results():
    s = Solver(HANDOFF)
    return {v["id"]: (v, s.solve(v["building_state"])) for v in GOLDEN}


def test_conservative_never_exceeds_upside(results):
    for vid, (_, r) in results.items():
        assert r["totals"]["conservative"] <= r["totals"]["upside"], vid


def test_true_payouts_are_known_decimals(results):
    for vid, (_, r) in results.items():
        for mode in (r, r["upside"]):
            for rid, amt in mode["payouts"].items():
                assert isinstance(amt, D) and amt is not UNKNOWN, (vid, rid)


def test_coned_plus_nws_within_project_cost(results):
    for vid, (v, r) in results.items():
        if r["rules"].get("CE-PAY-001") == "TRUE" and r["rules"].get("CE-NWS-001") == "TRUE":
            tpc = D(v["building_state"]["private"]["project"]["total_project_cost_usd"])
            assert r["payouts"]["CE-PAY-001"] + r["payouts"]["CE-NWS-001"] <= tpc, vid


def test_violated_fatal_edge_forces_false(results):
    for vid, (_, r) in results.items():
        for key, st in r["edges"].items():
            if st == "VIOLATED" and key.endswith(":FATAL"):
                assert r["rules"][key.split(":")[0]] == "FALSE", (vid, key)


def test_upside_reports_every_rule(results):
    for vid, (_, r) in results.items():
        assert len(r["upside"]["rules"]) == len(r["rules"]) == 58, vid


def test_upside_assumption_lifts_after_oct15_pending():
    # O4 (as of today): conservative CE-PAY-001 PENDING; upside replaces CE-TIME-001.fires with true
    v = next(x for x in GOLDEN if x["id"].startswith("O4"))
    r = Solver(HANDOFF).solve(v["building_state"])
    assert r["rules"]["CE-PAY-001"] == "PENDING"
    assert r["upside"]["rules"]["CE-PAY-001"] == "TRUE"
    assert r["upside"]["payouts"]["CE-PAY-001"] == D(305000)
