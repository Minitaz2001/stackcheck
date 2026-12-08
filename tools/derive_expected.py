"""Independent oracle for golden-vector expectations.

Written from the SOURCE DOCUMENTS, not from rules/*.yaml: it imports nothing from the handoff (no gates, no parser, no
rule files), and every constant below is hand-transcribed from the cited page. If this oracle and the Building
Agent's solver disagree on a vector, one of them misreads a source: adjudicate, never "fix" the vector to match.

Three-valued logic: True / False / None (UNKNOWN). Money and tonnes are exact Decimal.
Outcome strings: TRUE / FALSE / PENDING.
"""
from datetime import date
from decimal import Decimal as D

# ---- LL97 (law 2019 §28-320.3.1.1; 1 RCNY 103-14(c)(3); Info Guide v1.4 p118) ----
COEF = {  # tCO2e per kWh (elec) or per kBtu (others)
    "2024_2029": {"elec": D("0.000288962"), "gas": D("0.00005311"), "oil2": D("0.00007421"), "oil4": D("0.00007529"), "steam": D("0.00004493")},
    "2030_2034": {"elec": D("0.000145"), "gas": D("0.00005311"), "oil2": D("0.00007421"), "oil4": D("0.00007529"), "steam": D("0.0000432")},
}
FACTOR = {  # 103-14(c)(3)(ii)/(iii) tables, transcribed from the raw page text (page in comment)
    "2024_2029": {"Office": D("0.00758"), "Multifamily Housing": D("0.00675"), "Non-Refrigerated Warehouse": D("0.00426"),
                  "Worship Facility": D("0.00574"), "Medical Office": D("0.01074"), "Retail Store": D("0.00758"),
                  "Mailing Center/Post Office": D("0.00426"), "Manufacturing/Industrial Plant": D("0.00758"),
                  "Supermarket/Grocery Store": D("0.02381"), "Performing Arts": D("0.00846"),
                  "Urgent Care/Clinic/Other Outpatient": D("0.01181")},  # pp5-6
    "2030_2034": {"Office": D("0.002690852"), "Multifamily Housing": D("0.003346640"), "Non-Refrigerated Warehouse": D("0.000883187"),
                  "Worship Facility": D("0.001230602"), "Medical Office": D("0.002912778"), "Retail Store": D("0.002104490"),
                  "Mailing Center/Post Office": D("0.001980440"), "Manufacturing/Industrial Plant": D("0.001417030"),
                  "Supermarket/Grocery Store": D("0.006755190"), "Performing Arts": D("0.002472539"),
                  "Urgent Care/Clinic/Other Outpatient": D("0.005772375")},  # pp7-8
}
PENALTY = D("268")
LATE = D("0.50")

# ---- ConEd 2026 fact sheet p2-3 / manual (rate, unit-commodity group, NWS flag) ----
RATES = {
    "envelope_electric": (D("0.85"), "elec", "custom"), "envelope_steam": (D("150"), "elec", "custom"),
    "envelope_gas": (D("25"), "gas", "none"), "envelope_oil": (D("15"), "elec", "none"),
    "bas_electric": (D("0.35"), "elec", "custom"), "bas_steam": (D("80"), "elec", "none"), "bas_gas": (D("5"), "gas", "none"),
    "hvac_fuel_switch": (D("70"), "elec", "none"), "custom_electric": (D("0.35"), "elec", "custom"),
    "custom_gas": (D("5"), "gas", "none"), "boiler_oar": (D("1"), "gas", "none"),
    "vfd_prescriptive": (D("0.19"), "elec", "none"), "vfd_custom": (D("0.35"), "elec", "none"),
    "elevator_modernization": (D("0.30"), "elec", "custom"), "air_compressor": (D("250"), "elec", "prescriptive_or_custom"),
    "elec_space_heat_full": (D("120"), "elec", "none"), "elec_space_heat_phased": (D("70"), "elec", "none"),
    "elec_dhw": (D("200"), "elec", "none"), "waste_heat_electric": (D("0.56"), "elec", "none"),
    "pipe_insul_le2in": (D("7"), "gas", "none"), "refrig_case_replace": (D("0.19"), "elec", "prescriptive"),
    "anti_sweat_control": (D("25"), "elec", "prescriptive"),
}
# ---- FlexTech PON 4192 p3 ----
FT_RATE = {"commercial": D("0.50"), "industrial": D("0.50"), "multifamily_affordable": D("0.75"), "multifamily_market_rate": D("0.50")}
FT_RATE_UPSIDE = {"multifamily_affordable": D("1.00"), "industrial": D("0.75")}


