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
def enc_x485():
    """the x485-v0.3 option: the ANNY / STK-ANNY labels in T5A_ALLOW are checked against the handoff that holds them"""
    e = Encoder(T.HANDOFF.parent / "x485-v0.3")
    e.model()
    return e


def _enc_for(rid, enc, enc_x485):
    return enc_x485 if rid.startswith(("ANNY-", "STK-ANNY")) else enc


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
_PAY_BASES = None


def _pay_bases(solver):
    """Golden lots where CE-PAY-001 fires (27); NWS lots listed twice so the NWS invariants are reached often."""
    global _PAY_BASES
    if _PAY_BASES is None:
        out = []
        for v in VECTORS:
            r = solver.solve(v["building_state"])
            if r["rules"]["CE-PAY-001"] == "TRUE" or r["upside"]["rules"]["CE-NWS-001"] == "TRUE":
                out.append(v["building_state"])
                if r["upside"]["rules"]["CE-NWS-001"] == "TRUE":
                    out.append(v["building_state"])
        _PAY_BASES = out
    return _PAY_BASES


def grown_state(solver, rng):
    """A paying golden lot grown to up to 10 measures (clones with scaled cost/quantity/kW, or a fresh ConEd rate),
    mixed-use 30% of the time so scope shares bite. Shares are set by the caller."""
    import copy
    bs = copy.deepcopy(rng.choice(_pay_bases(solver)))
    proj = bs["private"].setdefault("project", {})
    ms = proj.get("measures") or []
    target = rng.randint(max(1, len(ms)), 10)
    rates = [r for r in solver.rates]
    while len(ms) < target:
        if ms and rng.random() < 0.7:
            m = copy.deepcopy(rng.choice(ms))
        else:
            m = {"rate_id": rng.choice(rates), "replaces": "operational"}
        f = Decimal(str(round(rng.uniform(0.05, 3.0), 4)))
        m["measure_id"] = f"g{len(ms)}"
        m["cost_usd"] = str((Decimal(str(m.get("cost_usd") or rng.randint(1000, 400000))) * f).quantize(Decimal("0.01")))
        m["quantity"] = str(Decimal(str(m.get("quantity") or rng.randint(1, 50000))) * f)
        m["peak_kw_saved"] = str(Decimal(str(m.get("peak_kw_saved") or rng.randint(0, 40))) * f)
        m["scope_share"] = "1"
        ms.append(m)
    proj["measures"] = ms
    if rng.random() < 0.3:
        pl = bs["public"].setdefault("pluto", {})
        pl["res_area"], pl["com_area"] = rng.choice([1000, 5000, 20000]), rng.choice([1000, 5000, 20000])
        bs["private"].setdefault("building", {})["commercial_share_of_mixed_use"] = "0.5"
    return bs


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
    rng = random.Random(seed)
    bs = grown_state(e.solver, rng) if rng.random() < 0.6 else random_state(e, rng, pools, p_unknown=p_unknown)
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


# --- the T5a allowlist's "no payout reads it", checked mechanically -----------------------------------------------

def _downstream(solver, rid):
    import re
    text = {r: json.dumps(rule, default=str) for r, rule in solver.rules.items()}
    seen, todo = set(), [rid]
    while todo:
        cur = todo.pop()
        pat = re.compile(r"outputs\.%s\." % re.escape(cur))
        for r, t in text.items():
            if r not in seen and r != cur and pat.search(t):
                seen.add(r)
                todo.append(r)
    return seen


@pytest.mark.parametrize("rid", sorted(T.T5A_ALLOW))
def test_t5a_allowlisted_rules_feed_no_total(enc, enc_x485, rid):
    enc = _enc_for(rid, enc, enc_x485)
    rule = enc.solver.rules[rid]
    assert not rule.get("payout_formula"), f"{rid} has a payout"
    down = _downstream(enc.solver, rid)
    assert "STK-TOT-001" not in down, f"{rid} reaches the stack total via {sorted(down)}"
    assert not [r for r in down if enc.solver.rules[r].get("payout_formula") and not r.startswith("LL97-")], \
        f"{rid} feeds an incentive payout: {sorted(down)}"


# --- off-grid backing for every PROVED (grid) result: shares drawn continuously at K=10 ---------------------------

def _shares(bs):
    for m in (((bs.get("private") or {}).get("project") or {}).get("measures") or []):
        if isinstance(m, dict) and "scope_share" in m:
            yield m, "scope_share"
    b = (bs.get("private") or {}).get("building") or {}
    if "commercial_share_of_mixed_use" in b:
        yield b, "commercial_share_of_mixed_use"


