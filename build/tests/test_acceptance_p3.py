"""P3 acceptance tests (research agent). READ-ONLY for the Building Agent.

The golden `expect` is a subset: only keys present are compared (HANDOFF P3). A mismatch is evidence, not a verdict:
log it in build/DISAGREEMENTS.md with the rule and source sentence each side relies on, then stop.
"""
import json
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest

from stackcheck.dsl import UNKNOWN
from stackcheck.solve import Solver

HANDOFF = Path(__file__).resolve().parents[2] / "handoff" / "v0.1"
GOLDEN = json.loads((HANDOFF / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))["vectors"]
STATUSES = {"TRUE", "FALSE", "PENDING"}
EDGE_STATUSES = {"SATISFIED", "VIOLATED", "OPEN", "DEAD"}


@pytest.fixture(scope="module")
def solver():
    return Solver(HANDOFF)


def same(exp, got):
    if exp is None:
        return got is UNKNOWN or got is None
    if isinstance(exp, bool):
        return got is exp
    if isinstance(exp, str):
        if isinstance(got, date):
            return got.isoformat() == exp
        if isinstance(got, D):
            try:
                return D(exp) == got
            except Exception:
                return False
        return got == exp
    return got == exp


def diff(v, res):
    e, out = v["expect"], []
    for k, x in e["rules"].items():
        if res["rules"].get(k) != x:
            out.append(f"rules[{k}]: golden {x}, solver {res['rules'].get(k)}")
    for k, x in (e.get("floor_rules") or {}).items():  # strict-floor verdicts (mutation r7: floor readings were unpinned)
        if res["floor"]["rules"].get(k) != x:
            out.append(f"floor_rules[{k}]: golden {x}, solver {res['floor']['rules'].get(k)}")
    for k, x in e["edges"].items():
        if res["edges"].get(k) != x:
            out.append(f"edges[{k}]: golden {x}, solver {res['edges'].get(k)}")
    for k, x in e["outputs"].items():
        if k not in res["outputs"] or not same(x, res["outputs"][k]):
            out.append(f"outputs[{k}]: golden {x}, solver {res['outputs'].get(k, '<missing>')}")
    for k, x in e["payouts"].items():
        if k not in res["payouts"] or not same(x, res["payouts"][k]):
            out.append(f"payouts[{k}]: golden {x}, solver {res['payouts'].get(k, '<missing>')}")
    for k in ("floor", "conservative", "upside"):
        if not same(e["totals"][k], res["totals"].get(k)):
            out.append(f"totals[{k}]: golden {e['totals'][k]}, solver {res['totals'].get(k)}")
    missing = set(res.get("missing_inputs") or [])
    if "missing_inputs" in e:  # oracle-derived since 2026-12-08: exact set equality
        want = set(e["missing_inputs"])
        if missing != want:
            out.append(f"missing_inputs: solver extra {sorted(missing - want)}, solver lacks {sorted(want - missing)}")
    for p in e.get("missing_includes") or []:
        if p not in missing:
            out.append(f"missing_inputs lacks {p}")
    return out


# keys each logged disagreement may move (bracketed key prefix in diff()); anything else on a disputed vector still fails
# (D6/D7 decided at the 2026-12-08 gate; no vector is disputed now. Add an entry here when a new one is logged.)
DISPUTE_SCOPE: dict[str, tuple[str, ...]] = {}


def test_vector_count():
    assert len(GOLDEN) == 189


@pytest.mark.parametrize("v", GOLDEN, ids=[v["id"] for v in GOLDEN])
def test_vector(solver, v):
    res = solver.solve(v["building_state"])
    problems = diff(v, res)
    if v.get("disputed"):  # a logged disagreement (build/DISAGREEMENTS.md): expected to fail until the gate decides
        assert problems, f"{v['id']} is marked disputed ({v['disputed']}) but now matches: clear the marker"
        scope = tuple(k for d in v["disputed"].split(", ") for k in DISPUTE_SCOPE[d])
        stray = [p for p in problems if not p.split("[", 1)[1].startswith(scope)]
        assert not stray, f"{v['id']}: failures outside the scope of {v['disputed']}: " + "; ".join(stray)
        pytest.xfail(f"disputed {v['disputed']}: " + "; ".join(problems))
    assert not problems, f"{v['id']}:\n  " + "\n  ".join(problems)


def test_result_shape(solver):
    res = solver.solve(GOLDEN[0]["building_state"])
    for key in ("rules", "edges", "outputs", "payouts", "totals", "missing_inputs", "upside"):
        assert key in res, key
    assert set(res["rules"].values()) <= STATUSES
    assert set(res["edges"].values()) <= EDGE_STATUSES
    assert all(isinstance(x, D) for x in res["payouts"].values())
    assert all(isinstance(res["totals"][k], D) for k in ("floor", "conservative", "upside"))
    for key in ("rules", "outputs", "payouts"):
        assert key in res["upside"], f"upside.{key}"
    assert len(res["rules"]) == 58  # every rule gets a status


def test_solve_is_pure(solver):
    import copy
    bs = copy.deepcopy(GOLDEN[0]["building_state"])
    before = copy.deepcopy(bs)
    a = solver.solve(bs)
    b = solver.solve(bs)
    assert bs == before
    assert a["rules"] == b["rules"] and a["totals"] == b["totals"]


def test_bbl_and_bin_stay_strings(solver):
    # typed leaves come from the schema, never from pattern-matching digit strings (rule_dsl §3a)
    env = solver.make_env(GOLDEN[0]["building_state"], mode="CONSERVATIVE")
    assert env.lookup(("public", "bbl")) == GOLDEN[0]["building_state"]["public"]["bbl"]
    assert isinstance(env.lookup(("public", "pluto", "gsf_total")), D)
    from datetime import date
    assert isinstance(env.lookup(("as_of",)), date)
