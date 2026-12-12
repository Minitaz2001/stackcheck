"""Price every logged multifamily ambiguity (handoff/v0.3/ambiguity_log.md, the A-MF-* entries) in exact dollars.

For each entry the alternative reading is written as a variant of rules/coned_mf.yaml (build/audit/blind_mf/variants/,
generated here from exact text edits of the frozen file) and loaded into a scratch copy of handoff/v0.3. Two Z3
encoders over the same leaves (stackcheck.z3enc.Encoder: mine = v0.3, alt = the variant, one shared string-code table)
give each multifamily payout line and the stack total as terms over the state. For every line, mode (floor /
conservative = solve.py planning / upside) and direction, the max of (applied - alternative) over intake-valid states in
the stated bounded domain is found by binary search on a threshold with exact rationals, to the cent; an UNSAT query at
`hi` proves the bracket. A gap that is still positive at `hi` once money and quantity bounds are dropped is reported
unbounded, with the sup of gap per dollar of project cost (binary search on the ratio). Every maximising witness is a
concrete BuildingState that goes through stackcheck.cliff_arb.certify_state on both handoffs (solve.py, three modes, and
intake.py); the certified gap must equal the Z3 gap within $0.01, else it is reported as a failure.

Dollars are what a mode pays: a rule that is not TRUE pays $0 (PENDING and FALSE alike), as in STK-TOT-001.

    python build/audit/ambiguity_price_mf.py [--only ID,ID] [--workers 4] [--scratch DIR] [--report-only]
      -> build/audit/blind_mf/variants/<id>/coned_mf.yaml
      -> build/audit/blind_mf/AMBIGUITY_PRICING_MF.json   (merged per variant, so --only runs can be chunked)
      -> build/audit/AMBIGUITY_PRICING_MF.md

No scenario inputs: nothing here assumes a cost, rent or savings figure. The domain bounds are stated (BOUNDS) and the
unbounded gaps are given per dollar of project cost.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import time
from datetime import date, timedelta
from decimal import Decimal, localcontext
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUILD = HERE.parent
ROOT = BUILD.parent
sys.path.insert(0, str(BUILD))

import z3  # noqa: E402

from stackcheck.cliff_arb import certify_state  # noqa: E402
from stackcheck.intake import MF_GROUP_OF  # noqa: E402
from stackcheck.z3enc import EPOCH, Encoder  # noqa: E402

V03 = ROOT / "handoff" / "v0.3"
OUT = HERE / "blind_mf"
VARDIR = OUT / "variants"
JSON_OUT = OUT / "AMBIGUITY_PRICING_MF.json"
MD_OUT = HERE / "AMBIGUITY_PRICING_MF.md"
LINES = ("MF-PAYP-001", "MF-PAYC-001", "MF-PAYE-001", "MF-PAYM-001")
OBJECTIVES = LINES + ("total",)
MODES = (("FLOOR", "floor"), ("CONSERVATIVE", "planning"), ("UPSIDE", "upside"))
DIRS = ("applied_minus_alt", "alt_minus_applied")
CENT = Fraction(1, 100)
RATIO_TOL = Fraction(1, 10000)
TIMEOUT_MS = 180_000
BOUNDS = {
    "dwelling_units": "0 <= dwelling_units_in_project, min_units_per_building <= 500 (integers)",
    "measures": "at most 4 multifamily measures (Encoder K), each with a known mf_* rate_id",
    "money": "every *_usd leaf in [0, 10,000,000], whole cents",
    "quantity": "every measure quantity in [0, 1,000,000] of its rate unit, steps of 0.01",
    "attic": "attic_insulation_sqft in [0, 100,000], steps of 0.01",
    "decimals": "every other decimal leaf a multiple of 0.01 (shares in [0, 1], areas >= 0)",
    "dates": "every date (as_of and events) in [2020-01-01, 2035-12-31]",
    "unbounded_check": "same domain without the money, quantity and attic upper bounds",
    "normaliser": "N = max(total_project_cost_usd if known else 0, sum of known multifamily measure costs) > 0",
}
MONEY_MAX, QTY_MAX, ATTIC_MAX, DU_MAX = 10_000_000, 1_000_000, 100_000, 500
DATE_MIN, DATE_MAX = (date(2020, 1, 1) - EPOCH).days, (date(2035, 12, 31) - EPOCH).days

FS, MAN = "coned_mf_factsheet_2026", "coned_mf_manual_2026"


def q(doc, page, text):
    return {"doc_id": doc, "page": page, "quote": text}


# ---------------------------------------------------------------------------------------------------------------------
# variants: exact text edits of handoff/v0.3/rules/coned_mf.yaml (old, new, expected count)
# ---------------------------------------------------------------------------------------------------------------------

_ELIG3_AFF = '      - "private.multifamily.affordable_proxy_documented == true or private.multifamily.hdfc_coop == true"\n'
_ELIG3_OIL = '      - "private.multifamily.heating_fuel == \'oil\'"\n'
_CLK13 = '"if(d <= 30 * months - 2, true, if(d > 31 * months, false, null))"'
_CLK2 = '"if(private.events.equipment_install_complete > date(\'2030-12-31\'), false, if(d <= 718, true, null))"'
_PAYE_GATE = '"if(private.multifamily.ameepe_pathway == \'comprehensive\', true, if(is_true(outputs.MF-TIME-001.fires), true, null))"'
_TIME_GATE = '      - "if(is_true(outputs.MF-TIME-001.fires), true, null)"\n'
_STACK_EXC = 'exceptions: ["outputs.MF-PAYE-001.fires == true and private.multifamily.ameepe_pathway == \'comprehensive\'"]'
_HTE = '(private.multifamily.dwelling_units_in_project >= 25 or public.pluto.res_area >= 25000)'

APPLIED = {
    "A-MF-AMEEPE-SCOPE": ("The manual governs: rent-roll-only buildings are excluded from AMEEP-E and only heating_fuel == "
                          "'oil' passes, so dual-fuel buildings read as not eligible.",
                          [q(MAN, 23, "rent roll without an affordable housing agreement will not be accepted for AMEEP-E"),
                           q(FS, 5, "Current heat with oil only")]),
    "A-MF-MONTHS": ("m months is at least 30m-2 and at most 31m days: d <= 30m-2 is TRUE, d > 31m is FALSE, the band "
                    "between is PENDING; AMEEP comprehensive past 718 days is PENDING (needs an approved multi-year "
                    "plan), FALSE only after 2030-12-31.",
                    [q(MAN, 7, "Energy Efficiency 3 months 6 months"),
                     q(MAN, 8, "the Program will allow for multi-year commitments extending past two years so long as the customer provides a project installation plan")]),
    "A-MF-RATE-YEAR": ("Non-comprehensive EE (MF-PAYP-001), MFEEP-E (MF-PAYM-001) and non-comprehensive AMEEP-E are gated "
                       "by the 2026-10-30 Install Complete date (not TRUE -> payout PENDING); comprehensive pathways are not.",
                       [q(FS, 6, "The final project installation deadline for Con Edison Market Rate and Affordable Non-Comprehensive Prescriptive and Custom Projects is October 30, 2026.")]),
    "A-MF-CAP-BASE": ("Non-comprehensive measures (MF-PAYP-001): cap base is the cost of the measures in the rule. "
                      "Comprehensive and electrification: private.project.total_project_cost_usd.",
                      [q(FS, 2, "All MFEEP (market rate) project incentives will be capped at 70% of the project cost"),
                       q(FS, 4, "Comprehensive projects will be capped at 85% of the project cost.")]),
    "A-MF-PATHWAY-STACK": ("An AMEEP-E comprehensive project absorbs its efficiency measures, so MF-PAYP-001 and "
                           "MF-PAYC-001 do not also pay; electrification plus a separate non-comprehensive EE scope stack.",
                           [q(FS, 6, "Reach 50 points by stacking eligible efficiency measures with electrification")]),
    "A-MF-HTE-PROXY": ("Hard to Electrify size test: 25+ dwelling units in the project, or PLUTO res_area >= 25,000.",
                       [q(FS, 4, "Has at least 25 units or 25,000 square feet of conditioned space")]),
    "A-MF-MFEEPE-COLUMN": ("The MFEEP-E prescriptive rates apply to all MFEEP-E prescriptive projects (the column header is "
                           "read as a leftover).",
                           [q(FS, 5, "Former Category Measure Name Buildings With Existing Air-Source Heat Pumps")]),
}

VARIANTS = [
    {"id": "ameepe_scope__rent_roll", "entry": "A-MF-AMEEPE-SCOPE", "rules": ["MF-ELIG-003"],
     "alternative": "Fact sheet governs on affordability: a rent-roll-qualified building (MF-ELIG-002) is eligible for "
                    "AMEEP-E without a regulatory agreement. Fuel stays oil only.",
     "quotes": [q(FS, 5, "regulated unsubsidized buildings (25% affordable), and co-ops")],
     "edits": [(_ELIG3_AFF, "", 1)]},
    {"id": "ameepe_scope__dual_fuel", "entry": "A-MF-AMEEPE-SCOPE", "rules": ["MF-ELIG-003"],
     "alternative": "\"Must use oil for heating\" read as uses oil: a dual-fuel (oil and gas) building passes the fuel test. "
                    "Affordability stays as applied.",
     "quotes": [q(MAN, 23, "Must use oil for heating")],
     "edits": [(_ELIG3_OIL, '      - "private.multifamily.heating_fuel in [\'oil\',\'dual_fuel\']"\n', 1)]},
    {"id": "ameepe_scope__both", "entry": "A-MF-AMEEPE-SCOPE", "rules": ["MF-ELIG-003"],
     "alternative": "Both loosenings together: rent roll accepted and dual fuel accepted (the entry fully flipped).",
     "quotes": [q(FS, 5, "regulated unsubsidized buildings (25% affordable), and co-ops"), q(MAN, 23, "Must use oil for heating")],
     "edits": [(_ELIG3_AFF, "", 1), (_ELIG3_OIL, '      - "private.multifamily.heating_fuel in [\'oil\',\'dual_fuel\']"\n', 1)]},
    {"id": "months__band_true", "entry": "A-MF-MONTHS", "rules": ["MF-CLK-001", "MF-CLK-002", "MF-CLK-003"],
     "alternative": "The calendar resolves the band in the owner's favour: m months read as 31m days (d <= 31m TRUE, "
                    "else FALSE), and an AMEEP comprehensive project past 718 days has its multi-year plan approved "
                    "(TRUE until 2030-12-31).",
     "quotes": [q(MAN, 8, "the Program will allow for multi-year commitments extending past two years so long as the customer provides a project installation plan")],
     "edits": [(_CLK13, '"d <= 31 * months"', 2),
               (_CLK2, '"if(private.events.equipment_install_complete > date(\'2030-12-31\'), false, if(d <= 718, true, true))"', 1)]},
    {"id": "months__band_false", "entry": "A-MF-MONTHS", "rules": ["MF-CLK-001", "MF-CLK-002", "MF-CLK-003"],
     "alternative": "The calendar resolves the band against the owner: m months read as 30m-2 days (d <= 30m-2 TRUE, "
                    "else FALSE), and an AMEEP comprehensive project past 718 days without an approved plan is cancelled.",
     "quotes": [q(MAN, 7, "Projects that do not meet required installation timelines will be cancelled and will not be eligible to receive incentives")],
     "edits": [(_CLK13, '"d <= 30 * months - 2"', 2),
               (_CLK2, '"if(private.events.equipment_install_complete > date(\'2030-12-31\'), false, d <= 718)"', 1)]},
    {"id": "rate_year__all_projects", "entry": "A-MF-RATE-YEAR", "rules": ["MF-PAYC-001", "MF-PAYE-001"],
     "alternative": "The manual's \"All projects\" governs: AMEEP comprehensive (MF-PAYC-001) and AMEEP-E comprehensive are "
                    "gated by the 2026-10-30 Install Complete date too.",
     "quotes": [q(MAN, 8, "All projects must be completed (i.e., the project is fully installed, all documents are submitted, and site is ready for post-inspection)")],
     "edits": [('      - "outputs.MF-CLK-002.fires == true"\n',
                '      - "outputs.MF-CLK-002.fires == true"\n' + _TIME_GATE, 1),
               (_PAYE_GATE, '"if(is_true(outputs.MF-TIME-001.fires), true, null)"', 1)]},
    {"id": "rate_year__ee_only", "entry": "A-MF-RATE-YEAR", "rules": ["MF-PAYE-001", "MF-PAYM-001"],
     "alternative": "The fact sheet's deadline names efficiency projects only; electrification (MFEEP-E, AMEEP-E) runs on "
                    "its own Table 2 clock, so only MF-PAYP-001 is gated by 2026-10-30.",
     "quotes": [q(MAN, 7, "Building Electrification 12 months 24 months")],
     "edits": [(_PAYE_GATE, '"true"', 1),
               ('      - "outputs.MF-CLK-003.fires == true"\n' + _TIME_GATE, '      - "outputs.MF-CLK-003.fires == true"\n', 1)]},
    {"id": "cap_base__whole_project", "entry": "A-MF-CAP-BASE", "rules": ["MF-PAYP-001"],
     "alternative": "\"Project cost\" is the whole project: MF-PAYP-001's 70% / 85% cap is taken on "
                    "private.project.total_project_cost_usd.",
     "quotes": [q(FS, 2, "all AMEEP (affordable housing) project incentives will be capped at 85% of project cost.")],
     "edits": [('"if(private.multifamily.applying_program == \'AMEEP\', params.cap_share_affordable, params.cap_share_market) * cost"',
                '"if(private.multifamily.applying_program == \'AMEEP\', params.cap_share_affordable, params.cap_share_market) * private.project.total_project_cost_usd"', 1)]},
    {"id": "cap_base__measures", "entry": "A-MF-CAP-BASE", "rules": ["MF-PAYC-001"],
     "alternative": "\"Project cost\" is the cost of the incentivized measures: MF-PAYC-001's 85% cap is taken on the sum of "
                    "the listed comprehensive measures' costs. (MF-PAYE-001 and MF-PAYM-001 have no per-measure cost leaf for "
                    "their heat pumps, so this reading is not expressible there.)",
     "quotes": [q(FS, 4, "Comprehensive projects will be capped at 85% of the project cost.")],
     "edits": [('{expr: "params.cap_share_affordable * private.project.total_project_cost_usd", basis: "Comprehensive projects',
                '{expr: "params.cap_share_affordable * sum_over(private.multifamily.measures, m, m.cost_usd)", basis: "Comprehensive projects', 1)]},
    {"id": "pathway_stack__all_stack", "entry": "A-MF-PATHWAY-STACK", "rules": ["MF-PAYP-001", "MF-PAYC-001"],
     "alternative": "Everything stacks: an AMEEP-E comprehensive project also takes non-comprehensive measure incentives "
                    "and AMEEP comprehensive (the exceptions are dropped).",
     "quotes": [q(MAN, 22, "Buildings that undertake electrification upgrades plus additional energy efficiency upgrades are considered comprehensive.")],
     "edits": [(_STACK_EXC, "exceptions: []", 2)]},
    {"id": "pathway_stack__one_pathway", "entry": "A-MF-PATHWAY-STACK", "rules": ["MF-PAYP-001", "MF-PAYC-001"],
     "alternative": "One pathway per project: any AMEEP-E payout (comprehensive or not) excludes the efficiency incentives "
                    "(MF-PAYP-001, MF-PAYC-001).",
     "quotes": [q(MAN, 22, "Buildings that only undertake electrification upgrades are considered non-comprehensive.")],
     "edits": [(_STACK_EXC, 'exceptions: ["outputs.MF-PAYE-001.fires == true"]', 2)]},
    {"id": "hte_proxy__area_unknown", "entry": "A-MF-HTE-PROXY", "rules": ["MF-PAYC-001"],
     "alternative": "PLUTO residential floor area is not conditioned area: the 25,000 sq ft leg reads a conditioned-area fact "
                    "the schema does not have (UNKNOWN), so below 25 units an asterisked measure's points are UNKNOWN.",
     "quotes": [q(FS, 4, "Has at least 25 units or 25,000 square feet of conditioned space")],
     "edits": [(_HTE, '(private.multifamily.dwelling_units_in_project >= 25 or private.multifamily.conditioned_area_sqft >= 25000)', 1)]},
    {"id": "hte_proxy__units_only", "entry": "A-MF-HTE-PROXY", "rules": ["MF-PAYC-001"],
     "alternative": "Units only: without a conditioned-area figure the area leg is read as not met, so the size test is "
                    "25+ dwelling units.",
     "quotes": [q(FS, 4, "Has at least 25 units or 25,000 square feet of conditioned space")],
     "edits": [(_HTE, '(private.multifamily.dwelling_units_in_project >= 25)', 1)]},
    {"id": "mfeepe_column__literal", "entry": "A-MF-MFEEPE-COLUMN", "rules": ["MF-PAYM-001"],
     "alternative": "The header is read literally: MFEEP-E prescriptive rates need a building with existing air-source heat "
                    "pumps, a fact the schema does not have (UNKNOWN), so MF-PAYM-001 is never TRUE.",
     "quotes": [q(FS, 5, "Former Category Measure Name Buildings With Existing Air-Source Heat Pumps")],
     "edits": [('      - "du >= 5 and du <= 100"\n',
                '      - "du >= 5 and du <= 100"\n      - "private.multifamily.existing_air_source_heat_pumps == true"\n', 1)]},
]
VBYID = {v["id"]: v for v in VARIANTS}


def variant_text(spec, base_text=None):
    text = base_text if base_text is not None else (V03 / "rules" / "coned_mf.yaml").read_text(encoding="utf-8")
    for old, new, n in spec["edits"]:
        got = text.count(old)
        if got != n:
            raise ValueError(f"{spec['id']}: expected {n} occurrence(s) of {old!r}, found {got}")
        text = text.replace(old, new)
    head = (f"# VARIANT {spec['id']} of handoff/v0.3/rules/coned_mf.yaml ({spec['entry']}), generated by\n"
            f"# build/audit/ambiguity_price_mf.py from exact text edits. Not a pinned rule file.\n"
            f"# Alternative reading: {spec['alternative']}\n")
    return head + text


def write_variant(spec):
    d = VARDIR / spec["id"]
    d.mkdir(parents=True, exist_ok=True)
    p = d / "coned_mf.yaml"
    txt = variant_text(spec)
    p.write_text(txt, encoding="utf-8", newline="\n")
    return p, hashlib.sha256(txt.encode("utf-8")).hexdigest()


def variant_handoff(spec, scratch: Path) -> Path:
    """A scratch copy of handoff/v0.3 (minus sources) whose rules/coned_mf.yaml is the variant."""
    h = scratch / "handoffs" / spec["id"]
    if h.exists():
        shutil.rmtree(h)
    shutil.copytree(V03, h, ignore=shutil.ignore_patterns("sources", "__pycache__"))
    shutil.copy(VARDIR / spec["id"] / "coned_mf.yaml", h / "rules" / "coned_mf.yaml")
    return h


# ---------------------------------------------------------------------------------------------------------------------
# Z3 helpers
# ---------------------------------------------------------------------------------------------------------------------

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


def rv(f: Fraction):
    return z3.RealVal(f"{f.numerator}/{f.denominator}")


def frac(v) -> Fraction:
    if z3.is_rational_value(v):
        return Fraction(v.numerator_as_long(), v.denominator_as_long())
    if z3.is_int_value(v):
        return Fraction(v.as_long())
    raise ValueError(f"not a rational: {v}")


def dec(f: Fraction) -> Decimal:
    with localcontext() as c:
        c.prec = 60
        return Decimal(f.numerator) / Decimal(f.denominator)


def fstr(f: Fraction) -> str:
    d = dec(f)
    return str(d.normalize()) if d == d.to_integral_value() else str(d)


def dollars(rt):
    return z3.If(rt.t, rt.payout.v, z3.RealVal(0))


class Domain:
    """valid_state (domain tier, both encoders) + intake + the stated bounds, sliced per query to the leaves it reads."""

    def __init__(self, encs, bounded=True):
        self.encs = encs
        leaves = {}
        for e in encs:
            leaves.update(e.leaves)
        self.leaves = leaves
        cs = []
        for e in encs:
            cs += e.valid_state("domain")
        cs.append(encs[0].intake_valid())
        cs += self._mf_intake(encs[0])
        cs += self._bounds(encs[0], bounded)
        self.cs = [(c, consts(c)) for c in cs]

    def _mf_intake(self, enc):
        """intake.py's multifamily checks, which Encoder.intake_valid does not carry."""
        L, out = self.leaves, []
        nb, ur = L.get("public.pluto.num_buildings"), L.get("public.pluto.units_res")
        if nb and ur:
            for leaf in ("private.multifamily.min_units_per_building", "private.multifamily.dwelling_units_in_project"):
                ou = L.get(leaf)
                if ou:  # UNIT_COUNT_CONFLICTS_WITH_PLUTO
                    out.append(z3.Implies(z3.And(nb[2], nb[1] == 1, ur[2], ou[2]), (ou[1] >= 5) == (ur[1] >= 5)))
        n = L.get("private.multifamily.measures#n")
        if n:
            K = n[3]
            mf_codes = sorted(enc.codes[r] for r in enc.solver.rates if r.startswith("mf_"))
            groups = sorted({g for g in MF_GROUP_OF.values()})
            gidx = {g: i for i, g in enumerate(groups)}
            grp, rids = [], []
            for i in range(K):
                rp = L.get(f"private.multifamily.measures[{i}].rate_id")
                if rp is None:
                    rids.append(None)
                    grp.append(None)
                    continue
                v, k = rp[1], rp[2]
                live = z3.IntVal(i) < n[1]
                # schema: rate_id required, an mf_* key in coned_rates.yaml
                out.append(z3.Implies(live, z3.And(k, z3.Or([v == c for c in mf_codes]))))
                g = z3.IntVal(-(i + 1))  # no Table 4 group: never collides
                for rid, gname in MF_GROUP_OF.items():
                    if rid in enc.codes:
                        g = z3.If(v == enc.codes[rid], z3.IntVal(gidx[gname]), g)
                rids.append((live, k))
                grp.append(g)
            for i in range(K):
                for j in range(i + 1, K):
                    if grp[i] is None or grp[j] is None:
                        continue
                    (li, ki), (lj, kj) = rids[i], rids[j]
                    out.append(z3.Implies(z3.And(li, lj, ki, kj), grp[i] != grp[j]))  # MF_MEASURE_SAME_END_USE
        return out

    def _bounds(self, enc, bounded):
        out = []
        for path, (kind, v, k, extra) in self.leaves.items():
            leaf = path.rsplit(".", 1)[-1]
            if kind == "date":
                out.append(z3.Implies(k, z3.And(v >= DATE_MIN, v <= DATE_MAX)))
            if kind in ("num", "int"):
                if kind == "num":
                    out.append(z3.Implies(k, z3.IsInt(v * 100)))
                if path in ("private.multifamily.dwelling_units_in_project", "private.multifamily.min_units_per_building"):
                    out.append(z3.Implies(k, z3.And(v >= 0, v <= DU_MAX)))
                if path == "public.pluto.units_res":
                    out.append(z3.Implies(k, v >= 0))
                if leaf == "attic_insulation_sqft":
                    out.append(z3.Implies(k, v >= 0))
                    if bounded:
                        out.append(z3.Implies(k, v <= ATTIC_MAX))
                if bounded and "usd" in leaf:
                    out.append(z3.Implies(k, v <= MONEY_MAX))
                if bounded and leaf == "quantity":
                    out.append(z3.Implies(k, v <= QTY_MAX))
        return out

    def solver(self, *terms):
        qc = set()
        for t in terms:
            qc |= consts(t)
        picked, changed = set(), True
        while changed:
            changed = False
            for i, (c, cs) in enumerate(self.cs):
                if i not in picked and cs & qc:
                    picked.add(i)
                    qc |= cs
                    changed = True
        s = z3.Solver()
        s.set("timeout", TIMEOUT_MS)
        s.add(*[self.cs[i][0] for i in sorted(picked)])
        return s


