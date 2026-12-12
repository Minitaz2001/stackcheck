"""T7 equivalence: the Z3 encoding equals the Python interpreter, key by key, on concrete states.

Compared per mode: every rule status, every edge, every output, every payout of a TRUE payout rule, the total.
Numbers: the Z3 rational, rounded half-even to 28 significant digits, must equal the interpreter's Decimal (gate).
"""
from __future__ import annotations

import decimal
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction

import z3

from .dsl import UNKNOWN
from .z3enc import EDGE_NAME, EPOCH, Encoder, TermEval

CTX = decimal.Context(prec=28, rounding=decimal.ROUND_HALF_EVEN)


def q28(fr: Fraction) -> Decimal:
    return CTX.divide(Decimal(fr.numerator), Decimal(fr.denominator))


def _status(t, f):
    return "TRUE" if t else "FALSE" if f else "PENDING"


def _sv_value(sv, ev):
    """Concrete Python value of a symbolic SV under TermEval `ev` (UNKNOWN when not known)."""
    if sv.kind == "null":
        return UNKNOWN
    if sv.kind == "bool":
        return True if ev(sv.t) else False if ev(sv.f) else UNKNOWN
    if sv.kind in ("num", "date", "str"):
        if not ev(sv.k):
            return UNKNOWN
        x = ev(sv.v)
        if sv.kind == "num":
            return ("num", x)
        if sv.kind == "date":
            return EPOCH + timedelta(days=int(x))
        return ("str", int(x))
    if sv.kind == "list":
        if not ev(sv.k):
            return UNKNOWN
        n = int(ev(sv.n))
        return ("list", [_sv_value(it, ev) for it in sv.items[:n]])
    return ("other", sv.kind)


def _same(py, sym, enc):
    py = UNKNOWN if py is None else py  # a null list item inside an output list is UNKNOWN
    if py is UNKNOWN or sym is UNKNOWN:
        return py is sym
    if isinstance(sym, tuple) and sym[0] == "num":
        return isinstance(py, Decimal) and q28(sym[1]) == CTX.plus(py)
    if isinstance(sym, tuple) and sym[0] == "str":
        return isinstance(py, str) and enc.codes.get(py) == sym[1]
    if isinstance(sym, tuple) and sym[0] == "list":
        return isinstance(py, list) and len(py) == len(sym[1]) and all(_same(a, b, enc) for a, b in zip(py, sym[1]))
    if isinstance(sym, bool):
        return py is sym
    if isinstance(sym, date):
        return py == sym
    return False


def compare(enc: Encoder, building_state, res=None):
    """List of mismatches between the interpreter and the encoding on one state."""
    res = res or enc.solver.solve(building_state)
    ev = TermEval(enc.concretize(building_state))
    models = enc.model()
    bad = []
    for mode, py in (("FLOOR", res["floor"]), ("CONSERVATIVE", res), ("UPSIDE", res["upside"])):
        run = models[mode]
        for rid, rt in run.rules.items():
            st = _status(ev(rt.t), ev(rt.f))
            if py["rules"][rid] != st:
                bad.append(f"{mode} rules[{rid}]: py {py['rules'][rid]}, z3 {st}")
            if rt.has_payout and st == "TRUE":
                got = _sv_value(rt.payout, ev)
                if not _same(py["payouts"].get(rid, UNKNOWN), got, enc):
                    bad.append(f"{mode} payouts[{rid}]: py {py['payouts'].get(rid)}, z3 {got}")
            for key, sv in rt.outputs.items():
                got = _sv_value(sv, ev)
                pv = py["outputs"].get(f"{rid}.{key}", UNKNOWN)
                if not _same(pv, got, enc):
                    bad.append(f"{mode} outputs[{rid}.{key}]: py {pv!r}, z3 {got!r}")
            if mode == "CONSERVATIVE" or "edges" in py:
                for key, term in rt.edges.items():
                    got = EDGE_NAME[int(ev(term))]
                    if py["edges"].get(key) != got:
                        bad.append(f"{mode} edges[{key}]: py {py['edges'].get(key)}, z3 {got}")
        tot = q28(ev(run.total))
        want = res["totals"][mode.lower()]
        if tot != CTX.plus(want):
            bad.append(f"{mode} total: py {want}, z3 {tot}")
    return bad


def z3_check(enc: Encoder, building_state, terms):
    """Cross-check TermEval against Z3 itself: model-evaluate `terms` with every leaf fixed."""
    sub = enc.concretize(building_state)
    s = z3.Solver()
    for c, v in sub.items():
        s.add(c == v)
    assert s.check() == z3.sat
    m = s.model()
    ev = TermEval(sub)
    out = []
    for t in terms:
        zv = m.eval(t, model_completion=True)
        pv = ev(t)
        zp = (True if z3.is_true(zv) else False) if z3.is_bool(zv) else Fraction(str(zv.as_fraction() if z3.is_rational_value(zv) else zv.as_long()))
        if zp != pv:
            out.append((str(t)[:80], zp, pv))
    return out