def dd(s):
    return date.fromisoformat(s) if s else None


def dec(x):
    return None if x is None else D(str(x))


def AND(*xs):
    if any(x is False for x in xs):
        return False
    return True if all(x is True for x in xs) else None


def OR(*xs):
    if any(x is True for x in xs):
        return True
    return False if all(x is False for x in xs) else None


def NOT(x):
    return None if x is None else (not x)


def CMP(a, op, b):
    if a is None or b is None:
        return None
    return {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b, "==": a == b, "!=": a != b}[op]


def IN(x, lst):
    if x is None or lst is None:
        return None
    return x in lst


def coalesce(a, b):
    return a if a is not None else b


def tri(x):
    return {True: "TRUE", False: "FALSE", None: "PENDING"}[x]


def fires(o):
    return {"TRUE": True, "FALSE": False, "PENDING": None}[o]


def in_window(as_of, start, end):
    return (start is None or as_of >= dd(start)) and (end is None or as_of <= dd(end))


def outcome(as_of, window, pre, exc=False, amount=True):
    """window=(start,end); pre/exc tri; amount: False if the formula/caps are UNKNOWN"""
    if not in_window(as_of, *window):
        return "FALSE"
    r = AND(pre, NOT(exc))
    if r is True and amount is None:
        return "PENDING"
    return tri(r)


def edge_status(live, ev, before, after, rel):
    if not live:
        return "DEAD"
    b, a = dd(ev.get(before)), dd(ev.get(after))
    if b is None or a is None:
        return "OPEN"
    ok = b < a if rel == "<" else b <= a
    return "SATISFIED" if ok else "VIOLATED"


def ll97(bs, x):
    pub, as_of = bs["public"], dd(bs["as_of"])
    cbl, pl, l84 = pub["cbl"], pub["pluto"], pub["ll84"]
    on = cbl.get("on_ll97_cbl")
    x["rules"]["LL97-COV-001"] = cov1 = outcome(as_of, ("2024-01-01", None), CMP(on, "==", True))
    gsf = coalesce(dec(cbl.get("dof_gsf")), dec(pl.get("gsf_total")))
    nb = coalesce(cbl.get("dof_building_count"), pl.get("num_buildings"))
    # §28-320.1: (i) one building > 25,000; (ii) 2+ buildings on a lot together > 50,000
    if gsf is None:
        cs = None
    elif gsf <= 25000:
        cs = False
    elif gsf > 50000:
        cs = True
    else:
        cs = True if nb == 1 else None
    x["outputs"]["LL97-COV-002.covered_statutory"] = cs
    x["rules"]["LL97-COV-003"] = "TRUE" if (on is not None and cs is not None and on != cs) else "FALSE"
    pw = cbl.get("compliance_pathways")
    a320 = OR(IN(0, pw), IN(1, pw), IN(2, pw))
    fy = None if pw is None else (2024 if 0 in pw else 2026 if 1 in pw else 2035 if 2 in pw else None)
    x["outputs"]["LL97-PATH-001.article_320"] = a320
    uses = l84.get("property_uses")
    for per, lim_id, emi_id, pen_id, maxyr, win in (("2024_2029", "LL97-LIM-001", "LL97-EMI-001", "LL97-PEN-001", 2029, ("2024-01-01", "2029-12-31")),
                                                   ("2030_2034", "LL97-LIM-002", "LL97-EMI-002", "LL97-PEN-003", 2034, ("2024-01-01", "2034-12-31"))):
        lim = None
        if uses is not None:
            parts = [dec(u["gfa_sf"]) * FACTOR[per][u["espm_type"]] if u["espm_type"] in FACTOR[per] and u.get("gfa_sf") is not None else None for u in uses]
            lim = None if any(p is None for p in parts) else sum(parts, D(0))
        en = [dec(l84.get(k)) for k in ("elec_grid_kwh", "natural_gas_kbtu", "fuel_oil_2_kbtu", "fuel_oil_4_kbtu", "district_steam_kbtu")]
        emi = None if any(e is None for e in en) else sum((e * c for e, c in zip(en, COEF[per].values())), D(0))
        x["outputs"][f"{lim_id}.limit_tco2e"] = lim
        x["outputs"][f"{emi_id}.emissions_tco2e"] = emi
        amt = None if (lim is None or emi is None) else max(D(0), emi - lim) * PENALTY
        pre = AND(fires(cov1), a320, CMP(fy, "<=", maxyr))
        o = outcome(as_of, win, pre, False, amt)
        x["rules"][pen_id] = o
        if o == "TRUE":
            x["payouts"][pen_id] = amt
    x["prov"]["LL97"] = "statute_arithmetic (103-14 factors + §28-320.3.1.1 coefficients, hand-transcribed) + cbl_oracle"