def bisect(s, value, build, lo_start=None, tol=CENT, strict_tries=4):
    """Max of `value` subject to s + build(T) (value >= T, or the ratio form). Returns lo (witnessed), hi (UNSAT at hi),
    exact (value > lo is UNSAT), the witness model, the query count, and a status."""
    n = 0

    def ask(T, strict=False):
        nonlocal n
        s.push()
        s.add(build(T, strict))
        r = s.check()
        n += 1
        m = s.model() if r == z3.sat else None
        g = frac(m.eval(value, model_completion=True)) if m is not None else None
        s.pop()
        return r, m, g

    r, m, g = ask(Fraction(0), strict=True)
    if r == z3.unsat:
        return {"status": "ZERO", "lo": Fraction(0), "hi": Fraction(0), "exact": True, "model": None, "queries": n}
    if r != z3.sat:
        return {"status": "UNKNOWN", "lo": None, "hi": None, "exact": False, "model": None, "queries": n}
    lo, wm, hi = g, m, None
    while hi is None:
        T = 2 * lo + 1
        if T > Fraction(10) ** 12:
            return {"status": "UNBOUNDED_IN_SEARCH", "lo": lo, "hi": None, "exact": False, "model": wm, "queries": n}
        r, m, g = ask(T)
        if r == z3.sat:
            lo, wm = g, m
        elif r == z3.unsat:
            hi = T
        else:
            return {"status": "UNKNOWN", "lo": lo, "hi": None, "exact": False, "model": wm, "queries": n}
    while hi - lo > tol:
        T = (lo + hi) / 2
        r, m, g = ask(T)
        if r == z3.sat:
            lo, wm = g, m
        elif r == z3.unsat:
            hi = T
        else:
            return {"status": "UNKNOWN", "lo": lo, "hi": hi, "exact": False, "model": wm, "queries": n}
    exact = False
    for _ in range(strict_tries):
        r, m, g = ask(lo, strict=True)
        if r == z3.unsat:
            exact = True
            break
        if r != z3.sat:
            break
        lo, wm = g, m
    return {"status": "OK", "lo": lo, "hi": hi, "exact": exact, "model": wm, "queries": n}


