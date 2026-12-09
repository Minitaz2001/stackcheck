"""P4 step 0: mutation analysis of the golden vectors.

Each mutant changes one thing in one rule file (operator, precondition, cap, edge, window, param, literal). The mutant
is "killed" when any golden vector's compared keys (the P3 acceptance comparison) change from golden; "unobserved"
when some vector's full solver result changes but only in keys the golden subset does not compare (an oracle-coverage
gap); "survived" when no vector's result changes at all (an input-coverage gap, or an equivalent mutant). Mutants are written to a scratch copy of the handoff; the
handoff itself is never touched.

    python -m stackcheck.mutate [--out MUTATION.json]
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import shutil
import sys
import tempfile
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import yaml

from stackcheck.dsl import UNKNOWN
from stackcheck.solve import Solver

from .handoff import handoff_dir
HANDOFF = handoff_dir()
RULE_FILES = [f for f in ["ll97.yaml", "flextech.yaml", "coned_ci.yaml", "icap.yaml", "stacking.yaml", "coned_mf.yaml"]
              if (HANDOFF / "rules" / f).exists()]
EXPR_FIELDS = ("preconditions", "exceptions", "payout_formula", "caps", "let", "outputs")

REL = re.compile(r"<=|>=|==|!=|<|>")
REL_SWAP = {"<": "<=", "<=": "<", ">": ">=", ">=": ">", "==": "!=", "!=": "=="}
BOOL = re.compile(r"\b(and|or)\b")
NUM = re.compile(r"(?<![\w.'\-])(\d+(?:\.\d+)?)(?![\w.'\-])")
DATE = re.compile(r"date\('(\d{4}-\d{2}-\d{2})'\)")


def _bump(s: str) -> str:
    """Add one unit in the last place: '0.50' -> '0.51', '500000' -> '500001'."""
    d = Decimal(s)
    return str(d + Decimal(1).scaleb(d.as_tuple().exponent))


def _expr_mutants(expr: str):
    """(description, mutated expression) for one DSL string."""
    for m in REL.finditer(expr):
        op = m.group(0)
        yield f"rel {op}->{REL_SWAP[op]} @{m.start()}", expr[:m.start()] + REL_SWAP[op] + expr[m.end():]
    for m in BOOL.finditer(expr):
        new = "or" if m.group(1) == "and" else "and"
        yield f"bool {m.group(1)}->{new} @{m.start()}", expr[:m.start()] + new + expr[m.end():]
    for m in DATE.finditer(expr):
        for k in (-1, 1):
            d = date.fromisoformat(m.group(1)) + timedelta(days=k)
            yield f"date {m.group(1)}{k:+d}d", expr[:m.start(1)] + d.isoformat() + expr[m.end(1):]
    for m in NUM.finditer(expr):
        yield f"num {m.group(1)}->{_bump(m.group(1))}", expr[:m.start()] + _bump(m.group(1)) + expr[m.end():]


def _param_paths(params, prefix=()):
    for k, v in (params or {}).items():
        if isinstance(v, dict):
            yield from _param_paths(v, prefix + (k,))
        elif isinstance(v, str):
            try:
                Decimal(v)
            except Exception:
                continue
            yield prefix + (k,)


def mutants(doc: dict):
    """(rule_id, class, description, mutated doc) for one rule file."""
    for path in _param_paths(doc.get("params")):
        d = copy.deepcopy(doc)
        cur = d["params"]
        for k in path[:-1]:
            cur = cur[k]
        cur[path[-1]] = _bump(cur[path[-1]])
        yield "params", "param", "params." + ".".join(path) + " +1ulp", d
    for i, r in enumerate(doc["rules"]):
        rid = r["rule_id"]

        def put(fn):
            d = copy.deepcopy(doc)
            fn(d["rules"][i])
            return d

        for field in ("preconditions", "exceptions"):
            for j in range(len(r.get(field) or [])):
                yield rid, f"drop_{field[:-1]}", f"drop {field}[{j}]", put(lambda x, f=field, j=j: x[f].pop(j))
        for j in range(len(r.get("caps") or [])):
            yield rid, "drop_cap", f"drop caps[{j}]", put(lambda x, j=j: x["caps"].pop(j))
        for j, e in enumerate(r.get("chronological_prerequisites") or []):
            nrel = "<=" if e["relation"] == "<" else "<"
            yield rid, "edge_rel", f"edge[{j}] {e['relation']}->{nrel}", put(lambda x, j=j, n=nrel: x["chronological_prerequisites"][j].__setitem__("relation", n))
            nsev = "RISK" if e["severity"] == "FATAL" else "FATAL"
            yield rid, "edge_sev", f"edge[{j}] {e['severity']}->{nsev}", put(lambda x, j=j, n=nsev: x["chronological_prerequisites"][j].__setitem__("severity", n))
        for side in ("start", "end"):
            v = (r.get("effective_window") or {}).get(side)
            if v:
                v = v if isinstance(v, date) else date.fromisoformat(str(v))
                for k in (-1, 1):
                    yield rid, "window", f"window.{side}{k:+d}d", put(lambda x, s=side, nv=v + timedelta(days=k): x["effective_window"].__setitem__(s, nv))
        # expressions
        slots = []
        for field in ("preconditions", "exceptions"):
            slots += [((field, j), s) for j, s in enumerate(r.get(field) or [])]
        if r.get("payout_formula"):
            slots.append((("payout_formula",), r["payout_formula"]))
        slots += [(("caps", j, "expr"), c["expr"]) for j, c in enumerate(r.get("caps") or [])]
        slots += [(("let", k), s) for k, s in (r.get("let") or {}).items()]
        slots += [(("outputs", k), s) for k, s in (r.get("outputs") or {}).items()]
        # 2026-12-08: the mode assumptions are rule text too; a floor assumption the vectors cannot miss is the point
        for fld in ("upside_assumptions", "floor_assumptions"):
            for k, u in (r.get(fld) or {}).items():
                yield rid, f"drop_{fld.split('_')[0]}", f"drop {fld}.{k}", put(lambda x, f=fld, k=k: x[f].pop(k))
                slots.append(((fld, k, "with"), str(u["with"])))
        for where, s in slots:
            for desc, new in _expr_mutants(str(s)):

                def setter(x, where=where, new=new):
                    cur = x
                    for k in where[:-1]:
                        cur = cur[k]
                    cur[where[-1]] = new

                cls = desc.split()[0]
                yield rid, cls, f"{'.'.join(map(str, where))}: {desc}", put(setter)


def _same(exp, got):
    if exp is None:
        return got is UNKNOWN or got is None
    if isinstance(exp, bool):
        return got is exp
    if isinstance(exp, str) and isinstance(got, date):
        return got.isoformat() == exp
    if isinstance(exp, str) and isinstance(got, Decimal):
        try:
            return Decimal(exp) == got
        except Exception:
            return False
    return got == exp


def mismatches(v, res):
    """Compared keys (the P3 acceptance comparison) where the solver result differs from golden."""
    e, out = v["expect"], set()
    out |= {("rules", k) for k, x in e["rules"].items() if res["rules"].get(k) != x}
    out |= {("floor_rules", k) for k, x in (e.get("floor_rules") or {}).items() if res["floor"]["rules"].get(k) != x}
    out |= {("edges", k) for k, x in e["edges"].items() if res["edges"].get(k) != x}
    for sec in ("outputs", "payouts"):
        out |= {(sec, k) for k, x in e[sec].items() if k not in res[sec] or not _same(x, res[sec][k])}
    out |= {("totals", k) for k in ("floor", "conservative", "upside") if not _same(e["totals"][k], res["totals"][k])}
    if "missing_inputs" in e and set(res["missing_inputs"]) != set(e["missing_inputs"]):
        out.add(("missing_inputs", ""))
    if any(p not in set(res["missing_inputs"]) for p in e.get("missing_includes") or []):
        out.add(("missing_includes", ""))
    return out


def killed_by(solver, vectors, ignore=None):
    """First vector with a compared key that differs from golden, or None. `ignore[vid]`: keys a disputed vector
    already gets wrong on the unmutated rules; they cannot witness a kill, the vector's other keys still can."""
    for v in vectors:
        if mismatches(v, solver.solve(v["building_state"])) - (ignore or {}).get(v["id"], set()):
            return v["id"]
    return None


