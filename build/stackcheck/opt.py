"""CP-SAT bundle search over the v0.3 multifamily measure menu, under the S3 certification contract.

Contract (FINDINGS §7, S3): opt never emits an uncertified dollar. `search()` returns a candidate (the measure mix plus
opt's own predicted per-rule dollars); `certify()` runs that candidate through solve.py in all three modes and
intake.py, and only certified figures leave this module (`Certified`). Tests assert |predicted - certified| <= $0.01
per rule and per mode; a mismatch is an encoding bug to report, never to patch over.

What opt encodes (read from handoff/v0.3, which it never modifies; the formulas are typed here from the rules so the
comparison with solve.py means something):
  - MF-PAYC-001: AMEEP comprehensive points (manual Table 4) -> Tier A/B/C at 80/100/130 (Table 5) x dwelling units,
    + ConEd adder, + the 5-25 unit adder; hard-to-electrify points only if pre-1979, steam and (25+ units or 25k sf
    residential); over 500 units is case by case (PENDING), so opt doesn't predict it; capped at 85% of project cost.
  - MF-PAYE-001: AMEEP-E per-unit rate by scope; comprehensive (+$2k per end use) needs 50 AMEEP-E points and no
    fossil measure; capped at 85% of project cost and $1M. "Fossil measure" is read as the hard-to-electrify
    equipment records (boilers, furnaces, gas water heaters, burners): opt sets fossil_measures_included from them.
  - The two are exclusive when AMEEP-E is comprehensive (MF-PAYC-001's exception).
  - One record per Table 4 end use (intake.MF_END_USE); `end_use_groups=False` drops that to show what the rules alone
    would pay for a stuffed list (intake then flags MF_MEASURE_SAME_END_USE).

Measure costs are not in any program document. Without a cost table opt maximizes certified payout, then minimizes
the number of measures; with one (`Costs`) it can maximize payout - cost, respect a budget, or maximize payout per
capex dollar (Dinkelbach). Cliff searches (`cliffs()`) report the payout jump of crossing each threshold, which is
the break-even cost of the added scope: no cost assumption needed.
"""
from __future__ import annotations

import copy
import json
import math
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_CEILING
from pathlib import Path

import yaml
from ortools.sat.python import cp_model

from .intake import MF_END_USE, MF_GROUP_OF, check as intake_check

U = 10000  # money unit: $0.0001, so 85% of a cent-denominated cost is an exact integer
TIER_PTS = {"A": 80, "B": 100, "C": 130}  # manual Table 5
MAX_DU_PREDICTED = 500  # above: "case by case" (MF-PAYC-001 holds PENDING)
DATED = {"mf_ntp_issued": "2026-01-15", "equipment_install_start": "2026-02-01", "equipment_install_complete": "2026-09-30"}
D0 = Decimal(0)


@dataclass(frozen=True)
class Measure:
    rid: str
    pts_ameep: int
    pts_ameepe: int
    hte: bool
    group: str | None


@dataclass
class Building:
    du: int
    track: str = "ameep"             # "ameep": rent-roll AMEEP (gas heat); "ameepe": regulated affordable on oil
    year_built: int | None = 1960
    res_area: int | None = None
    steam: bool | None = False        # steam heat distribution (needed for hard-to-electrify points)
    scope: str = "both"              # AMEEP-E electrification scope
    label: str = ""

    def hte_ok(self):
        if self.year_built is None or self.steam is None:
            return None
        if not (self.year_built < 1979 and self.steam):
            return False
        return self.du >= 25 or (self.res_area or 0) >= 25000


@dataclass
class Costs:
    per_measure: dict = field(default_factory=dict)  # rate_id -> Decimal installed cost
    base: Decimal = D0                                # rest of the project (e.g. the heat pumps for AMEEP-E)
    budget: Decimal | None = None


@dataclass
class Candidate:
    building: Building
    measures: list
    paths: dict          # {"ameep_pathway": ..., "ameepe_pathway": ...}
    predicted: dict      # rule -> Decimal (TRUE rules only)
    project_cost: Decimal
    points: dict
    note: str = ""

    @property
    def total(self):
        return sum(self.predicted.values(), D0)


@dataclass
class Certified:
    candidate: Candidate
    by_mode: dict        # mode -> {rule: Decimal}
    totals: dict         # mode -> Decimal (solve.py STK-TOT totals)
    intake: list
    mismatches: list

    @property
    def ok(self):
        return not self.mismatches


