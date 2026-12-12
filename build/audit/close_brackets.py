"""Close the UNKNOWN brackets left in AMBIGUITY_PRICING_MF.json by case splitting and per-line decomposition.

The pricer (ambiguity_price_mf.py) asks Z3 for max(gap) over the whole domain in one query family. Where that times out
the record is UNKNOWN with a witnessed `max` and sometimes an UNSAT `hi`. The hard part is always the same: proving
nothing lies between the true optimum and a loose bound. Here the domain is split into cases on the leaves that route
the multifamily lines (applying_program x ameep_pathway, refined by dwelling-unit band and then ameepe_pathway), and in
each case:

  line objective   U_c = the line's own max in the case (one query; if that times out, max(plus) - min(minus) in
                   the case, each a single-encoder question).
  total            total gap = sum of line gaps (every non-multifamily rule has identical terms in both encodings,
                   `other_rules_identical`), so U_c = sum over lines of each line's max IN THE CASE. Inside one case
                   the routing is fixed, which is what makes this sum tight (globally, PAYP's 85% column and PAYC
                   cannot both be on, but the global sum of line maxima pretends they can).

A case with U_c <= the best witnessed value is closed. Otherwise Z3 maximises the gap inside the case with every
proven line bound added as a lemma, starting at the top (often attained); if that still times out the case is refined.
A case that cannot be refined further stays open, and its U_c is the reported upper end. Domain: the r8 domain the
pricing ran on (Encoder.STAGED_V04 = False), so the closed brackets are the same question the pricer asked.

Every new maximiser is a concrete BuildingState certified through solve.py + intake.py on both handoffs (S3).
Queries still unresolved are written as SMT-LIB2 under blind_mf/smt2/ (cvc5 is not installed here).

    python -I build/audit/close_brackets.py --only VARIANT [--line-ms 120000 --total-ms 300000]   -> blind_mf/closed/VARIANT.json
    python -I build/audit/close_brackets.py --merge        # folds blind_mf/closed/*.json into AMBIGUITY_PRICING_MF.json
    python -I build/audit/ambiguity_price_mf.py --report-only
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import z3  # noqa: E402

import ambiguity_price_mf as P  # noqa: E402

P.Encoder.STAGED_V04 = False
SMT2 = P.OUT / "smt2"
CLOSED = P.OUT / "closed"
MF = "private.multifamily."


def _ask(s, cond, ms):
    s.push()
    s.set("timeout", ms)
    s.add(cond)
    r = s.check()
    m = s.model() if r == z3.sat else None
    s.pop()
    return r, m


def maximise(s, value, ms, hi=None, tol=P.CENT, tag=None):
    """Max of value on s. With hi (a proven upper bound) the top is tried first. Returns status/lo/hi/exact/model."""
    r, m = _ask(s, value > 0, ms)
    if r == z3.unsat:
        return {"status": "ZERO", "lo": Fraction(0), "hi": Fraction(0), "exact": True, "model": None}
    if r != z3.sat:
        return {"status": "UNKNOWN", "lo": None, "hi": hi, "exact": False, "model": None}
    lo, lm = P.frac(m.eval(value, model_completion=True)), m
    if hi is not None:
        r, m = _ask(s, value >= P.rv(hi), ms)
        if r == z3.sat:
            return {"status": "OK", "lo": P.frac(m.eval(value, model_completion=True)), "hi": hi, "exact": True, "model": m}
    else:
        while hi is None:
            T = 2 * lo + 1
            r, m = _ask(s, value >= P.rv(T), ms)
            if r == z3.sat:
                lo, lm = P.frac(m.eval(value, model_completion=True)), m
            elif r == z3.unsat:
                hi = T
            else:
                return {"status": "UNKNOWN", "lo": lo, "hi": None, "exact": False, "model": lm}
    while hi - lo > tol:
        T = (lo + hi) / 2
        r, m = _ask(s, value >= P.rv(T), ms)
        if r == z3.sat:
            lo, lm = P.frac(m.eval(value, model_completion=True)), m
        elif r == z3.unsat:
            hi = T
        else:
            if tag:
                SMT2.mkdir(parents=True, exist_ok=True)
                s.push()
                s.add(value >= P.rv(T))
                (SMT2 / f"{tag}.smt2").write_text(s.to_smt2(), encoding="utf-8")
                s.pop()
            return {"status": "UNKNOWN", "lo": lo, "hi": hi, "exact": False, "model": lm}
    exact = False
    for _ in range(4):
        r, m = _ask(s, value > P.rv(lo), ms)
        if r == z3.unsat:
            exact = True
            break
        if r != z3.sat:
            break
        lo, lm = P.frac(m.eval(value, model_completion=True)), m
    return {"status": "OK", "lo": lo, "hi": hi, "exact": exact, "model": lm}


def bound_of(res):
    """Proven upper bound from a maximise() result (None if not proven)."""
    if res["status"] == "ZERO":
        return Fraction(0)
    if res["status"] == "OK":
        return res["lo"] if res["exact"] else res["hi"]
    return res.get("hi")


def close_variant(vid, recs, line_ms, total_ms):
    spec = P.VBYID[vid]
    alt_h = P.variant_handoff(spec, Path(tempfile.mkdtemp(prefix="close_")))
    codes = {}
    mine = P.Encoder(P.V03, codes=codes)
    alt = P.Encoder(alt_h, codes=codes)
    MM, MA = mine.model(), alt.model()
    dom = P.Domain([mine, alt], bounded=True)
    L = dom.leaves
    mode_of = {pm: m for m, pm in P.MODES}

    def leaf_case(path, val):
        kind, v, k, _ = L[path]
        if val is None:
            return z3.Not(k)
        return z3.And(k, v == mine.code(val))

    def du_case(lo, hi):
        kind, v, k, _ = L[MF + "dwelling_units_in_project"]
        if lo is None:
            return z3.Not(k)
        return z3.And(k, v >= lo, v <= hi)

    prog = [(f"program={x}", leaf_case(MF + "applying_program", x)) for x in ("MFEEP", "AMEEP", None)]
    path = [(f"ameep_pathway={x}", leaf_case(MF + "ameep_pathway", x)) for x in ("comprehensive", "non_comprehensive", None)]
    du = [(f"du={a}-{b}" if a is not None else "du=unknown", du_case(a, b))
          for a, b in ((0, 4), (5, 25), (26, 100), (101, 500), (None, None))]
    epath = [(f"ameepe_pathway={x}", leaf_case(MF + "ameepe_pathway", x)) for x in ("comprehensive", "non_comprehensive", None)]
    refinements = [du, epath]

    def gap_line(mode, rid, direction):
        dm, da = P.dollars(MM[mode].rules[rid]), P.dollars(MA[mode].rules[rid])
        return (dm - da if direction == "applied_minus_alt" else da - dm), dm, da

    out = {}
    unknown = sorted((k for k, r in recs.items() if r["status"] == "UNKNOWN" and not r.get("same_terms_as")),
                     key=lambda k: k[1] == "total")
    for key in unknown:
        pm, obj, direction = key
        mode = mode_of[pm]
        rec = recs[key]
        t0 = time.time()
        lines = list(P.LINES) if obj == "total" else [obj]
        gaps = {r: gap_line(mode, r, direction)[0] for r in lines}
        gap = z3.Sum(list(gaps.values())) if obj == "total" else gaps[obj]
        best, best_m, best_case = Fraction(0), None, None
        cases = [((a, b), z3.And(ca, cb)) for a, ca in prog for b, cb in path]
        cases = [([n for n in names], c) for names, c in cases]
        log, open_cases = [], []
        while cases:
            names, c = cases.pop(0)
            sc = dom.solver(gap, c)
            sc.add(c)
            r0, _ = _ask(sc, z3.BoolVal(True), line_ms)
            if r0 == z3.unsat:
                log.append({"case": names, "U": "infeasible"})
                continue
            # per-line bounds inside the case
            lb, lemmas = {}, []
            for rid, g in gaps.items():
                sl = dom.solver(g, c)
                sl.add(c)
                res = maximise(sl, g, line_ms)
                b = bound_of(res)
                if b is None and obj != "total":
                    _, dm, da = gap_line(mode, rid, direction)
                    plus, minus = (dm, da) if direction == "applied_minus_alt" else (da, dm)
                    sp, sm = dom.solver(plus, c), dom.solver(minus, c)
                    sp.add(c)
                    sm.add(c)
                    bp, bm = bound_of(maximise(sp, plus, line_ms)), bound_of(maximise(sm, -minus, line_ms))
                    b = bp + bm if bp is not None and bm is not None else None
                if b is None:
                    gl = recs.get((pm, rid, direction))
                    b = (Fraction(gl["max"]) if gl and gl.get("exact") and gl.get("max") is not None else
                         Fraction(gl["hi"]) if gl and gl.get("hi") else None)
                lb[rid] = b
                if b is not None:
                    lemmas.append(g <= P.rv(b))
                if res["status"] == "OK" and obj != "total" and res["lo"] > best:
                    best, best_m, best_case = res["lo"], res["model"], names
            if any(b is None for b in lb.values()):
                U = None
            else:
                U = sum((b for b in lb.values() if b > 0), Fraction(0))
            entry = {"case": names, "line_bounds": {k: (P.fstr(v) if v is not None else None) for k, v in lb.items()},
                     "U": P.fstr(U) if U is not None else None}
            if U is not None and U <= best + P.CENT:
                entry["closed"] = "U <= best"
                log.append(entry)
                continue
            if obj == "total" or best_case != names:
                st = dom.solver(gap, c)
                st.add(c, *lemmas)
                res = maximise(st, gap, total_ms, hi=U, tag=f"{vid}__{pm}__{obj}__{direction}__{'_'.join(names)}")
                entry["solve"] = {"status": res["status"], "lo": P.fstr(res["lo"]) if res["lo"] is not None else None,
                                  "hi": P.fstr(res["hi"]) if res.get("hi") is not None else None, "exact": res["exact"]}
                if res["lo"] is not None and res["lo"] > best and res["model"] is not None:
                    best, best_m, best_case = res["lo"], res["model"], names
                if res["status"] in ("OK", "ZERO") and res["exact"]:
                    entry["closed"] = "exact in case"
                    log.append(entry)
                    continue
                if res.get("hi") is not None:
                    U = res["hi"] if U is None else min(U, res["hi"])
                    entry["U"] = P.fstr(U)
                    if U <= best + P.CENT:
                        entry["closed"] = "U <= best after solve"
                        log.append(entry)
                        continue
            depth = len(names) - 2
            if depth < len(refinements):
                for n2, c2 in refinements[depth]:
                    cases.append((names + [n2], z3.And(c, c2)))
                entry["refined"] = True
            else:
                entry["open"] = True
                open_cases.append(U)
            log.append(entry)
            print(f"    {vid} {key} case {names}: U={entry['U']} best={P.fstr(best)} "
                  f"{'refine' if entry.get('refined') else 'OPEN'}", flush=True)
        hi = max([best] + [u for u in open_cases if u is not None]) if all(u is not None for u in open_cases) else None
        exact = not open_cases
        new = {"status": "OK" if best > 0 or exact else "UNKNOWN", "max": P.fstr(best), "hi": P.fstr(hi) if hi is not None else None,
               "exact": exact, "why": "closed by close_brackets.py (case split + per-line decomposition)",
               "cases": log, "best_case": best_case, "seconds": round(time.time() - t0, 1)}
        if best == 0 and exact:
            new["status"] = "ZERO"
        if best_m is not None:
            m = best_m
            new["witness"] = P.witness_state([mine, alt], m)
            new["pred_applied"] = {md: {k: P.fstr(v) for k, v in d.items()} for md, d in P.predictions(MM, m).items()}
            new["pred_alt"] = {md: {k: P.fstr(v) for k, v in d.items()} for md, d in P.predictions(MA, m).items()}
            du_ = P.Domain([mine, alt], bounded=False)
            su = du_.solver(gap)
            ru, _ = _ask(su, gap >= P.rv(hi if hi is not None else best) + P.rv(P.CENT), line_ms)
            new["bounded"] = "BOUNDED" if ru == z3.unsat else ("UNBOUNDED" if ru == z3.sat else "UNKNOWN")
            pa = {md: {k: Fraction(v) for k, v in d.items()} for md, d in new["pred_applied"].items()}
            pb = {md: {k: Fraction(v) for k, v in d.items()} for md, d in new["pred_alt"].items()}
            cm, ca = P.certify_pair(new["witness"], pa, pb, alt_h)
            g = P.cert_value(cm, pm, obj) - P.cert_value(ca, pm, obj)
            if direction == "alt_minus_applied":
                g = -g
            new["cert"] = cert_record(cm, ca, g, new["max"])
        out["|".join(key)] = new
        print(f"  {vid} {key}: {new['status']} max={new['max']} hi={new['hi']} exact={new['exact']} "
              f"bounded={new.get('bounded')} cert={(new.get('cert') or {}).get('ok')} {new['seconds']}s", flush=True)
    return out


def _v04_only(f):
    """The MF form of MEASURE_COST_EXCEEDS_PROJECT_COST (v0.4 staging): not an intake error in the r8 domain."""
    return f["code"] == "MEASURE_COST_EXCEEDS_PROJECT_COST" and any("private.multifamily.measures" in p for p in f["paths"])


def cert_record(cm, ca, g, zmax):
    """S3 certificate against the r8 domain the pricing ran on, plus the v0.4-intake verdict on the same witness."""
    r8_errs = [f["code"] for f in cm.intake_errors if not _v04_only(f)]
    match = abs(g - Decimal(zmax)) <= Decimal("0.01")
    clean = not cm.mismatches and not ca.mismatches
    return {"ok": match and clean and not r8_errs, "gap": str(g), "mismatches": cm.mismatches + [f"alt: {x}" for x in ca.mismatches],
            "intake_errors_r8": r8_errs, "v04_intake_valid": not cm.intake_errors,
            "intake_errors_v04": [f["code"] for f in cm.intake_errors]}


def recert():
    """Re-run the S3 certificate on every stored closed witness (no Z3)."""
    for f in sorted(CLOSED.glob("*.json")):
        vid = f.stem
        alt_h = P.variant_handoff(P.VBYID[vid], Path(tempfile.mkdtemp(prefix="recert_")))
        d = json.loads(f.read_text(encoding="utf-8"))
        for k, new in d.items():
            if not new.get("witness"):
                continue
            pm, obj, direction = k.split("|")
            pa = {md: {kk: Fraction(v) for kk, v in x.items()} for md, x in new["pred_applied"].items()}
            pb = {md: {kk: Fraction(v) for kk, v in x.items()} for md, x in new["pred_alt"].items()}
            cm, ca = P.certify_pair(new["witness"], pa, pb, alt_h)
            g = P.cert_value(cm, pm, obj) - P.cert_value(ca, pm, obj)
            if direction == "alt_minus_applied":
                g = -g
            new["cert"] = cert_record(cm, ca, g, new["max"])
            print(vid, k, new["cert"]["ok"], new["cert"]["gap"], "v04 intake valid:", new["cert"]["v04_intake_valid"])
        f.write_text(json.dumps(d, indent=1, default=str), encoding="utf-8")


def merge():
    data = json.loads(P.JSON_OUT.read_text(encoding="utf-8"))
    n = 0
    for f in sorted(CLOSED.glob("*.json")):
        vid = f.stem
        closed = json.loads(f.read_text(encoding="utf-8"))
        v = data["variants"][vid]
        for r in v["results"]:
            k = "|".join((r.get("same_terms_as") or r["mode"], r["objective"], r["direction"]))
            k0 = "|".join((r["mode"], r["objective"], r["direction"]))
            src = closed.get(k0) or (closed.get(k) if r.get("same_terms_as") else None)
            if src is None or r.get("status") != "UNKNOWN":
                continue
            keep = {kk: r[kk] for kk in ("mode", "objective", "direction", "same_terms_as") if kk in r}
            prior = {kk: r.get(kk) for kk in ("status", "max", "hi", "seconds")}
            r.clear()
            r.update(keep)
            r.update(src)
            r["pricer_first_pass"] = prior
            n += 1
    P.JSON_OUT.write_text(json.dumps(data, indent=1, default=str), encoding="utf-8")
    print(f"merged {n} records into {P.JSON_OUT}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    ap.add_argument("--merge", action="store_true")
    ap.add_argument("--recert", action="store_true")
    ap.add_argument("--line-ms", type=int, default=120_000)
    ap.add_argument("--total-ms", type=int, default=300_000)
    a = ap.parse_args()
    if a.merge:
        return merge()
    if a.recert:
        return recert()
    data = json.loads(P.JSON_OUT.read_text(encoding="utf-8"))
    CLOSED.mkdir(parents=True, exist_ok=True)
    for vid in a.only.split(","):
        recs = {(r["mode"], r["objective"], r["direction"]): r for r in data["variants"][vid]["results"]}
        res = close_variant(vid, recs, a.line_ms, a.total_ms)
        (CLOSED / f"{vid}.json").write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
