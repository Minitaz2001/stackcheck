"""The dossier: one building state in, one decision document out (stackcheck solve).

Three numbers per program, read off one solver pass per mode:

    floor     strict: no fact you can still learn lowers it (T9). Undated applications, unanswered measure fields and
              FATAL sequence edges whose dates are not both recorded all count $0 here.
    planning  the rules as written (CONSERVATIVE): unknown deadlines you can still meet count as met, PENDING = $0.
    upside    the looser reading of each open ambiguity, only where an upside_assumption names it.

floor <= planning <= upside at every state (T2). Everything below is a view of Solver.solve(); nothing here decides a
verdict. The dossier is a list of sections, each {"h", "p": [...], "table": {"cols", "rows"}}, rendered to markdown,
HTML or JSON by the functions at the bottom.
"""
from __future__ import annotations

import html
import json
import re
from decimal import Decimal
from pathlib import Path

import yaml

from .solve import Solver

HANDOFF = Path(__file__).resolve().parents[2] / "handoff" / "v0.1"

LINES = [  # program dollar lines: the three rules STK-TOT-001 sums
    ("ConEd C&I incentive", "CE-PAY-001"),
    ("ConEd Jamaica NWS bonus", "CE-NWS-001"),
    ("NYSERDA FlexTech cost-share", "FT-PAY-001"),
]
EXPOSURE = ["LL97-PEN-001", "LL97-PEN-003", "LL97-PEN-002"]  # reported beside the stack, never netted (STK-INFO-001)
DEADLINES = ["CE-WIN-001", "CE-TIME-001", "CE-NWS-004", "FT-WIN-001", "FT-TIME-001", "ICAP-WIN-001"]
MODES = [("floor", "FLOOR"), ("planning", "CONSERVATIVE"), ("upside", "UPSIDE")]
_DATE = re.compile(r"date\('(\d{4}-\d{2}-\d{2})'\)")


# ---------------------------------------------------------------------------
# formatting
# ---------------------------------------------------------------------------

def money(x) -> str:
    if not isinstance(x, Decimal):
        return "unknown"
    q = x.quantize(Decimal("0.01"))
    s = f"{q:,.2f}"
    return "$" + (s[:-3] if s.endswith(".00") else s)


def jsonable(x):
    if isinstance(x, Decimal):
        return str(x)
    if isinstance(x, dict):
        return {str(k): jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [jsonable(v) for v in x]
    if x is None or isinstance(x, (bool, int, float, str)):
        return x
    return str(x)  # UNKNOWN, dates


def show(v) -> str:
    if v is None or type(v).__name__ == "_Unknown" or str(v) == "UNKNOWN":
        return "UNKNOWN"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, Decimal):
        return format(v.normalize(), "f") if v == v.to_integral() else str(v)
    return str(v)


def cite(r: dict, i: int = 0) -> str:
    cs = r.get("citation") or []
    if not cs:
        return ""
    c = cs[min(i, len(cs) - 1)]
    return f'{c["doc_id"]} p{c.get("page")}: "{c.get("quote", "").strip()}"'


# ---------------------------------------------------------------------------
# catalogues: schema leaf descriptions, event descriptions
# ---------------------------------------------------------------------------

class Catalogue:
    def __init__(self, handoff: Path):
        self.schema = json.loads((handoff / "schema" / "building_state.json").read_text(encoding="utf-8"))
        self.events = yaml.safe_load((handoff / "schema" / "events.yaml").read_text(encoding="utf-8"))["events"]

    def _resolve(self, node):
        while isinstance(node, dict) and "$ref" in node:
            node = self.schema["$defs"][node["$ref"].rsplit("/", 1)[1]]
        return node

    def describe(self, path: str) -> str:
        segs = path.split(".")
        if segs[:2] == ["private", "events"] and len(segs) == 3:
            e = self.events.get(segs[2]) or {}
            return e.get("desc", "") + (" (point of no return)" if e.get("point_of_no_return") else "")
        node, desc = self.schema, ""
        for seg in segs:
            name = re.sub(r"\[\d+\]$", "", seg.split("#")[0])
            node = self._resolve(node)
            props = node.get("properties") or {}
            if name not in props:
                return desc
            node = props[name]
            desc = node.get("description", desc) if isinstance(node, dict) else desc
            if seg.endswith("]") and isinstance(node, dict) and "items" in node:
                node = node["items"]
        return desc

    def template(self, as_of: str) -> dict:
        def blank(node):
            node = self._resolve(node)
            t = node.get("type")
            types = t if isinstance(t, list) else [t]
            if "object" in types and "properties" in node:
                return {k: blank(v) for k, v in node["properties"].items() if k != "provenance"}
            if "object" in types and "null" not in types:
                return {}
            if "array" in types:
                return []
            if types == ["string"]:
                return ""  # required, never null (public.bbl): the check names it until it is filled in
            return None
        out = blank(self.schema)
        out["schema_version"] = "0.1"
        out["as_of"] = as_of
        return out


