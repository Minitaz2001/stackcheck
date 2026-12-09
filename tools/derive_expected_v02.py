"""v0.2 oracle: the v0.1 oracle (derive_expected, unchanged) plus the ConEd multifamily rules.

Same discipline as v0.1: transcribed from the SOURCE pages, not from rules/coned_mf.yaml. It imports nothing from the
handoff. Pages: MFEEP & AMEEP manual (coned.com copy, labelled V1.1) p9 building eligibility, p10 affordable-housing
definition and rent roll, p12 Table 3 (HDFC deed is an HPD proxy), p23 §5.3.4.1 AMEEP-E; fact sheet p2 caps (70% vs
85%); joint LMI plan p48 (HSTPA rent-stabilized buildings and NOAH use the rent roll).

Missing inputs follow rule_dsl.md §3a: an UNKNOWN leaf is missing only if a PENDING rule actually read it, left to
right, lazy and/or/if, plus the missing inputs of PENDING rules it references.
"""
from decimal import Decimal as D

import derive_expected as base
from derive_expected import AND, OR, CMP, dec, jsonable  # noqa: F401  (jsonable re-exported for gates)

_UNK = object()


class _R:
    def __init__(self, bs):
        self.bs, self.paths = bs, []

    def g(self, path):
        cur = self.bs
        for s in path.split("."):
            cur = cur.get(s) if isinstance(cur, dict) else None
            if cur is None:
                break
        if cur is None:
            self.paths.append(path)
        return cur


def _tri(o):
    return "TRUE" if o is True else "FALSE" if o is False else "PENDING"


def _pre(*thunks):
    """precondition list: AND, stop at the first FALSE (later ones unread)."""
    vals = []
    for t in thunks:
        v = t()
        vals.append(v)
        if v is False:
            break
    return AND(*vals)


def _lor(*thunks):
    """Kleene or, left to right, stop at TRUE."""
    seen_unknown = False
    for t in thunks:
        v = t()
        if v is True:
            return True
        if v is None:
            seen_unknown = True
    return None if seen_unknown else False


def mf(bs):
    S, miss = {}, {}
    # MF-ELIG-001 (manual p9): existing building, five or more units in each participating building; new construction out
    r = _R(bs)
    def units():  # one building on the lot: PLUTO's count is the building's; otherwise ask the owner (never override)
        nb = r.g("public.pluto.num_buildings")
        if nb is None:
            return None
        return r.g("public.pluto.units_res") if nb == 1 else r.g("private.multifamily.min_units_per_building")
    o = _pre(lambda: CMP(r.g("public.pluto.units_res"), ">=", 5),  # lot total: necessary condition
             lambda: CMP(units(), ">=", 5))
    if o is not False:
        nc = r.g("private.building.new_construction")
        if nc is True:
            o = False
        elif nc is None:
            o = None
    S["MF-ELIG-001"] = _tri(o); miss["MF-ELIG-001"] = r.paths if o is None else []

    # MF-ELIG-002 (manual p10, p12; LMI plan p48): proxy, HDFC deed, or rent roll >= 25% of units at <= 80% AMI
    r = _R(bs)
    e1 = {"TRUE": True, "FALSE": False}.get(S["MF-ELIG-001"])
    o = _pre(lambda: e1,
             lambda: _lor(lambda: CMP(r.g("private.multifamily.affordable_proxy_documented"), "==", True),
                          lambda: CMP(r.g("private.multifamily.hdfc_coop"), "==", True),
                          lambda: CMP(dec(r.g("private.multifamily.rent_roll_share_units_le_80ami")), ">=", D("0.25"))))
    S["MF-ELIG-002"] = _tri(o)
    miss["MF-ELIG-002"] = (r.paths + (miss["MF-ELIG-001"] if S["MF-ELIG-001"] == "PENDING" else [])) if o is None else []

    # MF-ELIG-003 (manual p23): regulated affordable or HDFC only (rent roll alone refused), and oil heat
    r = _R(bs)
    e2 = {"TRUE": True, "FALSE": False}.get(S["MF-ELIG-002"])
    o = _pre(lambda: e2,
             lambda: _lor(lambda: CMP(r.g("private.multifamily.affordable_proxy_documented"), "==", True),
                          lambda: CMP(r.g("private.multifamily.hdfc_coop"), "==", True)),
             lambda: CMP(r.g("private.multifamily.heating_fuel"), "==", "oil"))
    S["MF-ELIG-003"] = _tri(o)
    miss["MF-ELIG-003"] = (r.paths + (miss["MF-ELIG-002"] if S["MF-ELIG-002"] == "PENDING" else [])) if o is None else []

    # MF-TRAP-001 (fact sheet p2): AMEEP-eligible yet filed as MFEEP
    r = _R(bs)
    o = _pre(lambda: e2,
             lambda: CMP(r.g("private.multifamily.applying_program"), "==", "MFEEP"))
    S["MF-TRAP-001"] = _tri(o)
    miss["MF-TRAP-001"] = (r.paths + (miss["MF-ELIG-002"] if S["MF-ELIG-002"] == "PENDING" else [])) if o is None else []

    # MF-INFO-001 (manual p23): rent-roll-only building (affordable, but neither proxy nor HDFC)
    r = _R(bs)
    o = _pre(lambda: e2,
             lambda: CMP(r.g("private.multifamily.affordable_proxy_documented"), "==", False),
             lambda: CMP(r.g("private.multifamily.hdfc_coop"), "==", False))
    S["MF-INFO-001"] = _tri(o)
    miss["MF-INFO-001"] = (r.paths + (miss["MF-ELIG-002"] if S["MF-ELIG-002"] == "PENDING" else [])) if o is None else []
    return S, miss


def expected(bs):
    x = base.expected(bs)
    S, miss = mf(bs)
    x["rules"].update(S)
    allm = set(x["missing_inputs"])
    for rid, st in S.items():
        if st == "PENDING":
            allm |= set(miss[rid])
    x["missing_inputs"] = sorted(allm)
    return x
