"""v0.3 oracle: the v0.2 oracle (unchanged) plus ConEd multifamily payouts and clocks.

Transcribed from the SOURCE pages, not from rules/coned_mf.yaml or rules/coned_rates.yaml: the rate and points tables
below were typed from the October 2026 fact sheet (pp2-6) and manual Table 4 (p16), Table 2 (p7), Table 5 (p17). It
imports nothing from the handoff. Same author as the rules, so this is a second transcription, not an independent
reading (build/MUTATION.md says the same of v0.1.1).

Readings shared with the rules (ambiguity log): A-MF-MONTHS (m months: <= 30m-2 days TRUE, > 31m FALSE, band PENDING),
A-MF-RATE-YEAR, A-MF-CAP-BASE, A-MF-PATHWAY-STACK, A-MF-HTE-PROXY, A-MF-MFEEPE-COLUMN, A-MF-AMEEPE-SCOPE.

Missing inputs follow rule_dsl.md §3a as the solver implements it: every UNKNOWN leaf a PENDING rule reads (lets in
full, preconditions up to the first FALSE, exceptions, payout and caps), left to right, lazy and/or/if, plus the
missing inputs of any PENDING rule whose output it reads (is_true() reads it too).
"""
from datetime import date
from decimal import Decimal as D

import derive_expected_v02 as v02
from derive_expected_v02 import jsonable  # noqa: F401  (gates call oracle.jsonable)

# fact sheet (effective October 2026): id -> (market rate $/unit, affordable $/unit, points AMEEP comprehensive
# [manual Table 4], points AMEEP-E [fact sheet p6], hard-to-electrify asterisk [fact sheet p4])
PAID = {
    "mf_attic_gas_none": ("5", "5", 30, 30, 0), "mf_attic_prewar_degraded": ("0", "4", 30, 30, 0),
    "mf_attic_oil_none": ("0", "5", 30, 30, 0), "mf_roof_spf": ("8", "8", 30, 30, 0), "mf_roof_rigid": ("10", "10", 30, 30, 0),
    "mf_wall_cavity": ("200", "200", 40, 40, 0), "mf_window": ("240", "240", 40, 40, 0), "mf_air_sealing": ("3", "5", 10, 10, 0),
    "mf_elevator": ("0.25", "0.35", 20, 20, 0), "mf_vfd_prescriptive": ("0.19", "0.29", 15, 0, 0),
    "mf_vfd_custom": ("0.35", "0.50", 15, 0, 0), "mf_vfd_booster": ("0.35", "0.50", 15, 0, 0), "mf_ecm": ("0.35", "0.50", 15, 15, 0),
    "mf_exhaust_fan_motor": ("0.35", "0.50", 15, 0, 0), "mf_adv_thermostat": ("0.16", "0.18", 10, 10, 0),
    "mf_custom_electric": ("0.35", "0.50", 0, 0, 0), "mf_fuel_switch_hvac": ("70", "70", 0, 0, 0),
    "mf_steam_boiler": ("4", "5", 30, 0, 1), "mf_furnace": ("0", "4", 30, 0, 1), "mf_storage_wh": ("4000", "6000", 20, 0, 1),
    "mf_instant_wh": ("3", "4", 20, 0, 1), "mf_ems_10_19": ("1500", "2000", 15, 15, 0), "mf_ems_20_40": ("3000", "3300", 15, 15, 0),
    "mf_ems_41_99": ("6000", "6700", 15, 15, 0), "mf_ems_100_249": ("9000", "10000", 15, 15, 0), "mf_ems_therm": ("3", "4", 15, 15, 0),
    "mf_pipe_lt2": ("5", "6", 10, 10, 0), "mf_pipe_ge2": ("9", "10", 10, 10, 0), "mf_custom_gas": ("3", "4", 0, 0, 0),
    "mf_secondary_steam_wx": ("40", "40", 0, 0, 0), "mf_secondary_oil_wx": ("40", "40", 0, 0, 0),
    "mf_bas_secondary_steam": ("40", "40", 15, 15, 0), "mf_bas_secondary_oil": ("40", "40", 15, 15, 0),
}
POINTS_ONLY = {  # manual Table 4 (p16); AMEEP-E points from fact sheet p6
    "mf_pts_air_handlers": (15, 0, 0), "mf_pts_chiller": (30, 0, 0), "mf_pts_ventilation_overhaul": (30, 30, 0),
    "mf_pts_cooling_tower": (20, 0, 0), "mf_pts_smart_tre": (20, 0, 0), "mf_pts_hrv_erv": (20, 0, 0), "mf_pts_bms": (15, 15, 0),
    "mf_pts_ems": (15, 15, 0), "mf_pts_hydronic_pumps": (15, 0, 0), "mf_pts_dhw_pumps": (15, 0, 0), "mf_pts_exhaust_fans": (15, 0, 0),
    "mf_pts_steam_traps": (10, 0, 0), "mf_pts_orifice_plates": (10, 0, 0), "mf_pts_boiler_burner": (10, 0, 1),
    "mf_pts_low_flow": (10, 0, 0), "mf_pts_master_venting": (10, 0, 0), "mf_pts_trv": (10, 0, 0), "mf_pts_dhw_controls": (10, 0, 0),
    "mf_pts_equipment_insulation": (10, 0, 0), "mf_pts_refrigerators": (10, 10, 0),
}
CAP_MR, CAP_AFF, CAP_MFE, CAP_E_USD = D("0.70"), D("0.85"), D("0.50"), D(1000000)  # fact sheet p2, p5
TIER = {"A": (750, 250, 200), "B": (1500, 200, 300), "C": (2000, 200, 400)}  # manual Table 5 p17
AMEEPE = {"space_heat": (12000, 14000), "dhw": (2400, 4400), "both": (14400, 18400)}  # fact sheet p6
MFEEPE = {"space_heat": 5000, "dhw": 1000}  # fact sheet p5 (2C, 6A)
MF = "private.multifamily."
EDGE = "mf_ntp_issued<=equipment_install_start:FATAL"


