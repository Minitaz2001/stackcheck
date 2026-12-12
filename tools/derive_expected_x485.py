"""x485-v0.3 oracle: the v0.3 oracle (unchanged) plus RPTL 485-x (ANNY-*) and its fusion notes (STK-ANNY*).

Transcribed from the SOURCE text (RPTL 485-x as added by L.2024 ch.56 pt UU; ZR 23-22 / 27-111; LL97 28-320.3(8)(i)
and the DOB Article 320 guide p12; ConEd MF manual pp9-12), not from rules/rptl_485x.yaml or rules/stacking_x485.yaml.
Constants are typed here by hand. Same author as the rules and the same session, so this is a second transcription,
not an independent reading. The readings it shares with the rules are the ambiguity log's A-X485-* entries.

Every ANNY rule is opt-in: it reads is_true(private.residential.x485_project) first, so a state without a 485-x
project gets every ANNY rule FALSE and the v0.3 expectations unchanged.
"""
from datetime import date, timedelta
from decimal import Decimal as D

import derive_expected_v03 as v03
from derive_expected_v03 import jsonable  # noqa: F401  (gates call oracle.jsonable)

R = "private.residential."
E = "private.events."
COMMENCE_AFTER, COMMENCE_BY, COMPLETE_BY = date(2022, 6, 15), date(2034, 6, 15), date(2038, 6, 15)   # 485-x 1(r)
B_SHARE, A_SHARE, WAMI_80, WAMI_60, BANDS, TOP = D("0.20"), D("0.25"), D("0.80"), D("0.60"), D(3), D("1.00")  # 1(a)(b)
WAGE = {"base": D("40"), "A": D("72.45"), "B": D("63")}   # 3(a)(b)(c), +2.5% each July 1 from 2025
ESC = D("1.025")


# ------------------------------------------------------------------ Kleene helpers (None = UNKNOWN)

def cmp(a, op, b):
    if a is None or b is None:
        return None
    return {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b, "==": a == b}[op]


def neg(x):
    return None if x is None else (not x)


def is_true(x):
    return x is True


def is_false(x):
    return x is False


def ar(f, *xs):
    if any(x is None for x in xs):
        return None
    try:
        return f(*xs)
    except ZeroDivisionError:
        return None


class Rd:
    """reads the state; records every UNKNOWN leaf read and every PENDING rule whose fires it reads"""

    def __init__(self, bs, st):
        self.bs, self.st, self.paths, self.refs = bs, st, [], []

    def leaf(self, path):
        cur = self.bs
        for s in path.split("."):
            cur = cur.get(s) if isinstance(cur, dict) else None
            if cur is None:
                break
        if cur is None:
            self.paths.append(path)
        return cur

    def num(self, path):
        x = self.leaf(path)
        return None if x is None else D(str(x))

    def day(self, path):
        x = self.leaf(path)
        return None if x is None else date.fromisoformat(x)

    def fires(self, rid):
        s = self.st[rid]
        if s is None:
            self.refs.append(rid)
        return s


def chain(*thunks):
    """AND of preconditions, left to right; stops at the first FALSE"""
    out = True
    for t in thunks:
        v = t()
        if v is False:
            return False
        if v is None:
            out = None
    return out


def kand(a, b_thunk):
    if a is False:
        return False
    b = b_thunk()
    if b is False:
        return False
    return None if (a is None or b is None) else True


def iff(c, a_thunk, b_thunk):
    if c is None:
        return None
    return a_thunk() if c else b_thunk()


def wage(base, as_of):
    """base x 1.025^k, k = July 1 escalations (2025..2038) on or before as_of; exact, then rounded half-even to $0.000001"""
    import decimal
    from fractions import Fraction
    k = sum(1 for y in range(2025, 2039) if date(y, 7, 1) <= as_of)
    f = Fraction(str(base)) * Fraction(41, 40) ** k
    return (D(f.numerator) / D(f.denominator)).quantize(D("0.000001"), rounding=decimal.ROUND_HALF_EVEN).normalize()


# ------------------------------------------------------------------ the rules

ORDER = ["ANNY-WIN-001", "ANNY-WIN-002", "ANNY-APP-001", "ANNY-CLS-001", "ANNY-AFF-001", "ANNY-ELIG-001",
         "ANNY-WAGE-001", "ANNY-BSW-001", "ANNY-FEE-001", "ANNY-CLIFF-001", "ANNY-ZON-001",
         "STK-ANNYICAP-001", "STK-ANNYCONED-001", "STK-ANNYAMEEP-001", "STK-ANNYLL97-001", "STK-ANNYUAP-001"]
