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

from .handoff import handoff_dir
HANDOFF = handoff_dir()

LINES = [  # program dollar lines: the three rules STK-TOT-001 sums
    ("ConEd C&I incentive", "CE-PAY-001"),
    ("ConEd Jamaica NWS bonus", "CE-NWS-001"),
    ("NYSERDA FlexTech cost-share", "FT-PAY-001"),
]
MF_LINES = [  # v0.3: the multifamily payouts STK-TOT-001 adds when the handoff has them
    ("ConEd multifamily measures (MFEEP / AMEEP)", "MF-PAYP-001"),
    ("ConEd AMEEP comprehensive (points tiers)", "MF-PAYC-001"),
    ("ConEd AMEEP-E electrification", "MF-PAYE-001"),
    ("ConEd MFEEP-E electrification", "MF-PAYM-001"),
]
MF_TRAP = "MF-TRAP-001"


def line_defs(rules) -> list[tuple[str, str]]:
    return [(lab, rid) for lab, rid in LINES + MF_LINES if rid in rules]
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


def clip(text, n: int) -> str:
    """Shorten to at most n characters on a word boundary, ending in an ellipsis; never cuts a word in half."""
    t = " ".join(str(text).split())
    if len(t) <= n:
        return t
    cut = t[:n - 1]
    sp = cut.rfind(" ")
    if sp > n // 3:
        cut = cut[:sp]
    return cut.rstrip(" ,;:.-—(") + "…"


def _quote(text: str, n: int | None = None) -> str:
    """A cited quote, clipped inside its quotation marks so the closing mark always survives."""
    q = " ".join(str(text).split())
    if n is not None:
        q = clip(q, max(n - 2, 8))
    return f'"{q}"'


def cite(r: dict, i: int = 0, n: int | None = None) -> str:
    cs = r.get("citation") or []
    if not cs:
        return ""
    c = cs[min(i, len(cs) - 1)]
    head = f'{c["doc_id"]} p{c.get("page")}: '
    return head + _quote(c.get("quote", ""), None if n is None else n - len(head))


def _page_text(doc_id: str, page) -> str:
    p = HANDOFF / "sources" / "text" / doc_id / f"p{int(page):04d}.txt"
    return " ".join(p.read_text(encoding="utf-8").split()) if p.exists() else ""


# FT-PAY-001's citation list carries one cost-share row (multifamily market rate) as its rate source. The rate the
# rule applies depends on private.building.sector_for_flextech, so the dossier quotes the matching row of the same
# pinned page instead. Each fragment is checked verbatim against the corpus text at render time (and by a test); a
# fragment that is not on the page is never shown. Footnote markers glued to a word ("Commercial6") are dropped for
# display only.
FT_SECTOR_QUOTES = {
    "commercial": ("nyserda_pon4192_summary", 3, ["Commercial6 50-75%"]),
    "institutional": ("nyserda_pon4192_summary", 3, ["Commercial6 50-75%"]),  # the rule applies the commercial rate
    "industrial": ("nyserda_pon4192_summary", 3, ["Industrial5 50%-75%"]),
    "multifamily_affordable": ("nyserda_pon4192_summary", 3, ["75% - 100%", "Multifamily - Affordable"]),
    "multifamily_market_rate": ("nyserda_pon4192_summary", 3, ["Multifamily - Market Rate 50%"]),
    "hospital": ("nyserda_pon4192_summary", 3, ["All other Hospitals may receive up to a 50% cost-share."]),
    "safety_net_hospital": ("nyserda_pon4192_summary", 3, ["Safety Net Hospitals and Hospitals located in a Disadvantaged "
                            "Community that have not previously participated in the FlexTech Program (PON4192) are eligible "
                            "for up to 75% cost-share, up to $250,000"]),
}
FT_CAP_CITATION = 4  # sector-neutral: "up to $500,000 or up to 20% Annual Energy Expenditure"
_FOOTNOTE = re.compile(r"(?<=[A-Za-z])\d{1,2}(?![0-9])")


def ft_sector_quote(sector) -> tuple[str, int, str] | None:
    spec = FT_SECTOR_QUOTES.get(sector)
    if not spec:
        return None
    doc, page, frags = spec
    text = _page_text(doc, page)
    if not text or not all(f in text for f in frags):
        return None
    return doc, page, " … ".join(_FOOTNOTE.sub("", f) for f in frags)


