"""Rent-roll threshold arbitrage (MF-ELIG-002) on frozen handoff/v0.3, under the S3 certification contract.

The question: a building whose rent roll sits just under AMEEP's 25% line can cross it by really lowering some rents to
the qualifying ceiling. How few units does that take, what does crossing buy (certified), and what do the reductions
cost (scenario)? Manual p10: "Twenty-five percent of the units must have a calculated household income no more than 80%
of the State or area median income, whichever is higher, based on the assumption that 30% of household income is
applied to housing costs (i.e., rent)." Applicants submit "the annual rent, size, and occupancy for each apartment".

What is certified and what is a scenario:
  - CERTIFIED (solve.py in floor / planning / upside, plus intake.py, via cliff_arb.certify_state): the building's best
    AMEEP comprehensive outcome at the crossing share (opt.search's bundle, rent_roll_share = needed / du), its outcome
    below the line filed under MFEEP (share = n0 / du, same scope), and the at-line building after one qualifying unit
    drops out. This module predicts every one of those figures (and MF-ELIG-002's status) independently; a gap over
    $0.01 from solve.py is a reported failure, never patched.
  - PROGRAM FIGURES: the 25% line and the 30%-of-income rent assumption (manual p10). Income limits by household size
    come from audit/arb/inputs/ami_2026.json (fetched and quoted); which table the IC's rent-roll tool uses is an open
    question, so the table is a parameter. Persistence of a stabilized preferential rent: hcr_preferential_rent.json.
  - SCENARIO INPUTS (never program figures): rents, household sizes, which units are stabilized, each unit's monthly gap
    above its ceiling, the remaining tenancy T of a stabilized tenant, the installation duration, and (measure-level
    scenario only) savings quantities and measure costs.

Qualifying test: unit i counts iff 12 x rent_i / 0.30 <= limit(household size of i), i.e. rent_i <= ceiling_i =
0.30 x limit / 12, floored to a cent (equality counts). needed = ceil(du / 4) (exactly 25% qualifies: MF-ELIG-002 reads
">= 0.25"), k = needed - n0.

Concession: a real lease reduction to the ceiling, reported truthfully. Pulling unit i costs 12 x gap_i for an
unregulated unit (one lease year) and 12 x T x gap_i for a rent-stabilized one, since under HSTPA a preferential rent
stays for the life of the tenancy (HCR Fact Sheet #40). CP-SAT picks the k units with the least total concession; a
sort reaches the same optimum and is kept as a cross-check.

Scope of the certified delta: with no measure quantities the measure-level part (affordable vs market-rate rates, 85%
vs 70% caps) is unpriced: MFEEP non-comprehensive reads PENDING below the line and counts $0 in all three modes. The
true delta is max(AMEEP comprehensive, AMEEP non-comprehensive) - MFEEP non-comprehensive on the same scope; the
certified grid figure is exact when the building would earn nothing priced under MFEEP, and `measure_scenario` prices
the general case on scenario quantities.
"""
from __future__ import annotations

import copy
import json
import math
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_CEILING, ROUND_DOWN, ROUND_UP
from fractions import Fraction
from pathlib import Path

from ortools.sat.python import cp_model

from .cliff_arb import TOL, V03, StateCert, certify_state
from .opt import Building, Candidate, Menu, search, to_state

D0 = Decimal(0)
THRESHOLD = Fraction(1, 4)              # MF-ELIG-002 ">= 0.25" (manual p10 "Twenty-five percent")
RENT_SHARE_OF_INCOME = Fraction(3, 10)  # manual p10 "30% of household income is applied to housing costs"
AMI_JSON = Path(__file__).resolve().parents[1] / "audit" / "arb" / "inputs" / "ami_2026.json"
LIMIT_TABLES = ("hpd_2026_80ami", "hud_fy2026_80", "nyserda_march2026_nyc", "smi_80_statewide_derived")
DEFAULT_TABLE = "hpd_2026_80ami"
MODES = ("floor", "planning", "upside")
PAY_RULES = ("MF-PAYP-001", "MF-PAYC-001", "MF-PAYE-001", "MF-PAYM-001")
CP_WORKERS = 4