# ---------------------------------------------------------------------------
# analysis
# ---------------------------------------------------------------------------

def dollars(mode_res: dict, rid: str) -> Decimal:
    return mode_res["payouts"].get(rid, Decimal(0)) if mode_res["rules"].get(rid) == "TRUE" else Decimal(0)


def analyse(state: dict, solver: Solver | None = None, cat: Catalogue | None = None) -> dict:
    """Structured analysis (JSON-able after jsonable()); the renderers read only this."""
    solver = solver or Solver(HANDOFF)
    cat = cat or Catalogue(solver.handoff)
    res = solver.solve(state)
    by = {"floor": res["floor"], "planning": {k: res[k] for k in ("rules", "outputs", "payouts", "edges",
                                                                  "missing_inputs", "missing_by_rule")},
          "upside": res["upside"]}
    R = solver.rules

    lines = []
    for label, rid in LINES:
        lines.append({"label": label, "rule": rid,
                      "status": {m: by[m]["rules"][rid] for m, _ in MODES},
                      "usd": {m: dollars(by[m], rid) for m, _ in MODES}})
    totals = {"floor": res["totals"]["floor"], "planning": res["totals"]["conservative"],
              "upside": res["totals"]["upside"]}

    exposure = [{"rule": rid, "title": R[rid]["title"], "status": by["planning"]["rules"][rid],
                 "usd": by["planning"]["payouts"].get(rid)} for rid in EXPOSURE if rid in R]

    # what moves the floor: each missing input inherits the upside-minus-floor gap of every dollar line it holds
    gap = {rid: by["upside"]["payouts"].get(rid, Decimal(0)) * (by["upside"]["rules"][rid] == "TRUE")
           - dollars(by["floor"], rid) for _, rid in LINES}
    paths: dict[str, dict] = {}
    for m, _ in MODES:
        for rid, ps in by[m]["missing_by_rule"].items():
            for p in ps:
                e = paths.setdefault(p, {"path": p, "gates": set(), "modes": set(), "usd": Decimal(0)})
                e["gates"].add(rid)
                e["modes"].add(m)
    line_ids = [rid for _, rid in LINES]
    for e in paths.values():
        e["usd"] = sum((gap[r] for r in e["gates"] if r in gap), Decimal(0))
        e["holds"] = sorted(r for r in e["gates"] if r in line_ids)
        e["blocks_planning"] = "planning" in e["modes"]
        e["desc"] = cat.describe(e["path"])
        e["gates"] = sorted(e["gates"])
        e["modes"] = [m for m, _ in MODES if m in e["modes"]]
    missing = sorted(paths.values(), key=lambda e: (-e["usd"], not e["holds"], -len(e["gates"]), e["path"]))

    # points of no return: the FATAL and RISK edges, read in planning (live = rule not FALSE)
    edges = []
    for rid in solver.order:
        for e in R[rid].get("chronological_prerequisites") or []:
            key = f"{rid}:{e['before']}{e['relation']}{e['after']}:{e['severity']}"
            st = by["planning"]["edges"].get(key)
            if st is None:
                continue
            ev = ((state.get("private") or {}).get("events") or {})
            edges.append({"rule": rid, "severity": e["severity"], "status": st, "before": e["before"],
                          "after": e["after"], "relation": e["relation"], "effect": e.get("effect", ""),
                          "before_date": ev.get(e["before"]), "after_date": ev.get(e["after"])})
    edges.sort(key=lambda e: (e["severity"] != "FATAL", {"VIOLATED": 0, "OPEN": 1, "SATISFIED": 2, "DEAD": 3}[e["status"]]))

    deadlines = []
    for rid in DEADLINES:
        if rid not in R:
            continue
        text = json.dumps({k: R[rid].get(k) for k in ("let", "preconditions")})
        deadlines.append({"rule": rid, "title": R[rid]["title"], "dates": sorted(set(_DATE.findall(text))),
                          "status": {m: by[m]["rules"][rid] for m, _ in MODES}})

    traps = [{"rule": rid, "title": R[rid]["title"], "status": by["planning"]["rules"][rid], "cite": cite(R[rid])}
             for rid in solver.order if R[rid].get("kind") == "trap" and by["planning"]["rules"][rid] != "FALSE"]

    # why the three numbers differ: assumptions on rules whose verdict or dollars move between modes
    why = []
    for rid in solver.order:
        st = {m: by[m]["rules"][rid] for m, _ in MODES}
        usd = {m: by[m]["payouts"].get(rid) for m, _ in MODES}
        for m, field, other in (("floor", "floor_assumptions", "planning"), ("upside", "upside_assumptions", "planning")):
            if (st[m], usd[m]) != (st[other], usd[other]):
                for k, a in (R[rid].get(field) or {}).items():
                    why.append({"rule": rid, "mode": m, "name": k, "basis": a.get("basis", "")})
        if st["floor"] == "PENDING" and st["planning"] == "TRUE" and any(
                e["rule"] == rid and e["severity"] == "FATAL" and e["status"] == "OPEN" for e in edges):
            why.append({"rule": rid, "mode": "floor", "name": "open_fatal_edge",
                        "basis": "a FATAL sequence edge is not discharged (both dates recorded, order kept), so a date "
                                 "still to be learned could void this rule; the strict floor holds it at PENDING"})

    verdicts = []
    for _, rid in LINES:
        verdicts.append({"rule": rid, "title": R[rid]["title"], "status": by["planning"]["rules"][rid],
                         "cite": cite(R[rid]), "flag": R[rid].get("determinism_flag")})

    # wording the 2026-12-08 gate requires (HANDOFF.md, "Dossier wording required by the gate")
    P = by["planning"]["rules"]
    advice = []
    if P.get("STK-EXCL-001") in ("TRUE", "PENDING"):
        advice.append("Get ConEd's written confirmation that the FlexTech study is a separate project before filing the "
                      "FlexTech application (ConEd's same-project clause says \"applied for\").")
    if any(e["status"] == "TRUE" for e in exposure) or any(P.get(r) in ("TRUE", "PENDING") for r in ("LL97-EMI-001", "LL97-LIM-001")):
        advice.append("LL97 figures are from LL84 as reported; confirm the building has no unmetered fuel-oil deliveries "
                      "(A-LL84-NA-ZERO). Penalties are upper bounds.")
    if P.get("CE-ELIG-003") == "PENDING":
        advice.append("Send 12 months of ConEd bills to unlock the electric-measure estimate (A-CE-PEAK-ACCOUNT).")
    if P.get("CE-ELIG-003") in ("FALSE", "PENDING"):
        advice.append("ConEd's Small and Medium Business program is an alternative this tool does not model; a $0 C&I "
                      "electric line is not $0 utility eligibility.")
    for rid, ev, deadline in (("CE-WIN-001", "coned_application_submitted", "2026-12-31"),
                              ("FT-WIN-001", "flextech_application_complete", "2030-12-31"),
                              ("ICAP-WIN-001", "icap_preliminary_filed", "2029-03-01")):
        if P.get(rid) == "PENDING" and ((state.get("private") or {}).get("events") or {}).get(ev) is None:
            advice.append(f"Did you file before {deadline}? Enter `private.events.{ev}`; until then this counts $0 in "
                          "the planning stack (D11).")
    codes = {f["code"] for f in res["intake"]}
    if "MEASURE_COST_EXCEEDS_PROJECT_COST" in codes:
        advice.append("ConEd C&I + NWS are not shown as bounded by project cost until the measure costs fit inside it (D14).")
    if "COMPLETION_BEFORE_INSTALL" in codes:
        advice.append("The 2026-10-15 rate guarantee and the NWS ready-by verdicts are unstable until the completion and "
                      "install dates agree.")

    pub = state.get("public") or {}
    return {
        "advice": advice,
        "bbl": pub.get("bbl"), "address": pub.get("address"), "as_of": state.get("as_of"),
        "intake": res["intake"], "lines": lines, "totals": totals, "exposure": exposure, "missing": missing,
        "edges": edges, "deadlines": deadlines, "traps": traps, "why": why, "verdicts": verdicts,
        "rules": {m: by[m]["rules"] for m, _ in MODES},
    }