def coned(bs, x, upside=False):
    pub, pv, as_of = bs["public"], bs["private"], dd(bs["as_of"])
    if upside:  # write into a scratch copy; upside replaces CE-TIME-001.fires with true
        x = {"rules": {}, "outputs": {}, "payouts": {}, "edges": {}, "prov": {}}
    ca, b, pr, ev = pv["coned_account"], pv["building"], pv["project"], pv.get("events") or {}
    app = dd(ev.get("coned_application_submitted"))
    R = x["rules"]
    R["CE-WIN-001"] = outcome(as_of, ("2026-01-01", None), AND(CMP(coalesce(app, as_of), ">=", date(2026, 1, 1)), CMP(coalesce(app, as_of), "<=", date(2026, 12, 31))))
    comp = dd(ev.get("coned_completion_submitted"))
    R["CE-TIME-001"] = outcome(as_of, ("2026-01-01", None), CMP(coalesce(comp, as_of), "<=", date(2026, 10, 15)))
    time_ok = True if (upside or R["CE-TIME-001"] == "TRUE") else None
    R["CE-ELIG-001"] = outcome(as_of, ("2026-01-01", None), AND(IN(ca.get("account_class"), ["commercial", "industrial"]), CMP(ca.get("directly_metered"), "==", True)))
    R["CE-EXCL-001"] = outcome(as_of, ("2026-01-01", None), CMP(b.get("is_multifamily_per_coned"), "==", True))
    R["CE-ELIG-003"] = outcome(as_of, ("2026-01-01", None), CMP(dec(ca.get("rolling12_avg_peak_kw")), ">", D(100)))
    R["CE-ELIG-004"] = outcome(as_of, ("2026-01-01", None), NOT(IN(ca.get("gas_service_class"), ["SC-14", "negotiated"])))
    R["CE-ELIG-005"] = outcome(as_of, ("2026-01-01", None), CMP(b.get("new_construction"), "==", False))
    R["CE-ELIG-006"] = outcome(as_of, ("2026-01-01", None), OR(CMP(b.get("gut_renovation"), "==", True), CMP(b.get("existing_equipment_fully_operational"), "==", True)))
    L = pv["prior_incentives"].get("applied_or_received_same_project")
    R["CE-EXCL-002"] = outcome(as_of, ("2026-01-01", None), OR(IN("NYSERDA_OTHER", L), IN("CONED_OTHER", L), IN("OTHER_UTILITY", L)))
    ms = pr.get("measures")
    res = dec(pub["pluto"].get("res_area"))

    def group_sum(g):
        if ms is None:
            return None, None
        raw, cost = D(0), D(0)
        for m in ms:
            rate, grp, _ = RATES[m["rate_id"]]
            if grp != g:
                continue
            if res is None:
                return None, None
            scope = dec(m.get("scope_share")) if res > 0 else D(1)
            q, c = dec(m.get("quantity")), dec(m.get("cost_usd"))
            if scope is None or q is None or c is None:
                return None, None
            raw += min(rate * q, c) * scope
            cost += c * scope
        return raw, cost

    exc = OR(fires(R["CE-EXCL-001"]), fires(R["CE-EXCL-002"]))
    base = [fires(R[k]) for k in ("CE-WIN-001", "CE-ELIG-001", "CE-ELIG-005", "CE-ELIG-006")]
    sub = {}
    for rid, g, gate in (("CE-PAYE-001", "elec", "CE-ELIG-003"), ("CE-PAYG-001", "gas", "CE-ELIG-004")):
        raw, cost = group_sum(g)
        R[rid] = outcome(as_of, ("2026-01-01", None), AND(*base, fires(R[gate])), exc, raw)
        sub[rid] = (raw, cost)
    pre = AND(OR(fires(R["CE-PAYE-001"]), fires(R["CE-PAYG-001"])), time_ok)
    raw = sum((sub[k][0] for k in sub if R[k] == "TRUE"), D(0))
    cost = sum((sub[k][1] for k in sub if R[k] == "TRUE"), D(0))
    o = outcome(as_of, ("2026-01-01", None), pre, False, raw)
    live = o != "FALSE"
    for bef in ("coned_piol_signed", "coned_pre_inspection_complete", "coned_ntp_issued"):
        st = edge_status(live, ev, bef, "equipment_install_start", "<")
        x["edges"][f"CE-PAY-001:{bef}<equipment_install_start:FATAL"] = st
        if st == "VIOLATED":
            o = "FALSE"
    R["CE-PAY-001"] = o
    ce_pay = min(raw, D("0.5") * cost, D(1000000)) if o == "TRUE" else D(0)
    if o == "TRUE":
        x["payouts"]["CE-PAY-001"] = ce_pay
    # NWS
    nws = (pub["zones"] or {}).get("coned_jamaica_network")
    R["CE-NWS-004"] = outcome(as_of, ("2026-01-01", "2027-05-01"), CMP(coalesce(app, as_of), "<=", date(2026, 12, 31)))
    ckw = None if ms is None else (None if any(RATES[m["rate_id"]][2] == "custom" and m.get("peak_kw_saved") is None for m in ms)
                                   else sum((dec(m["peak_kw_saved"]) for m in ms if RATES[m["rate_id"]][2] == "custom"), D(0)))
    R["CE-NWS-002"] = outcome(as_of, ("2026-01-01", "2026-12-31"), CMP(ckw, ">=", D(15)))
    bonus = None
    if ms is not None:
        bonus = D(0)
        for m in ms:
            flag = RATES[m["rate_id"]][2]
            if flag == "none" or (flag == "custom" and R["CE-NWS-002"] != "TRUE"):
                continue
            kw, c = dec(m.get("peak_kw_saved")), dec(m.get("cost_usd"))
            if kw is None or c is None:
                bonus = None
                break
            bonus += min(kw * 2000, c)
    tpc = dec(pr.get("total_project_cost_usd"))
    amt = None if (bonus is None or tpc is None) else min(bonus, tpc - ce_pay)
    pre = AND(fires(R["CE-PAYE-001"]), fires(R["CE-PAY-001"]), CMP(nws, "==", True), fires(R["CE-NWS-004"]))
    o = outcome(as_of, ("2026-01-01", "2026-12-31"), pre, False, amt)
    st = edge_status(o != "FALSE", ev, "coned_nws_pre_mv_complete", "equipment_install_start", "<")
    x["edges"]["CE-NWS-001:coned_nws_pre_mv_complete<equipment_install_start:FATAL"] = st
    if st == "VIOLATED":
        o = "FALSE"
    R["CE-NWS-001"] = o
    if o == "TRUE":
        x["payouts"]["CE-NWS-001"] = amt
    x["prov"]["CONED"] = "source_reading (manual v1.1 pp6-15, fact sheet pp2-3)"
    return ce_pay if R["CE-PAY-001"] == "TRUE" else D(0), (amt if o == "TRUE" else D(0))


