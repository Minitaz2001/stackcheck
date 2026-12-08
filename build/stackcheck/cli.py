"""stackcheck: verify an NYC building-incentive stack for one lot.

    stackcheck template [--as-of DATE] [-o state.json]     blank BuildingState, every leaf null (= UNKNOWN)
    stackcheck check STATE                                 schema + intake findings (exit 1 on any)
    stackcheck solve STATE [--format md|html|json] [-o F]  the dossier: floor / planning / upside, what to learn next
    stackcheck explain STATE RULE [--mode floor|planning|upside|all]
                                                           every expression of one rule, evaluated, with its sources
    stackcheck whatif STATE --set PATH=VALUE ...           what changes if you learn these facts
    stackcheck diff STATE_A STATE_B                        what changed between two states
    stackcheck rules [--program P]                         the rule catalogue
    stackcheck verify [--full] [--mutation]                gates, tests, and (full) the theorem suite and T7

PATH is dotted, with list indices: private.events.coned_ntp_issued, private.project.measures[0].replaces.
VALUE is read as JSON when it parses (true, null, 3) and as a string otherwise (2026-03-10, operational).
Money stays a decimal string: --set private.study.study_cost_usd='"50000"'.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from . import dossier as D

BUILD = Path(__file__).resolve().parents[1]
ROOT = BUILD.parent
MODE_OF = {"floor": "FLOOR", "planning": "CONSERVATIVE", "conservative": "CONSERVATIVE", "upside": "UPSIDE"}


def _handoff(a) -> Path:
    return Path(a.handoff or os.environ.get("STACKCHECK_HANDOFF") or D.HANDOFF)


def _solver(a):
    from .solve import Solver
    return Solver(_handoff(a))


def _load(path) -> dict:
    text = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    return json.loads(text)


def _emit(text: str, out: str | None):
    if out:
        Path(out).write_text(text, encoding="utf-8")
        print(f"wrote {out}", file=sys.stderr)
    else:
        sys.stdout.write(text if text.endswith("\n") else text + "\n")


def _render(S, fmt, data=None, title="stackcheck dossier"):
    if fmt == "json":
        return json.dumps(D.jsonable(data), indent=2, ensure_ascii=False)
    return D.to_html(S, title) if fmt == "html" else D.to_markdown(S)


# ---------------------------------------------------------------------------
# state editing
# ---------------------------------------------------------------------------

_SEG = re.compile(r"([^.\[\]]+)|\[(\d+)\]")


def set_path(state: dict, path: str, value):
    toks = [(n, int(i) if i else None) for n, i in _SEG.findall(path)]
    keys = [n if n else i for n, i in toks]
    cur = state
    for k, nxt in zip(keys, keys[1:]):
        if isinstance(k, int):
            while len(cur) <= k:
                cur.append({} if not isinstance(nxt, int) else [])
            cur = cur[k]
        else:
            if cur.get(k) is None:
                cur[k] = [] if isinstance(nxt, int) else {}
            cur = cur[k]
    last = keys[-1]
    if isinstance(last, int):
        while len(cur) <= last:
            cur.append(None)
    cur[last] = value


def parse_value(text: str):
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def apply_sets(state: dict, sets: list[str]) -> dict:
    s = copy.deepcopy(state)
    for item in sets or []:
        if "=" not in item:
            raise SystemExit(f"--set needs PATH=VALUE, got {item!r}")
        p, v = item.split("=", 1)
        set_path(s, p.strip(), parse_value(v))
    return s


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------

def cmd_template(a):
    cat = D.Catalogue(_handoff(a))
    _emit(json.dumps(cat.template(a.as_of or dt.date.today().isoformat()), indent=2), a.out)
    return 0


def schema_errors(state: dict, handoff: Path) -> list[str]:
    from jsonschema import Draft202012Validator, FormatChecker
    schema = json.loads((handoff / "schema" / "building_state.json").read_text(encoding="utf-8"))
    v = Draft202012Validator(schema, format_checker=FormatChecker())
    return [f"{'.'.join(str(p) for p in e.absolute_path) or '(root)'}: {e.message}"
            for e in sorted(v.iter_errors(state), key=lambda e: list(map(str, e.absolute_path)))]


def cmd_check(a):
    from .intake import check
    state = _load(a.state)
    errs = schema_errors(state, _handoff(a))
    for e in errs:
        print(f"schema  {e}")
    found = check(state)
    for f in found:
        print(f"intake  {f['code']}: {f['message']}")
    if not errs and not found:
        print("ok: schema valid, no intake findings")
    return 1 if errs or found else 0


def _guard(state, a):
    errs = schema_errors(state, _handoff(a))
    if errs and not a.force:
        print("the state does not match the schema; fix it or pass --force:", file=sys.stderr)
        for e in errs[:20]:
            print("  " + e, file=sys.stderr)
        raise SystemExit(2)


def cmd_solve(a):
    state = apply_sets(_load(a.state), a.set)
    _guard(state, a)
    an = D.analyse(state, _solver(a))
    _emit(_render(D.sections(an, top=a.top), a.format, an), a.out)
    return 0


def cmd_explain(a):
    state = apply_sets(_load(a.state), a.set)
    _guard(state, a)
    s = _solver(a)
    if a.rule not in s.rules:
        close = [r for r in s.rules if a.rule.upper() in r]
        raise SystemExit(f"no rule {a.rule!r}" + (f"; did you mean {', '.join(close[:5])}?" if close else ""))
    modes = ["floor", "planning", "upside"] if a.mode == "all" else [a.mode]
    traces = [s.trace(state, a.rule, MODE_OF[m]) for m in modes]
    S = [sec for t in traces for sec in D.explain_sections(t)]
    _emit(_render(S, a.format, traces, f"stackcheck explain {a.rule}"), a.out)
    return 0


def _diff_sections(an_a, an_b, d, label_a, label_b):
    rows = [[m, D.money(x), D.money(y), D.money(y - x)] for m, (x, y) in d["totals"].items()]
    S = [{"h": f"{label_a} → {label_b}",
          "p": ["no change in any total" if not rows else "totals that moved:"],
          "table": {"cols": ["mode", "before", "after", "change"], "rows": rows} if rows else None}]
    if d["rules"]:
        S.append({"h": "verdicts that moved",
                  "table": {"cols": ["mode", "rule", "before", "after"],
                            "rows": [[r["mode"], r["rule"], r["from"], r["to"]] for r in d["rules"]]}})
    new = {f["code"] for f in an_b["intake"]} - {f["code"] for f in an_a["intake"]}
    if new:
        S.append({"h": "new intake findings", "p": sorted(new)})
    return [s for s in S if s.get("table") is not None or s.get("p")]


def cmd_whatif(a):
    base = _load(a.state)
    after = apply_sets(base, a.set)
    _guard(after, a)
    s = _solver(a)
    an_a, an_b = D.analyse(base, s), D.analyse(after, s)
    d = D.diff(an_a, an_b)
    _emit(_render(_diff_sections(an_a, an_b, d, "as given", "with " + ", ".join(a.set)), a.format, d), a.out)
    return 0


def cmd_diff(a):
    sa, sb = _load(a.a), _load(a.b)
    s = _solver(a)
    an_a, an_b = D.analyse(sa, s), D.analyse(sb, s)
    d = D.diff(an_a, an_b)
    _emit(_render(_diff_sections(an_a, an_b, d, a.a, a.b), a.format, d), a.out)
    return 0


def cmd_rules(a):
    s = _solver(a)
    rows = [[rid, r.get("program", ""), r.get("kind", ""), r.get("determinism_flag", ""), r.get("title", "")]
            for rid, r in s.rules.items() if not a.program
            or r.get("program", "").upper().startswith(a.program.upper()) or rid.startswith(a.program.upper())]
    S = [{"h": f"{len(rows)} rules", "table": {"cols": ["rule", "program", "kind", "flag", "title"], "rows": rows}}]
    _emit(_render(S, a.format, rows, "stackcheck rules"), a.out)
    return 0


def cmd_verify(a):
    py = sys.executable
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    steps = [("gates G0-G8", [py, "gates.py"], ROOT / "handoff" / "v0.1"),
             ("pytest", [py, "-m", "pytest", "-q"], BUILD),
             ("T9 fuzz, 5000 refinements", [py, "-m", "stackcheck.t9fuzz", "--n", "5000", "--out", "T9FUZZ.json"], BUILD)]
    if a.full:
        steps += [("theorems T1-T9", [py, "-m", "stackcheck.theorems", "--out", "THEOREMS.json"], BUILD),
                  ("T7 exactness, 2000 states", [py, "-m", "stackcheck.t7", "--n", "2000", "--out", "T7.json"], BUILD)]
    if a.mutation:
        steps += [("mutation analysis", [py, "-m", "stackcheck.mutate", "--out", "MUTATION_latest.json"], BUILD)]
    failed = 0
    for name, cmd, cwd in steps:
        t = time.time()
        p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
        ok = p.returncode == 0
        failed += not ok
        tail = [l for l in (p.stdout + p.stderr).strip().splitlines() if l.strip()][-1:] or [""]
        print(f"{'PASS' if ok else 'FAIL'}  {name:28s} {time.time() - t:7.1f}s  {tail[0][:110]}")
        if not ok and a.verbose:
            print(p.stdout[-4000:], p.stderr[-4000:])
    return 1 if failed else 0


# ---------------------------------------------------------------------------

def build_parser():
    ap = argparse.ArgumentParser(prog="stackcheck", description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__.split("\n", 2)[2])
    ap.add_argument("--handoff", help="rules/schema directory (default: handoff/v0.1, or $STACKCHECK_HANDOFF)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def out_opts(p, fmt=True):
        if fmt:
            p.add_argument("--format", "-f", choices=["md", "html", "json"], default="md")
        p.add_argument("--out", "-o")

    p = sub.add_parser("template", help="blank BuildingState");
    p.add_argument("--as-of"); out_opts(p, fmt=False); p.set_defaults(fn=cmd_template)
    p = sub.add_parser("check", help="schema + intake"); p.add_argument("state"); p.set_defaults(fn=cmd_check)
    for name, fn, h in (("solve", cmd_solve, "the dossier"), ("explain", cmd_explain, "trace one rule"),
                        ("whatif", cmd_whatif, "effect of learning facts")):
        p = sub.add_parser(name, help=h)
        p.add_argument("state", help="BuildingState JSON, or - for stdin")
        if name == "explain":
            p.add_argument("rule")
            p.add_argument("--mode", choices=["floor", "planning", "upside", "all"], default="all")
        p.add_argument("--set", action="append", default=[], metavar="PATH=VALUE", required=name == "whatif")
        p.add_argument("--force", action="store_true", help="run even if the state fails the schema")
        if name == "solve":
            p.add_argument("--top", type=int, default=15, help="missing inputs to list")
        out_opts(p); p.set_defaults(fn=fn)
    p = sub.add_parser("diff", help="compare two states"); p.add_argument("a"); p.add_argument("b"); out_opts(p)
    p.set_defaults(fn=cmd_diff)
    p = sub.add_parser("rules", help="rule catalogue"); p.add_argument("--program"); out_opts(p); p.set_defaults(fn=cmd_rules)
    p = sub.add_parser("verify", help="run the verification stack")
    p.add_argument("--full", action="store_true", help="also theorems (~15 min) and T7")
    p.add_argument("--mutation", action="store_true", help="also mutation analysis (slow)")
    p.add_argument("--verbose", "-v", action="store_true"); p.set_defaults(fn=cmd_verify)
    return ap


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    a = build_parser().parse_args(argv)
    return a.fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
