"""T9 by random refinement, on the interpreter: the strict floor never decreases as facts arrive.

The Z3 statement of T9 (theorems.py) quantifies over every refinement; this is the same claim checked by sampling,
fast and with no solver timeouts, so it runs in `stackcheck verify` and catches a floor regression in seconds. A pair
(s, s') has s' refine s: every leaf known in s keeps its value in s', an unknown leaf may take any valid value, a list
of unknown length may become any list. Pairs whose s' fails intake (gate D14) are skipped, as in T9.

Four kinds of pair:
    sequence  a vector that pays in planning, its FATAL-edge dates partly filled at random; s forgets 1-2 of them and
              s' dates them anywhere (the shape the Z3 T9 caught on 2026-12-08: an OPEN edge later violated)
    forget    s = a golden vector with 1-6 known leaves (or whole lists) forgotten, s' = the vector itself
    forget+   as forget, then s' fills the remaining unknowns from a random donor
    random    s = a threshold-biased random state (T7's generator), s' fills its unknowns from a donor

    python -m stackcheck.t9fuzz --n 20000 --out T9FUZZ.json
"""
from __future__ import annotations

import copy
import json
from decimal import Decimal
from pathlib import Path

from .intake import check as intake_check
from .t7 import _get, _set, literal_pools, random_state
from .z3enc import Encoder

LINES = ("CE-PAY-001", "CE-NWS-001", "FT-PAY-001")
MF_LINES = ("MF-PAYP-001", "MF-PAYC-001", "MF-PAYE-001", "MF-PAYM-001")  # --lines all: those present in the rules (v0.3)
_W: dict = {}


def _floor(res, lines=LINES):
    f = res["floor"]
    return res["totals"]["floor"], {r: (f["payouts"].get(r, Decimal(0)) if f["rules"][r] == "TRUE" else Decimal(0)) for r in lines}


def _leaf_paths(enc, state):
    """Leaf paths the encoding reads that exist (known or null) in this state's list shape."""
    out = []
    for p, (kind, *_r) in enc.leaves.items():
        if kind == "len" or p == "as_of":
            continue
        if "[" in p:
            base, idx = p.split("[")[0], int(p.split("[")[1].split("]")[0])
            lst, ok = _get(state, base)
            if not ok or not isinstance(lst, list) or idx >= len(lst):
                continue
        out.append(p)
    return out


def _lists(enc):
    return [p[:-2] for p, (kind, *_r) in enc.leaves.items() if kind == "len"]


def forget(enc, rng, base):
    s = copy.deepcopy(base)
    if rng.random() < 0.2:
        lp = rng.choice(_lists(enc))
        if _get(s, lp)[1]:
            _set(s, lp, None)
        return s
    known = [p for p in _leaf_paths(enc, s) if _get(s, p)[0] is not None]
    for p in rng.sample(known, min(len(known), rng.randint(1, 6))):
        _set(s, p, None)
    return s


def refine(enc, rng, s, donor, p_fill=0.6):
    r = copy.deepcopy(s)
    for lp in _lists(enc):
        val, ok = _get(r, lp)
        if (not ok or val is None) and rng.random() < p_fill:
            dv, dok = _get(donor, lp)
            if dok and isinstance(dv, list):
                _set(r, lp, copy.deepcopy(dv))
    for p in _leaf_paths(enc, r):
        val, ok = _get(r, p)
        if val is None and rng.random() < p_fill:
            dv, dok = _get(donor, p)
            if dok and dv is not None:
                _set(r, p, copy.deepcopy(dv))
    return r


def _init(handoff, lines=LINES):
    enc = Encoder(Path(handoff))
    enc.model()  # populates enc.leaves
    lines = tuple(r for r in lines if r in enc.solver.rules)
    doc = json.loads((Path(handoff) / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))
    bases = [v["building_state"] for v in doc["vectors"]]
    fatal = sorted({e[k] for r in enc.solver.rules.values() for e in r.get("chronological_prerequisites") or []
                    if e["severity"] == "FATAL" for k in ("before", "after")})
    paid = [b for b in bases if enc.solver.solve(b)["totals"]["conservative"] > 0]
    _W.update(enc=enc, pools=literal_pools(enc), bases=bases, fatal=fatal, paid=paid, lines=lines)


