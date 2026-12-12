"""P4 verifier suite: theorems over the Z3 encoding (stackcheck.z3enc).

Every check is reported as one of
  PROVED          unsat(valid_state ∧ antecedent ∧ ¬consequent), and sat(valid_state ∧ antecedent) (non-vacuity)
  PROVED (grid)   same, after fixing every share leaf in the query to the gate's grid (nonlinear fallback)
  VACUOUS         unsat(valid_state ∧ antecedent): the proof would be empty, so it is never reported as PROVED
  COUNTEREXAMPLE  a model of valid_state ∧ antecedent ∧ ¬consequent, rendered as BuildingState leaves
  UNKNOWN         the solver timed out on every route
A theorem names the rules it is about (unlike the interpreter and the encoding, which name none); the query only
contains the terms of those rules and the leaves they read, and valid_state is sliced to those leaves.

    python -m stackcheck.theorems [--rules DIR] [--out THEOREMS.json]
"""
from __future__ import annotations

import itertools
import json
import random
import re
import time
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path

import z3

from .z3enc import EDGE, FALSE, SV, TRUE, Encoder, boolv, num

GRID = ["0", "0.01", "0.25", "0.5", "0.6", "0.75", "0.99", "1"]
SHARE_LEAVES = ("scope_share", "commercial_share_of_mixed_use")
from .handoff import handoff_dir
HANDOFF = handoff_dir()


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def consts(*es):
    seen, out, stack = set(), set(), [e for e in es if e is not None]
    while stack:
        x = stack.pop()
        if not z3.is_expr(x):
            continue
        i = x.get_id()
        if i in seen:
            continue
        seen.add(i)
        if z3.is_const(x) and x.decl().kind() == z3.Z3_OP_UNINTERPRETED:
            out.add(x)
        else:
            stack.extend(x.children())
    return out


def prime(c):
    return z3.Const(c.decl().name() + "'", c.sort())


@dataclass
class Result:
    theorem: str
    name: str
    mode: str
    status: str
    method: str = "exact"
    detail: str = ""
    cex: dict = field(default_factory=dict)
    seconds: float = 0.0
    tier: str = "domain"
    attempts: list = field(default_factory=list)  # T9: each method tried, in order ({method, status, seconds, detail})


class Prover:
    def __init__(self, enc: Encoder, timeout_ms=5000):
        self.enc = enc
        self.timeout = timeout_ms
        self._vs = {t: [(c, consts(c)) for c in enc.valid_state(t)] for t in ("schema", "domain")}
        self.by_const = {}
        self.leaves = dict(enc.leaves)
        for path, (kind, v, k, extra) in enc.leaves.items():
            self.by_const[v.get_id()] = (path, "v", kind)
            self.by_const[k.get_id()] = (path, "k", kind)

    def vs(self, tier, qc, copy2=None):
        out = [c for c, cs in self._vs[tier] if cs & qc]
        if copy2 is not None:
            out += [z3.substitute(c, copy2) for c, cs in self._vs[tier] if cs & qc]
        return out

    def _solve(self, cs):
        s = z3.Solver()
        s.set("timeout", self.timeout)
        s.add(*cs)
        r = s.check()
        return r, (s.model() if r == z3.sat else None)

    def render(self, m, qc, show=None):
        out = {}
        for c in sorted(qc, key=lambda c: c.decl().name()):
            meta = self.by_const.get(c.get_id())
            if meta is None or meta[1] != "v":
                continue
            path, _, kind = meta
            kc = self.leaves[path][2]
            if kind == "len":
                known = z3.is_true(m.eval(kc, model_completion=True))
                out[path[:-2] + " (length)"] = str(m.eval(c, model_completion=True)) if known else "UNKNOWN (list)"
                continue
            known = z3.is_true(m.eval(kc, model_completion=True))
            if not known:
                out[path] = "UNKNOWN"
                continue
            val = m.eval(c, model_completion=True)
            if kind == "date":
                from .z3enc import EPOCH
                from datetime import timedelta
                out[path] = (EPOCH + timedelta(days=val.as_long())).isoformat()
            elif kind in ("str", "enum"):
                rev = {v: s for s, v in self.enc.codes.items()}
                out[path] = rev.get(val.as_long(), f"<code {val.as_long()}>")
            elif kind == "tri":
                out[path] = z3.is_true(val)
            else:
                out[path] = str(val.as_decimal(6)) if z3.is_rational_value(val) or z3.is_algebraic_value(val) else str(val)
        for name, term in (show or {}).items():
            out["=> " + name] = str(m.eval(term, model_completion=True))
        return out

    def check(self, theorem, name, mode, ante, cons, tier="domain", extra=(), show=None, copy2=None, grid=True):
        t0 = time.time()
        qc = consts(ante, cons, *extra)
        base = self.vs(tier, qc, copy2) + list(extra)
        res = self._route(base, ante, cons)
        method = "exact"
        if res[0] == "UNKNOWN" and grid:
            res, method = self._grid(base, ante, cons, qc, copy2), "grid"
        status, m = res
        self.last_model = m
        r = Result(theorem, name, mode, status if not (status == "PROVED" and method == "grid") else "PROVED (grid)",
                   method, tier=tier)
        if status == "COUNTEREXAMPLE":
            r.cex = self.render(m, qc, show)
            if copy2 is not None:  # the refined copy: show only the leaves whose value differs from copy 1
                for c, c2 in copy2:
                    meta = self.by_const.get(c.get_id())
                    if meta is None or meta[1] != "v":
                        continue
                    path = meta[0]
                    k1 = z3.is_true(m.eval(self.leaves[path][2], model_completion=True))
                    k2c = next((b for a, b in copy2 if a.eq(self.leaves[path][2])), None)
                    k2 = z3.is_true(m.eval(k2c, model_completion=True)) if k2c is not None else k1
                    v1, v2 = m.eval(c, model_completion=True), m.eval(c2, model_completion=True)
                    if k1 != k2 or (k2 and not v1.eq(v2)):
                        r.cex[f"{path} (refined)"] = self.render_value(path, v2) if k2 else "UNKNOWN"
        r.seconds = round(time.time() - t0, 2)
        return r

    def render_value(self, path, val):
        kind = self.leaves[path][0]
        if kind == "date":
            from datetime import timedelta
            from .z3enc import EPOCH
            return (EPOCH + timedelta(days=val.as_long())).isoformat()
        if kind in ("str", "enum"):
            rev = {v: s for s, v in self.enc.codes.items()}
            return rev.get(val.as_long(), f"<code {val.as_long()}>")
        if kind == "tri":
            return z3.is_true(val)
        return str(val)

    def _route(self, base, ante, cons):
        w, _ = self._solve(base + [ante])
        if w == z3.unsat:
            return "VACUOUS", None
        r, m = self._solve(base + [ante, z3.Not(cons)])
        if r == z3.unsat:
            return ("PROVED", None) if w == z3.sat else ("UNKNOWN", None)
        if r == z3.sat:
            return "COUNTEREXAMPLE", m
        return "UNKNOWN", None

    def _grid(self, base, ante, cons, qc, copy2):
        shares = [c for c in qc if self.by_const.get(c.get_id(), ("", "", ""))[1] == "v"
                  and self.by_const[c.get_id()][0].rsplit(".", 1)[-1] in SHARE_LEAVES]
        if copy2 is not None:
            shares += [copy2_c for c in shares for (orig, copy2_c) in copy2 if orig.eq(c)]
        if not shares:
            return "UNKNOWN", None
        combos = [[g] * len(shares) for g in GRID]
        rng = random.Random(0)
        combos += [[rng.choice(GRID) for _ in shares] for _ in range(24)]
        any_unknown = False
        for combo in combos:
            sub = [(c, z3.RealVal(g)) for c, g in zip(shares, combo)]
            fix = lambda e: z3.substitute(e, sub)
            r = self._route([fix(b) for b in base], fix(ante), fix(cons))
            if r[0] == "COUNTEREXAMPLE":
                return r
            if r[0] == "UNKNOWN":
                any_unknown = True
        return ("UNKNOWN", None) if any_unknown else ("PROVED", None)