def cite_for(rid: str, r: dict, state: dict, n: int | None = None) -> str:
    """The citation that supports this rule's number for this building (sector-matched for FT-PAY-001)."""
    if rid == "FT-PAY-001":
        sector = (((state.get("private") or {}).get("building") or {}).get("sector_for_flextech"))
        q = ft_sector_quote(sector)
        if q:
            head = f"{q[0]} p{q[1]}: "
            return head + _quote(q[2], None if n is None else n - len(head))
        return cite(r, FT_CAP_CITATION, n)
    return cite(r, 0, n)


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

    defs = line_defs(R)
    lines = []
    for label, rid in defs:
        st = {m: by[m]["rules"][rid] for m, _ in MODES}
        if rid.startswith("MF-") and set(st.values()) == {"FALSE"}:
            continue  # a multifamily track this building can't use: nothing to show
        lines.append({"label": label, "rule": rid, "status": st,
                      "usd": {m: dollars(by[m], rid) for m, _ in MODES}})
    shown = [l["rule"] for l in lines]
    totals = {"floor": res["totals"]["floor"], "planning": res["totals"]["conservative"],
              "upside": res["totals"]["upside"]}

    exposure = [{"rule": rid, "title": R[rid]["title"], "status": by["planning"]["rules"][rid],
                 "usd": by["planning"]["payouts"].get(rid)} for rid in EXPOSURE if rid in R]

    # what moves the floor: each missing input inherits the upside-minus-floor gap of every dollar line it holds
    gap = {rid: by["upside"]["payouts"].get(rid, Decimal(0)) * (by["upside"]["rules"][rid] == "TRUE")
           - dollars(by["floor"], rid) for _, rid in defs}
    paths: dict[str, dict] = {}
    for m, _ in MODES:
        for rid, ps in by[m]["missing_by_rule"].items():
            for p in ps:
                e = paths.setdefault(p, {"path": p, "gates": set(), "modes": set(), "usd": Decimal(0)})
                e["gates"].add(rid)
                e["modes"].add(m)
    line_ids = [rid for _, rid in defs]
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

    traps = [{"rule": rid, "title": R[rid]["title"], "status": by["planning"]["rules"][rid], "cite": cite_for(rid, R[rid], state)}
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
    for rid in shown:
        verdicts.append({"rule": rid, "title": R[rid]["title"], "status": by["planning"]["rules"][rid],
                         "cite": cite_for(rid, R[rid], state), "flag": R[rid].get("determinism_flag")})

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
    if P.get("MF-TIME-001") == "FALSE" and any(P.get(r) == "PENDING" for _, r in MF_LINES):
        advice.append("Installed after ConEd's 2026-10-30 multifamily deadline: the fact sheet says incentives may be "
                      "\"revised or reduced\", so the affected lines count $0 until ConEd confirms an amount (MF-TIME-001).")
    codes = {f["code"] for f in res["intake"]}
    if "MEASURE_COST_EXCEEDS_PROJECT_COST" in codes:
        advice.append("ConEd C&I + NWS are not shown as bounded by project cost until the measure costs fit inside it (D14).")
    if "COMPLETION_BEFORE_INSTALL" in codes:
        advice.append("The 2026-10-15 rate guarantee and the NWS ready-by verdicts are unstable until the completion and "
                      "install dates agree.")

    pub = state.get("public") or {}
    priv = state.get("private") or {}
    tpc = ((priv.get("project") or {}).get("total_project_cost_usd"))
    try:
        tpc = Decimal(str(tpc)) if tpc not in (None, "") else None
    except Exception:
        tpc = None
    floor_only = sorted(set(by["floor"]["missing_inputs"]) - set(by["planning"]["missing_inputs"]))
    mf_trap = None
    if MF_TRAP in R:
        o = by["planning"]["outputs"]
        mf_trap = {"status": P.get(MF_TRAP), "forfeited": o.get(f"{MF_TRAP}.forfeited_usd"),
                   "ameep": o.get(f"{MF_TRAP}.ameep_usd"), "mfeep": o.get(f"{MF_TRAP}.mfeep_usd")}
    return {
        "advice": advice,
        "mf_trap": mf_trap,
        "project": {"total_project_cost_usd": tpc,
                    "sector_for_flextech": (priv.get("building") or {}).get("sector_for_flextech")},
        "floor_only_missing": floor_only,
        "titles": {rid: R[rid].get("title", "") for rid in solver.order},
        "events": dict(priv.get("events") or {}),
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

def _clip_cite(c: str, n: int) -> str:
    """Clip a rendered citation ('doc pN: "quote"') inside the quote, keeping both quotation marks."""
    if len(c) <= n or '"' not in c:
        return c if len(c) <= n else clip(c, n)
    head, q = c.split('"', 1)
    return head + _quote(q.rstrip('"'), n - len(head))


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
                                      clip(e["desc"], 140)] for e in m]}})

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
                            "rows": [[t["rule"], _st(t["status"]), t["title"], _clip_cite(t["cite"], 220)] for t in a["traps"]]}})

    risk = [e for e in a["edges"] if e["severity"] == "RISK" and e["status"] in ("OPEN", "VIOLATED")]
    if risk:
        S.append({"h": "sequencing risks (not fatal)",
                  "table": {"cols": ["status", "first", "then", "rule", "effect"],
                            "rows": [[e["status"], e["before"], e["after"], e["rule"], e["effect"]] for e in risk]}})

    S.append({"h": "verdicts and their sources",
              "table": {"cols": ["rule", "planning", "flag", "source"],
                        "rows": [[v["rule"], _st(v["status"]), v["flag"] or "", _clip_cite(v["cite"], 260)] for v in a["verdicts"]]}})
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
# contractor audience: a two-page bid attachment (stackcheck solve --audience contractor)
# ---------------------------------------------------------------------------