def flextech(bs, x, upside=False):
    pv, as_of = bs["private"], dd(bs["as_of"])
    b, st, ca, ev = pv["building"], pv["study"], pv["coned_account"], pv.get("events") or {}
    R = x["rules"] if not upside else {}
    win = ("", "2030-12-31")
    w = (None, "2030-12-31")
    r = {}
    r["FT-WIN-001"] = outcome(as_of, w, True)
    sec = b.get("sector_for_flextech")
    r["FT-ELIG-001"] = outcome(as_of, w, IN(sec, ["commercial", "industrial", "institutional", "multifamily_affordable", "multifamily_market_rate", "hospital", "safety_net_hospital"]))
    r["FT-ELIG-002"] = outcome(as_of, w, CMP(ca.get("sbc_paid"), "==", True))
    r["FT-ELIG-003"] = outcome(as_of, w, CMP(b.get("in_operation_more_than_1yr"), "==", True))
    r["FT-EXCL-001"] = outcome(as_of, w, CMP(b.get("customer_controls_hvac"), "==", False))
    r["FT-EXCL-002"] = outcome(as_of, w, IN(st.get("service_type"), ["lighting_only", "detailed_engineering_design"]))
    cost, spend = dec(st.get("study_cost_usd")), dec(b.get("annual_energy_expenditure_usd"))
    rate = None if sec is None else (FT_RATE_UPSIDE.get(sec) if upside and sec in FT_RATE_UPSIDE else FT_RATE.get(sec, D("0.50")))
    if sec == "safety_net_hospital" and st.get("first_time_flextech_participant") is True and cost is not None:
        raw = min(cost, D(250000)) * D("0.75") + max(D(0), cost - D(250000)) * D("0.50")
    else:
        raw = None if (cost is None or rate is None) else cost * rate
    amt = None if (raw is None or spend is None) else min(raw, D(500000), D("0.20") * spend)
    pre = AND(*(fires(r[k]) for k in ("FT-WIN-001", "FT-ELIG-001", "FT-ELIG-002", "FT-ELIG-003")))
    o = outcome(as_of, w, pre, OR(fires(r["FT-EXCL-001"]), fires(r["FT-EXCL-002"])), amt)
    s1 = edge_status(o != "FALSE", ev, "flextech_application_complete", "flextech_study_work_start", "<=")
    s2 = edge_status(o != "FALSE", ev, "flextech_po_issued", "flextech_study_work_start", "<=")
    if s1 == "VIOLATED":
        o = "FALSE"
    r["FT-PAY-001"] = o
    if not upside:
        R.update(r)
        x["edges"]["FT-PAY-001:flextech_application_complete<=flextech_study_work_start:FATAL"] = s1
        x["edges"]["FT-PAY-001:flextech_po_issued<=flextech_study_work_start:RISK"] = s2
        if o == "TRUE":
            x["payouts"]["FT-PAY-001"] = amt
        x["prov"]["FLEXTECH"] = "source_reading (PON 4192 pp3-6)"
    return (amt if o == "TRUE" else D(0)), o


