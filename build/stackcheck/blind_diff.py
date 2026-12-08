"""Blind ConEd re-encoding vs mine, in Z3 (travis Q9).

Two encoders over the same leaves (shared names, shared string codes). Two diffs:
  local  per ConEd rule and mode: upstream outputs are free variables shared by both encodings, so a difference is
         attributable to that rule's own reading (a decomposition difference shows up as an unshared input).
  chain  CE-PAY-001 / CE-NWS-001 dollars and the stack total as functions of the state alone: is there a valid state
         where the two encodings pay different conservative or upside dollars?
Representation is normalised for dollars: a rule that fires at $0 and one that does not fire both pay $0.

    python -m stackcheck.blind_diff [--blind build/blind/coned_ci.gemini.yaml] [--out BLIND_Z3.json]
"""
from __future__ import annotations

import json
from decimal import Decimal, getcontext
import shutil
import tempfile
from dataclasses import asdict
from pathlib import Path

import z3

from .theorems import HANDOFF, Prover, consts, local_rule
from .z3enc import Encoder

getcontext().prec = 40
BUILD = Path(__file__).resolve().parents[1]


def encoders(blind_file):
    codes = {}
    mine = Encoder(HANDOFF, codes=codes)
    d = Path(tempfile.mkdtemp(prefix="stackcheck_blind_"))
    shutil.copy(blind_file, d / "coned_ci.yaml")
    blind = Encoder(HANDOFF, rules_dir=d, codes=codes)
    mine.model(), blind.model()
    return mine, blind


def model_state(encs, m):
    """BuildingState dict for a Z3 model over the leaves of every encoder (exact decimals, codes decoded)."""
    from datetime import timedelta
    from .t7 import _set
    from .z3enc import EPOCH
    leaves = {}
    for e in encs:
        leaves.update(e.leaves)
    rev = {v: s for s, v in encs[0].codes.items()}
    ev = lambda x: m.eval(x, model_completion=True)
    out = {"public": {"bbl": "1000000001"}, "private": {}}
    for path, (kind, v, k, extra) in sorted(leaves.items(), key=lambda kv: (kv[1][0] != "len", kv[0].count("["), kv[0])):
        if kind == "len":
            if z3.is_true(ev(k)):
                n = ev(v).as_long()
                rec = any(p.startswith(path[:-2] + "[0].") for p in leaves)
                _set(out, path[:-2], [{} if rec else None for _ in range(n)])
            else:
                _set(out, path[:-2], None)
            continue
        if not z3.is_true(ev(k)):
            continue
        val = ev(v)
        if kind == "tri":
            x = z3.is_true(val)
        elif kind in ("num", "int"):
            fr = val.as_fraction()
            x = int(fr) if kind == "int" else str(Decimal(fr.numerator) / Decimal(fr.denominator))
        elif kind == "date":
            x = (EPOCH + timedelta(days=val.as_long())).isoformat()
        else:
            x = rev.get(val.as_long(), f"<code {val.as_long()}>")
        if "[" in path:
            _set(out, path, x)  # only lands inside an existing item (list length decides)
        else:
            _set(out, path, x)
    return out


def trace(mine, blind, m):
    """Run both interpreters on the witness state; every rule whose status or payout differs, in rule order."""
    bs = model_state([mine, blind], m)
    a, b = mine.solver.solve(bs), blind.solver.solve(bs)
    diffs = []
    for mode, ra, rb in (("CONS", a, b), ("UP", a["upside"], b["upside"])):
        for rid in mine.solver.order:
            sa, sb = ra["rules"].get(rid), rb["rules"].get(rid)
            pa, pb = ra["payouts"].get(rid), rb["payouts"].get(rid)
            if sa != sb or (pa != pb and not (pa in (None, 0) and pb in (None, 0))):
                diffs.append(f"{mode} {rid}: mine {sa} {pa if pa is not None else ''} | blind {sb} {pb if pb is not None else ''}".strip())
        diffs.append(f"{mode} total: mine {(a if mode == 'CONS' else a)['totals']['conservative' if mode == 'CONS' else 'upside']}"
                     f" | blind {b['totals']['conservative' if mode == 'CONS' else 'upside']}")
    return diffs


def _kleene(tf):
    return {(True, False): "TRUE", (False, True): "FALSE", (False, False): "PENDING"}.get(tuple(tf), "BOTH")