# ---------------------------------------------------------------------------
# local (single-rule) encoding with free upstream inputs, for T5a
# ---------------------------------------------------------------------------

def local_rule(enc: Encoder, rid: str, mode: str):
    full = enc.model()[mode]
    inputs = []

    def fresh_like(src: SV, tag):
        if src.kind == "bool":
            sv = boolv(z3.Bool(tag + ".t"), z3.Bool(tag + ".f"))
        elif src.kind == "num":
            sv = num(z3.Real(tag), z3.Bool(tag + "?"))
        elif src.kind in ("date", "str"):
            sv = SV(src.kind, v=z3.Int(tag), k=z3.Bool(tag + "?"))
        else:
            return src  # lists and records stay functions of the leaves (which are refined)
        inputs.append(sv)
        return sv

    class Row(dict):
        def __init__(self, dep):
            super().__init__()
            self.dep = dep

        def get(self, key, default=None):
            if not dict.__contains__(self, key):
                dr = full.rules[self.dep]
                src = {"fires": boolv(dr.t, dr.f), "payout": dr.payout}.get(key) or dr.outputs.get(key)
                if src is None:
                    return default
                self[key] = fresh_like(src, f"in:{rid}:{self.dep}.{key}")
            return dict.__getitem__(self, key)

    class Res(dict):
        def __contains__(self, k):
            return k in full.rules

        def __getitem__(self, k):
            if not dict.__contains__(self, k):
                dict.__setitem__(self, k, Row(k))
            return dict.__getitem__(self, k)

    rt = enc._eval_rule(rid, Res(), mode)
    return rt, inputs


def refinement(enc: Encoder, qc, inputs, pairs, only=None):
    """Copy 2 refines copy 1: every leaf known in copy 1 is known in copy 2 with the same value. `only`: restrict
    refinement to leaves whose path passes the filter; other leaves are equal in both copies."""
    p = {c.get_id(): c2 for c, c2 in pairs}
    cs = []
    for path, (kind, v, k, extra) in enc.leaves.items():
        if v not in qc and k not in qc:
            continue
        v2, k2 = p.get(v.get_id(), v), p.get(k.get_id(), k)
        if only is None or only(path):
            cs.append(z3.Implies(k, z3.And(k2, v2 == v)))
        else:
            cs += [k2 == k, v2 == v]
    for sv in inputs:
        if sv.kind == "bool":
            t2, f2 = p.get(sv.t.get_id(), sv.t), p.get(sv.f.get_id(), sv.f)
            cs += [z3.Implies(sv.t, t2), z3.Implies(sv.f, f2), z3.Not(z3.And(sv.t, sv.f)), z3.Not(z3.And(t2, f2))]
        else:
            v2, k2 = p.get(sv.v.get_id(), sv.v), p.get(sv.k.get_id(), sv.k)
            cs.append(z3.Implies(sv.k, z3.And(k2, v2 == sv.v)))
    return cs


# ---------------------------------------------------------------------------
# theorems
# ---------------------------------------------------------------------------

def t1(enc, P):
    out = []
    for mode, run in enc.model().items():
        for rid, rt in run.rules.items():
            fatal = [k for k in rt.edges if k.endswith(":FATAL")]
            if fatal:
                out.append(P.check("T1", rid, mode, rt.t, z3.And([rt.edges[k] != EDGE["VIOLATED"] for k in fatal]), tier="schema"))
    return out


def t2_caps(enc, P):
    out = []
    for mode, run in enc.model().items():
        for rid, rt in run.rules.items():
            if rt.has_payout and rt.caps:
                out.append(P.check("T2-caps", rid, mode, rt.t, z3.And([rt.payout.v <= c.v for c in rt.caps]), tier="schema"))
    return out


def t2_stk(enc, P):
    out = []
    deps = sorted(enc.solver._compiled["STK-TOT-001"]["deps"])
    for mode, run in enc.model().items():
        tot = run.rules["STK-TOT-001"]
        parts = [z3.If(run.rules[d].t, run.rules[d].payout.v, 0) for d in deps if run.rules[d].has_payout]
        out.append(P.check("T2-STK", "STK-TOT-001", mode, tot.t, tot.payout.v <= z3.Sum(parts), tier="schema"))
    return out


D14 = ("D14: false of the rules as written. CE-PAY-001 is capped by eligible measure cost, CE-NWS-001 by total project "
       "cost, and nothing ties the two inputs together. Holds under the antecedent sum(measure cost) <= total project "
       "cost (the next result)")