CONTRACTOR_COLS = ["Secured Today", "Expected (If Sequenced)", "Upside Potential"]  # floor, planning, upside
CE_LINES = ("CE-PAY-001", "CE-NWS-001")  # paid against the installed work; FlexTech pays for a study, not the install
INSTALL_LINES = CE_LINES + tuple(r for _, r in MF_LINES)  # every ConEd line paid against the installed work
LL97_2030 = "LL97-PEN-003"
# chronological order of the project steps; it respects every sequence edge in the rules (a test checks this)
SEQUENCE = ["flextech_application_complete", "flextech_po_issued", "flextech_study_work_start", "flextech_study_complete",
            "coned_application_submitted", "coned_piol_issued", "coned_piol_signed", "coned_pre_inspection_complete",
            "coned_nws_agreement_signed", "icap_preliminary_filed", "dob_first_permit_issued", "construction_start",
            "icap_no_permit_letter_filed", "coned_ntp_issued", "mf_ntp_issued", "coned_nws_pre_mv_complete", "equipment_install_start",
            "equipment_install_complete", "coned_completion_submitted", "icap_final_filed"]
SHORT = {"coned_application_submitted": "ConEd application", "coned_piol_issued": "offer letter",
         "coned_piol_signed": "signed offer letter", "coned_pre_inspection_complete": "pre-inspection",
         "coned_ntp_issued": "NTP", "mf_ntp_issued": "multifamily NTP", "coned_nws_pre_mv_complete": "NWS pre-measurement",
         "flextech_application_complete": "FlexTech application", "flextech_study_work_start": "study start",
         "equipment_install_start": "install start", "equipment_install_complete": "install completion",
         "coned_completion_submitted": "completion filing", "icap_preliminary_filed": "ICAP preliminary filing",
         "dob_first_permit_issued": "first DOB permit"}


def checklist(a: dict) -> list[dict]:
    """Do-not-forfeit steps: every event on a live (not DEAD) project sequence edge, in SEQUENCE order."""
    from . import labels as L
    live = [e for e in a["edges"] if e["status"] != "DEAD" and not e["rule"].startswith("LL97")]
    steps = {}
    for e in live:
        for ev in (e["before"], e["after"]):
            steps.setdefault(ev, {"event": ev, "label": L.step(ev), "date": a["events"].get(ev),
                                  "after": [], "rules": set(), "fatal": False, "violated": False, "effects": []})
        st = steps[e["after"]]
        st["after"].append((e["before"], e["relation"], e["severity"], e["status"]))
        for ev in (e["before"], e["after"]):
            steps[ev]["rules"].add(e["rule"])
        if e["severity"] == "FATAL":
            for ev in (e["before"], e["after"]):
                steps[ev]["fatal"] = True
            if e["effect"] and e["effect"] not in st["effects"]:
                st["effects"].append(e["effect"])
        if e["status"] == "VIOLATED":
            st["violated"] = "FATAL" if e["severity"] == "FATAL" or st["violated"] == "FATAL" else "RISK"
    order = {ev: i for i, ev in enumerate(SEQUENCE)}
    out = sorted(steps.values(), key=lambda s: (order.get(s["event"], len(SEQUENCE)), s["event"]))
    for s in out:
        s["rules"] = sorted(s["rules"])
    return out