def rec(rid):
    """(commodity, mr, aff, pts_ameep, pts_ameepe, hte) or None for an id this table doesn't know."""
    if rid in PAID:
        mr, aff, pa, pe, h = PAID[rid]
        return ("mf", D(mr), D(aff), pa, pe, h)
    if rid in POINTS_ONLY:
        pa, pe, h = POINTS_ONLY[rid]
        return ("mf_points", D(0), D(0), pa, pe, h)
    return None


class R:
    """Reads the building state, recording every UNKNOWN leaf and every PENDING rule output read, in order."""

    def __init__(self, bs, st):
        self.bs, self.st, self.paths, self.refs = bs, st, [], []

    def g(self, path):
        cur = self.bs
        for s in path.replace("[", ".[").split("."):
            if s.startswith("["):
                i = int(s[1:-1])
                cur = cur[i] if isinstance(cur, list) and i < len(cur) else None
            else:
                cur = cur.get(s) if isinstance(cur, dict) else None
            if cur is None:
                break
        if cur is None:
            self.paths.append(path)
        return cur

    def fires(self, rid):
        s = self.st[rid]
        if s == "PENDING":
            self.refs.append(rid)
            return None
        return s == "TRUE"


def cmp(a, op, b):
    if a is None or b is None:
        return None
    if isinstance(a, str) != isinstance(b, str) or isinstance(a, bool) != isinstance(b, bool):
        return False if op == "==" else (True if op == "!=" else None)
    return {"<": lambda: a < b, "<=": lambda: a <= b, ">": lambda: a > b, ">=": lambda: a >= b,
            "==": lambda: a == b, "!=": lambda: a != b}[op]()


def kand(*ts):
    unk = False
    for t in ts:
        v = t()
        if v is False:
            return False
        if v is None:
            unk = True
    return None if unk else True


def kor(*ts):
    unk = False
    for t in ts:
        v = t()
        if v is True:
            return True
        if v is None:
            unk = True
    return None if unk else False


def iff(c, a, b):
    return None if c is None else (a() if c else b())


def num(x):
    return None if x is None else D(str(x))


def arith(f, *xs):
    return None if any(x is None for x in xs) else f(*xs)


def sum_over(r, body):
    lst = r.g(MF + "measures")
    if lst is None:
        return None
    tot, unk = D(0), False
    for i, _ in enumerate(lst):
        v = body(i)
        if v is None:
            unk = True
        else:
            tot += D(v)
    return None if unk else tot