class Menu:
    def __init__(self, handoff: Path):
        h = Path(handoff)
        rates = yaml.safe_load((h / "rules" / "coned_rates.yaml").read_text(encoding="utf-8"))["rates"]
        self.measures = [Measure(rid, int(r["points_ameep"]), int(r["points_ameepe"]), r["points_hte_only"] == "1",
                                 MF_GROUP_OF.get(rid))
                         for rid, r in rates.items() if str(r.get("commodity", "")).startswith("mf")]
        doc = yaml.safe_load((h / "rules" / "coned_mf.yaml").read_text(encoding="utf-8"))
        self.p = {k: Decimal(str(v)) for k, v in doc["params"].items()}
        self.handoff = h
        golden = json.loads((h / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))["vectors"]
        self.template = next(v for v in golden if v["id"] == "MF-P01")["building_state"]

    def tier_rate(self, t: str, du: int) -> Decimal:
        k = t.lower()
        r = self.p[f"comp_tier_{k}_usd_per_du"] + self.p[f"comp_coned_adder_{k}"]
        return r + (self.p[f"comp_small_adder_{k}"] if du <= 25 else D0)

    def ameepe_rate(self, scope: str, comp: bool) -> Decimal:
        key = {"space_heat": "sh", "dhw": "dhw", "both": "both"}[scope]
        return self.p[f"ameepe_{key}{'_comp' if comp else ''}_usd_per_du"]


def _u(x: Decimal) -> int:
    v = x * U
    if v != v.to_integral_value():
        raise ValueError(f"{x} is finer than $0.0001")
    return int(v)


def search(menu: Menu, b: Building, objective: str = "max", costs: Costs | None = None, end_use_groups: bool = True,
           force: dict | None = None, exclude_bundles: list | None = None, time_limit: float = 10.0,
           allowed: set | None = None) -> Candidate | None:
    """One CP-SAT candidate. objective: "max" (payout, then fewest measures), "net" (payout - cost), "ratio"
    (payout / cost, Dinkelbach), "min_measures" (fewest measures meeting `force`). force: {"tier": "A"|"B"|"C"|None,
    "ameepe_comp": bool, "payc": bool, "max_tier": "A"|"B"|"C"} restricts the pathway mix (for cliff searches)."""
    if objective == "ratio":
        return _dinkelbach(menu, b, costs, end_use_groups, force, time_limit)  # (allowed: not yet for ratio)
    return _solve(menu, b, objective, costs, end_use_groups, force or {}, exclude_bundles or [], time_limit, lam=None,
                  allowed=allowed)