# ---------------------------------------------------------------------------
# random states, biased toward every threshold the rules mention
# ---------------------------------------------------------------------------

def literal_pools(enc: Encoder):
    """Numeric and date literals from rules and params, each with its neighbours (±0.01, ±1, ±1 day)."""
    import re
    from datetime import date as _date
    nums, dates = set(), set()
    for rid, r in enc.solver.rules.items():
        text = json.dumps({k: r.get(k) for k in ("let", "preconditions", "exceptions", "payout_formula", "caps",
                                                 "outputs", "effective_window")}, default=str)
        for m in re.finditer(r"(?<![\w.\-])(\d+(?:\.\d+)?)(?![\w.\-])", text):
            nums.add(Decimal(m.group(1)))
        for m in re.finditer(r"(\d{4}-\d{2}-\d{2})", text):
            dates.add(_date.fromisoformat(m.group(1)))
    for params in enc.solver.params.values():
        stack = [params]
        while stack:
            p = stack.pop()
            for v in p.values():
                if isinstance(v, dict):
                    stack.append(v)
                elif isinstance(v, Decimal):
                    nums.add(v)
    npool = sorted({x + d for x in nums for d in (Decimal("-1"), Decimal("-0.01"), Decimal(0), Decimal("0.01"), Decimal(1))
                    if x + d >= 0} | {Decimal(0), Decimal("0.5"), Decimal(1)})
    dpool = sorted({d + timedelta(days=k) for d in dates for k in (-1, 0, 1)})
    return npool, dpool


import json  # noqa: E402  (used by literal_pools)


def random_state(enc: Encoder, rng, pools, p_unknown=0.25):
    """One BuildingState dict covering every leaf the encoding reads, values from the threshold pools."""
    npool, dpool = pools
    rate_ids = list(enc.solver.rates)
    espm = sorted({t for rows in enc.solver.factors.values() for t in rows})
    out = {"public": {}, "private": {}}

    def put(path, val):
        parts = path.replace("]", "").split(".")
        cur = out
        for i, part in enumerate(parts):
            name, _, idx = part.partition("[")
            last = i == len(parts) - 1
            if idx:
                lst = cur.setdefault(name, [])
                while len(lst) <= int(idx):
                    lst.append({})
                if last:
                    lst[int(idx)] = val
                else:
                    cur = lst[int(idx)]
            elif last:
                cur[name] = val
            else:
                cur = cur.setdefault(name, {})

    lens = {}
    for path, (kind, v, k, extra) in enc.leaves.items():
        if kind == "len":
            base = path[:-2]
            lens[base] = None if rng.random() < 0.15 else rng.randint(0, extra)
    for base, n in lens.items():
        put(base, None if n is None else [])
    for path, (kind, v, k, extra) in sorted(enc.leaves.items()):
        if kind == "len":
            continue
        base = path.split("[")[0] if "[" in path else None
        if base is not None:
            n = lens.get(base)
            idx = int(path.split("[")[1].split("]")[0])
            if n is None or idx >= n:
                continue
        if path == "as_of":
            put(path, rng.choice(dpool).isoformat())
            continue
        if rng.random() < p_unknown and not path.endswith(".rate_id"):
            if base is None or "." in path.split("]")[-1]:
                put(path, None)
                continue
        leaf = path.rsplit(".", 1)[-1]
        if kind == "tri":
            put(path, rng.random() < 0.5)
        elif kind == "num":
            x = rng.choice(npool) if rng.random() < 0.8 else Decimal(rng.randint(0, 2_000_000))
            if "share" in leaf:
                x = rng.choice([Decimal(0), Decimal("0.01"), Decimal("0.2"), Decimal("0.25"), Decimal("0.5"), Decimal("0.6"), Decimal("0.99"), Decimal(1)])
            put(path, str(x.quantize(Decimal("0.01")) if "usd" in leaf else x))
        elif kind == "int":
            put(path, int(rng.choice([0, 1, 2, 3, 4, 2024, 2025, 2026, 2030, 2035])) if "year" in leaf or "pathways" in path else rng.randint(0, 4))
        elif kind == "date":
            put(path, rng.choice(dpool).isoformat())
        elif kind == "enum":
            put(path, rng.choice(extra))
        elif leaf == "rate_id":
            put(path, rng.choice(rate_ids))
        elif leaf == "espm_type":
            put(path, rng.choice(espm + ["Unlisted type"]))
        elif leaf == "gas_service_class":
            put(path, rng.choice(["SC-14", "SC-2", "SC-9", "negotiated"]))
        else:
            put(path, f"s{rng.randint(0, 3)}")
    # list items that are records need a dict even when every field was left unknown
    for base, n in lens.items():
        if n:
            node = out
            for part in base.split("."):
                node = node.setdefault(part, {}) if isinstance(node, dict) else node
    if "as_of" not in out:
        out["as_of"] = rng.choice(dpool).isoformat()
    out["public"].setdefault("bbl", "1000000001")
    return out