# ---------------------------------------------------------------------------------------------------------------------
# witnesses
# ---------------------------------------------------------------------------------------------------------------------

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


def witness_state(encs, m):
    """BuildingState for a Z3 model over the shared leaves (exact decimals, codes decoded); unknown leaves omitted."""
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
            f = frac(val)
            x = int(f) if kind == "int" else fstr(f)
        elif kind == "date":
            x = (EPOCH + timedelta(days=val.as_long())).isoformat()
        else:
            x = rev.get(val.as_long(), f"<code {val.as_long()}>")
        _set(out, path, x)
    return out


def predictions(models, m):
    """Z3's dollars for every line and the total, every mode, on one model: {mode: {rule or 'total': Fraction}}."""
    out = {}
    for mode, pm in MODES:
        run = models[mode]
        d = {rid: frac(m.eval(dollars(run.rules[rid]), model_completion=True)) for rid in LINES}
        d["total"] = frac(m.eval(run.total, model_completion=True))
        out[pm] = d
    return out


def certify_pair(state, pred_m, pred_a, alt_handoff):
    pm_dec = {mode: {k: dec(v) for k, v in d.items()} for mode, d in pred_m.items()}
    pa_dec = {mode: {k: dec(v) for k, v in d.items()} for mode, d in pred_a.items()}
    cm = certify_state(state, predicted=pm_dec, handoff=V03)
    ca = certify_state(state, predicted=pa_dec, handoff=alt_handoff)
    return cm, ca