def t2_nws(enc, P, extra_name="", extra=()):
    out = []
    for mode, run in enc.model().items():
        nws, pay = run.rules["CE-NWS-001"], run.rules["CE-PAY-001"]
        tpc = enc.state_path(("private", "project", "total_project_cost_usd"))
        cons = z3.And(tpc.k, z3.If(pay.t, pay.payout.v, 0) + nws.payout.v <= tpc.v)
        show = {"CE-PAY-001.payout": pay.payout.v, "CE-NWS-001.payout": nws.payout.v}
        r = P.check("T2-NWS", "CE-NWS-001 (as written)" + extra_name, mode, nws.t, cons, extra=extra, show=show)
        if r.status == "COUNTEREXAMPLE":
            r.detail = D14
        out.append(r)
        out.append(P.check("T2-NWS", "CE-NWS-001 given sum(measure cost) <= total project cost" + extra_name, mode,
                           nws.t, cons, extra=tuple(extra) + (enc.cost_consistency(),), show=show))
    return out


def t2_cons_le_up(enc, P):
    m = enc.model()
    return [P.check("T2-cons<=upside", "STK-TOT-001", "both", TRUE, m["CONSERVATIVE"].total <= m["UPSIDE"].total,
                    show={"conservative": m["CONSERVATIVE"].total, "upside": m["UPSIDE"].total})]


def t2_floor_le_cons(enc, P):
    m = enc.model()
    return [P.check("T2-floor<=conservative", "STK-TOT-001", "both", TRUE, m["FLOOR"].total <= m["CONSERVATIVE"].total,
                    show={"floor": m["FLOOR"].total, "conservative": m["CONSERVATIVE"].total})]


T9_AS_WRITTEN = ("as written, without the intake antecedent: a completion dated before its own install lets a later "
                 "install date flip CE-TIME-001 / CE-NWS-004 to FALSE; intake flags that input (COMPLETION_BEFORE_INSTALL), "
                 "and the next result holds under it")


T9_LINES = ("CE-PAY-001", "CE-NWS-001", "FT-PAY-001", "MF-PAYP-001", "MF-PAYC-001", "MF-PAYE-001", "MF-PAYM-001")


def t9_lines(enc):
    """{rule id: FLOOR dollars of that program line}, for the lines present in the rules (MF-* from v0.3)."""
    run = enc.model()["FLOOR"]
    return {rid: z3.If(run.rules[rid].t, run.rules[rid].payout.v, 0) for rid in T9_LINES if rid in run.rules}


def _lemma_then_exact(enc, P, rid, name, line, intake, exact):
    """t9_lemma first; PROVED by it stands (sound: the abstraction only drops constraints and adds proved lemmas).
    Anything else falls back to `exact()`, the two-copy query. Both attempts are recorded on the result."""
    lem = t9_lemma(enc, P, rid, line, intake)
    first = {"method": "lemma", "status": lem.status, "seconds": lem.seconds, "detail": lem.detail}
    if lem.status == "PROVED":
        lem.name, lem.attempts = name, [first]
        return lem
    r = exact()
    r.name = name
    r.attempts = [first, {"method": "exact", "status": r.status, "seconds": r.seconds}]
    r.seconds = round(lem.seconds + r.seconds, 2)
    return r


def t9(enc, P):
    """The strict floor never decreases as facts arrive. Copy 2 refines copy 1 (every known leaf keeps its value, any
    unknown leaf may become anything valid); FLOOR dollars(copy 1) <= FLOOR dollars(copy 2) for each program line. The
    floor total is the sum of the lines (checked on one copy, T9-sum), so the per-line results compose into the
    total without asking Z3 for the two-copy total, which the grid fallback could not finish (12-08 run). With
    floor <= conservative at every state (T2-floor<=conservative), the floor is <= the planning total of every state
    the owner can reach. stackcheck.t9fuzz samples the same claim on the interpreter.
    Both statements (as written; given intake on the refined state) try t9_lemma first and fall back to the exact
    two-copy query when the lemma does not prove (12-09: MF-PAYP-001 as written was UNKNOWN after 300 s exact)."""
    out = []
    run = enc.model()["FLOOR"]
    line = t9_lines(enc)
    out.append(P.check("T9-sum", "STK-TOT-001 FLOOR total = " + " + ".join(line) + " FLOOR dollars", "FLOOR",
                       TRUE, run.total == sum(line.values()), grid=False))
    for rid, total in line.items():
        intake = enc.intake_valid()
        qc = consts(total, intake)
        pairs = [(c, prime(c)) for c in qc]
        total2, intake2 = z3.substitute(total, pairs), z3.substitute(intake, pairs)
        ref = refinement(enc, qc, [], pairs)
        show = {"floor (copy 1)": total, "floor (refined)": total2}
        name = f"{rid}: floor never decreases under refinement (as written)"
        r = _lemma_then_exact(enc, P, rid, name, total, TRUE, lambda: P.check(
            "T9", name, "FLOOR", TRUE, total <= total2, extra=ref, copy2=pairs, show=show, grid=False))
        if r.status == "COUNTEREXAMPLE":
            r.detail = T9_AS_WRITTEN
        out.append(r)
        name = f"{rid}: floor never decreases under refinement, given intake passes on the refined state"
        out.append(_lemma_then_exact(enc, P, rid, name, total, intake, lambda: P.check(
            "T9", name, "FLOOR", TRUE, total <= total2, extra=tuple(ref) + (intake2,), copy2=pairs, show=show,
            grid=False)))
    return out


# ---------------------------------------------------------------------------
# T9 teeth: the same methods on an encoder whose FLOOR edge-hold is removed must NOT prove the floor
# ---------------------------------------------------------------------------

_HOLD_LINE = "held.append(both)"