@settings(max_examples=400, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(seed=st.integers(0, 2**32 - 1),
       shares=st.lists(st.fractions(0, 1, max_denominator=10**6), min_size=12, max_size=12),
       slack=st.fractions(0, 2, max_denominator=1000))
def test_k10_continuous_shares(gen10, seed, shares, slack):
    e, pools = gen10
    bs = grown_state(e.solver, random.Random(seed))
    for (holder, key), fr in zip(_shares(bs), shares):
        holder[key] = str(Decimal(fr.numerator) / Decimal(fr.denominator))
    ms = ((bs.get("private") or {}).get("project") or {}).get("measures")
    costs = [Decimal(str(m["cost_usd"])) for m in ms or [] if isinstance(m, dict) and m.get("cost_usd") is not None]
    if ms is not None and costs:  # make the D14 antecedent hold: total project cost >= sum of measure costs
        bs["private"].setdefault("project", {})["total_project_cost_usd"] = str(sum(costs) * (1 + Decimal(slack.numerator) / Decimal(slack.denominator)))
    res = e.solver.solve(bs)
    # T2-cons<=upside
    assert _total(res, "conservative") <= _total(res, "upside")
    for mode, r in (("conservative", res), ("upside", res["upside"])):
        pay, nws = r["payouts"].get("CE-PAY-001"), r["payouts"].get("CE-NWS-001")
        # T8-1 payouts >= 0
        for amt in (pay, nws):
            assert amt is None or Decimal(str(amt)) >= 0
        # T2-NWS / T8-1 clause 3 under the D14 antecedent
        tpc = ((bs.get("private") or {}).get("project") or {}).get("total_project_cost_usd")
        if r["rules"].get("CE-NWS-001") == "TRUE" and nws is not None and tpc is not None and ms is not None \
                and all(isinstance(m, dict) and m.get("cost_usd") is not None for m in ms):
            ce = Decimal(str(pay)) if r["rules"].get("CE-PAY-001") == "TRUE" and pay is not None else Decimal(0)
            assert ce + Decimal(str(nws)) <= Decimal(str(tpc)) + Decimal("1e-18"), (mode, ce, nws, tpc)


def test_k10_generator_reaches_the_guards(gen10):
    """The property tests above are only as good as how often their guards fire (uniform random states never fire
    CE-PAY-001: measured 0/2000). The grown-golden generator must keep reaching them."""
    e, _ = gen10
    hit = {"pay": 0, "nws": 0, "beyond_K": 0, "mixed": 0}
    n = 300
    for seed in range(n):
        rng = random.Random(seed)
        bs = grown_state(e.solver, rng)
        for holder, key in _shares(bs):
            holder[key] = str(Decimal(rng.random()).quantize(Decimal("0.000001")))
        r = e.solver.solve(bs)
        hit["pay"] += r["rules"]["CE-PAY-001"] == "TRUE"
        hit["nws"] += r["rules"]["CE-NWS-001"] == "TRUE"
        hit["beyond_K"] += len(bs["private"]["project"]["measures"]) > K_DEFAULT["private.project.measures"]
        hit["mixed"] += Decimal(str((bs["public"].get("pluto") or {}).get("res_area") or 0)) > 0
    assert hit["pay"] >= 0.5 * n and hit["nws"] >= 0.15 * n and hit["beyond_K"] >= 0.4 * n and hit["mixed"] >= 0.15 * n, hit


# --- the T5 labels are syntactic: check each against the rule's own text ------------------------------------------
# (a Laya second opinion agreed on 14/20 and was wrong on all 6 disagreements; a pattern check is the right tool)

_LABEL_PATTERN = {T._KNOWN_GATE: r"known\(", T._PROXY: r"coalesce\(private\.[^,]+,\s*public\.", T._WARN: r"not is_(true|false)\(",
                  T._OPT_IN: r"is_true\(private\.residential\.x485_project\)"}
_OPT_IN_WINDOW = {"ANNY-WIN-001": r"if\(as_of <= date\(", "ANNY-APP-001": r"if\(as_of <= deadline",
                  "ANNY-WIN-002": r"not is_true\(private\.events\.x485_commencement > date\("}


_GATE_PATTERN = {T._ACTION: r"if\(as_of <= date\(", T._OUTCOME: r"not is_true\(private\.events\.[a-z_]+ > date\(",
                 T._D15: r"unanswered_replaces", T._D8: r"not is_false\(outputs\.CE-PAY-001\.fires\)"}


@pytest.mark.parametrize("rid", sorted(T.T5A_ALLOW) + sorted(T.T5A_GATE))
def test_t5a_label_matches_rule_text(enc, enc_x485, rid):
    import re
    enc = _enc_for(rid, enc, enc_x485)
    text = json.dumps({k: enc.solver.rules[rid].get(k) for k in ("let", "preconditions")}, default=str)
    if rid in T.T5A_GATE:
        label = T.T5A_GATE[rid]
        pat = next(p for prefix, p in _GATE_PATTERN.items() if label.startswith(prefix))
        assert re.search(pat, text), f"{rid}: label '{label[:40]}' but text {text[:300]}"
        return
    label = T.T5A_ALLOW[rid]
    pat = next(p for prefix, p in _LABEL_PATTERN.items() if label.startswith(prefix))
    assert re.search(pat, text), f"{rid}: label '{label[:40]}' but text {text[:300]}"
    if "planning/upside:" in label:
        assert re.search(_OPT_IN_WINDOW[rid], text), f"{rid}: window label but text {text[:300]}"


def test_t9_strict_floor_proved_for_every_line_under_intake():
    """The strict floor's claim (D15): every program line PROVED under intake, and the total is their sum. A slide to
    UNKNOWN (the exact two-copy query times out on the CE lines) fails here rather than reading as 'not refuted'."""
    rs = _theorems()
    t9 = {r["name"]: r for r in rs if r["theorem"] == "T9"}
    for rid in ("CE-PAY-001", "CE-NWS-001", "FT-PAY-001"):
        r = t9[f"{rid}: floor never decreases under refinement, given intake passes on the refined state"]
        assert r["status"] == "PROVED", (rid, r["status"], r.get("detail"))
        written = t9[f"{rid}: floor never decreases under refinement (as written)"]
        assert written["status"] == "PROVED" or written["detail"] == T.T9_AS_WRITTEN, (rid, written["status"])
    assert [r["status"] for r in rs if r["theorem"] == "T9-sum"] == ["PROVED"]