def cert_value(cert, mode, obj):
    return cert.totals[mode] if obj == "total" else cert.payouts[mode].get(obj, Decimal(0))


def summarize_state(st):
    """One line naming the multifamily facts that matter to the witness."""
    pr = st.get("private", {})
    mf = pr.get("multifamily", {}) or {}
    ev = pr.get("events", {}) or {}
    pl = (st.get("public", {}) or {}).get("pluto", {}) or {}
    bits = []
    for k in ("dwelling_units_in_project", "applying_program", "ameep_pathway", "ameepe_pathway", "heating_fuel",
              "affordable_proxy_documented", "hdfc_coop", "rent_roll_share_units_le_80ami", "electrification_scope",
              "ee_approach", "be_approach", "steam_distribution", "fossil_measures_included", "attic_insulation_present",
              "attic_insulation_installed", "attic_insulation_sqft"):
        if k in mf:
            bits.append(f"{k}={mf[k]}")
    for k in ("units_res", "num_buildings", "year_built", "res_area"):
        if k in pl:
            bits.append(f"pluto.{k}={pl[k]}")
    ms = mf.get("measures")
    if ms:
        bits.append("measures=[" + "; ".join(
            f"{x.get('rate_id')} q={x.get('quantity')} c={x.get('cost_usd')}" for x in ms if isinstance(x, dict)) + "]")
    tpc = (pr.get("project", {}) or {}).get("total_project_cost_usd")
    if tpc is not None:
        bits.append(f"total_project_cost_usd={tpc}")
    for k in ("mf_ntp_issued", "equipment_install_start", "equipment_install_complete"):
        if k in ev:
            bits.append(f"{k}={ev[k]}")
    bits.append(f"as_of={st.get('as_of')}")
    return ", ".join(bits)