def encoder_without_floor_hold(handoff, rules_dir=None, K=None):
    """Test-only. An Encoder identical to z3enc.Encoder except that FLOOR no longer holds a TRUE rule at PENDING on an
    OPEN FATAL edge (z3enc._eval_rule: `if mode == "FLOOR": held.append(both)`, the D15 item 3 fix). Built by
    re-compiling _eval_rule's own source with that one statement replaced by `pass`, so it tracks the real encoder;
    raises if the statement is not found exactly once (a refactor then breaks the teeth check loudly). z3enc.py is
    not touched."""
    import inspect
    import textwrap
    from . import z3enc
    src = textwrap.dedent(inspect.getsource(z3enc.Encoder._eval_rule))
    if src.count(_HOLD_LINE) != 1:
        raise RuntimeError(f"teeth: expected one '{_HOLD_LINE}' in z3enc.Encoder._eval_rule, found {src.count(_HOLD_LINE)}")
    ns = dict(vars(z3enc))
    exec(compile(src.replace(_HOLD_LINE, "pass  # teeth: FLOOR edge-hold removed"), z3enc.__file__ + " (teeth)", "exec"), ns)
    cls = type("EncoderWithoutFloorHold", (z3enc.Encoder,), {"_eval_rule": ns["_eval_rule"]})
    return cls(handoff, rules_dir=rules_dir, K=K)


def t9_teeth(handoff, timeout_ms=60000, lines=None, rules_dir=None):
    """Run T9's two methods on the hold-removed encoder: for each line and both statements, the lemma (must not be
    PROVED) and the exact two-copy query (should find the drop). Returns a JSON-able dict with statuses and times."""
    t0 = time.time()
    enc = encoder_without_floor_hold(handoff, rules_dir=rules_dir)
    P = Prover(enc, timeout_ms)
    rows = []
    for rid, total in t9_lines(enc).items():
        if lines and rid not in lines:
            continue
        intake = enc.intake_valid()
        qc = consts(total, intake)
        pairs = [(c, prime(c)) for c in qc]
        total2, intake2 = z3.substitute(total, pairs), z3.substitute(intake, pairs)
        ref = refinement(enc, qc, [], pairs)
        show = {"floor (copy 1)": total, "floor (refined)": total2}
        for stmt, ante, extra in (("as written", TRUE, tuple(ref)), ("given intake", intake, tuple(ref) + (intake2,))):
            lem = t9_lemma(enc, P, rid, total, ante)
            ex = P.check("T9-teeth", f"{rid} ({stmt})", "FLOOR", TRUE, total <= total2, extra=extra, copy2=pairs,
                         show=show, grid=False)
            rows.append({"line": rid, "statement": stmt, "lemma": lem.status, "lemma_seconds": lem.seconds,
                         "lemma_detail": lem.detail, "exact": ex.status, "exact_seconds": ex.seconds, "exact_cex": ex.cex})
    bad = [f"{r['line']} ({r['statement']})" for r in rows if r["lemma"] == "PROVED"]
    return {"what": "T9 on z3enc with the FLOOR edge-hold removed (encoder_without_floor_hold): the lemma must not "
                    "prove any line, and the exact query should find the floor drop",
            "timeout_ms": timeout_ms, "rows": rows, "lemma_proved_without_hold": bad,
            "exact_found_drop": sum(r["exact"] == "COUNTEREXAMPLE" for r in rows), "queries": len(rows),
            "seconds": round(time.time() - t0, 2)}


def _sub_ids(e):
    seen, st = set(), [e]
    while st:
        x = st.pop()
        if x.get_id() not in seen:
            seen.add(x.get_id())
            st.extend(x.children())
    return seen


def t9_lemma(enc, P, rid, line, intake):
    """T9 by lemma abstraction (12-08). The exact two-copy query times out on the CE lines: every measure term
    min(rate x qty, cost) x share appears twice, under Kleene known-flags, for K measures. Two lemmas per sum_over term,
    each a small query over one measure: (a) once known, a term keeps its value under refinement; (b) a known term is
    >= 0. Each proved term's value is then replaced, in both copies, by a fresh real carrying (a) and (b); known-flags
    stay concrete. Sound for PROVED: the abstraction only removes constraints, and every axiom added is a proved lemma
    (a term whose lemma fails stays concrete). A sat answer proves nothing, so the caller falls back to the exact query.
    The encoder's FLOOR edge-hold removed, this method finds the floor drop on both CE lines (12-08 teeth check)."""
    t0 = time.time()
    run = enc.model()["FLOOR"]

    def S(e):
        return z3.substitute(e, [(c, prime(c)) for c in consts(e)])

    def unsat(goal, extra=()):
        qc = {c for c in consts(goal, *extra) if not c.decl().name().endswith("'")}
        pairs = [(c, prime(c)) for c in qc]
        ref = refinement(enc, qc, [], pairs)
        r, _ = P._solve(P.vs("domain", qc | consts(*ref), pairs) + list(ref) + list(extra) + [z3.Not(goal)])
        return r == z3.unsat

    goal, intake2 = line <= S(line), S(intake)
    gid = _sub_ids(z3.And(goal, intake2))
    terms = {}
    for mode, _rid, _lst, ts, out in enc.sums:
        if mode == "FLOOR" and (out.v.get_id() in gid or out.k.get_id() in gid):
            for _live, t in ts:
                terms[(t.v.get_id(), t.k.get_id())] = t
    sub, ax, kept, nonneg = [], [], 0, 0
    for i, t in enumerate(terms.values()):
        if z3.is_const(t.v) or not unsat(z3.Implies(t.k, z3.And(S(t.k), S(t.v) == t.v))):
            continue
        x1, x2 = z3.Real(f"_t9x{i}"), z3.Real(f"_t9x{i}'")
        sub += [(t.v, x1), (S(t.v), x2)]
        ax.append(z3.Implies(t.k, z3.And(S(t.k), x2 == x1)))
        kept += 1
        if unsat(z3.Implies(t.k, t.v >= 0)):
            ax += [z3.Implies(t.k, x1 >= 0), z3.Implies(S(t.k), x2 >= 0)]
            nonneg += 1
    A = (lambda e: z3.substitute(e, sub)) if sub else (lambda e: e)
    ok = unsat(A(goal), ax + [A(intake2)])
    r = Result("T9", rid, "FLOOR", "PROVED" if ok else "UNKNOWN", method="lemma")
    r.detail = (f"lemma abstraction: {kept}/{len(terms)} sum_over terms abstracted (stable once known), {nonneg} "
                f"non-negative; {len(terms) - kept} kept concrete")
    r.seconds = round(time.time() - t0, 2)
    return r


_EXC_REF = re.compile(r"^(?:is_true\()?outputs\.([A-Z0-9-]+)\.fires(?:\)| == true)?$")