def rate_of(r, i):
    rid = r.g(f"{MF}measures[{i}].rate_id")
    return None if rid is None else rec(rid)


def pre_chain(*ts):
    vals = []
    for t in ts:
        v = t()
        vals.append(v)
        if v is False:
            return False
    return None if None in vals else True


def finish(r, rid, out, exc, pay, caps, edge_needed, S, M, P, E, F, mode_floor):
    """exceptions, payout/caps (§3a), FATAL NTP edge, status, missing, floor status."""
    if out is not False and exc:
        ev = [t() for t in exc]
        out = False if True in ev else (None if None in ev else out)
    amount = None
    if pay is not None and out is not False:
        pv = pay()
        vals = [None if pv is None else max(D(0), pv)] + [c() for c in caps]  # payout_formula is max(0, ...)
        if None in vals:
            out = None
        elif out is True:
            amount = min(vals)
    floor_out = out
    if edge_needed:
        key = f"{rid}:{EDGE}"
        if out is False:
            E[key] = "DEAD"
        else:
            ev = r.bs["private"].get("events") or {}
            a, b = ev.get("mf_ntp_issued"), ev.get("equipment_install_start")
            if a is None or b is None:
                E[key] = "OPEN"
                if out is True:
                    floor_out = None  # strict floor: an open FATAL edge holds the rule
            elif date.fromisoformat(a) <= date.fromisoformat(b):
                E[key] = "SATISFIED"
            else:
                E[key] = "VIOLATED"
                out = floor_out = False
    st = "TRUE" if out is True else "FALSE" if out is False else "PENDING"
    S[rid] = st
    if st == "TRUE" and pay is not None:
        P[rid] = amount
    m = list(r.paths)
    for ref in r.refs:
        m += M.get(ref, [])
    M[rid] = m if st == "PENDING" else []
    F[rid] = "TRUE" if floor_out is True else "FALSE" if floor_out is False else "PENDING"
    return st