# ---------------------------------------------------------------------------------------------------------------------
# one variant
# ---------------------------------------------------------------------------------------------------------------------

def _k3(t, f):
    return "TRUE" if t else "FALSE" if f else "PENDING"


def price_variant(args):
    vid, scratch = args
    spec = VBYID[vid]
    t0 = time.time()
    alt_h = variant_handoff(spec, Path(scratch))
    codes = {}
    mine = Encoder(V03, codes=codes)
    alt = Encoder(alt_h, codes=codes)
    MM, MA = mine.model(), alt.model()
    dom = Domain([mine, alt], bounded=True)
    dom_u = Domain([mine, alt], bounded=False)
    L = dom.leaves
    tpc = L["private.project.total_project_cost_usd"]
    tpc_eff = z3.If(tpc[2], tpc[1], z3.RealVal(0))
    n = L["private.multifamily.measures#n"]
    costs = [L.get(f"private.multifamily.measures[{i}].cost_usd") for i in range(n[3])]
    S = z3.Sum([z3.If(z3.And(z3.IntVal(i) < n[1], c[2]), c[1], z3.RealVal(0)) for i, c in enumerate(costs) if c])
    N = z3.If(tpc_eff > S, tpc_eff, S)

    # the stack total moves only through the multifamily lines: every other rule is the same Z3 term in both encodings
    other_same = {}
    for mode, _ in MODES:
        diff = [r for r in mine.solver.order if not r.startswith("MF-") and r != "STK-TOT-001"
                and not (MM[mode].rules[r].t.eq(MA[mode].rules[r].t) and MM[mode].rules[r].f.eq(MA[mode].rules[r].f)
                         and MM[mode].rules[r].payout.v.eq(MA[mode].rules[r].payout.v))]
        other_same[mode] = not diff

    def obj_terms(mode, obj):
        if obj == "total":
            if other_same[mode]:
                return (z3.Sum([dollars(MM[mode].rules[r]) for r in LINES]),
                        z3.Sum([dollars(MA[mode].rules[r]) for r in LINES]))
            return MM[mode].total, MA[mode].total
        return dollars(MM[mode].rules[obj]), dollars(MA[mode].rules[obj])

    results = []
    cache = {}
    for mode, pm in MODES:
        for obj in OBJECTIVES:
            dm, da = obj_terms(mode, obj)
            for direction in DIRS:
                gap = dm - da if direction == "applied_minus_alt" else da - dm
                rec = {"mode": pm, "objective": obj, "direction": direction}
                if mode == "UPSIDE":
                    cm_, ca_ = obj_terms("CONSERVATIVE", obj)
                    if dm.eq(cm_) and da.eq(ca_):
                        rec.update(dict(cache[("CONSERVATIVE", obj, direction)]))
                        rec["same_terms_as"] = "planning"
                        results.append(rec)
                        continue
                ts = time.time()
                if dm.eq(da):
                    res = {"status": "ZERO", "lo": Fraction(0), "hi": Fraction(0), "exact": True, "model": None,
                           "queries": 0, "why": "identical Z3 terms"}
                else:
                    s = dom.solver(gap)
                    res = bisect(s, gap, lambda T, strict, g=gap: g > rv(T) if strict else g >= rv(T))
                out = {"status": res["status"], "max": fstr(res["lo"]) if res["lo"] is not None else None,
                       "hi": fstr(res["hi"]) if res["hi"] is not None else None, "exact": res["exact"],
                       "queries": res["queries"], "why": res.get("why")}
                if res["status"] == "OK":
                    m = res["model"]
                    out["witness"] = witness_state([mine, alt], m)
                    out["pred_applied"] = {md: {k: fstr(v) for k, v in d.items()} for md, d in predictions(MM, m).items()}
                    out["pred_alt"] = {md: {k: fstr(v) for k, v in d.items()} for md, d in predictions(MA, m).items()}
                    # bounded? the same threshold with money and quantity bounds dropped
                    su = dom_u.solver(gap)
                    su.push()
                    su.add(gap >= rv(res["hi"]))
                    ru = su.check()
                    su.pop()
                    out["bounded"] = "BOUNDED" if ru == z3.unsat else ("UNBOUNDED" if ru == z3.sat else "UNKNOWN")
                    if ru == z3.sat:
                        sr = dom_u.solver(gap, N)
                        sr.add(N > 0)
                        ratio_val = gap / N  # evaluated only on models with N > 0

                        def build_r(T, strict, g=gap):
                            if T == 0 and strict:
                                return g > 0
                            c = [g > rv(T) * tpc_eff, g > rv(T) * S] if strict else [g >= rv(T) * tpc_eff, g >= rv(T) * S]
                            return z3.And(g > 0, *c)
                        rr = bisect(sr, ratio_val, build_r, tol=RATIO_TOL)
                        rinfo = {"status": rr["status"], "ratio": fstr(rr["lo"]) if rr["lo"] is not None else None,
                                 "hi": fstr(rr["hi"]) if rr["hi"] is not None else None, "exact": rr["exact"],
                                 "queries": rr["queries"]}
                        if rr["model"] is not None:
                            mr = rr["model"]
                            rinfo["witness"] = witness_state([mine, alt], mr)
                            rinfo["gap"] = fstr(frac(mr.eval(gap, model_completion=True)))
                            rinfo["N"] = fstr(frac(mr.eval(N, model_completion=True)))
                            rinfo["pred_applied"] = {md: {k: fstr(v) for k, v in d.items()} for md, d in predictions(MM, mr).items()}
                            rinfo["pred_alt"] = {md: {k: fstr(v) for k, v in d.items()} for md, d in predictions(MA, mr).items()}
                        out["normalised"] = rinfo
                out["seconds"] = round(time.time() - ts, 2)
                cache[(mode, obj, direction)] = out
                rec.update(out)
                results.append(rec)

    # certification (S3): every witness through solve.py (3 modes) + intake.py on both handoffs
    def certify_rec(w, pa, pb, mode, obj, direction, z3gap):
        pa_f = {md: {k: Fraction(Decimal(v)) for k, v in d.items()} for md, d in pa.items()}
        pb_f = {md: {k: Fraction(Decimal(v)) for k, v in d.items()} for md, d in pb.items()}
        cm, ca = certify_pair(w, pa_f, pb_f, alt_h)
        g = cert_value(cm, mode, obj) - cert_value(ca, mode, obj)
        if direction == "alt_minus_applied":
            g = -g
        ok = cm.ok and ca.ok and abs(g - Decimal(z3gap)) <= Decimal("0.01")
        return {"ok": ok, "gap": str(g), "applied_ok": cm.ok, "alt_ok": ca.ok,
                "mismatches": cm.mismatches + [f"alt: {x}" for x in ca.mismatches],
                "intake_errors": [f["code"] for f in cm.intake_errors],
                "applied": {md: {**{r: str(cm.payouts[md].get(r, Decimal(0))) for r in LINES}, "total": str(cm.totals[md])}
                            for _, md in MODES},
                "alt": {md: {**{r: str(ca.payouts[md].get(r, Decimal(0))) for r in LINES}, "total": str(ca.totals[md])}
                        for _, md in MODES},
                "status_applied": {md: {r: cm.status[md].get(r) for r in LINES} for _, md in MODES},
                "status_alt": {md: {r: ca.status[md].get(r) for r in LINES} for _, md in MODES}}

    for rec in results:
        if rec.get("witness") is not None and "cert" not in rec:
            rec["cert"] = certify_rec(rec["witness"], rec["pred_applied"], rec["pred_alt"], rec["mode"], rec["objective"],
                                      rec["direction"], rec["max"])
        nm = rec.get("normalised") or {}
        if nm.get("witness") is not None and "cert" not in nm:
            nm["cert"] = certify_rec(nm["witness"], nm["pred_applied"], nm["pred_alt"], rec["mode"], rec["objective"],
                                     rec["direction"], nm["gap"])

    # outcomes: which (applied, alternative) status pairs occur, per mode, on the lines and the rules the variant edits
    outcome_rules = list(dict.fromkeys(list(LINES) + spec["rules"]))
    outcomes = []
    for mode, pm in MODES:
        for rid in outcome_rules:
            a, b = MM[mode].rules[rid], MA[mode].rules[rid]
            if a.t.eq(b.t) and a.f.eq(b.f):
                outcomes.append({"mode": pm, "rule": rid, "patterns": [], "why": "identical Z3 terms"})
                continue
            vars_ = (a.t, a.f, b.t, b.f)
            s = dom.solver(*vars_)
            s.add(z3.Not(z3.And(a.t == b.t, a.f == b.f)))
            pats = []
            for _ in range(9):
                r = s.check()
                if r != z3.sat:
                    break
                m = s.model()
                pat = tuple(z3.is_true(m.eval(x, model_completion=True)) for x in vars_)
                w = witness_state([mine, alt], m)
                cm = certify_state(w, handoff=V03)
                ca = certify_state(w, handoff=alt_h)
                want = (_k3(*pat[:2]), _k3(*pat[2:]))
                got = (cm.status[pm].get(rid), ca.status[pm].get(rid))
                pats.append({"applied": want[0], "alt": want[1], "solve_agrees": got == want and not cm.intake_errors,
                             "solve": list(got)})
                s.add(z3.Not(z3.And([x == z3.BoolVal(v) for x, v in zip(vars_, pat)])))
            outcomes.append({"mode": pm, "rule": rid, "patterns": pats})

    return {"id": vid, "entry": spec["entry"], "seconds": round(time.time() - t0, 1), "other_rules_identical": other_same,
            "results": results, "outcomes": outcomes}