def icap(bs, x):
    pub, pv, as_of = bs["public"], bs["private"], dd(bs["as_of"])
    pl, z, b, pr, ev = pub["pluto"], pub["zones"] or {}, pv["building"], pv["project"], pv.get("events") or {}
    R = x["rules"]
    permit = dd(ev.get("dob_first_permit_issued"))
    R["ICAP-WIN-001"] = outcome(as_of, (None, "2029-03-01"), AND(as_of <= date(2029, 3, 1), CMP(coalesce(permit, as_of), "<=", date(2029, 4, 1))))
    rr, rt = dec(b.get("rentable_sf_residential")), dec(b.get("rentable_sf_total"))
    def div(a, b):
        return None if (a is None or b is None or b == 0) else a / b
    share = coalesce(div(rr, rt), div(dec(pl.get("res_area")), dec(pl.get("gsf_total"))))
    R["ICAP-EXCL-001"] = outcome(as_of, (None, None), CMP(share, ">=", D("0.20")))
    x["outputs"]["ICAP-EXCL-001.residential_share"] = share
    mn = CMP(pub.get("borough"), "==", "MN")
    R["ICAP-EXCL-002"] = outcome(as_of, (None, None), AND(mn, CMP(z.get("mn_south_of_96th_centerline"), "==", True), CMP(z.get("mn_south_of_59th_centerline"), "==", False)))
    R["ICAP-EXCL-003"] = outcome(as_of, (None, None), AND(mn, CMP(z.get("mn_south_of_59th_centerline"), "==", True)))
    av = coalesce(dec(b.get("taxable_assessed_value_usd")), dec(pl.get("assessed_total_usd")))
    thr = None if av is None else D("0.30") * av
    R["ICAP-MIN-001"] = outcome(as_of, (None, None), CMP(dec(pr.get("planned_capex_usd")), "<", thr))
    x["outputs"]["ICAP-MIN-001.min_expenditure_usd"] = thr
    ex, at = dec(pl.get("exempt_total_usd")), dec(pl.get("assessed_total_usd"))
    R["ICAP-INFO-002"] = outcome(as_of, (None, None), AND(CMP(ex, ">=", at), CMP(at, ">", D(0))))
    pre = AND(fires(R["ICAP-WIN-001"]), CMP(pr.get("requires_dob_permit"), "==", True),
              NOT(fires(R["ICAP-EXCL-001"]) is True), NOT(fires(R["ICAP-EXCL-002"]) is True))
    o = outcome(as_of, (None, "2029-03-01"), pre)
    live = o != "FALSE"
    s1 = edge_status(live, ev, "icap_preliminary_filed", "dob_first_permit_issued", "<=")
    s2 = edge_status(live, ev, "icap_preliminary_filed", "dob_first_permit_issued", "<")
    x["edges"]["ICAP-SEQ-001:icap_preliminary_filed<=dob_first_permit_issued:FATAL"] = s1
    x["edges"]["ICAP-SEQ-001:icap_preliminary_filed<dob_first_permit_issued:RISK"] = s2
    R["ICAP-SEQ-001"] = "FALSE" if s1 == "VIOLATED" else o
    x["sprung"] = s1 == "VIOLATED"
    x["prov"]["ICAP"] = "source_reading (RPTL 489-bbbbbb/cccccc/dddddd/gggggg; DOF page)"