def t3(enc, P):
    out = []
    for mode, run in enc.model().items():
        for rid, rt in run.rules.items():
            out.append(P.check("T3-one-outcome", rid, mode, TRUE, z3.Not(z3.And(rt.t, rt.f)), tier="schema"))
            if rt.has_payout:
                out.append(P.check("T3-known-payout", rid, mode, rt.t, rt.payout.k, tier="schema"))
            for e in enc.solver.rules[rid].get("exceptions") or []:
                m_ = _EXC_REF.match(str(e).strip())
                if m_ and m_.group(1) in run.rules:
                    x = run.rules[m_.group(1)]
                    out.append(P.check("T3-exclusion", f"{m_.group(1)} => not {rid}", mode, x.t, rt.f, tier="schema"))
    return out


_KNOWN_GATE = "known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it"
_PROXY = "coalesce(private, public proxy): better data replaces the PLUTO/DOF proxy by design; ICAP is trap-only, no payout"
_WARN = "not is_true / not is_false of an upstream rule: a warning shown while still possible, withdrawn once ruled out"
T5A_ALLOW = {  # rule -> why its pre-edge outcome may flip TRUE<->FALSE when an UNKNOWN is filled (built from the 12-08 run)
    "FT-CAP-002": _KNOWN_GATE + " (the soft cap is 'may be limited', a warning)",
    "FT-TIME-001": _KNOWN_GATE,
    "ICAP-EXCL-004": _KNOWN_GATE,
    "ICAP-INFO-001": _KNOWN_GATE,
    "LL97-COV-002": _KNOWN_GATE,
    "LL97-COV-003": _KNOWN_GATE + " (CBL-vs-statute disagreement note)",
    "LL97-ESPM-001": _KNOWN_GATE,
    "LL97-LIM-001": _KNOWN_GATE + " (limit is computed only once LL84 uses are known; penalty never netted)",
    "LL97-LIM-002": _KNOWN_GATE + " (as LL97-LIM-001)",
    "LL97-EMI-001": _KNOWN_GATE + " (emissions computed only once LL84 is known)",
    "LL97-EMI-002": _KNOWN_GATE + " (as LL97-EMI-001)",
    "ICAP-EXCL-001": _PROXY,
    "ICAP-MIN-001": _PROXY,
    "ICAP-SEQ-001": _WARN,
    "STK-SEQ-001": _WARN,
    "STK-INFO-001": _WARN,
}
# Flips on rules that DO feed dollars, each one a reading adopted at the gate (12-08). They make the conservative total
# "what you get if the facts still open go your way in time", not a floor over every future fact. Kept apart from
# T5A_ALLOW because test_t5a_allowlisted_rules_feed_no_total cannot hold for them.
_ACTION = ("D9/D11 action window: an undated filing reads TRUE while as_of is on or before the deadline (there is still time "
           "to file); dating the filing after the deadline flips it to FALSE")
_OUTCOME = ("D11 outcome deadline: not is_true(install > deadline) passes an undated install; adding an install date after the "
            "deadline to a completion dated on or before it flips TRUE to FALSE (an inconsistent pair, completion before "
            "install, that intake flags as COMPLETION_BEFORE_INSTALL)")
_D15 = ("D15 upside: an unanswered measure `replaces` is assumed operational in UPSIDE only "
        "(unanswered_measure_replaces_operational); answering it 'failed' withdraws that measure. Planning and floor read "
        "it as UNKNOWN and do not flip (the D12 building-answer fallback this replaced did)")
_D8 = ("D8: not is_false(outputs.CE-PAY-001.fires) lets a PENDING base incentive through (the bonus keeps its own clock); "
       "the base resolving to FALSE withdraws the bonus. Also carries the D15 upside measure assumption")
T5A_GATE = {
    "CE-WIN-001": _ACTION,
    "FT-WIN-001": _ACTION,
    "ICAP-WIN-001": _ACTION + " (ICAP is trap-only, no dollars, but the trap's armed/sprung reading follows it)",
    "CE-TIME-001": _OUTCOME,
    "CE-NWS-004": _OUTCOME + "; its application leg is an action window as above",
    "CE-NWS-002": _D15,
    "CE-NWS-001": _D8,
}


# x485-v0.3 option: every ANNY / STK-ANNY rule opens with is_true(private.residential.x485_project), a relevance gate
# by design (a state that declares no 485-x project evaluates exactly as v0.3, ANNY rules FALSE = not applicable, no
# new missing inputs). Declaring the project flips FALSE -> TRUE/PENDING in every mode. The ANNY rules carry no dollars.
_OPT_IN = ("x485 opt-in gate is_true(private.residential.x485_project): FALSE means 'no 485-x project declared', not "
           "'lost'; declaring one opens the rule. No ANNY rule feeds a payout")
for _rid in ("ANNY-CLS-001", "ANNY-AFF-001", "ANNY-ELIG-001", "ANNY-WAGE-001", "ANNY-BSW-001", "ANNY-FEE-001",
             "ANNY-CLIFF-001", "ANNY-ZON-001", "STK-ANNYICAP-001", "STK-ANNYCONED-001", "STK-ANNYAMEEP-001",
             "STK-ANNYLL97-001", "STK-ANNYUAP-001"):
    T5A_ALLOW[_rid] = _OPT_IN
T5A_ALLOW["ANNY-WIN-001"] = _OPT_IN + "; planning/upside: " + _ACTION
T5A_ALLOW["ANNY-APP-001"] = _OPT_IN + "; planning/upside: " + _ACTION
T5A_ALLOW["ANNY-WIN-002"] = (_OPT_IN + "; planning/upside: outcome deadline, a commencement dated after 2038-06-15 beside "
                             "a completion dated on or before it is an inconsistent pair (completion before commencement)")


