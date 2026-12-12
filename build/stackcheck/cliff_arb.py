"""Cliff arbitrage on frozen handoff/v0.3, under the S3 certification contract.

Nothing here emits a dollar that solve.py (three modes) and intake.py have not produced for a concrete BuildingState.
An optimizer (CP-SAT, HiGHS, Z3) may propose; `certify_state` disposes. A proposal whose predicted dollars differ from
solve.py's by more than $0.01 is a failure that is reported, never patched.

Submodules (each certifies through `certify_state`):
    arb_rent   rent-roll threshold (MF-ELIG-002): fewest real lease reductions that cross 25%, and what they buy
    arb_split  multi-year scope phasing across per-account-per-year caps (HiGHS MILP), LL97 penalties by year
    arb_cash   project balances through 2032: modeled incentives + three years of avoided LL97 penalties >= outlay

Scenario inputs (rents, savings, emissions, costs) are never program figures: every function that takes one says so,
and every report labels it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from .intake import check as intake_check
from .solve import Solver

D0 = Decimal(0)
TOL = Decimal("0.01")
MODES = (("floor", "floor"), ("planning", "conservative"), ("upside", "upside"))
V03 = Path(__file__).resolve().parents[2] / "handoff" / "v0.3"


@dataclass
class StateCert:
    totals: dict                      # mode -> Decimal (STK-TOT totals from solve.py)
    payouts: dict                     # mode -> {rule_id: Decimal}, TRUE rules only (what the mode actually pays)
    status: dict                      # mode -> {rule_id: "TRUE"|"FALSE"|"UNKNOWN"}
    intake: list                      # intake.py findings
    mismatches: list = field(default_factory=list)

    @property
    def intake_errors(self):
        return [f for f in self.intake if f.get("severity") == "error"]

    @property
    def ok(self):
        """Certified: every predicted figure matched solve.py within $0.01 and intake raised no error."""
        return not self.mismatches and not self.intake_errors


_SOLVERS: dict = {}


def solver(handoff: Path | str = V03) -> Solver:
    key = str(Path(handoff).resolve())
    if key not in _SOLVERS:
        _SOLVERS[key] = Solver(Path(handoff))
    return _SOLVERS[key]


def certify_state(state: dict, predicted: dict | None = None, handoff: Path | str = V03, tol: Decimal = TOL) -> StateCert:
    """Run one concrete state through solve.py (all three modes) and intake.py.

    predicted: optional {mode: {"total": Decimal, rule_id: Decimal, ...}} from an optimizer; every key given is
    compared to solve.py and any gap > tol is recorded in .mismatches (mode in floor / planning / upside).
    """
    res = solver(handoff).solve(state)
    runs = {"floor": res["floor"], "planning": res, "upside": res["upside"]}
    payouts, status = {}, {}
    for mode, run in runs.items():
        status[mode] = dict(run["rules"])
        payouts[mode] = {r: Decimal(str(v)) for r, v in run["payouts"].items() if run["rules"].get(r) == "TRUE"}
    totals = {m: Decimal(str(res["totals"][k])) for m, k in MODES}
    cert = StateCert(totals, payouts, status, intake_check(state))
    for mode, want in (predicted or {}).items():
        for key, val in want.items():
            got = totals[mode] if key == "total" else payouts[mode].get(key, D0)
            if abs(Decimal(str(got)) - Decimal(str(val))) > tol:
                cert.mismatches.append(f"{mode} {key}: predicted {val} vs solve {got} (status {status[mode].get(key)})")
    return cert


def money(x) -> str:
    x = Decimal(str(x))
    return f"${x:,.0f}" if x == x.to_integral_value() else f"${x:,.2f}"