def expected(bs):
    x = {"rules": {}, "outputs": {}, "payouts": {}, "edges": {}, "totals": {}, "prov": {}}
    ll97(bs, x)
    ce, nws = coned(bs, x)
    ft, fto = flextech(bs, x)
    icap(bs, x)
    # gate decision 2026-12-08: FlexTech study and ConEd measures are distinct projects; STK-EXCL-001 is a warning only
    both = x["rules"]["CE-PAY-001"] == "TRUE" and fto == "TRUE"
    x["rules"]["STK-EXCL-001"] = "TRUE" if both else ("FALSE" if (x["rules"]["CE-PAY-001"] == "FALSE" or fto == "FALSE") else "PENDING")
    cons = ce + nws + ft
    ft_up, _ = flextech(bs, x, upside=True)
    ce_up, nws_up = coned(bs, x, upside=True)
    x["totals"] = {"conservative": cons, "upside": ce_up + nws_up + ft_up}
    x["prov"]["STACK"] = "source_reading (ConEd p8 same-project clause; distinct projects per gate decision 2026-12-08; warning only)"
    return x


def jsonable(x):
    if isinstance(x, dict):
        return {k: jsonable(v) for k, v in x.items()}
    if isinstance(x, list):
        return [jsonable(v) for v in x]
    if isinstance(x, D):
        return format(x.normalize(), "f") if x != 0 else "0"
    return x