def t5a(enc, P, rules=None):
    out = []
    for mode in ("FLOOR", "CONSERVATIVE", "UPSIDE"):
        for rid in rules or enc.solver.order:
            rt, inputs = local_rule(enc, rid, mode)
            qc = consts(rt.pre_t, rt.pre_f, *[x for sv in inputs for x in (sv.t, sv.f, sv.v, sv.k) if x is not None])
            pairs = [(c, prime(c)) for c in qc]
            sub = lambda e: z3.substitute(e, pairs)
            ref = refinement(enc, qc, inputs, pairs)
            cons = z3.And(z3.Not(z3.And(rt.pre_t, sub(rt.pre_f))), z3.Not(z3.And(rt.pre_f, sub(rt.pre_t))))
            show = {"pre (copy 1)": _k3(rt.pre_t, rt.pre_f), "pre (copy 2)": _k3(sub(rt.pre_t), sub(rt.pre_f))}
            for sv in inputs:
                nm = str(sv.t)[:-2] if sv.kind == "bool" else str(sv.v)
                one = _k3(sv.t, sv.f) if sv.kind == "bool" else z3.If(sv.k, sv.v, -1)
                two = sub(one)
                show[nm] = one
                show[nm + " (refined)"] = two
            r = P.check("T5a", rid, mode, TRUE, cons, extra=ref, copy2=pairs, show=show)
            if r.status == "COUNTEREXAMPLE":
                # gate readings label planning/upside flips only: in FLOOR a dollar-feeding flip is a finding (T9),
                # except the outcome-deadline pair, which needs a completion dated before its install (intake rejects it)
                r.detail = T5A_ALLOW.get(rid) or (T5A_GATE.get(rid, "") if mode != "FLOOR" or T5A_GATE.get(rid, "").startswith(_OUTCOME) else "")
                r.cex = {k: v for k, v in r.cex.items() if "'" not in k}
                r.cex.update(_render_copy2(P, enc, r, qc, pairs))
            out.append(r)
    return out


def _k3(t, f):
    return z3.If(t, z3.StringVal("TRUE"), z3.If(f, z3.StringVal("FALSE"), z3.StringVal("PENDING")))


def _render_copy2(P, enc, r, qc, pairs):
    return {}


T5B_ALLOW = {  # rule -> why filling an event may move it FALSE -> TRUE (by design, not a defect)
    "FT-TIME-001": "relevance gate known(flextech_po_issued): the two-year note appears once a PO date exists (rule_dsl §2 allows known() for this)",
}
# (the 12-08 D11 set left: deadlines now key on the event with a not-is_true lower bound, so filling an event is
# monotone everywhere; only FT-TIME-001's relevance gate remains)


def t5b(enc, P):
    out = []
    m = enc.model()
    for mode, run in m.items():
        for rid, rt in run.rules.items():
            qc = consts(rt.t, rt.f)
            if not any(enc.leaves.get(P.by_const.get(c.get_id(), ("", "", ""))[0], ("",))[0] == "date"
                       and P.by_const[c.get_id()][0].startswith("private.events.") for c in qc):
                continue
            pairs = [(c, prime(c)) for c in qc]
            ref = refinement(enc, qc, [], pairs, only=lambda p: p.startswith("private.events."))
            r = P.check("T5b", rid, mode, rt.f, z3.Not(z3.substitute(rt.t, pairs)), extra=ref, copy2=pairs)
            if r.status == "COUNTEREXAMPLE":
                r.detail = T5B_ALLOW.get(rid, "")
            elif r.status == "VACUOUS":  # antecedent is "rule FALSE": unsat means the rule is never FALSE (itself a proof)
                r.status = "NOT APPLICABLE"
                r.detail = ("unsat(valid_state and FALSE): the rule is never FALSE, so there is no FALSE->TRUE move to "
                            "check (STK-TOT-001 fires unconditionally since gate D7)")
            out.append(r)
    return out


# ---------------------------------------------------------------------------
# T8 — travis's blind invariants
# ---------------------------------------------------------------------------

def _leaf(enc, dotted):
    return enc.state_path(tuple(dotted.split(".")))


def _measures(enc):
    return enc.lists.get("private.project.measures")


def t8_1(enc, P):
    out = []
    for mode, run in enc.model().items():
        pay, nws = run.rules["CE-PAY-001"], run.rules["CE-NWS-001"]
        tpc = _leaf(enc, "private.project.total_project_cost_usd")
        ms = _measures(enc)
        # eligible cost (manual p8 "project cost for eligible measure(s)") restated directly over the leaves rather than read
        # from the rules' outputs. It is the same formula as the rules' `cost` lets (every commodity in the rate table is
        # a C&I commodity), so this checks the cap plumbing, not the reading of "eligible"
        res = _leaf(enc, "public.pluto.res_area")
        elig = [enc.code(c) for c in ("electric", "steam", "oil", "electrification", "gas")]
        terms, known = [], []
        for i, it in enumerate(ms.items):
            live = z3.IntVal(i) < ms.n
            c, sh = enc.rec_field(it, "cost_usd"), enc.rec_field(it, "scope_share")
            com = enc._rate_field(enc.rec_field(it, "rate_id"), "commodity")
            is_elig = z3.And(com.k, z3.Or([com.v == e for e in elig]))
            mixed = z3.And(res.k, res.v > 0)
            terms.append(z3.If(z3.And(live, is_elig), c.v * z3.If(mixed, sh.v, 1), 0))
            known.append(z3.Implies(live, z3.And(c.k, com.k, res.k, z3.Implies(mixed, sh.k))))
        cost, cost_known = z3.Sum(terms), z3.And(known)
        out.append(P.check("T8-1", "CE-PAY-001 payout >= 0", mode, pay.t, pay.payout.v >= 0))
        out.append(P.check("T8-1", "CE-NWS-001 payout >= 0", mode, nws.t, nws.payout.v >= 0,
                           show={"CE-NWS-001.payout": nws.payout.v, "CE-PAY-001.payout": pay.payout.v}))
        out.append(P.check("T8-1", "CE-PAY-001 <= min(1M, 0.5 x eligible cost)", mode, z3.And(pay.t, ms.k, cost_known),
                           z3.And(pay.payout.v <= 1_000_000, pay.payout.v <= z3.RealVal("0.5") * cost),
                           show={"CE-PAY-001.payout": pay.payout.v, "eligible cost": cost}))
        inv = z3.And(tpc.k, z3.If(pay.t, pay.payout.v, 0) + nws.payout.v <= tpc.v)
        show = {"CE-PAY-001.payout": pay.payout.v, "CE-NWS-001.payout": nws.payout.v}
        r = P.check("T8-1", "NWS fires => CE + NWS <= total project cost (as written)", mode, nws.t, inv, show=show)
        if r.status == "COUNTEREXAMPLE":
            r.detail = D14
        out.append(r)
        out.append(P.check("T8-1", "NWS fires => CE + NWS <= total project cost, given sum(measure cost) <= total project cost",
                           mode, nws.t, inv, extra=(enc.cost_consistency(),), show=show))
    return out