def _sequence_hold(a: dict) -> list[str] | None:
    """The events the floor waits on, when the floor is $0 only because sequence dates are unrecorded."""
    if a["totals"]["floor"] != 0 or a["totals"]["planning"] <= 0:
        return None
    by = {l["rule"]: l for l in a["lines"]}
    held = [r for r in by if by[r]["status"]["floor"] != "TRUE" and by[r]["status"]["planning"] == "TRUE"]
    if not held:
        return None
    prefixes = tuple(p for r, ps in (("FT-PAY-001", ("flextech_",)), ("CE-PAY-001", ("coned_", "equipment_")),
                                     ("CE-NWS-001", ("coned_", "equipment_")))
                     + tuple((r, ("mf_", "equipment_")) for _, r in MF_LINES) if r in held for p in ps)
    fo = [p for p in a["floor_only_missing"] if not p.startswith(("private.events.icap", "private.events.dob",
                                                                  "private.events.construction", "private.events.ll97"))]
    if not fo or not all(p.startswith("private.events.") for p in fo):
        return None
    evs = {p.split(".", 2)[2] for p in fo if p.split(".", 2)[2].startswith(prefixes)}
    for e in a["edges"]:  # the FATAL steps of the held lines, which the floor will ask for next
        if e["rule"] in held and e["severity"] == "FATAL" and e["status"] == "OPEN":
            evs |= {x for x in (e["before"], e["after"]) if not a["events"].get(x)}
    order = {ev: i for i, ev in enumerate(SEQUENCE)}
    return sorted(evs, key=lambda e: order.get(e, 99)) or None


def _untrap(title: str) -> str:
    return re.sub(r"^TRAP:\s*", "", title)


def _and(xs):
    xs = list(xs)
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " & " + xs[-1]


def _c_usd(line, m):
    s = line["status"][m]
    if s == "TRUE":
        return money(line["usd"][m])
    if s == "PENDING":
        return "$0 locked" if m == "floor" and line["status"]["planning"] == "TRUE" else "$0 (pending)"
    return "—"


def _trap_usd(a: dict, t: dict) -> str:
    mt = a.get("mf_trap")
    if t["rule"] != MF_TRAP or not mt or not isinstance(mt["forfeited"], Decimal) or mt["forfeited"] <= 0:
        return ""
    return f" — forfeits {money(mt['forfeited'])} on this scope"


def _plain(text: str, describe=None) -> str:
    from . import labels as L
    return re.sub(r"`((?:private|public)\.[^`]+)`", lambda m: "“" + L.label(m.group(1), describe) + "”", text)