def _solve(menu, b, objective, costs, groups, force, exclude, time_limit, lam, allowed=None):
    m = cp_model.CpModel()
    hte = b.hte_ok()
    ms = [x for x in menu.measures if not (x.hte and hte is None)]  # an unknown HTE gate would hold the rule PENDING
    if allowed is not None:  # the measures that fit this building's plant (opt can't know it)
        ms = [x for x in ms if x.rid in allowed]
    if costs is None:  # without costs a measure that scores no points on this building can't change any payout
        ms = [x for x in ms if (x.pts_ameep if (not x.hte or hte) else 0) or x.pts_ameepe]
    x = {mm.rid: m.NewBoolVar(mm.rid) for mm in ms}
    if groups:
        for g, rids in MF_END_USE.items():
            vs = [x[r] for r in rids if r in x]
            if len(vs) > 1:
                m.AddAtMostOne(vs)
    pa = sum((mm.pts_ameep if (not mm.hte or hte) else 0) * x[mm.rid] for mm in ms)
    pe = sum(mm.pts_ameepe * x[mm.rid] for mm in ms)
    fossil = [x[mm.rid] for mm in ms if mm.hte]
    du = b.du
    cost_u = None
    if costs is not None:
        cost_u = _u(costs.base) + sum(_u(costs.per_measure.get(mm.rid, D0)) * x[mm.rid] for mm in ms)
        if costs.budget is not None:
            m.Add(cost_u <= _u(costs.budget))

    # MF-PAYC-001
    payc_ok = du <= MAX_DU_PREDICTED
    zc = {t: m.NewBoolVar(f"tier_{t}") for t in TIER_PTS}
    cp = m.NewBoolVar("payc")
    m.Add(sum(zc.values()) == cp)
    if not payc_ok:
        m.Add(cp == 0)
    m.Add(pa >= 80).OnlyEnforceIf(zc["A"]); m.Add(pa <= 99).OnlyEnforceIf(zc["A"])
    m.Add(pa >= 100).OnlyEnforceIf(zc["B"]); m.Add(pa <= 129).OnlyEnforceIf(zc["B"])
    m.Add(pa >= 130).OnlyEnforceIf(zc["C"])
    BIG = 10**13
    cap85 = None
    if cost_u is not None:  # 85% of project cost, exact: cost is whole cents, so 85 * cost_u / 100 is an integer
        cost_v = m.NewIntVar(0, BIG, "cost")
        m.Add(cost_v == cost_u)
        cap85 = m.NewIntVar(0, BIG, "cap85")
        m.Add(100 * cap85 == 85 * cost_v)
    payc_raw = m.NewIntVar(0, BIG, "payc_raw")
    m.Add(payc_raw == sum(_u(menu.tier_rate(t, du) * du) * zc[t] for t in TIER_PTS))
    payc = m.NewIntVar(0, BIG, "payc_usd")  # pinned to min(raw, caps): the prediction can't drift with the objective
    m.AddMinEquality(payc, [payc_raw] + ([cap85] if cap85 is not None else []))

    # MF-PAYE-001 (regulated oil buildings only)
    ce = m.NewBoolVar("ameepe_comp")
    paye = m.NewIntVar(0, BIG, "paye_usd")
    if b.track == "ameepe":
        m.Add(pe >= 50).OnlyEnforceIf(ce)
        for f in fossil:
            m.AddImplication(ce, f.Not())
        m.Add(cp + ce <= 1)
        base, comp = menu.ameepe_rate(b.scope, False), menu.ameepe_rate(b.scope, True)
        paye_raw = m.NewIntVar(0, BIG, "paye_raw")
        m.Add(paye_raw == _u(base * du) + _u((comp - base) * du) * ce)
        m.AddMinEquality(paye, [paye_raw, m.NewConstant(_u(menu.p["cap_electrification_project_usd"]))]
                         + ([cap85] if cap85 is not None else []))
    else:
        m.Add(ce == 0); m.Add(paye == 0)

    f = force
    if f.get("tier"):
        m.Add(zc[f["tier"]] == 1)
    if f.get("max_tier"):
        for t in TIER_PTS:
            if TIER_PTS[t] > TIER_PTS[f["max_tier"]]:
                m.Add(zc[t] == 0)
    if "payc" in f:
        m.Add(cp == int(f["payc"]))
    if "ameepe_comp" in f:
        m.Add(ce == int(f["ameepe_comp"]))
    for bundle in exclude:  # no-good cuts: find the next-best different mix
        m.AddBoolOr([x[r].Not() for r in bundle if r in x] + [x[r] for r in x if r not in bundle])

    pay = payc + paye
    nsel = sum(x.values())
    sv = cp_model.CpSolver()
    sv.parameters.max_time_in_seconds = time_limit
    sv.parameters.num_workers = 8
    if objective == "max":
        m.Maximize(pay)
        if sv.Solve(m) not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return None
        m.Add(pay >= int(sv.ObjectiveValue()))
        m.Minimize(nsel * 1000 + pa)  # fewest measures, then least overshoot
    elif objective == "net":
        if cost_u is None:
            raise ValueError("objective 'net' needs a cost table")
        m.Maximize(pay - cost_u)
    elif objective == "lam":
        num, den = lam
        m.Maximize(den * pay - num * cost_u)
    elif objective == "min_measures":
        m.Minimize(nsel * 1000 + pa)
    else:
        raise ValueError(objective)
    st = sv.Solve(m)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None
    sel = [mm.rid for mm in ms if sv.Value(x[mm.rid])]
    pred = {}
    if sv.Value(cp):
        pred["MF-PAYC-001"] = Decimal(sv.Value(payc)) / U
    if b.track == "ameepe":
        pred["MF-PAYE-001"] = Decimal(sv.Value(paye)) / U
    if cost_u is not None:
        pc = Decimal(sv.Value(cost_u)) / U
    else:  # no cost table: the smallest project cost at which neither 85% cap binds, rounded up to a dollar
        top = max(pred.values(), default=D0)
        pc = max((top / Decimal("0.85")).to_integral_value(ROUND_CEILING), Decimal(1))
    return Candidate(b, sel, {"ameep_pathway": "comprehensive" if sv.Value(cp) else "non_comprehensive",
                              "ameepe_pathway": "comprehensive" if sv.Value(ce) else "non_comprehensive"},
                     pred, pc, {"ameep": sv.Value(pa), "ameepe": sv.Value(pe),
                                "tier": next((t for t in TIER_PTS if sv.Value(zc[t])), None)},
                     note="" if st == cp_model.OPTIMAL else "feasible (time limit)")