def t8_2(enc, P):
    out = []
    ev = lambda e: _leaf(enc, f"private.events.{e}")
    inst = ev("equipment_install_start")
    forfeits = {
        "install on/before NTP": z3.And(inst.k, ev("coned_ntp_issued").k, inst.v <= ev("coned_ntp_issued").v),
        "install on/before pre-inspection": z3.And(inst.k, ev("coned_pre_inspection_complete").k, inst.v <= ev("coned_pre_inspection_complete").v),
        "install on/before PIOL signed": z3.And(inst.k, ev("coned_piol_signed").k, inst.v <= ev("coned_piol_signed").v),
    }
    mf = _leaf(enc, "private.building.is_multifamily_per_coned")
    forfeits["excluded multifamily"] = mf.t
    prior = enc.state_path(("private", "prior_incentives", "applied_or_received_same_project"))
    code = enc.code("NYSERDA_OTHER")
    forfeits["competing NYSERDA capital incentive"] = z3.And(prior.k, z3.Or([z3.And(z3.IntVal(i) < prior.n, it.k, it.v == code) for i, it in enumerate(prior.items)]))
    for mode, run in enc.model().items():
        pay, nws = run.rules["CE-PAY-001"], run.rules["CE-NWS-001"]
        for name, ante in forfeits.items():
            cons = z3.And(pay.f, nws.f, pay.payout.v == 0, nws.payout.v == 0)
            out.append(P.check("T8-2", name, mode, ante, cons,
                               show={"CE-PAY-001.t": pay.t, "CE-NWS-001.t": nws.t, "CE-PAY-001.f": pay.f, "CE-NWS-001.f": nws.f}))
    return out


def t8_3(enc, P):
    run = enc.model()["CONSERVATIVE"]
    peak = _leaf(enc, "private.coned_account.rolling12_avg_peak_kw")
    ante = z3.Or(z3.Not(peak.k), peak.v <= 100)
    out = [P.check("T8-3", f"peak <= 100 or UNKNOWN => {rid} not TRUE", "CONSERVATIVE", ante, z3.Not(run.rules[rid].t))
           for rid in ("CE-ELIG-003", "CE-PAYE-001")]
    gas = run.rules["CE-PAYG-001"]
    gsc = _leaf(enc, "private.coned_account.gas_service_class")
    ex = z3.And(peak.k, peak.v <= 100, gsc.k, gsc.v != enc.code("SC-14"), gas.t, gas.payout.v > 0)
    r = P.check("T8-3", "exists: non-SC-14 gas customer, peak <= 100, gas payout > 0", "CONSERVATIVE", TRUE, z3.Not(ex),
                show={"CE-PAYG-001.payout": gas.payout.v})
    # existence check: a COUNTEREXAMPLE to "no such state" is the witness
    r.status = {"COUNTEREXAMPLE": "WITNESS FOUND", "PROVED": "NO WITNESS", "PROVED (grid)": "NO WITNESS (grid)"}.get(r.status, r.status)
    out.append(r)
    return out


def t8_4(enc, P):
    out = []
    sector = _leaf(enc, "private.building.sector_for_flextech")
    stype = _leaf(enc, "private.study.service_type")
    study = _leaf(enc, "private.study.study_cost_usd")
    spend = _leaf(enc, "private.building.annual_energy_expenditure_usd")
    for mode, run in enc.model().items():
        ft = run.rules["FT-PAY-001"]
        ante = z3.And(ft.t, sector.k, sector.v == enc.code("commercial"), stype.k, stype.v == enc.code("energy_study"))
        cons = z3.And(ft.payout.v <= z3.RealVal("0.5") * study.v, ft.payout.v <= 500_000, ft.payout.v <= z3.RealVal("0.2") * spend.v)
        out.append(P.check("T8-4", "standard commercial study => FT <= min(0.5 study, 500k, 0.2 spend)", mode, ante, cons,
                           show={"FT-PAY-001.payout": ft.payout.v}))
    return out


def t8_4_point(enc):
    """First-time safety-net hospital, study $400k, spend $5M: the interpreter's figure under the D3 reading."""
    bs = {"as_of": "2026-03-01", "public": {"bbl": "1000000001", "borough": "MN"},
          "private": {"building": {"sector_for_flextech": "safety_net_hospital", "annual_energy_expenditure_usd": "5000000",
                                   "in_operation_more_than_1yr": True, "customer_controls_hvac": True},
                      "coned_account": {"sbc_paid": True},
                      "study": {"study_cost_usd": "400000", "service_type": "energy_study", "first_time_flextech_participant": True,
                                "entity_flextech_2yr_total_usd": "0"}}}
    res = enc.solver.solve(bs)
    return {"FT-PAY-001": res["rules"].get("FT-PAY-001"), "payout": str(res["payouts"].get("FT-PAY-001")),
            "bracket reading": "262500.00", "cost-share-cap reading": "283333.33",
            "reading adopted": "cost-share cap (gate D3)",
            "DAC hospital": "expressible since D3: FT-PAY-001 reads public.zones.nys_disadvantaged_community for sector 'hospital' (B82)"}


def t8_5(enc, P):
    out = []
    tot = _leaf(enc, "private.building.rentable_sf_total")
    res_ = _leaf(enc, "private.building.rentable_sf_residential")
    prelim, permit = _leaf(enc, "private.events.icap_preliminary_filed"), _leaf(enc, "private.events.dob_first_permit_issued")
    for mode, run in enc.model().items():
        ex1 = run.rules["ICAP-EXCL-001"]
        ante = z3.And(tot.k, res_.k, tot.v > 0, res_.v >= z3.RealVal("0.2") * tot.v)
        out.append(P.check("T8-5", "residential share >= 0.20 => ICAP-EXCL-001 TRUE", mode, ante, ex1.t,
                           show={"ICAP-EXCL-001.t": ex1.t}))
        seq = run.rules["ICAP-SEQ-001"]
        e_stat = next(k for k in seq.edges if k.endswith("<=dob_first_permit_issued:FATAL"))
        e_risk = next(k for k in seq.edges if k.endswith("<dob_first_permit_issued:RISK"))
        live = z3.Not(seq.pre_f)
        same = z3.And(prelim.k, permit.k, prelim.v == permit.v, live)
        out.append(P.check("T8-5", "prelim == permit => statutory SATISFIED, DOF RISK VIOLATED", mode, same,
                           z3.And(seq.edges[e_stat] == EDGE["SATISFIED"], seq.edges[e_risk] == EDGE["VIOLATED"])))
        late = z3.And(prelim.k, permit.k, prelim.v > permit.v, live)
        out.append(P.check("T8-5", "prelim > permit => both VIOLATED", mode, late,
                           z3.And(seq.edges[e_stat] == EDGE["VIOLATED"], seq.edges[e_risk] == EDGE["VIOLATED"])))
    return out


