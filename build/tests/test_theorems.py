"""P4: the Z3 layer as tests (travis decisions 3-7, 12-08).

Soundness bucket (T1, T2-caps, T2-STK, T3, T7 on the golden vectors) is proved live and must be PROVED.
Specification bucket (T2-NWS, T2-cons<=upside, T5a/b, T8) is read from THEOREMS.json, written by
`python -m stackcheck.theorems`; it is reported, not asserted, except that every specification counterexample must
carry a label (an allowlist reason or an open D-number). An unlabelled one is a new finding and fails.
Bounds: golden lots fit K (measures 4, property uses 6); interpreter property tests run at K=10 with Hypothesis.
"""
from __future__ import annotations

import json
import random
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from stackcheck import theorems as T
from stackcheck.t7 import compare, literal_pools, random_state
from stackcheck.z3enc import K_DEFAULT, Encoder

BUILD = Path(__file__).resolve().parents[1]
VECTORS = json.loads((T.HANDOFF / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))["vectors"]
SOUNDNESS = {"T1", "T2-caps", "T2-STK", "T3-one-outcome", "T3-known-payout", "T3-exclusion"}


@pytest.fixture(scope="module")
def enc():
    e = Encoder(T.HANDOFF)
    e.model()
    return e


@pytest.fixture(scope="module")
def prover(enc):
    return T.Prover(enc, 5000)


# --- soundness bucket: proved live ---------------------------------------------------------------------------

@pytest.mark.parametrize("step", [T.t1, T.t2_caps, T.t2_stk, T.t3], ids=["T1", "T2-caps", "T2-STK", "T3"])
def test_soundness_proved(enc, prover, step):
    rs = step(enc, prover)
    assert rs, "no obligations generated"
    bad = [f"{r.theorem} {r.name} {r.mode}: {r.status} {r.cex}" for r in rs if r.status != "PROVED"]
    assert not bad, "\n".join(bad)


def test_t7_vectors_exact(enc):
    """T7 on every golden vector: Z3 term DAG evaluated exactly == interpreter Decimal, to 28 significant digits."""
    bad = {}
    for v in VECTORS:
        b = compare(enc, v["building_state"])
        if b:
            bad[v["id"]] = b
    assert not bad, json.dumps(bad, indent=1)[:3000]


def test_t7_random_run_clean():
    """The 10k random-state T7 run (python -m stackcheck.t7) recorded zero mismatches."""
    p = BUILD / "T7.json"
    if not p.exists():
        pytest.skip("T7.json not produced yet")
    d = json.loads(p.read_text(encoding="utf-8"))
    assert d["random_states"] >= 10_000 and d["random_mismatches"] == 0 and not d["vector_mismatches"], d


# --- bounds -----------------------------------------------------------------------------------------------------

def test_golden_lots_fit_K(enc):
    """concretize raises EncodingError when a list is longer than its bound; every golden lot must fit."""
    assert K_DEFAULT["private.project.measures"] == 4 and K_DEFAULT["public.ll84.property_uses"] == 6
    for v in VECTORS:
        enc.concretize(v["building_state"])


def test_golden_lots_satisfy_domain_tier(enc):
    import z3
    vs = enc.valid_state("domain")
    for v in VECTORS:
        sub = list(enc.concretize(v["building_state"]).items())
        s = z3.Solver()
        s.add([z3.substitute(c, sub) for c in vs])
        assert s.check() == z3.sat, v["id"]


# --- specification bucket: reported; unlabelled counterexamples fail -------------------------------------------

def _theorems():
    p = BUILD / "THEOREMS.json"
    if not p.exists():
        pytest.skip("THEOREMS.json not produced yet (python -m stackcheck.theorems)")
    return json.loads(p.read_text(encoding="utf-8"))["results"]


def test_spec_counterexamples_are_labelled():
    rs = _theorems()
    soundness_bad = [r for r in rs if r["theorem"] in SOUNDNESS and r["status"] != "PROVED"]
    assert not soundness_bad, soundness_bad[:3]
    unlabelled = [f"{r['theorem']} {r['name']} {r['mode']}" for r in rs
                  if r["status"] == "COUNTEREXAMPLE" and r["theorem"] not in SOUNDNESS and not r.get("detail")]
    assert not unlabelled, "new specification finding(s) with no allowlist reason or D-number:\n" + "\n".join(unlabelled)


def test_no_vacuous_proof():
    rs = _theorems()
    vac = [f"{r['theorem']} {r['name']} {r['mode']}" for r in rs if r["status"] == "VACUOUS"]
    assert not vac, vac


# --- interpreter property tests at K=10 (Hypothesis drives the generator's seed and knobs) -----------------------

K10 = {k: 10 for k in K_DEFAULT}


@pytest.fixture(scope="module")
def gen10():
    e = Encoder(T.HANDOFF, K=K10)
    e.model()
    return e, literal_pools(e)


def _total(res, mode):
    return Decimal(str(res["totals"][mode]))


@settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(seed=st.integers(0, 2**32 - 1), p_unknown=st.sampled_from([0.0, 0.1, 0.25, 0.5]))
def test_k10_properties(gen10, seed, p_unknown):
    e, pools = gen10
    bs = random_state(e, random.Random(seed), pools, p_unknown=p_unknown)
    res = e.solver.solve(bs)
    up = res["upside"]
    # conservative never exceeds upside; no negative payout in either mode
    assert _total(res, "conservative") <= _total(res, "upside")
    for mode, r in (("conservative", res), ("upside", up)):
        for rid, amt in r["payouts"].items():
            if amt is not None:
                assert Decimal(str(amt)) >= 0, (mode, rid, amt)
        for rid, st_ in r["rules"].items():
            assert st_ in ("TRUE", "FALSE", "PENDING"), (rid, st_)
    # CE-PAY-001 respects both caps whenever its measure costs are all known
    pay = res["payouts"].get("CE-PAY-001")
    ms = ((bs.get("private") or {}).get("project") or {}).get("measures")
    if res["rules"].get("CE-PAY-001") == "TRUE" and pay is not None and isinstance(ms, list) and ms \
            and all(isinstance(m, dict) and m.get("cost_usd") is not None for m in ms):
        cost = sum(Decimal(str(m["cost_usd"])) for m in ms)
        assert Decimal(str(pay)) <= min(Decimal(1_000_000), Decimal("0.5") * cost) + Decimal("1e-20")