def diff(a: dict, b: dict) -> dict:
    """What changed between two analyses: totals and every rule verdict, per mode."""
    out = {"totals": {m: (a["totals"][m], b["totals"][m]) for m, _ in MODES if a["totals"][m] != b["totals"][m]},
           "rules": []}
    for m, _ in MODES:
        for rid, st in a["rules"][m].items():
            if b["rules"][m].get(rid) != st:
                out["rules"].append({"mode": m, "rule": rid, "from": st, "to": b["rules"][m].get(rid)})
    return out


# ---------------------------------------------------------------------------
# sections
# ---------------------------------------------------------------------------

def _st(s):
    return {"TRUE": "yes", "FALSE": "no", "PENDING": "pending"}.get(s, s)


def _usd_cell(line, m):
    s = line["status"][m]
    if s == "TRUE":
        return money(line["usd"][m])
    return "$0 (pending)" if s == "PENDING" else "—"


def sections(a: dict, top: int = 15) -> list[dict]:
    S = []
    head = " · ".join(x for x in (a.get("address"), f"BBL {a['bbl']}" if a.get("bbl") else None, f"as of {a['as_of']}") if x)
    S.append({"h": "stackcheck dossier", "p": [head]})

    if a["intake"]:
        S.append({"h": "intake: fix before relying on any number",
                  "p": [f"**{f['code']}** — {f['message']}" for f in a["intake"]]})

    if a.get("advice"):
        S.append({"h": "before you rely on this", "p": a["advice"]})

    rows = [[f"{l['label']} ({l['rule']})"] + [_usd_cell(l, m) for m, _ in MODES] for l in a["lines"]]
    rows.append(["**incentive stack**"] + [f"**{money(a['totals'][m])}**" for m, _ in MODES])
    S.append({"h": "the stack",
              "p": ["floor: no fact you can still learn lowers it. planning: the rules as written. upside: the looser "
                    "reading of each open ambiguity. floor ≤ planning ≤ upside, always."],
              "table": {"cols": ["program", "floor", "planning", "upside"], "rows": rows}})

    if a["exposure"]:
        S.append({"h": "LL97 exposure (beside the stack, never netted)",
                  "table": {"cols": ["rule", "what", "verdict", "amount"],
                            "rows": [[e["rule"], e["title"], _st(e["status"]),
                                      money(e["usd"]) if e["status"] == "TRUE" else "—"] for e in a["exposure"]]}})

    if a["why"]:
        S.append({"h": "why the three numbers differ",
                  "table": {"cols": ["rule", "mode", "assumption", "basis"],
                            "rows": [[w["rule"], w["mode"], w["name"], w["basis"]] for w in a["why"]]}})

    if a["missing"]:
        m = a["missing"][:top]
        S.append({"h": "what to find out next",
                  "p": ["ranked by the upside-minus-floor dollars of the program lines each input holds (an "
                        "attribution, not a marginal value: two inputs holding one line each carry its whole gap)."
                        + (f" {len(a['missing']) - top} more in the JSON output." if len(a["missing"]) > top else "")],
                  "table": {"cols": ["input", "holds", "gap", "missing in", "what it is"],
                            "rows": [[f"`{e['path']}`", ", ".join(e["holds"]) or ", ".join(e["gates"][:3]),
                                      money(e["usd"]) if e["usd"] else "—", ", ".join(e["modes"]),
                                      e["desc"][:140]] for e in m]}})

    fatal = [e for e in a["edges"] if e["severity"] == "FATAL"]
    if fatal:
        S.append({"h": "points of no return",
                  "p": ["FATAL edges: taking the later step before the earlier one forfeits the rule. OPEN = not both "
                        "dated yet; the strict floor counts the rule only once every FATAL edge is SATISFIED."],
                  "table": {"cols": ["status", "must come first", "then", "rule", "effect"],
                            "rows": [[f"**{e['status']}**" if e["status"] == "VIOLATED" else e["status"],
                                      f"{e['before']} ({e['before_date'] or '?'})",
                                      f"{e['after']} ({e['after_date'] or '?'})", e["rule"], e["effect"]]
                                     for e in fatal]}})

    if a["deadlines"]:
        S.append({"h": "deadlines",
                  "table": {"cols": ["rule", "deadline", "dates", "floor", "planning", "upside"],
                            "rows": [[d["rule"], d["title"], ", ".join(d["dates"])] + [_st(d["status"][m]) for m, _ in MODES]
                                     for d in a["deadlines"]]}})

    if a["traps"]:
        S.append({"h": "traps that apply",
                  "table": {"cols": ["rule", "verdict", "trap", "source"],
                            "rows": [[t["rule"], _st(t["status"]), t["title"], t["cite"][:220]] for t in a["traps"]]}})

    risk = [e for e in a["edges"] if e["severity"] == "RISK" and e["status"] in ("OPEN", "VIOLATED")]
    if risk:
        S.append({"h": "sequencing risks (not fatal)",
                  "table": {"cols": ["status", "first", "then", "rule", "effect"],
                            "rows": [[e["status"], e["before"], e["after"], e["rule"], e["effect"]] for e in risk]}})

    S.append({"h": "verdicts and their sources",
              "table": {"cols": ["rule", "planning", "flag", "source"],
                        "rows": [[v["rule"], _st(v["status"]), v["flag"] or "", v["cite"][:260]] for v in a["verdicts"]]}})
    return S