def contractor_sections(a: dict, describe=None, top: int = 8, draft: str | None = None) -> list[dict]:
    """Two printed pages. Page 1: the money and what to send. Page 2: the sequence that keeps it, and the sources."""
    from . import labels as L
    S = []
    head = " · ".join(x for x in (a.get("address"), f"BBL {a['bbl']}" if a.get("bbl") else None,
                                   f"evaluated {a['as_of']}") if x)
    p0 = [head]
    if draft:
        p0.insert(0, f"**DRAFT — {draft}**")
    S.append({"h": "Incentive Bid Sheet", "p": p0, "cls": "cover"})

    if a["intake"]:
        S.append({"h": "Fix before relying on these numbers", "cls": "intake",
                  "p": [f"**{f['code']}** — {f['message']}" for f in a["intake"]]})

    T = a["totals"]
    by = {l["rule"]: l for l in a["lines"]}
    inst = [r for r in INSTALL_LINES if r in by]
    ce = {m: sum((by[r]["usd"][m] for r in inst if by[r]["status"][m] == "TRUE"), Decimal(0)) for m, _ in MODES}
    ids = " + ".join(inst)
    ft = by["FT-PAY-001"]
    l97 = next((e for e in a["exposure"] if e["rule"] == LL97_2030), None)
    l97_usd = l97["usd"] if l97 and l97["status"] == "TRUE" and isinstance(l97["usd"], Decimal) else None
    tpc = a["project"]["total_project_cost_usd"]
    if tpc is not None:
        rows = [["Gross project cost (this bid)", money(tpc)],
                [f"ConEd incentives, expected if sequenced ({ids})", money(ce["planning"])],
                [f"ConEd incentives, upside ({ids})", money(ce["upside"])],
                [f"**Net owner cost range ({ids})**", f"**{money(tpc - ce['upside'])}" + (f" – {money(tpc - ce['planning'])}**"
                                                if ce["upside"] != ce["planning"] else "**")],
                [f"Net owner cost on today's secured incentives only ({ids}, floor)", money(tpc - ce["floor"])]]
        if ft["status"]["planning"] == "TRUE" or ft["status"]["upside"] == "TRUE":
            rows.append(["NYSERDA FlexTech study cost-share, expected (FT-PAY-001) — offsets the energy study, not the install",
                         _c_usd(ft, "planning")])
        rows.append([f"2030 LL97 annual fine at current energy use ({LL97_2030}) — shown beside, never netted",
                     (money(l97_usd) + " / yr") if l97_usd is not None else
                     ("$0 / yr" if l97 and l97["status"] == "FALSE" else "not computed (see LL84)")])
        S.append({"h": "Bid Net Cost Summary", "table": {"cols": ["", "amount"], "rows": rows}, "cls": "summary"})

    rows = [[f"{l['label']} ({l['rule']})"] + [_c_usd(l, m) for m, _ in MODES] for l in a["lines"]]
    rows.append(["**Incentive total (STK-TOT-001)**"] + [f"**{money(T[m])}**" for m, _ in MODES])
    p = ["Secured Today counts only what the recorded paperwork already locks in; no later fact lowers it. "
         "Expected assumes every open date in the checklist lands in time. Upside takes the looser reading where a "
         "program document is ambiguous."]
    hold = _sequence_hold(a)
    if hold:
        short = [SHORT.get(e, L.step(e).lower()) for e in hold]
        p.append(f"**Pre-start bid: $0 locked until the {_and(short)} {'is' if len(short) == 1 else 'are'} dated; "
                 f"{money(T['planning'])}–{money(T['upside'])} available by following the sequence on page 2.**")
    mt = a.get("mf_trap")
    if mt and mt["status"] == "TRUE" and isinstance(mt["forfeited"], Decimal) and mt["forfeited"] > 0:
        p.append(f"**Filed as market-rate MFEEP, this scope forfeits {money(mt['forfeited'])}: {money(mt['ameep'])} "
                 f"under AMEEP vs {money(mt['mfeep'])} under MFEEP ({MF_TRAP}). File under AMEEP.**")
    if tpc is None and l97_usd is not None:
        p.append(f"2030 LL97 annual fine at current energy use ({LL97_2030}): {money(l97_usd)} / yr — beside the stack, never netted.")
    S.append({"h": "Incentives", "p": p, "table": {"cols": ["program"] + CONTRACTOR_COLS, "rows": rows}})

    conds = [_plain(x, describe) for x in a.get("advice", [])]
    names = {rid: lab for lab, rid in LINES + MF_LINES}
    seen = set()
    for w in a["why"]:
        if w["rule"] in names and w["mode"] == "upside" and (w["rule"], w["name"]) not in seen:
            seen.add((w["rule"], w["name"]))
            conds.append(f"Upside only — {names[w['rule']]} ({w['rule']}): {clip(w['basis'], 230)}")
    if conds:
        S.append({"h": "Conditions on these numbers", "p": conds})

    if a["missing"]:
        rows = []
        for e in a["missing"][:top]:
            ids = e["holds"] or e["gates"][:2]
            rows.append([L.label(e["path"], describe),
                         ", ".join(f"{names.get(r) or clip(_untrap(a['titles'].get(r, r)), 48)} ({r})" for r in ids),
                         money(e["usd"]) if e["usd"] else "—"])
        S.append({"h": "What we need from you",
                  "p": ["Ranked by the dollars each answer can move from Upside into Secured."],
                  "table": {"cols": ["send us", "for", "can move"], "rows": rows}})

    steps = checklist(a)
    if steps:
        rows = []
        for i, st in enumerate(steps, 1):
            pre = {}
            for b, _, sev, _ in st["after"]:
                pre[b] = pre.get(b) == "FATAL" and "FATAL" or sev
            prereq = [f"{SHORT.get(b, L.step(b))}{' ✕' if sev == 'FATAL' else ''}" for b, sev in pre.items()]
            status = (f"**OUT OF ORDER — forfeits** ({st['date']})" if st["violated"] == "FATAL" else
                      f"out of order, at owner's risk ({st['date']})" if st["violated"] == "RISK" else
                      (f"done {st['date']}" if st["date"] else "☐"))
            rows.append([str(i), ("**" + st["label"] + "**") if st["fatal"] else st["label"],
                         "after " + _and(prereq) if prereq else "—", status, ", ".join(st["rules"])])
        S.append({"h": "Do-Not-Forfeit Sequence Checklist", "cls": "page",
                  "p": ["Do these in this order. **Bold** steps are points of no return. ✕ marks an order that forfeits "
                        "the incentive if broken; no paperwork afterwards repairs it."],
                  "table": {"cols": ["#", "step", "must come", "status", "rule"], "rows": rows}})
        eff = []
        for st in steps:
            for x in st["effects"]:
                if x not in eff:
                    eff.append(x)
        if eff:
            S.append({"h": "What a wrong order costs", "cls": "small", "p": [" · ".join(clip(x, 170) for x in eff)]})

    if a["traps"]:
        tr = sorted(a["traps"], key=lambda t: (t["status"] != "TRUE", t["rule"]))[:4]
        S.append({"h": "Traps on this building",
                  "table": {"cols": ["trap", "rule"], "rows": [[clip(_untrap(t["title"]), 120) + _trap_usd(a, t), t["rule"]]
                                                              for t in tr]}})

    S.append({"h": "Sources",
              "table": {"cols": ["rule", "program document, page and quote"],
                        "rows": [[v["rule"], _clip_cite(v["cite"], 150)] for v in a["verdicts"]]},
              "p": ["Estimates under the published PY2026 program documents; not a commitment by ConEd or NYSERDA. "
                    "Every figure traces to the rule named beside it; `stackcheck explain` shows the arithmetic."]})
    return S