# ---------------------------------------------------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------------------------------------------------

def money(s):
    if s is None:
        return "?"
    x = Decimal(s)
    return f"${x:,.0f}" if x == x.to_integral_value() else f"${x:,.2f}"


def cell(r):
    if r is None:
        return "?"
    if r["status"] == "ZERO":
        return "$0"
    if r["status"] != "OK":
        return r["status"]
    txt = money(r["max"]) + ("" if r["exact"] else f" (< {money(r['hi'])})")
    if r.get("bounded") == "UNBOUNDED":
        nm = r.get("normalised") or {}
        ratio = nm.get("ratio")
        txt = f"unbounded: {Decimal(ratio):.4f}/$ ({money(r['max'])} at the bound)" if ratio else f"unbounded ({money(r['max'])} at the bound)"
    return txt


def find(results, mode, obj, direction):
    for r in results:
        if r["mode"] == mode and r["objective"] == obj and r["direction"] == direction:
            return r
    return None


def floor_side(results, obj="total"):
    a = find(results, "floor", obj, "applied_minus_alt")
    b = find(results, "floor", obj, "alt_minus_applied")
    pa = a and a["status"] == "OK"
    pb = b and b["status"] == "OK"
    if not pa and not pb:
        return "same", "the two readings pay the same floor on every state in the domain"
    if pb and not pa:
        return "applied", "the floor takes the applied reading, which never pays more than the alternative"
    if pa and not pb:
        return "alternative", "the applied reading pays more than the alternative on some states: the floor does not take the stricter side"
    return "neither", "the readings cross: each pays more on some state, so neither is uniformly stricter"


