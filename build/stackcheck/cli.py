"""stackcheck: verify an NYC building-incentive stack for one lot.

    stackcheck template [--as-of DATE] [-o state.json]     blank BuildingState, every leaf null (= UNKNOWN)
    stackcheck fetch "ADDRESS|BBL" -o lot.json [--as-of DATE] [--mn-zone Z] [--jamaica yes|no] [--dac yes|no]
                                                           public records for a lot -> BuildingState, private UNKNOWN
    stackcheck ingest STATE --bill BILL.pdf --quote QUOTE.pdf -o draft.json
                                                           candidate private.* fields from documents, with a review table
    stackcheck review STATE --approve                      mark an ingested state's extracted fields as reviewed
    stackcheck check STATE                                 schema + intake findings (exit 1 on any)
    stackcheck solve STATE [--format md|html|json] [-o F]  the dossier: floor / planning / upside, what to learn next
    stackcheck explain STATE RULE [--mode floor|planning|upside|all]
                                                           every expression of one rule, evaluated, with its sources
    stackcheck whatif STATE --set PATH=VALUE ...           what changes if you learn these facts
    stackcheck diff STATE_A STATE_B                        what changed between two states
    stackcheck rules [--program P]                         the rule catalogue
    stackcheck verify [--full] [--mutation]                gates, tests, and (full) the theorem suite and T7
    stackcheck mutate --out M.json [--all] [--files F ...] [--workers N] [--report M.run.txt]
                                                           mutation analysis of the golden vectors (rules + rate records)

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
    p = Path(a.handoff or os.environ.get("STACKCHECK_HANDOFF") or ROOT / "handoff" / "v0.3")
    return p if p.is_absolute() or p.exists() else ROOT / p  # relative paths: cwd first, then the repo root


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


def cmd_fetch(a):
    from . import fetch as F
    out = Path(a.out)
    raw_path = out.with_name(out.stem + ".fetch.json")
    cat = D.Catalogue(_handoff(a))
    try:
        state, fx, report = F.fetch(a.target, a.as_of or dt.date.today().isoformat(), cat.template,
                                    _handoff(a) / "sources" / "raw" / "ll97_cbl26.xlsx", fixture_rel=raw_path.name,
                                    mn_zone=a.mn_zone, jamaica=a.jamaica, dac=a.dac, icap_scaa=a.icap_scaa)
    except F.FetchError as ex:
        print(f"fetch: {ex}", file=sys.stderr)
        return 2
    raw_path.write_text(json.dumps(fx, indent=1), encoding="utf-8")
    out.write_text(json.dumps(state, indent=1), encoding="utf-8")
    print(F.summary(report, state))
    errs = schema_errors(state, _handoff(a))
    for e in errs:
        print(f"schema  {e}")
    print(f"wrote {out} (raw responses: {raw_path})", file=sys.stderr)
    return 1 if errs else 0


def cmd_check(a):
    from .intake import check
    state = _load(a.state)
    errs = schema_errors(state, _handoff(a))
    for e in errs:
        print(f"schema  {e}")
    found = [] if errs else check(state)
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


def find_browser() -> str | None:
    """A Chromium-family browser for headless print-to-PDF ($STACKCHECK_BROWSER first)."""
    import shutil
    cands = [os.environ.get("STACKCHECK_BROWSER"),
             r"C:\Program Files\Google\Chrome\Application\chrome.exe",
             r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
             r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
             "/opt/pw-browsers/chromium", shutil.which("chromium"), shutil.which("google-chrome"),
             shutil.which("chrome"), shutil.which("msedge")]
    return next((c for c in cands if c and Path(c).exists()), None)


def html_to_pdf(html_text: str, out: str) -> None:
    import tempfile
    exe = find_browser()
    if not exe:
        raise SystemExit("no Chromium-family browser found for --format pdf; set STACKCHECK_BROWSER, or render html "
                         "and print it")
    target = Path(out).resolve()
    with tempfile.TemporaryDirectory(dir=target.parent) as td:
        rendered = Path(td) / "bid.pdf"
        src = Path(td) / "page.html"
        src.write_text(html_text, encoding="utf-8")
        cmd = [exe, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-pdf-header-footer",
               f"--user-data-dir={Path(td) / 'profile'}", f"--print-to-pdf={rendered}", src.resolve().as_uri()]
        result = subprocess.run(cmd, capture_output=True, timeout=120)
        if result.returncode or not rendered.is_file() or rendered.stat().st_size == 0:
            raise SystemExit(f"the browser did not write {out} (exit {result.returncode})")
        rendered.replace(target)
    print(f"wrote {out}", file=sys.stderr)


def review_status(state_path: str) -> str | None:
    """None: not an ingested state. 'approved': `stackcheck review --approve` signed this exact file. Otherwise
    'pending' (never reviewed, or the file changed after approval: the approval is bound to its sha256)."""
    from .ingest import sha256, sidecar_path
    if state_path == "-":
        return None
    side = sidecar_path(state_path)
    if not side.exists():
        return None
    rv = json.loads(side.read_text(encoding="utf-8")).get("review") or {}
    if rv.get("status") == "approved" and rv.get("state_sha256") == sha256(state_path):
        return "approved"
    return "pending"


def cmd_ingest(a):
    from . import ingest as I
    from .intake import check
    if not a.bill and not a.quote:
        raise SystemExit("ingest needs --bill and/or --quote")
    base = _load(a.state)
    bill = I.pdf_pages(a.bill) if a.bill else None
    quote = I.pdf_pages(a.quote) if a.quote else None
    if a.extractor == "llm":
        with I.llm_session(a.llm_url, spawn=a.spawn_llm) as llm:
            draft, side = I.ingest(base, bill, quote, "llm", ask=llm.ask)
    else:
        draft, side = I.ingest(base, bill, quote)
    out = Path(a.out)
    side["state"] = out.name
    side["base"] = str(a.state)
    side["documents"] = {k: {"path": str(p), "sha256": I.sha256(p), "pages": len(pg)}
                         for k, p, pg in (("bill", a.bill, bill), ("quote", a.quote, quote)) if p}
    side["check"] = {"schema_errors": schema_errors(draft, _handoff(a)), "intake": check(draft)}
    out.write_text(json.dumps(draft, indent=1), encoding="utf-8")
    sp = I.sidecar_path(out)
    sp.write_text(json.dumps(side, indent=1, default=str), encoding="utf-8")
    print(I.review_table(side))
    print(f"\nwrote {out} and {sp}. Review every row against the document, edit {out} where it is wrong, then\n"
          f"  stackcheck review {out} --approve\nbefore a contractor PDF can be rendered without a DRAFT stamp.")
    return 0


def cmd_review(a):
    from . import ingest as I
    from .intake import check
    sp = I.sidecar_path(a.state)
    if not sp.exists():
        raise SystemExit(f"{a.state} has no ingest sidecar ({sp.name}); nothing to review")
    side = json.loads(sp.read_text(encoding="utf-8"))
    state = _load(a.state)
    errors = schema_errors(state, _handoff(a))
    side["check"] = {"schema_errors": errors, "intake": [] if errors else check(state)}
    print(I.review_table(side))
    if a.approve:
        if side["check"]["schema_errors"]:
            raise SystemExit("the state fails the schema; fix it before approving")
        side["review"] = {"status": "approved", "approved_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                          "state_sha256": I.sha256(a.state), "intake_findings_at_approval": len(side["check"]["intake"])}
        sp.write_text(json.dumps(side, indent=1, default=str), encoding="utf-8")
        print(f"\napproved {a.state} (bound to its current contents; any later edit needs a new approval)")
    else:
        print(f"\nreview status: {review_status(a.state)}")
    return 0


def cmd_solve(a):
    state = apply_sets(_load(a.state), a.set)
    _guard(state, a)
    cat = D.Catalogue(_handoff(a))
    an = D.analyse(state, _solver(a), cat, floor_as_of=a.audience == "contractor")
    if a.format == "pdf" and not a.out:
        raise SystemExit("--format pdf needs --out FILE.pdf")
    if a.audience == "contractor":
        review = review_status(a.state)
        reasons = []
        if review == "pending":
            reasons.append("extracted fields are not reviewed")
        if review == "approved" and a.set:
            reasons.append("scenario overrides are outside the approved file")
        if an["pricing_review"]:
            reasons.append("pricing requires source confirmation")
        if an["intake"]:
            reasons.append("resolve intake findings")
        if reasons and not a.draft:
            raise SystemExit("; ".join(reasons + an["pricing_review"]) + ". Use --draft to inspect the estimate.")
        draft = "; ".join(reasons) or ("scenario for review" if a.draft else None)
        an["draft"] = draft
        S = D.contractor_sections(an, cat.describe, top=min(a.top, 8), draft=draft)
        if a.format == "json":
            text = json.dumps(D.jsonable(an), indent=2, ensure_ascii=False)
        elif a.format in ("html", "pdf"):
            text = D.to_html(S, "stackcheck bid sheet", css=D._PRINT_CSS)
        else:
            text = D.to_markdown(S)
    else:
        text = _render(D.sections(an, top=a.top), "html" if a.format == "pdf" else a.format, an)
    if a.format == "pdf":
        html_to_pdf(text, a.out)
    else:
        _emit(text, a.out)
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


def verification_issues(report):
    """A completed computation can still report a failed or inconclusive check."""
    if "vector_mismatches" in report:
        return len(report["vector_mismatches"]) + report["random_mismatches"]
    if "results" in report:
        accepted = {"PROVED", "PROVED (grid)", "WITNESS FOUND", "NOT APPLICABLE"}
        return sum(row["status"] not in accepted and not (
            row["status"] == "COUNTEREXAMPLE" and row.get("detail")
        ) for row in report["results"]) or int(not report["results"])
    raise ValueError("unrecognized verification report")


def cmd_verify(a):
    py = sys.executable
    hd = _handoff(a).resolve()
    env = dict(os.environ, PYTHONIOENCODING="utf-8", STACKCHECK_HANDOFF=str(hd))
    print(f"handoff: {hd}")
    tag = "" if hd == (ROOT / "handoff" / "v0.1").resolve() else "_" + hd.name.replace(".", "")  # v0.1 keeps its files
    steps = [("gates G0-G8", [py, "gates.py"], hd),
             ("pytest", [py, "-m", "pytest", "-q"], BUILD),
             ("T9 fuzz, 5000 refinements", [py, "-m", "stackcheck.t9fuzz", "--n", "5000", "--lines", "all", "--out", f"T9FUZZ{tag}.json"], BUILD)]
    if a.full:
        steps += [("theorems T1-T9", [py, "-m", "stackcheck.theorems", "--out", f"THEOREMS{tag}.json"], BUILD),
                  ("T7 exactness, 2000 states", [py, "-m", "stackcheck.t7", "--n", "2000", "--out", f"T7{tag}.json"], BUILD)]
    if a.mutation:
        steps += [("mutation analysis", [py, "-m", "stackcheck.mutate", "--out", f"MUTATION_latest{tag}.json"], BUILD)]
    failed = 0
    for name, cmd, cwd in steps:
        t = time.time()
        e = env if name != "pytest" else {k: v for k, v in env.items() if k != "STACKCHECK_HANDOFF"}  # tests pin their own versions
        p = subprocess.run(cmd, cwd=cwd, env=e, capture_output=True, text=True, encoding="utf-8", errors="replace")
        ok = p.returncode == 0
        if ok and name.startswith(("theorems ", "T7 ")):
            report = json.loads((BUILD / cmd[-1]).read_text(encoding="utf-8"))
            issues = verification_issues(report)
            if issues:
                print(f"{issues} unresolved or failing checks in {cmd[-1]}")
                ok = False
        failed += not ok
        tail = [l for l in (p.stdout + p.stderr).strip().splitlines() if l.strip()][-1:] or [""]
        print(f"{'PASS' if ok else 'FAIL'}  {name:28s} {time.time() - t:7.1f}s  {tail[0][:110]}")
        if not ok and a.verbose:
            print(p.stdout[-4000:], p.stderr[-4000:])
    return 1 if failed else 0


def cmd_x485(a):
    from . import x485 as X
    state = json.loads(Path(a.state).read_text(encoding="utf-8"))
    state, side = X.prefill(state, Path(a.db) if a.db else X.DEFAULT_DB)
    if a.project:
        state["private"]["residential"]["x485_project"] = True
    out = Path(a.out or a.state)
    out.write_text(json.dumps(state, indent=1, ensure_ascii=False) + chr(10), encoding="utf-8")
    out.with_suffix(".x485.json").write_text(json.dumps(side, indent=1, ensure_ascii=False) + chr(10), encoding="utf-8")
    for k, v in side["filled"].items():
        print(f"{k} = {v['value']!r}  ({v['source']})")
    if not side["filled"]:
        print(f"no uapcap row for BBL {side['bbl']}")
    return 0


def cmd_mutate(a):
    from . import mutate as M
    argv = ["--out", a.out, "--workers", str(a.workers)] + (["--all"] if a.all else []) + (["--rates"] if a.rates else [])
    argv += (["--files", *a.files] if a.files else []) + (["--report", a.report] if a.report else [])
    return M.main(argv, handoff=_handoff(a))


# ---------------------------------------------------------------------------

def build_parser():
    ap = argparse.ArgumentParser(prog="stackcheck", description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__.split("\n", 2)[2])
    ap.add_argument("--handoff", help="rules/schema directory (default: handoff/v0.3, or $STACKCHECK_HANDOFF)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def out_opts(p, fmt=True):
        if fmt:
            p.add_argument("--format", "-f", choices=["md", "html", "json"], default="md")
        p.add_argument("--out", "-o")

    p = sub.add_parser("template", help="blank BuildingState");
    p.add_argument("--as-of"); out_opts(p, fmt=False); p.set_defaults(fn=cmd_template)
    p = sub.add_parser("check", help="schema + intake"); p.add_argument("state"); p.set_defaults(fn=cmd_check)
    p = sub.add_parser("fetch", help="public records for a lot -> BuildingState (private UNKNOWN)")
    p.add_argument("target", help='an address ("295 Madison Ave, Manhattan") or a BBL (1012750050 or 1-01275-0050)')
    p.add_argument("--out", "-o", required=True); p.add_argument("--as-of")
    p.add_argument("--mn-zone", choices=["south59", "59to96", "north96"], help="Manhattan: where the lot sits against the 59th/96th St centerlines")
    yn = ["yes", "no"]
    p.add_argument("--jamaica", choices=yn, help="Queens: ConEd confirmed the lot is on the Jamaica network")
    p.add_argument("--dac", choices=yn, help="NYS disadvantaged community")
    p.add_argument("--icap-scaa", choices=yn, help="inside the ICAP special commercial abatement area")
    p.set_defaults(fn=cmd_fetch)
    p = sub.add_parser("ingest", help="candidate private.* fields from a bill and a quote, for review")
    p.add_argument("state", help="the lot's BuildingState (e.g. from `stackcheck fetch`)")
    p.add_argument("--bill", help="utility bill PDF"); p.add_argument("--quote", help="contractor quote PDF")
    p.add_argument("--out", "-o", required=True)
    p.add_argument("--extractor", choices=["rules", "llm"], default="rules",
                   help="rules: deterministic, offline (default); llm: a local OpenAI-compatible model proposes, the same checks verify")
    p.add_argument("--llm-url", default="http://127.0.0.1:8096/v1")
    p.add_argument("--spawn-llm", action="store_true", help="start the local model for this pass and shut it down after")
    p.set_defaults(fn=cmd_ingest)
    p = sub.add_parser("review", help="show an ingested state's review table; --approve to sign it off")
    p.add_argument("state"); p.add_argument("--approve", action="store_true"); p.set_defaults(fn=cmd_review)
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
            p.add_argument("--audience", choices=["audit", "contractor"], default="audit",
                           help="audit: the full dossier (default); contractor: a two-page bid attachment")
            p.add_argument("--draft", action="store_true", help="contractor: render an unreviewed ingest as a watermarked draft")
            p.add_argument("--format", "-f", choices=["md", "html", "json", "pdf"], default="md")
            p.add_argument("--out", "-o"); p.set_defaults(fn=fn)
            continue
        out_opts(p); p.set_defaults(fn=fn)
    p = sub.add_parser("diff", help="compare two states"); p.add_argument("a"); p.add_argument("b"); out_opts(p)
    p.set_defaults(fn=cmd_diff)
    p = sub.add_parser("rules", help="rule catalogue"); p.add_argument("--program"); out_opts(p); p.set_defaults(fn=cmd_rules)
    p = sub.add_parser("verify", help="run the verification stack")
    p.add_argument("--full", action="store_true", help="also theorems (~15 min) and T7")
    p.add_argument("--mutation", action="store_true", help="also mutation analysis (slow)")
    p.add_argument("--verbose", "-v", action="store_true"); p.set_defaults(fn=cmd_verify)
    p = sub.add_parser("x485", help="x485-v0.3 option: prefill private.residential from the uapcap zoning database")
    p.add_argument("action", choices=["prefill"]); p.add_argument("state")
    p.add_argument("--db", help="uapcap.sqlite (default: ../uapcap/build/db/uapcap.sqlite)")
    p.add_argument("--project", action="store_true", help="also declare x485_project = true")
    p.add_argument("--out", "-o"); p.set_defaults(fn=cmd_x485)
    p = sub.add_parser("mutate", help="mutation analysis of the golden vectors (rule files and rate records)")
    p.add_argument("--out", "-o", default="MUTATION.json"); p.add_argument("--report", help="by-file / by-class summary")
    p.add_argument("--all", action="store_true", help="every rule file plus the rate records")
    p.add_argument("--rates", action="store_true", help="add the rate records to the default rule files")
    p.add_argument("--files", nargs="+", help="rule files to mutate (coned_rates.yaml = rate records)")
    p.add_argument("--workers", type=int, default=1); p.set_defaults(fn=cmd_mutate)
    return ap


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    a = build_parser().parse_args(argv)
    return a.fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