def explain_sections(t: dict) -> list[dict]:
    S = [{"h": f"{t['rule_id']} in {t['mode'].lower()}",
          "p": [f"{t['title']}", f"verdict **{_st(t['status'])}**, payout {money(t['payout']) if isinstance(t['payout'], Decimal) else show(t['payout'])}"
                f" · window {t['window']['start'] or '−∞'} .. {t['window']['end'] or '∞'} · {t['determinism_flag'] or ''}"]}]
    held = [k for k, v in t["edges"].items() if k.endswith(":FATAL") and v == "OPEN"]
    if t["mode"] == "FLOOR" and t["status"] == "PENDING" and held:
        S[0]["p"].append("held by the strict floor: FATAL edge " + ", ".join(f"`{k}`" for k in held)
                         + " is OPEN, so a date still to be learned could void the rule")
    if t["assumptions"]:
        S.append({"h": "assumptions applied in this mode",
                  "table": {"cols": ["name", "replaces", "with", "basis"],
                            "rows": [[k, f"`{a['replace']}`", f"`{a['with']}`", a.get("basis", "")] for k, a in t["assumptions"].items()]}})
    for key, h in (("lets", "let"), ("preconditions", "preconditions (all must be true)"),
                   ("exceptions", "exceptions (any true voids the rule)")):
        if t[key]:
            S.append({"h": h, "table": {"cols": ["value", "expression"] if key != "lets" else ["name", "value", "expression"],
                                        "rows": [([x["name"]] if key == "lets" else []) + [show(x["value"]), f"`{x['expr']}`"] for x in t[key]]}})
    if t["payout_formula"] or t["caps"]:
        rows = ([["payout", show(t["payout_formula"]["value"]), f"`{t['payout_formula']['expr']}`"]] if t["payout_formula"] else [])
        rows += [["cap", show(c["value"]), f"`{c['expr']}` — {c['basis'] or ''}"] for c in t["caps"]]
        S.append({"h": "amount (the least of these)", "table": {"cols": ["", "value", "expression"], "rows": rows}})
    if t["edges"]:
        S.append({"h": "sequence edges", "table": {"cols": ["edge", "status"], "rows": [[k, v] for k, v in t["edges"].items()]}})
    if t["missing"]:
        S.append({"h": "unknown inputs this rule read", "p": [", ".join(f"`{m}`" for m in dict.fromkeys(t["missing"]))]})
    if t["citation"]:
        S.append({"h": "sources", "p": [f'{c["doc_id"]} p{c.get("page")} {c.get("section", "")}: "{c.get("quote", "").strip()}"' for c in t["citation"]]})
    if t["notes"]:
        S.append({"h": "notes", "p": [" ".join(str(t["notes"]).split())]})
    return S