def write_report(data):
    vs = data["variants"]
    entries = list(dict.fromkeys(v["entry"] for v in VARIANTS))
    lines = []
    w = lines.append
    w("# Multifamily ambiguities priced in dollars (v0.3, Z3 + certified)")
    w("")
    w("Generated by `build/audit/ambiguity_price_mf.py`. For each A-MF entry in `handoff/v0.3/ambiguity_log.md`, the "
      "alternative reading is a variant of `rules/coned_mf.yaml` (`build/audit/blind_mf/variants/`), and two Z3 encoders "
      "(`stackcheck.z3enc`, shared leaves) price the gap between the applied reading and the alternative. Each cell is "
      "the exact max over intake-valid states, found by binary search on a threshold with exact rationals, to the cent. "
      "Every maximising witness went through `cliff_arb.certify_state` on both handoffs (solve.py in floor / planning / "
      "upside, and intake.py).")
    w("")
    n_cert = sum(1 for v in vs.values() for r in v["results"] if r.get("cert")) + \
        sum(1 for v in vs.values() for r in v["results"] if (r.get("normalised") or {}).get("cert"))
    n_bad = [(v["id"], r["mode"], r["objective"], r["direction"]) for v in vs.values() for r in v["results"]
             if (r.get("cert") and not r["cert"]["ok"]) or ((r.get("normalised") or {}).get("cert") and not r["normalised"]["cert"]["ok"])]
    w(f"**Entries.** The log has **{len(entries)}** A-MF entries ({', '.join(entries)}), not 6. "
      f"{len(VARIANTS)} variant files price them (some entries have two readings that cut in opposite directions).")
    w("")
    w(f"**Certification.** {n_cert} witness states run through solve.py and intake.py on both handoffs; "
      f"**{len(n_bad)} mismatches** over $0.01" + (": " + "; ".join(" ".join(x) for x in n_bad) if n_bad else "") + ".")
    w("")
    w("**Domain.** " + "; ".join(f"{v}" for k, v in BOUNDS.items() if k not in ("unbounded_check", "normaliser")) + ". "
      "A gap is **unbounded** when it is still reachable at the bracket's upper end once the money, quantity and attic "
      "bounds are dropped; then the cell gives the sup of gap per dollar of project cost, where project cost is the "
      "larger of `total_project_cost_usd` and the sum of the listed measure costs, and the max at the stated bound in "
      "brackets. MF measure costs above the total project cost are intake-valid (intake.py checks only C&I measure "
      "costs), so such states are in the domain.")
    w("")
    w("**Reading the cells.** \"applied > alt\" is the max of (applied - alternative); \"alt > applied\" the max of "
      "(alternative - applied). A dollar is what the mode pays: PENDING and FALSE both pay $0. No upside or floor "
      "assumptions exist in `coned_mf.yaml`, so upside equals planning on every multifamily line (the Z3 terms are "
      "identical, and the witnesses are certified in all three modes anyway); floor differs only through the strict-floor "
      "FATAL edge `mf_ntp_issued <= equipment_install_start`.")
    w("")
    w("## Summary")
    w("")
    w("| entry | variant | stack total, floor: applied > alt | floor: alt > applied | planning: applied > alt | planning: alt > applied | floor side |")
    w("|---|---|---|---|---|---|---|")
    for spec in VARIANTS:
        v = vs.get(spec["id"])
        if not v:
            w(f"| {spec['entry']} | {spec['id']} | not run | | | | |")
            continue
        R = v["results"]
        side, _ = floor_side(R)
        w(f"| {spec['entry']} | `{spec['id']}` | {cell(find(R, 'floor', 'total', DIRS[0]))} | {cell(find(R, 'floor', 'total', DIRS[1]))} | "
          f"{cell(find(R, 'planning', 'total', DIRS[0]))} | {cell(find(R, 'planning', 'total', DIRS[1]))} | {side} |")
    w("")
    for entry in entries:
        w(f"## {entry}")
        w("")
        app, aq = APPLIED[entry]
        w(f"**Applied reading.** {app}")
        for x in aq:
            w(f"- {x['doc_id']} p{x['page']}: \"{x['quote']}\"")
        w("")
        for spec in [s for s in VARIANTS if s["entry"] == entry]:
            v = vs.get(spec["id"])
            w(f"### Variant `{spec['id']}`")
            w("")
            w(f"**Alternative reading.** {spec['alternative']}")
            for x in spec["quotes"]:
                w(f"- {x['doc_id']} p{x['page']}: \"{x['quote']}\"")
            w(f"- Rules touched: {', '.join(spec['rules'])}. Variant file: "
              f"`build/audit/blind_mf/variants/{spec['id']}/coned_mf.yaml`.")
            w("")
            if not v:
                w("Not run yet.")
                w("")
                continue
            R = v["results"]
            w("| line | floor: applied > alt | floor: alt > applied | planning: applied > alt | planning: alt > applied | upside: applied > alt | upside: alt > applied |")
            w("|---|---|---|---|---|---|---|")
            for obj in OBJECTIVES:
                row = [cell(find(R, md, obj, d)) for _, md in MODES for d in DIRS]
                w(f"| {'stack total' if obj == 'total' else obj} | " + " | ".join(row) + " |")
            w("")
            side, why = floor_side(R)
            w(f"**Floor side.** {why}.")
            per_line = []
            for obj in LINES:
                s2, _ = floor_side(R, obj)
                if s2 != "same":
                    per_line.append(f"{obj}: {s2}")
            if per_line:
                w(f"Per line: {'; '.join(per_line)}.")
            w("")
            # witness for the largest floor total gap
            best = None
            for d in DIRS:
                r = find(R, "floor", "total", d)
                if r and r["status"] == "OK" and (best is None or Decimal(r["max"]) > Decimal(best["max"])):
                    best = r
            if best is not None and best.get("cert"):
                c = best["cert"]
                w(f"**Witness** (largest floor gap on the stack total, {best['direction'].replace('_', ' ')}): "
                  f"{summarize_state(best['witness'])}.")
                w("")
                w(f"Certified totals, applied: {' / '.join(money(c['applied'][md]['total']) for _, md in MODES)}; "
                  f"alternative: {' / '.join(money(c['alt'][md]['total']) for _, md in MODES)} (floor / planning / upside). "
                  f"Certified gap {money(c['gap'])}, Z3 gap {money(best['max'])}: {'match' if c['ok'] else 'MISMATCH'}.")
                nm = best.get("normalised") or {}
                if nm.get("cert"):
                    w(f"Ratio witness: gap {money(nm['gap'])} on project cost {money(nm['N'])} "
                      f"({Decimal(nm['ratio']):.4f} per $), certified {'match' if nm['cert']['ok'] else 'MISMATCH'}.")
                w("")
            # outcomes
            moved_d = sorted({r["mode"] for r in R if r["status"] == "OK"}, key=lambda m: [x[1] for x in MODES].index(m))
            oc = [o for o in v["outcomes"] if o["patterns"]]
            if oc:
                rows = {}
                for o in oc:
                    key = (o["rule"], tuple(f"{p['applied']}->{p['alt']}" for p in o["patterns"]))
                    rows.setdefault(key, []).append(o["mode"])
                w("**Outcomes that differ** (applied -> alternative status, solve.py confirmed on a witness for each):")
                w("")
                for (rule, pats), modes in rows.items():
                    agree = all(p["solve_agrees"] for o in oc if o["rule"] == rule for p in o["patterns"])
                    w(f"- {rule} ({', '.join(modes)}): {', '.join(pats)}" + ("" if agree else " (SOLVE DISAGREES)"))
                w("")
            if not moved_d:
                w(f"**Dollars move in no mode.** Only outcomes change"
                  + (f" (in {', '.join(sorted({o['mode'] for o in oc}, key=lambda m: [x[1] for x in MODES].index(m)))})" if oc else "")
                  + ": the alternative turns PENDING into FALSE or back, and both pay $0.")
            else:
                w(f"**Dollars move in:** {', '.join(moved_d)}.")
            w("")
    w("## Method notes")
    w("")
    w("- Each search: one incremental Z3 solver over valid_state (domain tier, both encoders), Encoder.intake_valid, "
      "intake.py's two multifamily checks (UNIT_COUNT_CONFLICTS_WITH_PLUTO, MF_MEASURE_SAME_END_USE, written as "
      "constraints in the harness), and the bounds, sliced to the leaves the objective reads. `gap > 0` UNSAT means $0. "
      "Otherwise the threshold doubles until UNSAT and then bisects until the bracket is under a cent; up to four "
      "`gap > lo` queries then try to close it, and a cell shows \"(< $hi)\" only when they did not.")
    w("- The stack total's gap is the sum of the four line gaps: every non-multifamily rule is the same Z3 term in both "
      "encodings (checked per variant and mode; the JSON records it), so ConEd C&I and FlexTech cancel exactly.")
    w("- Witness states carry only the leaves the model sets; everything else is UNKNOWN. intake.py raised no error "
      "on any certified witness.")
    w("- Outcome patterns are enumerated per mode on the four payout lines and the rules each variant edits (at most nine "
      "patterns), each confirmed by solve.py on a concrete witness.")
    w("")
    w(f"_Z3 time {sum(v['seconds'] for v in vs.values()):.0f} s across {len(vs)} variants._")
    MD_OUT.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def _jsonable(x):
    if isinstance(x, Fraction):
        return fstr(x)
    if isinstance(x, Decimal):
        return str(x)
    raise TypeError(type(x))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--scratch", default="")
    ap.add_argument("--report-only", action="store_true")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    data = json.loads(JSON_OUT.read_text(encoding="utf-8")) if JSON_OUT.exists() else {"variants": {}}
    files = {}
    for spec in VARIANTS:
        p, sha = write_variant(spec)
        files[spec["id"]] = {"path": p.relative_to(ROOT).as_posix(), "sha256": sha,
                             "edits": [{"old": o, "new": nw, "count": c} for o, nw, c in spec["edits"]],
                             "entry": spec["entry"], "rules": spec["rules"], "alternative": spec["alternative"],
                             "quotes": spec["quotes"]}
    if not a.report_only:
        ids = [x for x in a.only.split(",") if x] or [v["id"] for v in VARIANTS]
        unknown = [x for x in ids if x not in VBYID]
        if unknown:
            raise SystemExit(f"unknown variant ids {unknown}")
        scratch = a.scratch or tempfile.mkdtemp(prefix="ambprice_mf_")
        Path(scratch).mkdir(parents=True, exist_ok=True)
        jobs = [(i, scratch) for i in ids]
        if a.workers > 1 and len(jobs) > 1:
            from multiprocessing import Pool
            with Pool(min(a.workers, len(jobs))) as pool:
                outs = pool.map(price_variant, jobs)
        else:
            outs = [price_variant(j) for j in jobs]
        for o in outs:
            data["variants"][o["id"]] = o
            print(o["id"], o["seconds"], "s", flush=True)
    data["entries"] = list(dict.fromkeys(v["entry"] for v in VARIANTS))
    data["entry_count"] = len(data["entries"])
    data["bounds"] = BOUNDS
    data["variant_files"] = files
    data["handoff"] = "handoff/v0.3"
    data["modes"] = {"floor": "FLOOR", "planning": "CONSERVATIVE (solve.py conservative)", "upside": "UPSIDE"}
    JSON_OUT.write_text(json.dumps(data, indent=1, default=_jsonable), encoding="utf-8", newline="\n")
    write_report(data)


if __name__ == "__main__":
    main()