def _job(seed):
    import random
    rng = random.Random(seed)
    enc, pools, bases = _W["enc"], _W["pools"], _W["bases"]
    u = rng.random()
    if u < 0.25:  # a paying state with 1-2 FATAL-edge dates unknown, then dated anywhere (the shape T9 caught 12-08)
        kind, base = "sequence", copy.deepcopy(rng.choice(_W["paid"]))
        ev = base["private"].setdefault("events", {}) or {}
        base["private"]["events"] = ev
        for e in _W["fatal"]:
            if ev.get(e) is None and rng.random() < 0.7:
                ev[e] = rng.choice(pools[1]).isoformat() if rng.random() < 0.5 else ev.get(e)
        names = rng.sample(_W["fatal"], rng.randint(1, 2))
        s = copy.deepcopy(base)
        for e in names:
            s["private"]["events"][e] = None
        s2 = copy.deepcopy(s)
        for e in names:
            s2["private"]["events"][e] = rng.choice(pools[1]).isoformat()
    elif u < 0.5:
        kind, base = "forget", rng.choice(bases)
        s, s2 = forget(enc, rng, base), base
    elif u < 0.75:
        kind, base = "forget+", rng.choice(bases)
        s = forget(enc, rng, base)
        s2 = refine(enc, rng, base, random_state(enc, rng, pools, p_unknown=0.0))
    else:
        kind = "random"
        s = random_state(enc, rng, pools)
        s2 = refine(enc, rng, s, random_state(enc, rng, pools, p_unknown=0.0))
    if any(f["severity"] == "error" for f in intake_check(s2)):
        return seed, kind, "skipped", None
    try:
        r1, r2 = enc.solver.solve(s), enc.solver.solve(s2)
    except Exception as exc:
        return seed, kind, "error", {"error": f"{type(exc).__name__}: {exc}"[:300], "s": s, "s2": s2}
    lines = _W.get("lines", LINES)
    (t1, l1), (t2, l2) = _floor(r1, lines), _floor(r2, lines)
    bad = [r for r in lines if l2[r] < l1[r]]
    if t2 < t1 or bad or t2 > r2["totals"]["conservative"]:
        return seed, kind, "violation", {"floor": [str(t1), str(t2)], "lines": {r: [str(l1[r]), str(l2[r])] for r in bad},
                                         "planning_refined": str(r2["totals"]["conservative"]), "s": s, "s2": s2}
    return seed, kind, "ok" if t1 == t2 else "rose", None


def main():
    import argparse
    import multiprocessing as mp
    import time
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=20000)
    ap.add_argument("--out", default="T9FUZZ.json")
    ap.add_argument("--workers", type=int, default=max(1, mp.cpu_count() - 2))
    ap.add_argument("--seed-offset", type=int, default=0, help="first seed; the run uses seeds [offset, offset + n)")
    ap.add_argument("--lines", default=",".join(LINES),
                    help="comma-separated program lines checked one by one (the floor total is always checked); "
                         "'all' = these plus the v0.3 multifamily lines present in the rules, as theorems.t9")
    a = ap.parse_args()
    from .handoff import handoff_dir
    handoff = str(handoff_dir())
    t0 = time.time()
    lines = tuple(a.lines.split(",")) if a.lines != "all" else LINES + MF_LINES
    from .solve import Solver
    lines = tuple(r for r in lines if r in Solver(Path(handoff)).rules)
    with mp.Pool(a.workers, initializer=_init, initargs=(handoff, lines)) as pool:
        rows = pool.map(_job, range(a.seed_offset, a.seed_offset + a.n), chunksize=50)
    tally: dict = {}
    for _s, k, outcome, _d in rows:
        tally.setdefault(k, {}).setdefault(outcome, 0)
        tally[k][outcome] += 1
    bad = [{"seed": s, "kind": k, "outcome": o, **d} for s, k, o, d in rows if o in ("violation", "error")]
    out = {"pairs": a.n, "seeds": [a.seed_offset, a.seed_offset + a.n], "lines": list(lines), "by_kind": tally, "violations": sum(1 for b in bad if b["outcome"] == "violation"),
           "errors": sum(1 for b in bad if b["outcome"] == "error"), "first": bad[:10],
           "seconds": round(time.time() - t0, 1)}
    Path(a.out).write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "first"}, indent=1))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