# ---------------------------------------------------------------------------
# renderers
# ---------------------------------------------------------------------------

def to_markdown(S: list[dict]) -> str:
    out = []
    for i, s in enumerate(S):
        out.append(("# " if i == 0 else "## ") + s["h"])
        out.append("")
        for p in s.get("p", []):
            out += [p, ""]
        t = s.get("table")
        if t:
            out.append("| " + " | ".join(t["cols"]) + " |")
            out.append("|" + "---|" * len(t["cols"]))
            for r in t["rows"]:
                out.append("| " + " | ".join(str(c).replace("|", "\\|").replace("\n", " ") for c in r) + " |")
            out.append("")
    return "\n".join(out)


def _inline(s: str) -> str:
    s = html.escape(str(s))
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    return re.sub(r"`(.+?)`", lambda m: "<code>" + m.group(1).replace(".", ".<wbr>") + "</code>", s)


_CSS = """
:root{--ink:#1d1f21;--mute:#6b6f76;--rule:#e3e3e0;--bg:#fbfbf9;--accent:#2d5b8a;--bad:#a33}
@media (prefers-color-scheme:dark){:root{--ink:#e6e6e3;--mute:#9a9ea5;--rule:#33363b;--bg:#16181b;--accent:#8fb4dc;--bad:#e07a7a}}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:1100px;margin:0 auto;padding:32px 24px 64px}
h1{font-size:26px;margin:0 0 4px}h2{font-size:17px;margin:36px 0 8px;border-bottom:1px solid var(--rule);padding-bottom:4px}
p{margin:6px 0;color:var(--ink)}main>p:first-of-type{color:var(--mute)}
table{border-collapse:collapse;width:100%;margin:8px 0;font-size:13.5px}
th,td{text-align:left;vertical-align:top;padding:6px 8px;border-bottom:1px solid var(--rule)}
th{color:var(--mute);font-weight:600}td.n{white-space:nowrap}.tw{overflow-x:auto}
code{font:12.5px ui-monospace,SFMono-Regular,Consolas,monospace;white-space:pre-wrap;overflow-wrap:anywhere}
strong{color:var(--accent)}section.intake strong{color:var(--bad)}
"""


def to_html(S: list[dict], title: str = "stackcheck dossier") -> str:
    out = [f"<!DOCTYPE html><html lang=en><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
           f"<title>{html.escape(title)}</title><style>{_CSS}</style></head><body><main>"]
    for i, s in enumerate(S):
        cls = " class=intake" if s["h"].startswith("intake") else ""
        out.append(f"<section{cls}>" + (f"<h1>{_inline(s['h'])}</h1>" if i == 0 else f"<h2>{_inline(s['h'])}</h2>"))
        out += [f"<p>{_inline(p)}</p>" for p in s.get("p", [])]
        t = s.get("table")
        if t:
            out.append("<div class=tw><table><thead><tr>" + "".join(f"<th>{_inline(c)}</th>" for c in t["cols"]) + "</tr></thead><tbody>")
            out += ["<tr>" + "".join(f"<td{' class=n' if len(str(c)) <= 24 else ''}>{_inline(c)}</td>" for c in r) + "</tr>"
                    for r in t["rows"]]
            out.append("</tbody></table></div>")
        out.append("</section>")
    out.append("</main></body></html>")
    return "\n".join(out)