def _canon(res):
    return json.dumps(res, sort_keys=True, default=lambda x: "UNKNOWN" if x is UNKNOWN else str(x))


def changed_on(solver, vectors, baseline):
    """First vector whose FULL solver result differs from the unmutated solver's, or None."""
    for v in vectors:
        if _canon(solver.solve(v["building_state"])) != baseline[v["id"]]:
            return v["id"]
    return None


def run(handoff=HANDOFF, files=RULE_FILES, log=sys.stderr):
    vectors = json.loads((handoff / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))["vectors"]
    base_solver = Solver(handoff)
    ignore = {v["id"]: mismatches(v, base_solver.solve(v["building_state"])) for v in vectors}
    stray = [vid for vid, m in ignore.items() if m and not next(v for v in vectors if v["id"] == vid).get("disputed")]
    assert not stray, f"baseline must be green on undisputed vectors before mutation analysis: {stray}"
    baseline = {v["id"]: _canon(base_solver.solve(v["building_state"])) for v in vectors}
    results = []
    with tempfile.TemporaryDirectory(prefix="stackcheck_mut_") as tmp:
        base = Path(tmp) / "v0.1"
        shutil.copytree(handoff, base, ignore=shutil.ignore_patterns("sources", "__pycache__"))
        for fname in files:
            original = (handoff / "rules" / fname).read_text(encoding="utf-8")
            doc = yaml.safe_load(original)
            for rid, cls, desc, mdoc in mutants(doc):
                (base / "rules" / fname).write_text(yaml.safe_dump(mdoc, sort_keys=False, allow_unicode=True, width=10_000), encoding="utf-8")
                try:
                    ms = Solver(base)
                    outcome = killed_by(ms, vectors, ignore)
                    status = "killed" if outcome else "survived"
                    if not outcome:  # survivor: does any vector see a change the golden subset does not compare?
                        seen = changed_on(ms, vectors, baseline)
                        status, outcome = ("unobserved", seen) if seen else ("survived", None)
                except Exception as exc:  # a mutant the solver rejects (e.g. type error) is detected, but not by a vector
                    outcome, status = f"{type(exc).__name__}: {exc}"[:160], "error"
                results.append({"file": fname, "rule": rid, "class": cls, "mutant": desc, "status": status, "by": outcome})
            (base / "rules" / fname).write_text(original, encoding="utf-8")
            print(f"{fname}: {sum(1 for r in results if r['file'] == fname)} mutants", file=log)
    return results


def summarize(results):
    by = {}
    for r in results:
        s = by.setdefault(r["class"], {"killed": 0, "unobserved": 0, "survived": 0, "error": 0})
        s[r["status"]] += 1
    tot = {k: sum(s[k] for s in by.values()) for k in ("killed", "unobserved", "survived", "error")}
    return {"total": tot, "by_class": by}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="MUTATION.json")
    a = ap.parse_args()
    res = run()
    summ = summarize(res)
    Path(a.out).write_text(json.dumps({"summary": summ, "mutants": res}, indent=1, default=str), encoding="utf-8")
    print(json.dumps(summ, indent=1))