_PRINT_CSS = """
:root{--ink:#16181b;--mute:#5d6168;--rule:#d9d9d4;--accent:#1f4f7d;--bad:#a32a2a;--soft:#f3f4f1}
*{box-sizing:border-box}body{margin:0;color:var(--ink);background:#fff;font:12px/1.35 "Segoe UI",system-ui,-apple-system,sans-serif}
main{max-width:8.5in;margin:0 auto;padding:.45in .5in}
h1{font-size:21px;margin:0 0 2px;letter-spacing:.2px}h2{font-size:13.5px;margin:14px 0 5px;text-transform:uppercase;letter-spacing:.6px;color:var(--accent)}
p{margin:4px 0}section.cover p{color:var(--mute);margin:0}section.cover p strong{color:var(--bad)}
table{border-collapse:collapse;width:100%;margin:4px 0 2px;font-size:11.5px}
th,td{text-align:left;vertical-align:top;padding:2px 6px;border-bottom:1px solid var(--rule)}
th{color:var(--mute);font-weight:600;font-size:10.5px;text-transform:uppercase;letter-spacing:.4px}
td.n{white-space:nowrap}td:last-child{text-align:left}
section.summary table td:last-child,section.money td.n{text-align:right}
section.summary table{background:var(--soft)}section.summary td{border-bottom:1px solid #fff}
strong{color:var(--accent)}section.intake{border:1.5px solid var(--bad);padding:4px 8px;margin-top:8px}section.intake strong{color:var(--bad)}
code{font:11px Consolas,monospace}
@page{size:Letter;margin:0}
section.small p{font-size:10.5px;margin:1px 0;line-height:1.3}
section.page td:nth-child(2),section.page td:nth-child(5){white-space:nowrap}section.page td{padding-top:1px;padding-bottom:1px}
@media print{main{padding:.38in .45in}section.page{break-before:page}tr{break-inside:avoid}h2{break-after:avoid}}
"""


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


def to_html(S: list[dict], title: str = "stackcheck dossier", css: str | None = None) -> str:
    out = [f"<!DOCTYPE html><html lang=en><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
           f"<title>{html.escape(title)}</title><style>{css or _CSS}</style></head><body><main>"]
    for i, s in enumerate(S):
        c = s.get("cls") or ("intake" if s["h"].startswith("intake") else "")
        cls = f" class={c}" if c else ""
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