APP_EDGE = "ANNY-APP-001:x485_completion<=x485_application_filed:RISK"


def run(bs, floor=False):
    """-> (status, outputs, missing_by_rule, edges) for one mode"""
    as_of = date.fromisoformat(bs["as_of"])
    st, outs, reads, refs, edges = {}, {}, {}, {}, {}

    def proj(r):
        return is_true(r.leaf(R + "x485_project"))

    def done(rid, r, status):
        st[rid], reads[rid], refs[rid] = status, list(r.paths), list(r.refs)

    # WIN-001: commencement after 2022-06-15 and on or before 2034-06-15 (action window)
    r = Rd(bs, st)
    c = r.day(E + "x485_commencement")
    if floor:
        in_time = cmp(c, "<=", COMMENCE_BY)
        after = cmp(c, ">", COMMENCE_AFTER)
    else:
        in_time = cmp(c, "<=", COMMENCE_BY)
        if in_time is None:
            in_time = True if as_of <= COMMENCE_BY else None
        after = not is_true(cmp(c, "<=", COMMENCE_AFTER))
    done("ANNY-WIN-001", r, chain(lambda: proj(r), lambda: after, lambda: in_time))

    # WIN-002: first residential CO on or before 2038-06-15 (outcome deadline)
    r = Rd(bs, st)
    comp = r.day(E + "x485_completion")
    ok = kand(cmp(comp, "<=", COMPLETE_BY), lambda: not is_true(cmp(r.day(E + "x485_commencement"), ">", COMPLETE_BY)))
    done("ANNY-WIN-002", r, chain(lambda: proj(r), lambda: ok))

    # APP-001: application not later than one year (365 days; A-X485-YEAR) after completion (action window)
    r = Rd(bs, st)
    comp = r.day(E + "x485_completion")
    deadline = None if comp is None else comp + timedelta(days=365)
    app = r.day(E + "x485_application_filed")
    filed = cmp(app, "<=", deadline)
    if not floor and filed is None:
        filed = iff(cmp(as_of, "<=", deadline), lambda: True, lambda: None)
    done("ANNY-APP-001", r, chain(lambda: proj(r), lambda: filed))
    if st["ANNY-APP-001"] is False:
        edges[APP_EDGE] = "DEAD"
    elif comp is None or app is None:
        edges[APP_EDGE] = "OPEN"
    else:
        edges[APP_EDGE] = "SATISFIED" if comp <= app else "VIOLATED"

    # CLS-001: class (1(ee) modest 6-99, 1(bb) large 100+, 1(ss) very large 150+ in Zone A/B; both at 150+ A/B)
    r = Rd(bs, st)
    u = r.num(R + "dwelling_units")
    done("ANNY-CLS-001", r, chain(lambda: proj(r), lambda: cmp(r.leaf(R + "all_rental"), "==", True), lambda: cmp(u, ">", D(5))))
    ro = Rd(bs, st)
    zone = ro.leaf(R + "zone_485x")
    zab = None if zone is None else zone in ("A", "B")
    outs["ANNY-CLS-001.class"] = iff(cmp(ro.leaf(R + "elects_option_c"), "==", True), lambda: "small_option_c_not_encoded",
                                     lambda: iff(kand(cmp(u, ">=", D(150)), lambda: zab), lambda: "large_and_very_large",
                                                 lambda: iff(cmp(u, ">=", D(100)), lambda: "large", lambda: "modest")))
    outs["ANNY-CLS-001.units_over_99"] = ar(lambda x: max(x - 99, D(0)), u)

    # AFF-001: affordability option for the class; UAP units count once in planning (A-X485-UAP-DOUBLE),
    # very-large terms govern a 150+ A/B site in planning (A-X485-S1)
    r = Rd(bs, st)
    u = r.num(R + "dwelling_units")
    aff, uap = r.num(R + "affordable_units"), r.num(R + "uap_units")
    a = ar(lambda x, y: x - y, aff, uap)
    vl = kand(cmp(u, ">=", D(150)), lambda: (lambda z: None if z is None else z in ("A", "B"))(r.leaf(R + "zone_485x")))
    min_share = iff(cmp(u, ">=", D(100)), lambda: A_SHARE, lambda: B_SHARE)
    max_wami = iff(vl, lambda: WAMI_60, lambda: WAMI_80)
    st_aff = chain(lambda: proj(r), lambda: cmp(r.leaf(R + "all_rental"), "==", True),
                   lambda: cmp(r.leaf(R + "elects_option_c"), "==", False), lambda: cmp(u, ">", D(5)),
                   lambda: cmp(a, ">=", ar(lambda m, x: m * x, min_share, u)),
                   lambda: cmp(r.num(R + "weighted_ami"), "<=", max_wami),
                   lambda: cmp(r.num(R + "income_bands"), "<=", BANDS),
                   lambda: cmp(r.num(R + "max_income_band"), "<=", TOP))
    done("ANNY-AFF-001", r, st_aff)
    outs["ANNY-AFF-001.required_share"] = min_share
    outs["ANNY-AFF-001.required_max_wami"] = max_wami
    outs["ANNY-AFF-001.share_485x_only"] = ar(lambda x, y: x / y, a, u)
    outs["ANNY-AFF-001.share_all_affordable"] = ar(lambda x, y: x / y, aff, u)

    # ELIG-001
    r = Rd(bs, st)
    done("ANNY-ELIG-001", r, chain(lambda: proj(r), *[(lambda rid: (lambda: cmp(r.fires(rid), "==", True)))(x)
                                                     for x in ("ANNY-WIN-001", "ANNY-WIN-002", "ANNY-APP-001", "ANNY-AFF-001")]))

    # WAGE-001: 3(a) 100+ units; 3(b)/(c) 150+ in Zone A / B
    r = Rd(bs, st)
    u = r.num(R + "dwelling_units")
    done("ANNY-WAGE-001", r, chain(lambda: proj(r), lambda: cmp(u, ">=", D(100))))
    ro = Rd(bs, st)
    outs["ANNY-WAGE-001.tier"] = iff(kand(cmp(u, ">=", D(150)), lambda: cmp(ro.leaf(R + "zone_485x"), "==", "A")), lambda: "A",
                                     lambda: iff(kand(cmp(u, ">=", D(150)), lambda: cmp(ro.leaf(R + "zone_485x"), "==", "B")),
                                                 lambda: "B", lambda: "base"))
    outs["ANNY-WAGE-001.base_floor_usd_per_hr"] = wage(WAGE["base"], as_of)
    outs["ANNY-WAGE-001.zone_a_ceiling_usd_per_hr"] = wage(WAGE["A"], as_of)
    outs["ANNY-WAGE-001.zone_b_ceiling_usd_per_hr"] = wage(WAGE["B"], as_of)

    # BSW-001: 9(d)(i) buildings under 30 units are exempt
    r = Rd(bs, st)
    done("ANNY-BSW-001", r, chain(lambda: proj(r), lambda: cmp(r.num(R + "largest_building_units"), ">=", D(30))))

    # FEE-001: 18(a) the agency 'may require' at most $3,000 (6-10 rental), $4,000 (12-99), $5,000 (100+); 11 uncovered (A-X485-FEE11)
    r = Rd(bs, st)
    u = r.num(R + "dwelling_units")
    per = iff(kand(cmp(u, ">", D(5)), lambda: cmp(u, "<", D(11))), lambda: D(3000),
              lambda: iff(kand(cmp(u, ">", D(11)), lambda: cmp(u, "<", D(100))), lambda: D(4000),
                          lambda: iff(cmp(u, ">=", D(100)), lambda: D(5000), lambda: None)))
    done("ANNY-FEE-001", r, chain(lambda: proj(r), lambda: cmp(u, ">", D(5))))
    outs["ANNY-FEE-001.max_fee_per_unit_usd"] = per
    outs["ANNY-FEE-001.max_fee_usd"] = ar(lambda p, x: p * x, per, u)

    # CLIFF-001
    r = Rd(bs, st)
    u = r.num(R + "dwelling_units")
    done("ANNY-CLIFF-001", r, chain(lambda: proj(r), lambda: cmp(r.leaf(R + "all_rental"), "==", True), lambda: cmp(u, ">=", D(100))))
    outs["ANNY-CLIFF-001.units_over_99"] = ar(lambda x: x - 99, u)
    outs["ANNY-CLIFF-001.required_share_at_99"] = B_SHARE
    outs["ANNY-CLIFF-001.required_share_here"] = A_SHARE

    # ZON-001: relevance gate on the zoned UAP capacity
    r = Rd(bs, st)
    st_zon = chain(lambda: proj(r), lambda: (lambda z: z is not None)(r.leaf(R + "zoned_units_uap")),
                   lambda: cmp(r.num(R + "zoned_units_uap"), ">=", D(100)))
    done("ANNY-ZON-001", r, st_zon)
    ro = Rd(bs, st)
    zu_o, zs_o = ro.num(R + "zoned_units_uap"), ro.num(R + "zoned_units_standard")
    outs["ANNY-ZON-001.crosses_100_via_uap"] = kand(cmp(zs_o, "<=", D(99)), lambda: cmp(zu_o, ">=", D(100)))
    outs["ANNY-ZON-001.zoned_units_lost_at_99"] = ar(lambda x: x - 99, zu_o)

    # STK-ANNYICAP-001: 485-x 11 (no other exemption) beside ICAP
    r = Rd(bs, st)
    done("STK-ANNYICAP-001", r, chain(lambda: proj(r), lambda: not is_false(r.fires("ANNY-ELIG-001"))))
    # STK-ANNYCONED-001
    r = Rd(bs, st)
    done("STK-ANNYCONED-001", r, chain(lambda: proj(r)))

    # STK-ANNYAMEEP-001: ConEd rent roll needs 25% of units at or below 80% AMI
    r = Rd(bs, st)
    u = r.num(R + "dwelling_units")
    done("STK-ANNYAMEEP-001", r, chain(lambda: proj(r), lambda: cmp(r.leaf(R + "all_rental"), "==", True)))
    ro = Rd(bs, st)
    aff = ro.num(R + "affordable_units")
    outs["STK-ANNYAMEEP-001.affordable_share"] = ar(lambda x, y: x / y, aff, u)
    outs["STK-ANNYAMEEP-001.may_clear_rent_roll"] = kand(cmp(aff, ">=", ar(lambda x: D("0.25") * x, u)),
                                                         lambda: cmp(ro.num(R + "max_income_band"), "<=", D("0.80")))

    # STK-ANNYLL97-001: >35% regulated -> Article 321; 1..<35% -> 2026; exactly 35% -> conflict (A-X485-LL97-35)
    r = Rd(bs, st)
    u, reg = r.num(R + "dwelling_units"), r.num(R + "regulated_units")
    done("STK-ANNYLL97-001", r, chain(lambda: proj(r), lambda: cmp(r.num(R + "planned_gsf"), ">", D(25000))))
    share = ar(lambda x, y: x / y, reg, u)
    outs["STK-ANNYLL97-001.regulated_share"] = share
    outs["STK-ANNYLL97-001.regulated_share_floor"] = ar(lambda x, y: x / y, Rd(bs, st).num(R + "affordable_units"), u)
    outs["STK-ANNYLL97-001.pathway"] = iff(cmp(share, ">", D("0.35")), lambda: "article_321",
                                           lambda: iff(kand(cmp(reg, ">=", D(1)), lambda: cmp(share, "<", D("0.35"))),
                                                       lambda: "article_320_from_2026",
                                                       lambda: iff(cmp(share, "==", D("0.35")), lambda: "conflict_at_35pct",
                                                                   lambda: "article_320_from_2024")))

    # STK-ANNYUAP-001
    r = Rd(bs, st)
    u = r.num(R + "dwelling_units")
    done("STK-ANNYUAP-001", r, chain(lambda: proj(r), lambda: cmp(r.num(R + "uap_units"), ">", D(0))))
    ro = Rd(bs, st)
    aff, uap = ro.num(R + "affordable_units"), ro.num(R + "uap_units")
    outs["STK-ANNYUAP-001.share_counted_once"] = ar(lambda x, y, z: (x - y) / z, aff, uap, u)
    outs["STK-ANNYUAP-001.share_counted_twice"] = ar(lambda x, y: x / y, aff, u)

    # missing inputs (rule_dsl §3a): UNKNOWN leaves a PENDING rule read, plus those of PENDING rules it references
    miss = {}
    for rid in ORDER:
        m = list(reads[rid])
        for ref in refs[rid]:
            m += miss.get(ref, [])
        miss[rid] = list(dict.fromkeys(m))
    status = {k: ("PENDING" if v is None else ("TRUE" if v else "FALSE")) for k, v in st.items()}
    return status, outs, miss, edges


def expected(bs):
    x = v03.expected(bs)
    status, outs, miss, edges = run(bs)
    fstatus, _, _, _ = run(bs, floor=True)
    x["rules"].update(status)
    x["floor_rules"].update(fstatus)
    x["outputs"].update(outs)
    x["edges"].update(edges)
    allm = set(x["missing_inputs"])
    for rid, s in status.items():
        if s == "PENDING":
            allm |= set(miss[rid])
    x["missing_inputs"] = sorted(allm)
    return x

