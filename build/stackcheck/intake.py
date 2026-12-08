"""Intake checks on a BuildingState before it is solved (gate D14, 2026-12-08).

The solver evaluates the rules as written on whatever it is given. Some inputs are inconsistent in a way no rule can
see, because two leaves that describe one fact are read by different rules. These checks name them, so the dossier
can refuse to present a number whose bound depends on the inputs agreeing. They never change a rule outcome.

D14: CE-PAY-001 is capped by measure costs and CE-NWS-001 by total project cost. "CE-PAY-001 + CE-NWS-001 <= total
project cost" (T2-NWS, T8-1) holds only when the measure costs fit inside the total project cost; the theorem suite
states that as a named antecedent, and this check is where the antecedent is enforced.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation


def _dec(x):
    if x is None or isinstance(x, bool):
        return None
    try:
        return Decimal(str(x))
    except InvalidOperation:
        return None


def check(building_state: dict) -> list[dict]:
    """Findings, each {"code", "severity", "message", "paths"}. Empty when nothing is inconsistent."""
    out = []
    pr = ((building_state.get("private") or {}).get("project") or {})
    tpc = _dec(pr.get("total_project_cost_usd"))
    ms = pr.get("measures") or []
    costs = [(i, _dec(m.get("cost_usd"))) for i, m in enumerate(ms) if isinstance(m, dict)]
    known = [(i, c) for i, c in costs if c is not None]
    if tpc is not None and known:
        s = sum((c for _, c in known), Decimal(0))
        if s > tpc:
            out.append({
                "code": "MEASURE_COST_EXCEEDS_PROJECT_COST", "severity": "error",
                "message": (f"Known measure costs sum to {s} but total project cost is {tpc}. The project cost must "
                            "include every measure; ConEd's C&I incentive and NWS bonus are capped by different "
                            "ones of these two figures, so their combined bound does not hold until they agree."),
                "paths": ["private.project.total_project_cost_usd"]
                         + [f"private.project.measures[{i}].cost_usd" for i, _ in known],
            })
    return out