def _input_constraints(inputs):
    """Free upstream inputs are another rule's outcome: Kleene-consistent bools, non-negative numbers."""
    cs, show, done = [], {}, set()
    for sv in inputs:
        key = (sv.t if sv.kind == "bool" else sv.v).get_id()
        if key in done:
            continue
        done.add(key)
        name = str(sv.t)[:-2] if sv.kind == "bool" else str(sv.v)
        if sv.kind == "bool":
            cs.append(z3.Not(z3.And(sv.t, sv.f)))
            show[name] = z3.If(sv.t, z3.IntVal(1), z3.If(sv.f, z3.IntVal(0), z3.IntVal(-1)))  # 1 TRUE, 0 FALSE, -1 PENDING
        elif sv.kind == "num":
            cs.append(z3.Implies(sv.k, sv.v >= 0))
            show[name] = z3.If(sv.k, sv.v, z3.RealVal(-1))  # -1 = UNKNOWN
        else:
            show[name] = z3.If(sv.k, sv.v, z3.IntVal(-1))
    return cs, show


def _dollars(rt):
    return z3.If(rt.t, rt.payout.v, 0)


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--blind", default=str(BUILD / "blind" / "coned_ci.gemini.yaml"))
    ap.add_argument("--out", default="BLIND_Z3.json")
    a = ap.parse_args()
    mine, blind = encoders(a.blind)
    P = Prover(mine, 5000)
    PB = Prover(blind, 5000)
    P._vs = {t: P._vs[t] + PB._vs[t] for t in P._vs}  # valid_state of both encoders' leaves
    P.by_const.update(PB.by_const)
    P.leaves.update(blind.leaves)
    out = []
    ce = [r for r in mine.solver.order if r.startswith("CE-")]
    for mode in ("CONSERVATIVE", "UPSIDE"):
        for rid in ce:
            a_rt, a_in = local_rule(mine, rid, mode)
            b_rt, b_in = local_rule(blind, rid, mode)
            extra, show_in = _input_constraints(a_in + b_in)
            outcome = (a_rt.t, a_rt.f, b_rt.t, b_rt.f)
            same = z3.And(a_rt.t == b_rt.t, a_rt.f == b_rt.f)
            seen = []  # one witness per distinct (mine, blind) outcome pattern
            for _ in range(8):
                cons = z3.Or(same, *[z3.And([o == z3.BoolVal(v) for o, v in zip(outcome, pat)]) for pat in seen])
                r = P.check("blind-local-status", rid, mode, z3.BoolVal(True), cons, extra=extra,
                            show={"mine.t": a_rt.t, "mine.f": a_rt.f, "blind.t": b_rt.t, "blind.f": b_rt.f, **show_in})
                if r.status != "COUNTEREXAMPLE":
                    if not seen:
                        out.append(r)
                    break
                pat = tuple(r.cex[f"=> {k}"] == "True" for k in ("mine.t", "mine.f", "blind.t", "blind.f"))
                r.detail = f"pattern {_kleene(pat[:2])} (mine) vs {_kleene(pat[2:])} (blind)"
                out.append(r)
                seen.append(pat)
            if a_rt.has_payout and b_rt.has_payout:
                for direction, cons in (("mine > blind", _dollars(a_rt) <= _dollars(b_rt)),
                                        ("mine < blind", _dollars(a_rt) >= _dollars(b_rt))):
                    r = P.check("blind-local-dollars", rid, mode, z3.BoolVal(True), cons, extra=extra,
                                show={"mine $": _dollars(a_rt), "blind $": _dollars(b_rt), **show_in})
                    r.detail = direction
                    out.append(r)
        ma, mb = mine.model()[mode], blind.model()[mode]
        pairs = [(rid, _dollars(ma.rules[rid]), _dollars(mb.rules[rid]), ma.rules[rid].t, mb.rules[rid].t)
                 for rid in ("CE-PAY-001", "CE-NWS-001")] + [("STK-TOT-001 total", ma.total, mb.total, None, None)]
        for name, da, db, ta, tb in pairs:
            for direction, cons in (("mine > blind", da <= db), ("mine < blind", da >= db)):
                show = {"mine $": da, "blind $": db}
                if ta is not None:
                    show.update({"mine status t": ta, "blind status t": tb})
                r = P.check("blind-chain-dollars", name, mode, z3.BoolVal(True), cons, show=show)
                r.detail = direction
                if r.status == "COUNTEREXAMPLE":
                    r.cex["trace"] = trace(mine, blind, P.last_model)
                out.append(r)
    for r in out:
        print(r.theorem, r.mode, r.name, r.status, r.seconds)
    Path(a.out).write_text(json.dumps([asdict(r) for r in out], indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