def mf3(bs, base_rules, base_miss, floor=False, fl_status=None):
    """Statuses, payouts, edges, missing and floor statuses of the v0.3 multifamily rules. In floor mode, rule
    references read fl_status (the floor statuses) instead of the conservative ones."""
    S = {k: v for k, v in base_rules.items() if k.startswith("MF-")}
    M = {k: list(v) for k, v in base_miss.items()}
    P, E, F = {}, {}, {}
    look = dict(S)
    if floor and fl_status:
        look.update(fl_status)
    asof = date.fromisoformat(bs["as_of"])
    if asof < date(2026, 1, 1):
        for rid in ("MF-TIME-001", "MF-CLK-001", "MF-CLK-002", "MF-CLK-003", "MF-PAYE-001", "MF-PAYP-001", "MF-PAYC-001", "MF-PAYM-001"):
            S[rid] = F[rid] = "FALSE"
            M[rid] = []
            if rid in PAY_RULES:
                E[f"{rid}:{EDGE}"] = "DEAD"
        return S, M, P, E, F

    def dd(x):
        return None if x is None else date.fromisoformat(x)

    # MF-TIME-001 (fact sheet p6): Install Complete by 2026-10-30
    r = R(bs, look)
    o = cmp(dd(r.g("private.events.equipment_install_complete")), "<=", date(2026, 10, 30))
    finish(r, "MF-TIME-001", o, [], None, [], False, S, M, P, E, F, floor); look["MF-TIME-001"] = S["MF-TIME-001"]

    def clock(rid, approach_leaf, m_pres, m_cust):
        r = R(bs, look)
        a, b = dd(r.g("private.events.mf_ntp_issued")), dd(r.g("private.events.equipment_install_complete"))
        d = None if a is None or b is None else D((b - a).days)
        months = iff(cmp(r.g(MF + approach_leaf), "==", "prescriptive"), lambda: D(m_pres), lambda: D(m_cust))
        lo = arith(lambda m: 30 * m - 2, months)
        hi = arith(lambda m: 31 * m, months)
        o = iff(cmp(d, "<=", lo), lambda: True, lambda: iff(cmp(d, ">", hi), lambda: False, lambda: None))
        finish(r, rid, o, [], None, [], False, S, M, P, E, F, floor); look[rid] = S[rid]

    clock("MF-CLK-001", "ee_approach", 3, 6)  # manual Table 2: EE 3 / 6 months
    # MF-CLK-002 (manual p7-8): AMEEP comprehensive 24 months (718 days sure), longer only with a plan, never past 2030
    r = R(bs, look)
    a, b = dd(r.g("private.events.mf_ntp_issued")), dd(r.g("private.events.equipment_install_complete"))
    d = None if a is None or b is None else D((b - a).days)
    o = iff(cmp(dd(r.g("private.events.equipment_install_complete")), ">", date(2030, 12, 31)), lambda: False,
            lambda: iff(cmp(d, "<=", D(718)), lambda: True, lambda: None))
    finish(r, "MF-CLK-002", o, [], None, [], False, S, M, P, E, F, floor); look["MF-CLK-002"] = S["MF-CLK-002"]
    clock("MF-CLK-003", "be_approach", 12, 24)  # manual Table 2: electrification 12 / 24 months

    def is_true(x):
        return x is True

    # MF-PAYE-001 (fact sheet p5-6; manual 5.3.4): AMEEP-E per dwelling unit
    r = R(bs, look)
    comp = kand(lambda: cmp(r.g(MF + "ameepe_pathway"), "==", "comprehensive"),
                lambda: cmp(sum_over(r, lambda i: (lambda x: None if x is None else x[4])(rate_of(r, i))), ">=", D(50)),
                lambda: cmp(r.g(MF + "fossil_measures_included"), "==", False))
    o = pre_chain(lambda: cmp(r.fires("MF-ELIG-003"), "==", True),
                  lambda: (lambda s: None if s is None else s in ("space_heat", "dhw", "both"))(r.g(MF + "electrification_scope")),
                  lambda: kor(lambda: cmp(r.g(MF + "attic_insulation_present"), "==", True),
                              lambda: cmp(r.g(MF + "attic_insulation_installed"), "==", True)),
                  lambda: cmp(r.fires("MF-CLK-003"), "==", True),
                  lambda: iff(cmp(r.g(MF + "ameepe_pathway"), "==", "comprehensive"), lambda: True,
                              lambda: iff(is_true(r.fires("MF-TIME-001")), lambda: True, lambda: None)))

    def pay_e():
        du = num(r.g(MF + "dwelling_units_in_project"))
        per = iff(cmp(r.g(MF + "electrification_scope"), "==", "both"),
                  lambda: iff(comp, lambda: D(AMEEPE["both"][1]), lambda: D(AMEEPE["both"][0])),
                  lambda: iff(cmp(r.g(MF + "electrification_scope"), "==", "space_heat"),
                              lambda: iff(comp, lambda: D(AMEEPE["space_heat"][1]), lambda: D(AMEEPE["space_heat"][0])),
                              lambda: iff(comp, lambda: D(AMEEPE["dhw"][1]), lambda: D(AMEEPE["dhw"][0]))))
        left = arith(lambda a, b: a * b, du, per)
        right = iff(comp, lambda: D(0), lambda: iff(cmp(r.g(MF + "attic_insulation_installed"), "==", True),
                                                   lambda: arith(lambda s: 5 * s, num(r.g(MF + "attic_insulation_sqft"))),
                                                   lambda: D(0)))
        return arith(lambda a, b: a + b, left, right)

    finish(r, "MF-PAYE-001", o,
           [lambda: cmp(r.g(MF + "common_area_only"), "==", True), lambda: cmp(r.g(MF + "received_redi_or_ira_funding"), "==", True)],
           pay_e, [lambda: arith(lambda c: CAP_AFF * c, num(r.g("private.project.total_project_cost_usd"))), lambda: CAP_E_USD],
           True, S, M, P, E, F, floor)
    look["MF-PAYE-001"] = F["MF-PAYE-001"] if floor else S["MF-PAYE-001"]

    def no_ameepe_comp(r):
        return kand(lambda: cmp(r.fires("MF-PAYE-001"), "==", True), lambda: cmp(r.g(MF + "ameepe_pathway"), "==", "comprehensive"))

    # MF-PAYP-001 (fact sheet pp2-4): non-comprehensive measures
    r = R(bs, look)

    def body_n(i):
        x = rate_of(r, i)
        return None if x is None else (1 if x[0] == "mf" else 0)

    def body_raw(i):
        x = rate_of(r, i)
        if x is None:
            return None
        if x[0] != "mf":
            return 0
        rt = iff(cmp(r.g(MF + "applying_program"), "==", "AMEEP"), lambda: x[2], lambda: x[1])
        q = num(r.g(f"{MF}measures[{i}].quantity"))
        return arith(lambda a, b: a * b, rt, q)

    def body_cost(i):
        x = rate_of(r, i)
        if x is None:
            return None
        return num(r.g(f"{MF}measures[{i}].cost_usd")) if x[0] == "mf" else 0

    n_paid = sum_over(r, body_n)
    raw = sum_over(r, body_raw)
    cost = sum_over(r, body_cost)
    o = pre_chain(lambda: cmp(r.fires("MF-ELIG-001"), "==", True),
                  lambda: cmp(n_paid, ">", D(0)),
                  lambda: kor(lambda: cmp(r.g(MF + "applying_program"), "==", "MFEEP"),
                              lambda: kand(lambda: cmp(r.fires("MF-ELIG-002"), "==", True),
                                           lambda: cmp(r.g(MF + "ameep_pathway"), "==", "non_comprehensive"))),
                  lambda: cmp(r.fires("MF-CLK-001"), "==", True),
                  lambda: iff(is_true(r.fires("MF-TIME-001")), lambda: True, lambda: None))
    finish(r, "MF-PAYP-001", o, [lambda: no_ameepe_comp(r)], lambda: raw,
           [lambda: arith(lambda s, c: s * c, iff(cmp(r.g(MF + "applying_program"), "==", "AMEEP"), lambda: CAP_AFF, lambda: CAP_MR), cost)],
           True, S, M, P, E, F, floor)

    # MF-PAYC-001 (manual 5.2.2, Tables 4-5): comprehensive points tiers
    r = R(bs, look)
    du = num(r.g(MF + "dwelling_units_in_project"))

    def body_pts(i):
        x = rate_of(r, i)
        if x is None:
            return None
        if x[5] == 1:
            hte = kand(lambda: cmp(num(r.g("public.pluto.year_built")), "<", D(1979)),
                       lambda: cmp(r.g(MF + "steam_distribution"), "==", True),
                       lambda: kor(lambda: cmp(num(r.g(MF + "dwelling_units_in_project")), ">=", D(25)),
                                   lambda: cmp(num(r.g("public.pluto.res_area")), ">=", D(25000))))
            return iff(hte, lambda: x[3], lambda: 0)
        return x[3]

    pts = sum_over(r, body_pts)
    o = pre_chain(lambda: cmp(r.fires("MF-ELIG-002"), "==", True),
                  lambda: cmp(r.g(MF + "ameep_pathway"), "==", "comprehensive"),
                  lambda: cmp(pts, ">=", D(80)),
                  lambda: iff(cmp(du, ">", D(500)), lambda: None, lambda: True),
                  lambda: cmp(r.fires("MF-CLK-002"), "==", True))

    def pay_c():
        def per(t):
            base, coned, small = TIER[t]
            return iff(cmp(du, "<=", D(25)), lambda: D(base + coned + small), lambda: D(base + coned))
        p = iff(cmp(pts, ">=", D(130)), lambda: per("C"), lambda: iff(cmp(pts, ">=", D(100)), lambda: per("B"), lambda: per("A")))
        return arith(lambda a, b: a * b, du, p)

    finish(r, "MF-PAYC-001", o, [lambda: no_ameepe_comp(r)], pay_c,
           [lambda: arith(lambda c: CAP_AFF * c, num(r.g("private.project.total_project_cost_usd")))],
           True, S, M, P, E, F, floor)

    # MF-PAYM-001 (fact sheet p5; manual 5.3.3): MFEEP-E prescriptive, 5-100 units
    r = R(bs, look)
    du = num(r.g(MF + "dwelling_units_in_project"))
    o = pre_chain(lambda: cmp(r.fires("MF-ELIG-001"), "==", True),
                  lambda: cmp(r.fires("MF-ELIG-003"), "==", False),
                  lambda: cmp(r.g(MF + "be_approach"), "==", "prescriptive"),
                  lambda: kand(lambda: cmp(du, ">=", D(5)), lambda: cmp(du, "<=", D(100))),
                  lambda: (lambda s: None if s is None else s in ("space_heat", "dhw", "both"))(r.g(MF + "electrification_scope")),
                  lambda: cmp(r.fires("MF-CLK-003"), "==", True),
                  lambda: iff(is_true(r.fires("MF-TIME-001")), lambda: True, lambda: None))

    def pay_m():
        p = iff(cmp(r.g(MF + "electrification_scope"), "==", "both"), lambda: D(MFEEPE["space_heat"] + MFEEPE["dhw"]),
                lambda: iff(cmp(r.g(MF + "electrification_scope"), "==", "space_heat"), lambda: D(MFEEPE["space_heat"]),
                            lambda: D(MFEEPE["dhw"])))
        return arith(lambda a, b: a * b, du, p)

    finish(r, "MF-PAYM-001", o, [], pay_m,
           [lambda: arith(lambda c: CAP_MFE * c, num(r.g("private.project.total_project_cost_usd"))), lambda: CAP_E_USD],
           True, S, M, P, E, F, floor)
    return S, M, P, E, F