def _get(d, path):
    cur = d
    for part in path.replace("]", "").split("."):
        name, _, idx = part.partition("[")
        if not isinstance(cur, dict) or name not in cur:
            return None, False
        cur = cur[name]
        if idx:
            if not isinstance(cur, list) or int(idx) >= len(cur):
                return None, False
            cur = cur[int(idx)]
    return cur, True


def _set(d, path, val):
    parts = path.replace("]", "").split(".")
    cur = d
    for i, part in enumerate(parts):
        name, _, idx = part.partition("[")
        last = i == len(parts) - 1
        if idx:
            lst = cur.get(name)
            if not isinstance(lst, list) or int(idx) >= len(lst):
                return False
            if last:
                lst[int(idx)] = val
                return True
            cur = lst[int(idx)]
            if not isinstance(cur, dict):
                return False
        elif last:
            cur[name] = val
            return True
        else:
            if not isinstance(cur.get(name), dict):
                cur[name] = {}
            cur = cur[name]
    return False


def perturbed_state(enc: Encoder, rng, pools, bases):
    """A golden vector's state with 1-4 leaves (or one whole list) overwritten from a uniform random state."""
    import copy
    base = copy.deepcopy(rng.choice(bases))
    donor = random_state(enc, rng, pools)
    lists = [p[:-2] for p, (kind, *_r) in enc.leaves.items() if kind == "len"]
    if rng.random() < 0.2:
        lp = rng.choice(lists)
        val, ok = _get(donor, lp)
        _set(base, lp, copy.deepcopy(val))
    else:
        flat = [p for p, (kind, *_r) in enc.leaves.items() if kind != "len" and "[" not in p]
        flat += [p for p, (kind, *_r) in enc.leaves.items() if kind != "len" and "[" in p and _get(base, p)[1] is not None]
        for p in rng.sample(flat, rng.randint(1, 4)):
            val, ok = _get(donor, p)
            _set(base, p, copy.deepcopy(val) if ok else None)
    return base


# ---------------------------------------------------------------------------
# CLI: python -m stackcheck.t7 --n 10000 --out T7.json [--rules DIR]
# ---------------------------------------------------------------------------

_W = {}


def _init(handoff, rules_dir):
    from pathlib import Path as _P
    enc = Encoder(_P(handoff), rules_dir=rules_dir)
    enc.model()
    bases = [v["building_state"] for v in json.loads((_P(handoff) / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))["vectors"]]
    _W.update(enc=enc, pools=literal_pools(enc), bases=bases)


def _job(seed):
    import random
    rng = random.Random(seed)
    enc = _W["enc"]
    kind = "uniform" if rng.random() < 0.3 else "perturbed"
    bs = random_state(enc, rng, _W["pools"]) if kind == "uniform" else perturbed_state(enc, rng, _W["pools"], _W["bases"])
    try:
        bad = compare(enc, bs)
    except Exception as exc:  # an interpreter type error on a random state is reported, not hidden
        return seed, kind, [f"error {type(exc).__name__}: {exc}"[:300]], None
    return seed, kind, bad, (bs if bad else None)


def main():
    import argparse
    import multiprocessing as mp
    import time
    from pathlib import Path as _P
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=10000)
    ap.add_argument("--out", default="T7.json")
    ap.add_argument("--rules", default=None)
    ap.add_argument("--workers", type=int, default=max(1, mp.cpu_count() - 2))
    ap.add_argument("--seed-offset", type=int, default=0, help="first seed; the run uses seeds [offset, offset + n)")
    ap.add_argument("--skip-vectors", action="store_true", help="skip the golden vectors (chunked runs compare them once)")
    a = ap.parse_args()
    from .handoff import handoff_dir
    handoff = str(handoff_dir())
    t0 = time.time()
    _init(handoff, a.rules)
    enc = _W["enc"]
    vec_bad = {}
    for v in ([] if a.skip_vectors else json.loads((_P(handoff) / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))["vectors"]):
        b = compare(enc, v["building_state"])
        if b:
            vec_bad[v["id"]] = b
    with mp.Pool(a.workers, initializer=_init, initargs=(handoff, a.rules)) as pool:
        rows = pool.map(_job, range(a.seed_offset, a.seed_offset + a.n), chunksize=50)
    bad = [{"seed": s, "kind": k, "mismatches": b, "state": st} for s, k, b, st in rows if b]
    kinds = {}
    for _s, k, _b, _st in rows:
        kinds[k] = kinds.get(k, 0) + 1
    out = {"vectors": 0 if a.skip_vectors else len(json.loads((_P(handoff) / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))["vectors"]),
           "vector_mismatches": vec_bad, "random_states": a.n, "seeds": [a.seed_offset, a.seed_offset + a.n],
           "by_kind": kinds, "random_mismatches": len(bad),
           "first_mismatches": bad[:20], "seconds": round(time.time() - t0, 1), "rules_dir": a.rules,
           "leaves": len(enc.leaves), "K": enc.K}
    _P(a.out).write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "first_mismatches"}, indent=1, default=str))


if __name__ == "__main__":
    main()