def _dinkelbach(menu, b, costs, groups, force, time_limit):
    if costs is None:
        raise ValueError("objective 'ratio' needs a cost table")
    lam = (0, 1)
    best = None
    for _ in range(30):
        c = _solve(menu, b, "lam", costs, groups, force or {}, [], time_limit, lam)
        if c is None or c.project_cost <= 0:
            return best
        r = c.total / c.project_cost
        if best is not None and r <= best.total / best.project_cost:
            return best
        best = c
        frac = r.as_integer_ratio() if hasattr(r, "as_integer_ratio") else None
        num, den = (frac if frac else (int(r * 10**6), 10**6))
        g = math.gcd(num, den)
        lam = (num // g, den // g)
    return best


def to_state(menu: Menu, c: Candidate, as_of: str = "2026-06-01", costs: Costs | None = None) -> dict:
    b = c.building
    s = copy.deepcopy(menu.template)
    s["as_of"] = as_of
    pl = s["public"]["pluto"]
    pl.update(units_res=b.du, num_buildings=1, year_built=b.year_built, res_area=b.res_area)
    mf = s["private"]["multifamily"]
    reg = b.track == "ameepe"
    mf.update(affordable_proxy_documented=reg, hdfc_coop=False, rent_roll_share_units_le_80ami=None if reg else "0.50",
              heating_fuel="oil" if reg else "gas", applying_program="AMEEP", dwelling_units_in_project=b.du,
              ameep_pathway=c.paths["ameep_pathway"], ee_approach=None, steam_distribution=b.steam,
              electrification_scope=b.scope if reg else None, be_approach="prescriptive" if reg else "custom",
              ameepe_pathway=c.paths["ameepe_pathway"] if reg else None, attic_insulation_present=True,
              attic_insulation_installed=False, attic_insulation_sqft=None,
              fossil_measures_included=any(MF_GROUP_OF.get(r) in ("boiler_furnace", "dhw_heater", "boiler_burner")
                                           for r in c.measures),
              common_area_only=False, received_redi_or_ira_funding=False,
              measures=[{"rate_id": r, "quantity": None,
                         "cost_usd": str(costs.per_measure[r]) if costs and r in costs.per_measure else None}
                        for r in c.measures])
    s["private"]["events"] = dict(DATED)
    s["private"]["project"]["total_project_cost_usd"] = str(c.project_cost)
    return s


MODES = (("floor", "floor"), ("planning", "conservative"), ("upside", "upside"))
MF_PAY = ("MF-PAYP-001", "MF-PAYC-001", "MF-PAYE-001", "MF-PAYM-001")


def certify(menu: Menu, c: Candidate, solver, costs: Costs | None = None, tol: Decimal = Decimal("0.01")) -> Certified:
    state = to_state(menu, c, costs=costs)
    res = solver.solve(state)
    runs = {"floor": res["floor"], "planning": res, "upside": res["upside"]}
    by_mode, bad = {}, []
    for mode, run in runs.items():
        got = {r: (run["payouts"].get(r, D0) if run["rules"].get(r) == "TRUE" else D0) for r in MF_PAY}
        by_mode[mode] = got
        for r in MF_PAY:
            want = c.predicted.get(r, D0)
            if abs(got[r] - want) > tol:
                bad.append(f"{mode} {r}: opt {want} vs solve {got[r]} (status {run['rules'].get(r)})")
        tot = res["totals"][dict(MODES)[mode]]
        if abs(tot - c.total) > tol:
            bad.append(f"{mode} total: opt {c.total} vs solve {tot}")
    return Certified(c, by_mode, {m: res["totals"][k] for m, k in MODES}, intake_check(state), bad)


def cliffs(menu: Menu, b: Building, solver, end_use_groups: bool = True) -> list[dict]:
    """Every threshold a bundle can cross on this building, each side found by CP-SAT (fewest measures) and certified.
    The payout jump is the break-even cost of the scope added to cross."""
    steps = [("no comprehensive", {"payc": False, "ameepe_comp": False}), ("Tier A", {"tier": "A", "ameepe_comp": False}),
             ("Tier B", {"tier": "B", "ameepe_comp": False}), ("Tier C", {"tier": "C", "ameepe_comp": False})]
    if b.track == "ameepe":
        steps.append(("AMEEP-E comprehensive (50 pts, no fossil)", {"payc": False, "ameepe_comp": True}))
    out = []
    for name, force in steps:
        c = search(menu, b, "min_measures", end_use_groups=end_use_groups, force=force)
        if c is None:
            out.append({"step": name, "feasible": False})
            continue
        cert = certify(menu, c, solver)
        out.append({"step": name, "feasible": True, "candidate": c, "certified": cert})
    return out