def trap_outputs(bs):
    """MF-TRAP-001 outputs (pure): the same measures at AMEEP vs MFEEP rates and caps."""
    lst = ((bs.get("private") or {}).get("multifamily") or {}).get("measures")
    if lst is None:
        return None, None, None
    aff = mr = cost = D(0)
    for m in lst:
        x = rec(m.get("rate_id")) if m.get("rate_id") is not None else None
        if x is None:
            return None, None, None
        if x[0] != "mf":
            continue
        if m.get("quantity") is None or m.get("cost_usd") is None:
            return None, None, None
        q, c = D(str(m["quantity"])), D(str(m["cost_usd"]))
        aff, mr, cost = aff + x[2] * q, mr + x[1] * q, cost + c
    a, b = min(aff, CAP_AFF * cost), min(mr, CAP_MR * cost)
    return a, b, a - b


PAY_RULES = ("MF-PAYE-001", "MF-PAYP-001", "MF-PAYC-001", "MF-PAYM-001")


def expected(bs):
    x = v02.expected(bs)
    _, base_miss = v02.mf(bs)
    S, M, P, E, F = mf3(bs, x["rules"], base_miss)
    # floor run: payout rules held by an open FATAL edge propagate to the rules that read them
    Sf, _, Pf, _, Ff = mf3(bs, x["rules"], base_miss, floor=True, fl_status={})
    x["rules"].update(S)
    x["edges"].update(E)
    x["floor_rules"].update({k: Ff[k] for k in Ff})
    for rid, amt in P.items():
        x["payouts"][rid] = amt
    allm = set(x["missing_inputs"])
    for rid in S:
        if S[rid] == "PENDING" and rid in M and not rid.startswith(("MF-ELIG", "MF-TRAP", "MF-INFO")):
            allm |= set(M[rid])
    x["missing_inputs"] = sorted(allm)
    mf_cons = sum((P[k] for k in PAY_RULES if S.get(k) == "TRUE"), D(0))
    mf_floor = sum((Pf[k] for k in PAY_RULES if Ff.get(k) == "TRUE" and k in Pf), D(0))
    x["totals"]["conservative"] += mf_cons
    x["totals"]["upside"] += mf_cons  # no multifamily upside assumptions: upside reads the conservative values
    x["totals"]["floor"] += mf_floor
    if "STK-TOT-001" in x["payouts"]:
        x["payouts"]["STK-TOT-001"] += mf_cons
    x["outputs"]["STK-TOT-001.multifamily_usd"] = mf_cons
    a, b, f = trap_outputs(bs)
    x["outputs"]["MF-TRAP-001.ameep_usd"] = a
    x["outputs"]["MF-TRAP-001.mfeep_usd"] = b
    x["outputs"]["MF-TRAP-001.forfeited_usd"] = f
    return x