SOUNDNESS = ("T1", "T2-caps", "T2-STK", "T3-one-outcome", "T3-known-payout", "T3-exclusion")


SLOW_STEPS = {"T2-NWS": 30000, "T8-1": 30000, "T9": 300000}  # ms; the nonlinear NWS cap needs longer than the 5 s default (12-08 run: UNKNOWN at 5 s)


STEPS = [("T1", t1), ("T2-caps", t2_caps), ("T2-STK", t2_stk), ("T3", t3), ("T2-NWS", t2_nws),
         ("T2-cons<=upside", t2_cons_le_up), ("T2-floor<=conservative", t2_floor_le_cons), ("T9", t9), ("T8-1", t8_1),
         ("T8-2", t8_2), ("T8-3", t8_3), ("T8-4", t8_4), ("T8-5", t8_5), ("T5b", t5b), ("T5a", t5a)]
MODES = ("FLOOR", "CONSERVATIVE", "UPSIDE")
MODE_STEPS = {"T1", "T2-caps", "T2-STK", "T3", "T2-NWS", "T8-1", "T8-2", "T8-4", "T8-5", "T5b"}  # loop over enc.model()


class _ModeView:
    """The encoder with model() restricted to some modes: lets one step run as per-mode chunks (--modes)."""

    def __init__(self, enc, modes):
        self._enc, self._modes = enc, tuple(modes)

    def model(self):
        return {m: r for m, r in self._enc.model().items() if m in self._modes}

    def __getattr__(self, k):
        return getattr(self._enc, k)


def run_all(enc, P, log=print, only=None, modes=None):
    results, notes = [], {}
    if modes:
        bad = [n for n, _ in STEPS if (not only or n in only) and n not in MODE_STEPS]
        if bad:
            raise SystemExit(f"--modes splits only {sorted(MODE_STEPS)}; also selected: {bad}")
    for name, fn in STEPS:
        if only and name not in only:
            continue
        t0 = time.time()
        saved = P.timeout
        if name in SLOW_STEPS:
            P.timeout = max(P.timeout, SLOW_STEPS[name])
        rs = fn(_ModeView(enc, modes) if modes else enc, P)
        P.timeout = saved
        results += rs
        counts = {}
        for r in rs:
            counts[r.status] = counts.get(r.status, 0) + 1
        log(f"{name}: {counts} ({round(time.time() - t0, 1)} s)")
    if not only or "T8-4" in only:
        notes["T8-4 point"] = t8_4_point(enc)
    return results, notes


def _step_of(theorem):
    names = [n for n, _ in STEPS]
    if theorem in names:
        return names.index(theorem)
    if theorem.startswith("T3-"):
        return names.index("T3")
    if theorem.startswith("T9"):
        return names.index("T9")
    raise ValueError(theorem)


def merge(out, parts):
    """One THEOREMS file from chunk files (--only / --modes runs): results in run_all's order (step, then mode, each
    chunk's own order kept within a step and mode), notes unioned, the chunks listed."""
    docs = [(p, json.loads(Path(p).read_text(encoding="utf-8"))) for p in parts]
    rs = [r for _p, d in docs for r in d["results"]]
    rs.sort(key=lambda r: (_step_of(r["theorem"]), MODES.index(r["mode"]) if r["mode"] in MODES else 0))
    keys = [(r["theorem"], r["name"], r["mode"]) for r in rs]
    dup = {k for k in keys if keys.count(k) > 1}
    if dup:
        raise SystemExit(f"merge: results in more than one chunk: {sorted(dup)[:5]}")
    notes = {}
    for _p, d in docs:
        notes.update(d.get("notes") or {})
    first = docs[0][1]
    Path(out).write_text(json.dumps({"rules_dir": first.get("rules_dir"), "K": first.get("K"), "results": rs, "notes": notes,
                                     "chunks": [{"file": Path(p).name, "only": d.get("only"), "modes": d.get("modes"),
                                                 "seconds": d.get("seconds"), "results": len(d["results"])}
                                                for p, d in docs]}, indent=1, default=str), encoding="utf-8")


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--rules", default=None)
    ap.add_argument("--out", default="THEOREMS.json")
    ap.add_argument("--timeout", type=int, default=5000)
    ap.add_argument("--only", default=None, help="comma-separated step names")
    ap.add_argument("--modes", default=None, help="comma-separated modes, for chunking the per-mode steps "
                                                   f"({', '.join(sorted(MODE_STEPS))})")
    ap.add_argument("--teeth", action="store_true", help="with T9: also run t9_teeth (FLOOR edge-hold removed) into notes")
    ap.add_argument("--merge", nargs="+", default=None, metavar="CHUNK", help="merge chunk files into --out, run nothing")
    a = ap.parse_args()
    if a.merge:
        merge(a.out, a.merge)
        return
    t0 = time.time()
    only = a.only.split(",") if a.only else None
    modes = a.modes.split(",") if a.modes else None
    enc = Encoder(HANDOFF, rules_dir=a.rules)
    P = Prover(enc, a.timeout)
    results, notes = run_all(enc, P, only=only, modes=modes)
    if a.teeth and (not only or "T9" in only):
        notes["T9 teeth"] = t9_teeth(HANDOFF, rules_dir=a.rules)
        print(f"T9 teeth: lemma proved without hold: {notes['T9 teeth']['lemma_proved_without_hold']}; exact found the "
              f"drop {notes['T9 teeth']['exact_found_drop']}/{notes['T9 teeth']['queries']} "
              f"({notes['T9 teeth']['seconds']} s)")
    Path(a.out).write_text(json.dumps({"rules_dir": a.rules, "K": enc.K, "results": [asdict(r) for r in results],
                                       "notes": notes, "handoff": str(HANDOFF), "only": only, "modes": modes,
                                       "seconds": round(time.time() - t0, 1)}, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
