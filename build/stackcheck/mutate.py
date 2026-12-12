"""P4 step 0: mutation analysis of the golden vectors.

Each mutant changes one thing in one rule file (operator, precondition, cap, edge, window, param, literal). The mutant
is "killed" when any golden vector's compared keys (the P3 acceptance comparison) change from golden; "unobserved"
when some vector's full solver result changes but only in keys the golden subset does not compare (an oracle-coverage
gap); "survived" when no vector's result changes at all (an input-coverage gap, or an equivalent mutant). Mutants are written to a scratch copy of the handoff; the
handoff itself is never touched.

    python -m stackcheck.mutate [--out MUTATION.json]
    python -m stackcheck.mutate --handoff handoff/v0.3 --all --workers 10 --out M.json --report M.run.txt
    python -m stackcheck.mutate --handoff handoff/v0.3 --files coned_rates.yaml --workers 10 --out part.json
    python -m stackcheck.mutate --merge part1.json part2.json --out M.json --report M.run.txt

2026-12-10 (r9): --vectors adds stress-vector files (oracle-derived, beside golden_bbls.json).

2026-12-09 (r8) additions, old behaviour unchanged by default: rate-record mutants for rules/coned_rates.yaml (every
numeric field of every rate row one unit in the last place up and down, set to zero, and usd_mr/usd_aff swapped; a
mutant that leaves the value unchanged is listed under "skipped_identical", not run), --workers N (a process pool,
each worker with its own scratch handoff; results come back in generation order, so --workers 1 and N write the same
file), --files / --all / --rates to pick what is mutated, --merge to join per-file chunks, and --report for the
by-file / by-class summary with kill rates.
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
RATES_FILE = "coned_rates.yaml"
# numeric rate-record fields (rule_dsl.md §2 names them usd_* / points_*; v0.1/v0.2 rows carry usd_per_unit only)
RATE_FIELDS = ("usd_per_unit", "usd_mr", "usd_aff", "points_ameep", "points_ameepe", "points_hte_only")
EXPR_FIELDS =("preconditions", "exceptions", "payout_formula", "caps", "let", "outputs")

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


# ---------------------------------------------------------------------------
# r8 additions: rate-record mutants, file lists
# ---------------------------------------------------------------------------

def _bump_down(s: str) -> str:
    """Subtract one unit in the last place: '0.50' -> '0.49', '0' -> '-1'."""
    d = Decimal(s)
    return str(d - Decimal(1).scaleb(d.as_tuple().exponent))


def rate_mutants(doc: dict, skipped: list | None = None):
    """(rate_id, class, description, mutated doc) for rules/coned_rates.yaml, rows in file order.

    Per numeric field (RATE_FIELDS present on the row): +1ulp (rate_up), -1ulp (rate_down), ->0 (rate_zero); per row
    with both usd_mr and usd_aff: the two swapped (rate_swap). A mutant whose value equals the original (zero on a zero
    field, a swap of equal rates) is not a mutant: it is appended to `skipped` as (rate_id, class, description)."""
    for rid, rec in (doc.get("rates") or {}).items():

        def put(fn, rid=rid):
            d = copy.deepcopy(doc)
            fn(d["rates"][rid])
            return d

        for f in RATE_FIELDS:
            if f not in rec or rec[f] is None:
                continue
            v = str(rec[f])
            for cls, tag, new in (("rate_up", "+1ulp", _bump(v)), ("rate_down", "-1ulp", _bump_down(v)), ("rate_zero", "->0", "0")):
                desc = f"rates.{rid}.{f} {tag}"
                if Decimal(new) == Decimal(v):
                    if skipped is not None:
                        skipped.append((rid, cls, desc))
                    continue
                yield rid, cls, desc, put(lambda x, f=f, new=new: x.__setitem__(f, new))
        if "usd_mr" in rec and "usd_aff" in rec:
            desc = f"rates.{rid}: usd_mr<->usd_aff"
            if Decimal(str(rec["usd_mr"])) == Decimal(str(rec["usd_aff"])):
                if skipped is not None:
                    skipped.append((rid, "rate_swap", desc))
                continue
            yield rid, "rate_swap", desc, put(lambda x: x.update(usd_mr=x["usd_aff"], usd_aff=x["usd_mr"]))


def file_mutants(fname: str, doc: dict, skipped: list | None = None):
    """mutants() for a rule file, rate_mutants() for the rate records."""
    return rate_mutants(doc, skipped) if fname == RATES_FILE else mutants(doc)


def all_rule_files(handoff=HANDOFF, rates=True):
    """Every rules/*.yaml with a `rules:` list (RULE_FILES' order first, then the rest by name), then the rate records."""
    have = sorted(f.name for f in (Path(handoff) / "rules").glob("*.yaml")
                  if (yaml.safe_load(f.read_text(encoding="utf-8")) or {}).get("rules"))
    order = [f for f in ["ll97.yaml", "flextech.yaml", "coned_ci.yaml", "icap.yaml", "stacking.yaml", "coned_mf.yaml"] if f in have]
    order += [f for f in have if f not in order]
    if rates and (Path(handoff) / "rules" / RATES_FILE).exists():
        order.append(RATES_FILE)
    return order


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


def _evaluate(base, fname, mdoc, vectors, ignore, baseline):
    """(status, by) for one mutant: write it into the scratch handoff `base` and run the golden vectors."""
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
    return status, outcome


# r8: process-pool workers. Each worker copies the handoff into its own directory under the parent's scratch dir,
# writes one mutant at a time into it and puts the original file back afterwards.
_W: dict = {}


def _winit(handoff, parent, vectors, ignore, baseline):
    base = Path(tempfile.mkdtemp(prefix="w_", dir=parent)) / "v0.1"
    shutil.copytree(handoff, base, ignore=shutil.ignore_patterns("sources", "__pycache__"))
    _W.update(base=base, vectors=vectors, ignore=ignore, baseline=baseline, orig={})


def _wrun(task):
    fname, mdoc = task
    base = _W["base"]
    if fname not in _W["orig"]:
        _W["orig"][fname] = (base / "rules" / fname).read_text(encoding="utf-8")
    try:
        return _evaluate(base, fname, mdoc, _W["vectors"], _W["ignore"], _W["baseline"])
    finally:
        (base / "rules" / fname).write_text(_W["orig"][fname], encoding="utf-8")


def run(handoff=HANDOFF, files=None, log=sys.stderr, workers=1, skipped=None, extra_vectors=()):
    """files=None: RULE_FILES' list for this handoff (the pre-r8 default). `skipped` collects identical rate mutants.
    `extra_vectors` (r9): JSON files of further oracle-derived vectors, run after the golden ones (never written back)."""
    handoff = Path(handoff)
    if files is None:
        files = [f for f in ["ll97.yaml", "flextech.yaml", "coned_ci.yaml", "icap.yaml", "stacking.yaml", "coned_mf.yaml"]
                 if (handoff / "rules" / f).exists()]
    vectors = json.loads((handoff / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))["vectors"]
    for xp in extra_vectors or ():
        vectors = vectors + json.loads(Path(xp).read_text(encoding="utf-8"))["vectors"]
    base_solver = Solver(handoff)
    ignore = {v["id"]: mismatches(v, base_solver.solve(v["building_state"])) for v in vectors}
    stray = [vid for vid, m in ignore.items() if m and not next(v for v in vectors if v["id"] == vid).get("disputed")]
    assert not stray, f"baseline must be green on undisputed vectors before mutation analysis: {stray}"
    baseline = {v["id"]: _canon(base_solver.solve(v["building_state"])) for v in vectors}
    results = []
    if workers > 1:
        return _run_pool(handoff, files, log, workers, skipped, vectors, ignore, baseline)
    with tempfile.TemporaryDirectory(prefix="stackcheck_mut_") as tmp:
        base = Path(tmp) / "v0.1"
        shutil.copytree(handoff, base, ignore=shutil.ignore_patterns("sources", "__pycache__"))
        for fname in files:
            original = (handoff / "rules" / fname).read_text(encoding="utf-8")
            doc = yaml.safe_load(original)
            for rid, cls, desc, mdoc in file_mutants(fname, doc, skipped):
                status, outcome = _evaluate(base, fname, mdoc, vectors, ignore, baseline)
                results.append({"file": fname, "rule": rid, "class": cls, "mutant": desc, "status": status, "by": outcome})
            (base / "rules" / fname).write_text(original, encoding="utf-8")
            print(f"{fname}: {sum(1 for r in results if r['file'] == fname)} mutants", file=log)
    return results


def _run_pool(handoff, files, log, workers, skipped, vectors, ignore, baseline):
    import multiprocessing as mp
    metas = []

    def tasks():
        for fname in files:
            doc = yaml.safe_load((handoff / "rules" / fname).read_text(encoding="utf-8"))
            for rid, cls, desc, mdoc in file_mutants(fname, doc, skipped):
                metas.append((fname, rid, cls, desc))
                yield fname, mdoc

    results = []
    parent = tempfile.mkdtemp(prefix="stackcheck_mutpool_")
    pool = mp.get_context("spawn").Pool(workers, initializer=_winit, initargs=(handoff, parent, vectors, ignore, baseline))
    try:
        outs = list(pool.imap(_wrun, tasks(), chunksize=2))  # ordered: same order as the sequential run
        pool.close()
    except BaseException:
        pool.terminate()
        raise
    finally:
        pool.join()
        shutil.rmtree(parent, ignore_errors=True)
    for (fname, rid, cls, desc), (status, outcome) in zip(metas, outs):
        results.append({"file": fname, "rule": rid, "class": cls, "mutant": desc, "status": status, "by": outcome})
    for fname in files:
        print(f"{fname}: {sum(1 for r in results if r['file'] == fname)} mutants", file=log)
    return results


def summarize(results):
    by = {}
    for r in results:
        s = by.setdefault(r["class"], {"killed": 0, "unobserved": 0, "survived": 0, "error": 0})
        s[r["status"]] += 1
    tot = {k: sum(s[k] for s in by.values()) for k in ("killed", "unobserved", "survived", "error")}
    return {"total": tot, "by_class": by}


STATUSES = ("killed", "unobserved", "survived", "error")


def _rate(n, d):
    return f"{100 * n / d:.1f}%" if d else "n/a"


def summary_text(results, skipped=(), title="mutation analysis"):
    """By file and by class: mutants, killed / unobserved / survived / error, kill rate (killed / mutants) and detection
    rate ((killed + unobserved + error) / mutants: some vector or the solver itself notices the mutant)."""
    def table(key, keys):
        rows = [f"| {key} | mutants | killed | unobserved | survived | error | kill rate | detection rate |",
                "|---|---|---|---|---|---|---|---|"]
        tot = dict.fromkeys(STATUSES, 0)
        for k in keys:
            c = dict.fromkeys(STATUSES, 0)
            for r in results:
                if r[key] == k:
                    c[r["status"]] += 1
            n = sum(c.values())
            for s_ in STATUSES:
                tot[s_] += c[s_]
            rows.append(f"| {k} | {n} | " + " | ".join(str(c[s_]) for s_ in STATUSES)
                        + f" | {_rate(c['killed'], n)} | {_rate(n - c['survived'], n)} |")
        n = sum(tot.values())
        rows.append(f"| **total** | **{n}** | " + " | ".join(f"**{tot[s_]}**" for s_ in STATUSES)
                    + f" | **{_rate(tot['killed'], n)}** | **{_rate(n - tot['survived'], n)}** |")
        return rows

    files = list(dict.fromkeys(r["file"] for r in results))
    classes = list(dict.fromkeys(r["class"] for r in results))
    out = [f"# {title}", "", "## by file", ""] + table("file", files) + ["", "## by class", ""] + table("class", classes)
    out += ["", "## not killed, by file and class", "", "| file | class | unobserved | survived | error |", "|---|---|---|---|---|"]
    for f in files:
        for c in classes:
            cnt = {s_: sum(1 for r in results if r["file"] == f and r["class"] == c and r["status"] == s_) for s_ in STATUSES}
            if cnt["unobserved"] + cnt["survived"] + cnt["error"]:
                out.append(f"| {f} | {c} | {cnt['unobserved']} | {cnt['survived']} | {cnt['error']} |")
    if skipped:
        by = {}
        for _rid, cls, _desc in skipped:
            by[cls] = by.get(cls, 0) + 1
        out += ["", f"Identical rate mutants not run (the mutated value equals the original): {len(skipped)} ("
                + ", ".join(f"{k} {v}" for k, v in by.items()) + ")."]
    return "\n".join(out) + "\n"


def merge(paths):
    """Concatenate chunk outputs (each a whole number of files) in the order given: (results, skipped, handoffs)."""
    results, skipped, handoffs, seen = [], [], [], set()
    for p in paths:
        d = json.loads(Path(p).read_text(encoding="utf-8"))
        files = set(r["file"] for r in d["mutants"])
        dup = files & seen
        assert not dup, f"{p}: files already merged from an earlier chunk: {sorted(dup)}"
        seen |= files
        results += d["mutants"]
        skipped += [tuple(x) for x in d.get("skipped_identical") or []]
        if d.get("handoff"):
            handoffs.append(d["handoff"])
    assert len(set(handoffs)) <= 1, f"chunks come from different handoffs: {sorted(set(handoffs))}"
    return results, skipped, (handoffs[0] if handoffs else None)


def _rel(p):
    p = Path(p).resolve()
    root = Path(__file__).resolve().parents[2]
    return p.relative_to(root).as_posix() if p.is_relative_to(root) else p.as_posix()


def write(out, results, skipped=(), handoff=None, report=None, title=None):
    summ = summarize(results)
    doc = {"summary": summ, "mutants": results}
    if handoff is not None:
        doc["handoff"] = handoff
    doc["skipped_identical"] = [list(x) for x in skipped]
    Path(out).write_text(json.dumps(doc, indent=1, default=str), encoding="utf-8")
    if report:
        Path(report).write_text(summary_text(results, skipped, title or f"mutation analysis: {Path(out).name}"), encoding="utf-8")
    return summ


def build_parser():
    ap = argparse.ArgumentParser(prog="stackcheck.mutate")
    ap.add_argument("--out", default="MUTATION.json")
    ap.add_argument("--handoff", help="handoff directory (default: $STACKCHECK_HANDOFF, else handoff/v0.1)")
    ap.add_argument("--files", nargs="+", help="rule files to mutate (coned_rates.yaml = rate-record mutants)")
    ap.add_argument("--all", action="store_true", help="every rule file with a rules: list, plus the rate records")
    ap.add_argument("--rates", action="store_true", help="add the rate records (coned_rates.yaml) to the file list")
    ap.add_argument("--workers", type=int, default=1, help="process pool size (default 1: the sequential run)")
    ap.add_argument("--report", help="also write the by-file / by-class summary (markdown tables) here")
    ap.add_argument("--merge", nargs="+", metavar="JSON", help="join chunk outputs into --out instead of running")
    ap.add_argument("--vectors", nargs="+", default=[], metavar="JSON",
                    help="r9: extra vector files (e.g. build/tests/vectors_v03_r9.json) run after golden_bbls.json")
    return ap


def main(argv=None, handoff=None):
    a = build_parser().parse_args(argv)
    if a.merge:
        res, skipped, hd = merge(a.merge)
        summ = write(a.out, res, skipped, hd, a.report)
        print(json.dumps(summ, indent=1))
        return 0
    if handoff is None:
        handoff = Path(a.handoff) if a.handoff else HANDOFF
        if not handoff.is_absolute() and not handoff.exists():
            handoff = Path(__file__).resolve().parents[2] / handoff
    handoff = Path(handoff)
    if a.files:
        files = list(a.files)
    elif a.all:
        files = all_rule_files(handoff, rates=True)
    else:
        files = [f for f in ["ll97.yaml", "flextech.yaml", "coned_ci.yaml", "icap.yaml", "stacking.yaml", "coned_mf.yaml"]
                 if (handoff / "rules" / f).exists()]
        if a.rates and (handoff / "rules" / RATES_FILE).exists():
            files.append(RATES_FILE)
    for f in files:
        if not (handoff / "rules" / f).exists():
            raise SystemExit(f"no such rule file: {handoff / 'rules' / f}")
    skipped = []
    res = run(handoff, files, workers=a.workers, skipped=skipped, extra_vectors=a.vectors)
    summ = write(a.out, res, skipped, _rel(handoff), a.report)
    print(json.dumps(summ, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