# ---------------------------------------------------------------------------------------------------------------------
# the qualifying test
# ---------------------------------------------------------------------------------------------------------------------

def load_limits(table: str = DEFAULT_TABLE, path: Path | str = AMI_JSON) -> dict[int, int]:
    """Annual 80% income limit (whole dollars) by household size 1-8 from the fetched, quoted table."""
    if table not in LIMIT_TABLES:
        raise KeyError(f"{table}: one of {LIMIT_TABLES}")
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    return {int(n): int(v) for n, v in doc["sources"][table]["limit_80_by_household_size"].items()}


def needed_units(du: int) -> int:
    """Fewest qualifying units for 25%: ceil(du / 4); exactly 25% counts (du = 10 needs 3)."""
    return -(-du // 4)


def ceiling_cents(limit_usd: int) -> int:
    """Highest monthly rent (cents) that still qualifies: 0.30 x limit / 12, floored to a cent."""
    return (limit_usd * 100 * RENT_SHARE_OF_INCOME.numerator) // (12 * RENT_SHARE_OF_INCOME.denominator)


def qualifies(rent_cents: int, limit_usd: int) -> bool:
    """12 x rent / 0.30 <= limit, in exact integers (rent in cents, limit in dollars)."""
    return 12 * rent_cents * RENT_SHARE_OF_INCOME.denominator <= limit_usd * 100 * RENT_SHARE_OF_INCOME.numerator


def share_str(count: int, du: int) -> str:
    """rent_roll_share_units_le_80ami as a schema decimal string. Exact whenever count/du terminates; otherwise 12
    places, rounded toward the line (down when at or above 25%, up when below), so the stored share is on the same
    side of 0.25 as the true count. Asserted."""
    f = Fraction(count, du)
    d = Decimal(count) / Decimal(du)
    if Fraction(d) != f:
        d = d.quantize(Decimal("1e-12"), rounding=ROUND_DOWN if f >= THRESHOLD else ROUND_UP)
    s = format(d.normalize(), "f") if d else "0"
    assert (Decimal(s) >= Decimal("0.25")) == (f >= THRESHOLD), (count, du, s)
    return s


def start_count(du: int, share_pct: int) -> int:
    """n0 = floor(share x du) for a nominal starting share given in whole percent."""
    return math.floor(Fraction(share_pct, 100) * du)


# ---------------------------------------------------------------------------------------------------------------------
# a rent roll (SCENARIO INPUT) and the CP-SAT choice of which leases to reduce
# ---------------------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Unit:
    rent_cents: int      # SCENARIO INPUT: current monthly rent
    household: int       # SCENARIO INPUT: occupancy (household size 1-8), which sets the unit's income limit
    stabilized: bool     # SCENARIO INPUT: rent-stabilized (a reduction becomes a preferential rent for the tenancy)


@dataclass
class Pull:
    du: int
    n0: int
    needed: int
    k: int
    chosen: list            # unit indices whose leases are reduced to the ceiling
    gaps_cents: list        # monthly gap of each chosen unit
    concession_cents: int   # CP-SAT optimum: sum of 12 x gap (unregulated) or 12 x T x gap (stabilized)
    greedy_cents: int       # cross-check: the k cheapest by sort
    stabilized_pulled: int
    tenancy_years: int
    status: str

    @property
    def monthly_cents(self) -> int:
        return sum(self.gaps_cents)


def count_qualifying(units: list, limits: dict) -> int:
    return sum(1 for u in units if qualifies(u.rent_cents, limits[u.household]))


def plan_pulls(units: list, limits: dict, tenancy_years: int, time_limit: float = 10.0) -> Pull:
    """Fewest real lease reductions that put the roll at 25%, at the least concession (CP-SAT).

    tenancy_years: SCENARIO INPUT, the remaining tenancy over which a stabilized unit's preferential rent persists."""
    du = len(units)
    n0 = count_qualifying(units, limits)
    need = needed_units(du)
    k = max(0, need - n0)
    cand = []
    for i, u in enumerate(units):
        ceil_c = ceiling_cents(limits[u.household])
        if u.rent_cents > ceil_c:
            gap = u.rent_cents - ceil_c
            cand.append((i, gap, 12 * gap * (tenancy_years if u.stabilized else 1)))
    if k > len(cand):
        raise ValueError("not enough non-qualifying units to reach 25%")
    m = cp_model.CpModel()
    x = {i: m.NewBoolVar(f"pull_{i}") for i, _, _ in cand}
    m.Add(sum(x.values()) == k)
    m.Minimize(sum(c * x[i] for i, _, c in cand))
    sv = cp_model.CpSolver()
    sv.parameters.max_time_in_seconds = time_limit
    sv.parameters.num_workers = CP_WORKERS
    st = sv.Solve(m)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise RuntimeError("CP-SAT found no pull set")
    chosen = [i for i, _, _ in cand if sv.Value(x[i])]
    gap_of = {i: g for i, g, _ in cand}
    cost_of = {i: c for i, _, c in cand}
    greedy = sum(sorted(c for _, _, c in cand)[:k])
    return Pull(du, n0, need, k, chosen, [gap_of[i] for i in chosen], sum(cost_of[i] for i in chosen), greedy,
                sum(1 for i in chosen if units[i].stabilized), tenancy_years, sv.StatusName(st))


def apply_pulls(units: list, limits: dict, pull: Pull) -> list:
    """The roll after the chosen leases are really reduced to the ceiling."""
    out = list(units)
    for i in pull.chosen:
        u = units[i]
        out[i] = Unit(ceiling_cents(limits[u.household]), u.household, u.stabilized)
    return out


HH_CYCLE = (1, 2, 2, 3, 3, 4, 1, 2, 3, 5)  # SCENARIO INPUT: household sizes, cycled over the units


def scenario_roll(du: int, n0: int, mean_gap_cents: int, limits: dict, stabilized_every: int = 2) -> list:
    """SCENARIO rent roll, deterministic. n0 units qualify with $25-$100 of headroom under their ceiling; the other
    du - n0 sit above it by gaps spread evenly from 0.1x to 1.9x mean_gap (mean = mean_gap), assigned in a fixed
    scrambled order; every `stabilized_every`-th non-qualifying unit is rent-stabilized."""
    units = []
    m = du - n0
    spread = [round(mean_gap_cents * (Fraction(1, 10) + Fraction(18, 10) * Fraction(j, max(m - 1, 1)))) for j in range(m)]
    order = sorted(range(m), key=lambda j: (j * 2654435761) % 2**32)
    for i in range(du):
        hh = HH_CYCLE[i % len(HH_CYCLE)]
        ceil_c = ceiling_cents(limits[hh])
        if i < n0:
            units.append(Unit(ceil_c - 2500 * (1 + i % 4), hh, False))
        else:
            j = i - n0
            units.append(Unit(ceil_c + spread[order[j]], hh, stabilized_every > 0 and j % stabilized_every == 1))
    return units


# ---------------------------------------------------------------------------------------------------------------------
# certification of the three states per building (at the line, below it under MFEEP, one turnover later)
# ---------------------------------------------------------------------------------------------------------------------

def grid_building(du: int) -> Building:
    """A rent-roll AMEEP candidate: gas heat (to_state), built 1960, no steam, so no hard-to-electrify points."""
    return Building(du, "ameep", 1960, None, False, label=f"{du} DU, rent roll, gas, 1960, no steam")


@dataclass
class CellCert:
    du: int
    share_pct: int
    n0: int
    needed: int
    candidate: Candidate
    states: dict             # name -> BuildingState
    certs: dict              # name -> StateCert
    predicted: dict          # name -> {mode: {"total": Decimal, rule: Decimal}}
    elig_expected: dict      # name -> "TRUE" | "FALSE"
    status_mismatches: list = field(default_factory=list)

    @property
    def k(self) -> int:
        return self.needed - self.n0

    @property
    def delta(self) -> dict:
        return {m: self.certs["at_line"].totals[m] - self.certs["below_mfeep"].totals[m] for m in MODES}

    @property
    def predicted_delta(self) -> dict:
        return {m: self.predicted["at_line"][m]["total"] - self.predicted["below_mfeep"][m]["total"] for m in MODES}

    @property
    def mismatches(self) -> list:
        out = [f"{name}: {x}" for name, c in self.certs.items() for x in c.mismatches] + list(self.status_mismatches)
        for m in MODES:
            if abs(self.delta[m] - self.predicted_delta[m]) > TOL:
                out.append(f"delta {m}: predicted {self.predicted_delta[m]} vs solve {self.delta[m]}")
        return out

    @property
    def intake_errors(self) -> list:
        return [f for c in self.certs.values() for f in c.intake_errors]

    @property
    def ok(self) -> bool:
        return not self.mismatches and not self.intake_errors


def _with(state: dict, **mf) -> dict:
    s = copy.deepcopy(state)
    s["private"]["multifamily"].update(mf)
    return s


def certify_cell(menu: Menu, du: int, n0: int, share_pct: int | None = None, candidate: Candidate | None = None,
                 handoff: Path | str = V03) -> CellCert:
    """Certify one building on both sides of the line. candidate: opt.search's best AMEEP bundle for this du (searched
    if not given). Predictions: at the line, opt's own dollars; below the line (MFEEP, same scope) and one turnover
    later (AMEEP, needed - 1), $0 in every mode, because MF-ELIG-002 fails and MFEEP non-comprehensive has no
    quantities to price (PENDING, which counts $0)."""
    need = needed_units(du)
    if n0 >= need:
        raise ValueError(f"{du} DU already qualifies at {n0} units")
    c = candidate or search(menu, grid_building(du))
    if c is None or c.paths["ameep_pathway"] != "comprehensive":
        raise RuntimeError(f"{du} DU: no AMEEP comprehensive bundle")
    base = to_state(menu, c)
    states = {
        "at_line": _with(base, rent_roll_share_units_le_80ami=share_str(need, du)),
        "below_mfeep": _with(base, rent_roll_share_units_le_80ami=share_str(n0, du), applying_program="MFEEP"),
        "one_turnover": _with(base, rent_roll_share_units_le_80ami=share_str(need - 1, du)),
    }
    pay_at = {r: c.predicted.get(r, D0) for r in PAY_RULES}
    zero = {r: D0 for r in PAY_RULES}
    predicted = {
        "at_line": {m: {"total": c.total, **pay_at} for m in MODES},
        "below_mfeep": {m: {"total": D0, **zero} for m in MODES},
        "one_turnover": {m: {"total": D0, **zero} for m in MODES},
    }
    elig = {"at_line": "TRUE", "below_mfeep": "FALSE", "one_turnover": "FALSE"}
    certs = {name: certify_state(st, predicted=predicted[name], handoff=handoff) for name, st in states.items()}
    cell = CellCert(du, share_pct if share_pct is not None else -1, n0, need, c, states, certs, predicted, elig)
    for name, cert in certs.items():
        for m in MODES:
            got = cert.status[m].get("MF-ELIG-002")
            if got != elig[name]:
                cell.status_mismatches.append(f"{name} {m} MF-ELIG-002: predicted {elig[name]} vs solve {got}")
    return cell


# ---------------------------------------------------------------------------------------------------------------------
# what the reductions cost against what crossing buys (scenario arithmetic on a certified delta)
# ---------------------------------------------------------------------------------------------------------------------

def break_even_gap(delta_floor: Decimal, k: int, tenancy_years: int | None = None) -> Decimal:
    """Monthly gap per pulled unit at which the concession equals the certified floor delta: delta / (12 k) for
    unregulated units (one lease year), delta / (12 k T) for stabilized units held for a tenancy of T years."""
    months = 12 * k * (tenancy_years or 1)
    return delta_floor / months


def concession_usd(k: int, mean_gap_usd: Decimal, tenancy_years: int | None = None) -> Decimal:
    """SCENARIO: k units pulled at an average monthly gap; one lease year if unregulated, 12 T months if stabilized."""
    return Decimal(12 * k * (tenancy_years or 1)) * mean_gap_usd


def cash_lag_months(install_months: int, lead_months: int = 0) -> int:
    """Months from the first reduced lease month to the incentive. The rent roll goes in with the application package
    (manual p10, Table 10), before the Notice to Proceed; a comprehensive incentive is "paid when the project is
    completed" (manual p18), install within 24 months of NTP (Table 2), disbursed "approximately 30 days" after
    invoicing (manual p30): lead (>= 0, SCENARIO) + install months (SCENARIO, <= 24 without a plan) + 1."""
    return lead_months + install_months + 1


def paid_before_incentive(k: int, mean_gap_usd: Decimal, install_months: int, tenancy_years: int | None = None,
                          lead_months: int = 0) -> Decimal:
    """SCENARIO: concession already paid when the incentive arrives (the concession lasts 12 months unregulated, 12 T
    months stabilized)."""
    dur = 12 * (tenancy_years or 1)
    return Decimal(k * min(cash_lag_months(install_months, lead_months), dur)) * mean_gap_usd


def drops_to_fall_below(qualifying: int, du: int) -> int:
    """Fragility: qualifying units that must leave the qualifying set (a turnover restoring a higher rent, a rent
    increase over the ceiling, a smaller household) before the roll is under 25%."""
    return qualifying - needed_units(du) + 1


# ---------------------------------------------------------------------------------------------------------------------
# measure-level scenario: the general delta max(AMEEP comp, AMEEP non-comp) - MFEEP non-comp, all certified
# ---------------------------------------------------------------------------------------------------------------------

SCENARIO_EVENTS = {"mf_ntp_issued": "2026-01-15", "equipment_install_start": "2026-02-01",
                   "equipment_install_complete": "2026-06-30"}  # 166 days: inside the 6-month custom clock (<= 178)


def measure_scenario(menu: Menu, du: int, n0: int, mmbtu_per_du: Decimal, candidate: Candidate | None = None,
                     handoff: Path | str = V03) -> dict:
    """SCENARIO: the opt bundle's paid (commodity 'mf') measures given savings quantities (mmbtu_per_du x du per paid
    measure, SCENARIO) and costs set to the smallest whole dollar at which neither the 70% nor the 85% cap binds
    (SCENARIO; so this isolates the rate gap, not the cap gap). Certifies three states and returns the predicted and
    certified figures; the general delta is max(AMEEP comprehensive, AMEEP non-comprehensive) - MFEEP
    non-comprehensive."""
    need = needed_units(du)
    c = candidate or search(menu, grid_building(du))
    rates = {r: menu_rates(menu)[r] for r in c.measures}
    paid = [r for r in c.measures if rates[r]["commodity"] == "mf"]
    qty = {r: mmbtu_per_du * du for r in paid}
    cost = {r: (rates[r]["usd_mr"] * qty[r] / Decimal("0.70")).to_integral_value(ROUND_CEILING) for r in paid}
    cost = {r: max(cost[r], (rates[r]["usd_aff"] * qty[r] / Decimal("0.85")).to_integral_value(ROUND_CEILING))
            for r in paid}
    base = to_state(menu, c)
    base["private"]["events"] = dict(SCENARIO_EVENTS)
    mf = base["private"]["multifamily"]
    mf["ee_approach"] = "custom"
    mf["measures"] = [{"rate_id": r, "quantity": str(qty[r]) if r in qty else None,
                       "cost_usd": str(cost[r]) if r in cost else None} for r in c.measures]
    tpc = max(c.project_cost, sum(cost.values(), D0))
    base["private"]["project"]["total_project_cost_usd"] = str(tpc)
    n_aff = sum((rates[r]["usd_aff"] * qty[r] for r in paid), D0)
    n_mr = sum((rates[r]["usd_mr"] * qty[r] for r in paid), D0)
    p_c = c.predicted["MF-PAYC-001"]
    states = {
        "ameep_comprehensive": _with(base, rent_roll_share_units_le_80ami=share_str(need, du)),
        "ameep_non_comprehensive": _with(base, rent_roll_share_units_le_80ami=share_str(need, du),
                                         ameep_pathway="non_comprehensive"),
        "mfeep_below_line": _with(base, rent_roll_share_units_le_80ami=share_str(n0, du), applying_program="MFEEP"),
    }
    pred = {"ameep_comprehensive": {"total": p_c, "MF-PAYC-001": p_c, "MF-PAYP-001": D0},
            "ameep_non_comprehensive": {"total": n_aff, "MF-PAYC-001": D0, "MF-PAYP-001": n_aff},
            "mfeep_below_line": {"total": n_mr, "MF-PAYC-001": D0, "MF-PAYP-001": n_mr}}
    certs = {k: certify_state(s, predicted={m: pred[k] for m in MODES}, handoff=handoff) for k, s in states.items()}
    delta = {m: max(certs["ameep_comprehensive"].totals[m], certs["ameep_non_comprehensive"].totals[m])
             - certs["mfeep_below_line"].totals[m] for m in MODES}
    pdelta = max(p_c, n_aff) - n_mr
    bad = [f"{k}: {x}" for k, cc in certs.items() for x in cc.mismatches]
    bad += [f"delta {m}: predicted {pdelta} vs solve {delta[m]}" for m in MODES if abs(delta[m] - pdelta) > TOL]
    return {"du": du, "n0": n0, "needed": need, "mmbtu_per_du_per_paid_measure": mmbtu_per_du, "paid_measures": paid,
            "quantities": qty, "costs": cost, "total_project_cost": tpc, "certs": certs, "predicted": pred,
            "delta": delta, "predicted_delta": pdelta, "mismatches": bad,
            "intake_errors": [f for cc in certs.values() for f in cc.intake_errors]}


_RATES: dict = {}


def menu_rates(menu: Menu) -> dict:
    key = str(menu.handoff)
    if key not in _RATES:
        import yaml
        raw = yaml.safe_load((Path(menu.handoff) / "rules" / "coned_rates.yaml").read_text(encoding="utf-8"))["rates"]
        _RATES[key] = {rid: {"commodity": r.get("commodity"), "usd_aff": Decimal(str(r.get("usd_aff", "0"))),
                             "usd_mr": Decimal(str(r.get("usd_mr", "0")))}
                       for rid, r in raw.items() if str(r.get("commodity", "")).startswith("mf")}
    return _RATES[key]


# ---------------------------------------------------------------------------------------------------------------------
# the grid (Track 2.1, 2026-12-10): units x starting shares, certified deltas, CP-SAT pulls, break-even and scenarios
# ---------------------------------------------------------------------------------------------------------------------

GRID_DU = (10, 20, 40, 75, 150, 300)
GRID_SHARE_PCT = (18, 20, 22, 24)
SCEN_MEAN_GAP_CENTS = (5000, 15000, 30000)   # SCENARIO: mean monthly gap above the ceiling, $50 / $150 / $300
SCEN_TENANCY_YEARS = 6                        # SCENARIO: remaining tenancy of a stabilized tenant
SCEN_INSTALL_MONTHS = (6, 12)                 # SCENARIO: application-to-completion; the incentive lands month +1
SCEN_MMBTU_PER_DU = Decimal("2")              # SCENARIO: savings per DU per paid measure for measure_scenario


def run_grid(handoff: Path | str = V03, du_list=GRID_DU, shares=GRID_SHARE_PCT, table: str = DEFAULT_TABLE) -> dict:
    """Every (du, share) cell: certified delta (3 states x 3 modes), k, CP-SAT pulls on the SCENARIO roll at each mean
    gap (unregulated-only roll and every-2nd-stabilized roll), break-even gaps, arb multiple, cash lag. Also one
    measure_scenario per du at the lowest share (the general delta when MFEEP earns priced dollars)."""
    menu = Menu(Path(handoff))
    lim = load_limits(table)
    cand, cells, meas, fails = {}, [], {}, []
    for du in du_list:
        cand[du] = search(menu, grid_building(du))
        for sp in shares:
            n0 = start_count(du, sp)
            if n0 >= needed_units(du):
                cells.append({"du": du, "share_pct": sp, "n0": n0, "note": "already at or above 25%"})
                continue
            cc = certify_cell(menu, du, n0, sp, cand[du], handoff)
            if not cc.ok:
                fails.append({"du": du, "share_pct": sp, "mismatches": cc.mismatches,
                              "intake": [f["code"] for f in cc.intake_errors]})
            d = cc.delta["floor"]
            row = {"du": du, "share_pct": sp, "n0": n0, "needed": cc.needed, "k": cc.k,
                   "share_before": share_str(n0, du), "share_after": share_str(cc.needed, du),
                   "bundle": cc.candidate.measures, "certified": cc.ok,
                   "delta": {m: str(v) for m, v in cc.delta.items()},
                   "at_line_total": {m: str(cc.certs["at_line"].totals[m]) for m in MODES},
                   "below_total": {m: str(cc.certs["below_mfeep"].totals[m]) for m in MODES},
                   "one_turnover_total": {m: str(cc.certs["one_turnover"].totals[m]) for m in MODES},
                   "drops_to_fall_below_at_line": drops_to_fall_below(cc.needed, du),
                   "break_even_gap_month_unregulated": str(break_even_gap(d, cc.k).quantize(Decimal("0.01"))),
                   "break_even_gap_month_stabilized_T": str(break_even_gap(d, cc.k, SCEN_TENANCY_YEARS).quantize(Decimal("0.01"))),
                   "scenarios": []}
            for g in SCEN_MEAN_GAP_CENTS:
                for stab_every, label in ((0, "unregulated"), (2, "every 2nd non-qualifying unit stabilized")):
                    roll = scenario_roll(du, n0, g, lim, stab_every)
                    assert count_qualifying(roll, lim) == n0
                    p = plan_pulls(roll, lim, SCEN_TENANCY_YEARS)
                    after = apply_pulls(roll, lim, p)
                    assert count_qualifying(after, lim) == cc.needed and p.concession_cents == p.greedy_cents
                    conc = Decimal(p.concession_cents) / 100
                    sc = {"mean_gap_usd_month": g // 100, "roll": label, "k": p.k, "cp_sat": p.status,
                          "pulled_stabilized": p.stabilized_pulled, "concession_usd": str(conc),
                          "monthly_reduction_usd": str(Decimal(p.monthly_cents) / 100),
                          "arb_multiple_floor": (str((d / conc).quantize(Decimal("0.1"))) if conc else "inf"),
                          "net_floor_usd": str(d - conc)}
                    for im in SCEN_INSTALL_MONTHS:
                        lag = cash_lag_months(im)
                        paid = sum(Decimal(gc) for gc in p.gaps_cents) / 100 * min(lag, 12)  # unregulated months run
                        sc[f"cash_lag_months_install_{im}"] = lag
                    row["scenarios"].append(sc)
            cells.append(row)
        try:
            ms = measure_scenario(menu, du, start_count(du, shares[0]), SCEN_MMBTU_PER_DU, cand[du], handoff)
            meas[du] = {"n0": ms["n0"], "paid_measures": ms["paid_measures"], "delta": {m: str(v) for m, v in ms["delta"].items()},
                        "totals": {k: {m: str(v) for m, v in c.totals.items()} for k, c in ms["certs"].items()},
                        "certified": not ms["mismatches"] and not ms["intake_errors"], "mismatches": ms["mismatches"]}
        except Exception as exc:  # reported, never hidden
            meas[du] = {"error": f"{type(exc).__name__}: {exc}"[:300]}
    return {"handoff": str(handoff), "limit_table": table, "grid": cells, "measure_scenario": meas, "failures": fails,
            "scenario_inputs": {"mean_gap_cents": SCEN_MEAN_GAP_CENTS, "tenancy_years": SCEN_TENANCY_YEARS,
                                "install_months": SCEN_INSTALL_MONTHS, "mmbtu_per_du_per_paid_measure": str(SCEN_MMBTU_PER_DU),
                                "roll": "scenario_roll(): deterministic, n0 qualifying units with $25-$100 headroom, gaps 0.1x-1.9x mean"}}


if __name__ == "__main__":
    import argparse
    import time
    ap = argparse.ArgumentParser(prog="stackcheck.arb_rent")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "audit" / "arb" / "rent_grid.json"))
    a = ap.parse_args()
    t0 = time.time()
    res = run_grid()
    res["seconds"] = round(time.time() - t0, 1)
    Path(a.out).write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    print(f"{len(res['grid'])} cells, {len(res['failures'])} certification failures, {res['seconds']} s -> {a.out}")
