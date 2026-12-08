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


def replaces_ok(m, b, upside=False):
    """Gate D12 (manual p9), three-way field: operational -> eligible; failed -> not unless gut renovation; nothing (an
    add-on) -> the building-level answer; null = not answered -> UNKNOWN (upside assumes operational)."""
    r = m.get("replaces")
    if r is None and upside:
        r = "operational"
    return OR(CMP(r, "==", "operational"),
              AND(CMP(r, "==", "nothing"), CMP(b.get("existing_equipment_fully_operational"), "==", True)),
              CMP(b.get("gut_renovation"), "==", True))


def action(ok, as_of, deadline):
    """Gates D9/D11: an apply/file-by deadline on its own event. ok = the event-date comparison (None if undated).
    Undated: TRUE while as_of <= deadline (you can still do it), UNKNOWN after (did you, in time?)."""
    if ok is not None:
        return ok
    return True if as_of <= deadline else None


def by_outcome(ev, deadline, lower):
    """Gates D9/D11: a complete/ready-by deadline. TRUE when dated in time; FALSE when dated late or a known lower bound
    (installation complete) is already past it; otherwise UNKNOWN, whatever as_of is."""
    return AND(CMP(ev, "<=", deadline), not (lower is not None and lower > deadline))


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
    # gate D6: COV-003 compares against CBL26 itself, which does not exist before 2026-03-01
    x["rules"]["LL97-COV-003"] = outcome(as_of, ("2026-03-01", None), on is not None and cs is not None and on != cs)
    pw = cbl.get("compliance_pathways")
    a320 = OR(IN(0, pw), IN(1, pw), IN(2, pw))
    fy = None if pw is None else (2024 if 0 in pw else 2026 if 1 in pw else 2035 if 2 in pw else None)
    x["outputs"]["LL97-PATH-001.article_320"] = a320
    uses = l84.get("property_uses")
    ry = l84.get("report_year")  # gate D9: the period rules key on the reporting year, not on as_of
    for per, lim_id, emi_id, pen_id, maxyr, win in (("2024_2029", "LL97-LIM-001", "LL97-EMI-001", "LL97-PEN-001", 2029, ("2024-01-01", None)),
                                                   ("2030_2034", "LL97-LIM-002", "LL97-EMI-002", "LL97-PEN-003", 2034, ("2024-01-01", None))):
        lim = None
        if uses is not None:
            parts = [dec(u["gfa_sf"]) * FACTOR[per][u["espm_type"]] if u["espm_type"] in FACTOR[per] and u.get("gfa_sf") is not None else None for u in uses]
            lim = None if any(p is None for p in parts) else sum(parts, D(0))
        en = [dec(l84.get(k)) for k in ("elec_grid_kwh", "natural_gas_kbtu", "fuel_oil_2_kbtu", "fuel_oil_4_kbtu", "district_steam_kbtu")]
        emi = None if any(e is None for e in en) else sum((e * c for e, c in zip(en, COEF[per].values())), D(0))
        x["outputs"][f"{lim_id}.limit_tco2e"] = lim
        x["outputs"][f"{emi_id}.emissions_tco2e"] = emi
        amt = None if (lim is None or emi is None) else max(D(0), emi - lim) * PENALTY
        pre = AND(fires(cov1), a320, CMP(fy, "<=", maxyr), CMP(ry, "<=", maxyr))
        o = outcome(as_of, win, pre, False, amt)
        x["rules"][pen_id] = o
        if o == "TRUE":
            x["payouts"][pen_id] = amt
    x["prov"]["LL97"] = "statute_arithmetic (103-14 factors + §28-320.3.1.1 coefficients, hand-transcribed) + cbl_oracle"


def coned(bs, x, upside=False, floor=False, sink=None):
    """floor: the strict floor (gate 2026-12-08): undated filings do not count, the NWS bonus needs C&I TRUE, and its
    project-cost cap stays unknown while a commodity sub-incentive is PENDING."""
    pub, pv, as_of = bs["public"], bs["private"], dd(bs["as_of"])
    if upside or floor:  # write into a scratch copy; upside replaces CE-TIME-001.fires with true
        x = {"rules": {}, "outputs": {}, "payouts": {}, "edges": {}, "prov": {}}
    ca, b, pr, ev = pv["coned_account"], pv["building"], pv["project"], pv.get("events") or {}
    app = dd(ev.get("coned_application_submitted"))
    R = x["rules"]
    app_ok = AND(CMP(app, ">=", date(2026, 1, 1)), CMP(app, "<=", date(2026, 12, 31)))
    R["CE-WIN-001"] = outcome(as_of, ("2026-01-01", None), app_ok if floor else action(app_ok, as_of, date(2026, 12, 31)))
    comp, inst = dd(ev.get("coned_completion_submitted")), dd(ev.get("equipment_install_complete"))
    R["CE-TIME-001"] = outcome(as_of, ("2026-01-01", None), by_outcome(comp, date(2026, 10, 15), inst))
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
            gate = replaces_ok(m, b, upside)
            if gate is None:
                return None, None
            if gate is False:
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
    if not (upside or floor):
        x["_ce_cost"] = {"elec": sub["CE-PAYE-001"][1], "gas": sub["CE-PAYG-001"][1]}
    pre = AND(OR(fires(R["CE-PAYE-001"]), fires(R["CE-PAYG-001"])), time_ok)
    raw = sum((sub[k][0] for k in sub if R[k] == "TRUE"), D(0))
    cost = sum((sub[k][1] for k in sub if R[k] == "TRUE"), D(0))
    o = outcome(as_of, ("2026-01-01", None), pre, False, raw)
    live = o != "FALSE"
    x["_ce_pay_live"] = live
    for bef in ("coned_piol_signed", "coned_pre_inspection_complete", "coned_ntp_issued"):
        st = edge_status(live, ev, bef, "equipment_install_start", "<")
        x["edges"][f"CE-PAY-001:{bef}<equipment_install_start:FATAL"] = st
        if st == "VIOLATED":
            o = "FALSE"
        elif floor and st == "OPEN" and o == "TRUE":  # strict floor: an undischarged FATAL edge holds the rule
            o = "PENDING"
    R["CE-PAY-001"] = o
    ce_pay = min(raw, D("0.5") * cost, D(1000000)) if o == "TRUE" else D(0)
    if o == "TRUE":
        x["payouts"]["CE-PAY-001"] = ce_pay
    # NWS
    nws = (pub["zones"] or {}).get("coned_jamaica_network")
    ready = by_outcome(comp, date(2027, 5, 1), inst)
    if upside:  # install_ready_not_known_late: ready in time unless a date already shows it is not
        ready = ready is not False
    nws_app = CMP(app, "<=", date(2026, 12, 31))
    R["CE-NWS-004"] = outcome(as_of, ("2026-01-01", None), AND(nws_app if floor else action(nws_app, as_of, date(2026, 12, 31)), ready))
    cm = None if ms is None else [m for m in ms if RATES[m["rate_id"]][2] == "custom"]
    cg = None if cm is None else [replaces_ok(m, b, upside) for m in cm]
    ckw = None if (cm is None or any(gt is None or (gt and m.get("peak_kw_saved") is None) for m, gt in zip(cm, cg)))         else sum((dec(m["peak_kw_saved"]) for m, gt in zip(cm, cg) if gt), D(0))
    R["CE-NWS-002"] = outcome(as_of, ("2026-01-01", None), CMP(ckw, ">=", D(15)))
    bonus = None
    if ms is not None:
        bonus = D(0)
        for m in ms:
            flag = RATES[m["rate_id"]][2]
            if flag == "none" or (flag == "custom" and R["CE-NWS-002"] != "TRUE"):
                continue
            gate = replaces_ok(m, b, upside)
            if gate is None:
                bonus = None
                break
            if gate is False:
                continue
            kw, c = dec(m.get("peak_kw_saved")), dec(m.get("cost_usd"))
            if kw is None or c is None:
                bonus = None
                break
            bonus += min(kw * 2000, c)
    tpc = dec(pr.get("total_project_cost_usd"))
    # D2: clamped (gate decision 11). D8: the cap counts the C&I incentive at its full 2026 rate (an upper bound on a
    # reduced rate), and the bonus needs C&I to be possible, not paid at the guaranteed rate (own clock, p15).
    ce_full = min(raw, D("0.5") * cost, D(1000000))
    if floor and any(R[k] == "PENDING" for k in sub):  # a PENDING sub-incentive could still shrink the cap
        ce_full = None
    amt = None if (bonus is None or tpc is None or ce_full is None) else min(bonus, max(D(0), tpc - ce_full))
    base = fires(R["CE-PAY-001"]) if floor else (fires(R["CE-PAY-001"]) is not False)
    pre = AND(fires(R["CE-PAYE-001"]), base, CMP(nws, "==", True), fires(R["CE-NWS-004"]))
    o = outcome(as_of, ("2026-01-01", None), pre, False, amt)
    x["_nws_live"] = o != "FALSE"
    st = edge_status(o != "FALSE", ev, "coned_nws_pre_mv_complete", "equipment_install_start", "<")
    x["edges"]["CE-NWS-001:coned_nws_pre_mv_complete<equipment_install_start:FATAL"] = st
    if st == "VIOLATED":
        o = "FALSE"
    elif floor and st == "OPEN" and o == "TRUE":
        o = "PENDING"
    R["CE-NWS-001"] = o
    if o == "TRUE":
        x["payouts"]["CE-NWS-001"] = amt
    x["prov"]["CONED"] = "source_reading (manual v1.1 pp6-15, fact sheet pp2-3)"
    if sink is not None:  # floor verdicts of every rule this pass computed (expect.floor_rules, mutation r7)
        sink.update(R)
    return ce_pay if R["CE-PAY-001"] == "TRUE" else D(0), (amt if o == "TRUE" else D(0))


def flextech(bs, x, upside=False, floor=False, sink=None):
    pv, as_of = bs["private"], dd(bs["as_of"])
    b, st, ca, ev = pv["building"], pv["study"], pv["coned_account"], pv.get("events") or {}
    scratch = upside or floor
    R = x["rules"] if not scratch else {}
    w = (None, None)  # gate D9: 2030-12-31 is the application deadline (FT-WIN-001), not the rules' edition
    r = {}
    ft_app = CMP(dd(ev.get("flextech_application_complete")), "<=", date(2030, 12, 31))
    r["FT-WIN-001"] = outcome(as_of, w, ft_app if floor else action(ft_app, as_of, date(2030, 12, 31)))
    sec = b.get("sector_for_flextech")
    r["FT-ELIG-001"] = outcome(as_of, w, IN(sec, ["commercial", "industrial", "institutional", "multifamily_affordable", "multifamily_market_rate", "hospital", "safety_net_hospital"]))
    r["FT-ELIG-002"] = outcome(as_of, w, CMP(ca.get("sbc_paid"), "==", True))
    r["FT-ELIG-003"] = outcome(as_of, w, CMP(b.get("in_operation_more_than_1yr"), "==", True))
    r["FT-EXCL-001"] = outcome(as_of, w, CMP(b.get("customer_controls_hvac"), "==", False))
    r["FT-EXCL-002"] = outcome(as_of, w, IN(st.get("service_type"), ["lighting_only", "detailed_engineering_design"]))
    cost, spend = dec(st.get("study_cost_usd")), dec(b.get("annual_energy_expenditure_usd"))
    rate = None if sec is None else (FT_RATE_UPSIDE.get(sec) if upside and sec in FT_RATE_UPSIDE else FT_RATE.get(sec, D("0.50")))
    # footnote 6 (gate D3, 2026-12-08): "up to 75% cost-share, up to $250,000, and up to 50% cost-share after that":
    # $250,000 caps the 75% cost-share. First-time safety-net hospitals, and first-time hospitals in a DAC. The tier
    # only raises the share, so an unknown first-time / DAC answer gets the commercial 50%.
    dac = (bs["public"].get("zones") or {}).get("nys_disadvantaged_community")
    tier = sec in ("safety_net_hospital", "hospital") and st.get("first_time_flextech_participant") is True         and (sec == "safety_net_hospital" or dac is True)
    if tier and cost is not None:
        raw = min(cost * D("0.75"), D("0.50") * cost + (D("0.75") - D("0.50")) * D(250000) / D("0.75"))
    else:
        raw = None if (cost is None or rate is None) else cost * rate
    amt = None if (raw is None or spend is None) else min(raw, D(500000), D("0.20") * spend)
    pre = AND(*(fires(r[k]) for k in ("FT-WIN-001", "FT-ELIG-001", "FT-ELIG-002", "FT-ELIG-003")))
    o = outcome(as_of, w, pre, OR(fires(r["FT-EXCL-001"]), fires(r["FT-EXCL-002"])), amt)
    s1 = edge_status(o != "FALSE", ev, "flextech_application_complete", "flextech_study_work_start", "<=")
    s2 = edge_status(o != "FALSE", ev, "flextech_po_issued", "flextech_study_work_start", "<=")
    if s1 == "VIOLATED":
        o = "FALSE"
    elif floor and s1 == "OPEN" and o == "TRUE":
        o = "PENDING"
    r["FT-PAY-001"] = o
    if not scratch:
        R.update(r)
        x["edges"]["FT-PAY-001:flextech_application_complete<=flextech_study_work_start:FATAL"] = s1
        x["edges"]["FT-PAY-001:flextech_po_issued<=flextech_study_work_start:RISK"] = s2
        if o == "TRUE":
            x["payouts"]["FT-PAY-001"] = amt
        x["prov"]["FLEXTECH"] = "source_reading (PON 4192 pp3-6)"
    if sink is not None:
        sink.update(r)
    return (amt if o == "TRUE" else D(0)), o


def icap(bs, x):
    pub, pv, as_of = bs["public"], bs["private"], dd(bs["as_of"])
    pl, z, b, pr, ev = pub["pluto"], pub["zones"] or {}, pv["building"], pv["project"], pv.get("events") or {}
    R = x["rules"]
    permit = dd(ev.get("dob_first_permit_issued"))
    prelim = dd(ev.get("icap_preliminary_filed"))  # gate D9: both deadlines on their own events
    R["ICAP-WIN-001"] = outcome(as_of, (None, None), AND(action(CMP(prelim, "<=", date(2029, 3, 1)), as_of, date(2029, 3, 1)),
                                                       OR(CMP(pr.get("requires_dob_permit"), "==", False),
                                                          action(CMP(permit, "<=", date(2029, 4, 1)), as_of, date(2029, 4, 1)))))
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
    o = outcome(as_of, (None, None), pre)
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
    fl_rules = {}
    ft_fl, _ = flextech(bs, x, floor=True, sink=fl_rules)
    ce_fl, nws_fl = coned(bs, x, floor=True, sink=fl_rules)
    # ICAP-WIN-001 in the floor: both legs strict (undated_prelim_not_counted, undated_permit_not_counted)
    pv_ev = bs["private"].get("events") or {}
    fl_rules["ICAP-WIN-001"] = outcome(dd(bs["as_of"]), (None, None), AND(
        CMP(dd(pv_ev.get("icap_preliminary_filed")), "<=", date(2029, 3, 1)),
        OR(CMP(bs["private"]["project"].get("requires_dob_permit"), "==", False),
           CMP(dd(pv_ev.get("dob_first_permit_issued")), "<=", date(2029, 4, 1)))))
    x["floor_rules"] = fl_rules
    x["totals"] = {"floor": ce_fl + nws_fl + ft_fl, "conservative": cons, "upside": ce_up + nws_up + ft_up}
    x["prov"]["STACK"] = "source_reading (ConEd p8 same-project clause; distinct projects per gate decision 2026-12-08; warning only)"
    pays = {k: _payout_of(x["rules"][k], x["payouts"].get(k)) for k in ("FT-PAY-001", "CE-PAY-001", "CE-NWS-001")}
    more(bs, x, pays)
    x["rules"]["STK-TOT-001"] = "TRUE"  # gate D7: arithmetic over the programs that fire; no window of its own
    if x["rules"]["STK-TOT-001"] == "TRUE":
        x["payouts"]["STK-TOT-001"] = cons
    x["outputs"]["STK-TOT-001.coned_usd"] = ce + nws
    x["outputs"]["STK-TOT-001.flextech_usd"] = ft
    x["outputs"]["STK-TOT-001.icap_usd"] = D(0)
    x["missing_inputs"] = missing(bs, x, pays)
    for k in [k for k in x if k.startswith("_")]:
        del x[k]
    return x


def jsonable(x):
    if isinstance(x, dict):
        return {k: jsonable(v) for k, v in x.items()}
    if isinstance(x, list):
        return [jsonable(v) for v in x]
    if isinstance(x, D):
        return format(x.normalize(), "f") if x != 0 else "0"
    if isinstance(x, date):
        return x.isoformat()
    return x


# =====================================================================================================================
# v0.1.1 (2026-12-08, P4 step 0): the oracle reports every rule, edge and output, and derives missing inputs.
#
# Before this, the oracle reported 34/58 rules, 8/17 edges and 8/26 outputs, so mutation analysis could never kill a
# mutant in the other rules. These additions were written by the same author AFTER the rule files existed: they are a
# second transcription, not an independent reading (see build/MUTATION.md).
# =====================================================================================================================
from datetime import timedelta


def _payout_of(status, amt):
    return amt if status == "TRUE" else (D(0) if status == "FALSE" else None)


def more(bs, x, pays):
    """Statuses/outputs/edges for the rules the per-program functions above leave out. pays: rule -> payout value."""
    pub, pv, as_of = bs["public"], bs["private"], dd(bs["as_of"])
    cbl, pl, l84, z = pub["cbl"], pub["pluto"], pub["ll84"], pub["zones"] or {}
    b, ca, st, pr, ev = pv["building"], pv["coned_account"], pv["study"], pv["project"], pv.get("events") or {}
    R, O, E = x["rules"], x["outputs"], x["edges"]
    # ---- LL97 ----
    pw = cbl.get("compliance_pathways")
    O["LL97-COV-001.pathways"] = pw
    R["LL97-COV-002"] = outcome(as_of, ("2024-01-01", None), pl.get("gsf_total") is not None or cbl.get("dof_gsf") is not None)
    R["LL97-PATH-001"] = outcome(as_of, ("2026-03-01", None), fires(R["LL97-COV-001"]))
    O["LL97-PATH-001.first_penalty_year"] = None if pw is None else (2024 if 0 in pw else 2026 if 1 in pw else 2035 if 2 in pw else None)
    O["LL97-PATH-001.mixed_pathways"] = AND(O["LL97-PATH-001.article_320"], OR(IN(3, pw), IN(4, pw)))
    uses_known = l84.get("property_uses") is not None
    R["LL97-ESPM-001"] = outcome(as_of, ("2024-01-01", None), uses_known)
    ry = l84.get("report_year")
    R["LL97-LIM-001"] = outcome(as_of, ("2024-01-01", None), AND(uses_known, CMP(ry, "<=", 2029)))
    R["LL97-LIM-002"] = outcome(as_of, ("2024-01-01", None), AND(uses_known, CMP(ry, "<=", 2034)))
    R["LL97-LIM-003"] = "FALSE"  # A-LL97-OCC-MAP: disabled
    elec_known = l84.get("elec_grid_kwh") is not None
    R["LL97-EMI-001"] = outcome(as_of, ("2024-01-01", None), AND(elec_known, CMP(ry, "<=", 2029)))
    R["LL97-EMI-002"] = outcome(as_of, ("2024-01-01", None), AND(elec_known, CMP(ry, "<=", 2034)))
    gsf = coalesce(dec(cbl.get("dof_gsf")), dec(pl.get("gsf_total")))
    late = None if gsf is None else min(gsf * LATE, gsf * LATE * 12)
    o = outcome(as_of, ("2025-05-01", None), AND(fires(R["LL97-COV-001"]), CMP(O["LL97-PATH-001.article_320"], "==", True)), False, late)
    R["LL97-PEN-002"] = o
    if o == "TRUE":
        x["payouts"]["LL97-PEN-002"] = late
    E["LL97-PEN-002:ll97_report_filed<=ll97_report_due:RISK"] = edge_status(o != "FALSE", ev, "ll97_report_filed", "ll97_report_due", "<=")
    # ---- FlexTech ----
    w = (None, None)
    ent = dec(st.get("entity_flextech_2yr_total_usd"))
    ftp = pays["FT-PAY-001"]
    R["FT-CAP-002"] = outcome(as_of, w, AND(ent is not None, CMP(None if (ent is None or ftp is None) else ent + ftp, ">", D(1000000))))
    po = dd(ev.get("flextech_po_issued"))
    R["FT-TIME-001"] = outcome(as_of, w, po is not None)
    O["FT-TIME-001.study_deadline"] = None if po is None else po + timedelta(days=730)
    R["FT-INFO-001"] = outcome(as_of, w, CMP(fires(R["LL97-COV-001"]), "==", True))
    # ---- ConEd ----
    cw = ("2026-01-01", None)
    R["CE-ELIG-002"] = outcome(as_of, cw, AND(CMP(dec(pl.get("res_area")), ">", D(0)), CMP(dec(pl.get("com_area")), ">", D(0))))
    O["CE-ELIG-002.eligible_scope_share"] = dec(b.get("commercial_share_of_mixed_use"))
    pk = dec(ca.get("rolling12_avg_peak_kw"))
    R["CE-INFO-001"] = outcome(as_of, cw, AND(CMP(pk, ">=", D(100)), CMP(pk, "<=", D(300)), CMP(ca.get("account_class"), "==", "commercial")))
    R["CE-NWS-003"] = outcome(as_of, ("2026-01-01", None), CMP(z.get("coned_jamaica_network"), "==", True))
    O["CE-NWS-004.install_deadline"] = date(2027, 5, 1)
    O["CE-PAYE-001.eligible_cost"] = x["_ce_cost"]["elec"]
    O["CE-PAYG-001.eligible_cost"] = x["_ce_cost"]["gas"]
    live_pay = x["_ce_pay_live"]
    for bef, aft, rel in (("coned_application_submitted", "coned_piol_issued", "<"), ("coned_piol_issued", "coned_piol_signed", "<="),
                          ("coned_piol_signed", "coned_pre_inspection_complete", "<="), ("coned_pre_inspection_complete", "coned_ntp_issued", "<="),
                          ("equipment_install_complete", "coned_completion_submitted", "<=")):
        E[f"CE-PAY-001:{bef}{rel}{aft}:RISK"] = edge_status(live_pay, ev, bef, aft, rel)
    E["CE-NWS-001:coned_nws_agreement_signed<equipment_install_start:RISK"] = edge_status(x["_nws_live"], ev, "coned_nws_agreement_signed", "equipment_install_start", "<")
    # ---- ICAP ----
    req = pr.get("requires_dob_permit")
    o = outcome(as_of, (None, None), AND(fires(R["ICAP-WIN-001"]), CMP(req, "==", False)))
    R["ICAP-SEQ-002"] = o
    cs = dd(ev.get("construction_start"))
    O["ICAP-SEQ-002.letter_deadline"] = None if cs is None else cs + timedelta(days=30)
    E["ICAP-SEQ-002:construction_start<=icap_no_permit_letter_filed:RISK"] = edge_status(o != "FALSE", ev, "construction_start", "icap_no_permit_letter_filed", "<=")
    seq1 = fires(R["ICAP-SEQ-001"])
    o = outcome(as_of, (None, None), CMP(seq1, "==", True))
    R["ICAP-SEQ-003"] = o
    pm = dd(ev.get("dob_first_permit_issued"))
    O["ICAP-SEQ-003.final_application_target"] = None if pm is None else pm + timedelta(days=365)
    E["ICAP-SEQ-003:icap_preliminary_filed<icap_final_filed:RISK"] = edge_status(o != "FALSE", ev, "icap_preliminary_filed", "icap_final_filed", "<")
    R["ICAP-SEQ-004"] = outcome(as_of, (None, None), CMP(seq1, "==", True))
    share = O["ICAP-EXCL-001.residential_share"]
    O["ICAP-EXCL-001.deminimis"] = CMP(share, "<", D("0.05"))
    O["ICAP-EXCL-003.new_construction_barred"] = CMP(b.get("new_construction"), "==", True)
    capex = dec(pr.get("planned_capex_usd"))
    R["ICAP-EXCL-004"] = outcome(as_of, (None, None), capex is not None)
    R["ICAP-INFO-001"] = outcome(as_of, (None, None), capex is not None)
    thr = O["ICAP-MIN-001.min_expenditure_usd"]
    O["ICAP-MIN-001.shortfall_usd"] = None if (thr is None or capex is None) else max(D(0), thr - capex)
    O["ICAP-MIN-001.min_expenditure_deadline"] = None if pm is None else pm + timedelta(days=1461)
    # ---- stacking ----
    nwsf, cepf = fires(R["CE-NWS-001"]), fires(R["CE-PAY-001"])
    R["STK-CAP-001"] = outcome(as_of, ("2026-01-01", None), CMP(nwsf, "==", True))
    tpc = dec(pr.get("total_project_cost_usd"))
    cp, np_ = pays["CE-PAY-001"], pays["CE-NWS-001"]
    O["STK-CAP-001.coned_total"] = None if (cp is None or np_ is None or tpc is None) else min(cp + np_, tpc)
    R["STK-SEQ-001"] = outcome(as_of, ("2026-01-01", None), AND(seq1 is not False, cepf is not False))
    R["STK-INFO-001"] = outcome(as_of, ("2024-01-01", None), fires(R["LL97-COV-001"]) is not False)


# ---- missing inputs (rule_dsl §3a): UNKNOWN leaves a PENDING rule actually reaches, plus those of PENDING rules it
# references. Transcribed per rule, honouring left-to-right short-circuit of and/or, lazy if/coalesce, and the
# precondition list stopping at the first FALSE. Element leaves are named <list>[i].<field>. ----
class _Reads:
    def __init__(self, bs):
        self.bs, self.paths, self.refs = bs, [], []

    def g(self, path):
        cur = self.bs
        for seg in path.split("."):
            cur = cur.get(seg) if isinstance(cur, dict) else None
        if cur is None:
            self.paths.append(path)
        return cur

    def el(self, lst_path, i, elem, field):
        v = elem.get(field) if isinstance(elem, dict) else None
        if v is None:
            self.paths.append(f"{lst_path}[{i}].{field}")
        return v

    def ref(self, rid, value):
        self.refs.append(rid)
        return value


def _lazy_or(*thunks):
    saw = False
    for t in thunks:
        v = t()
        if v is True:
            return True
        if v is None:
            saw = True
    return None if saw else False


def _lazy_and(*thunks):
    saw = False
    for t in thunks:
        v = t()
        if v is False:
            return False
        if v is None:
            saw = True
    return None if saw else True


def _pre_list(*thunks):  # precondition list: stop at the first FALSE
    return _lazy_and(*thunks)


def missing(bs, x, pays):
    S = x["rules"]
    F = {k: fires(v) for k, v in S.items()}
    MEAS = "private.project.measures"

    def gate_reads(r, i, m):  # D12 replacement gate (three-way), read left to right with lazy and/or
        v = r.el(MEAS, i, m, "replaces")
        a = CMP(v, "==", "operational")
        if a is True:
            return True
        c = CMP(v, "==", "nothing")
        mid = False if c is False else AND(c, CMP(r.g("private.building.existing_equipment_fully_operational"), "==", True))
        if OR(a, mid) is True:
            return True
        return OR(a, mid, CMP(r.g("private.building.gut_renovation"), "==", True))

    def reads_of(rid, r):
        g = r.g
        if rid == "LL97-COV-001":
            g("public.cbl.on_ll97_cbl")
        elif rid in ("LL97-PATH-001", "FT-INFO-001", "STK-INFO-001"):
            r.ref("LL97-COV-001", None)
        elif rid in ("LL97-PEN-001", "LL97-PEN-003"):
            if _pre_list(lambda: r.ref("LL97-COV-001", F["LL97-COV-001"]), lambda: r.ref("LL97-PATH-001", x["outputs"]["LL97-PATH-001.article_320"]),
                         lambda: r.ref("LL97-PATH-001", True),
                         lambda: CMP(g("public.ll84.report_year"), "<=", 2029 if rid == "LL97-PEN-001" else 2034)) is not False:
                r.refs += ["LL97-EMI-001", "LL97-LIM-001"] if rid == "LL97-PEN-001" else ["LL97-EMI-002", "LL97-LIM-002"]
        elif rid == "LL97-PEN-002":
            r.ref("LL97-COV-001", None); r.ref("LL97-PATH-001", None)
            if g("public.cbl.dof_gsf") is None:
                g("public.pluto.gsf_total")
            if g("public.cbl.dof_gsf") is None:  # cap re-reads the same coalesce
                g("public.pluto.gsf_total")
        elif rid == "FT-WIN-001":
            g("private.events.flextech_application_complete")
        elif rid == "CE-WIN-001":
            g("private.events.coned_application_submitted")
        elif rid == "CE-TIME-001":
            c = dd(g("private.events.coned_completion_submitted"))
            if CMP(c, "<=", date(2026, 10, 15)) is not False:
                g("private.events.equipment_install_complete")
        elif rid == "CE-NWS-004":
            a = dd(g("private.events.coned_application_submitted"))
            if action(CMP(a, "<=", date(2026, 12, 31)), dd(bs["as_of"]), date(2026, 12, 31)) is not False:
                c = dd(g("private.events.coned_completion_submitted"))
                if CMP(c, "<=", date(2027, 5, 1)) is not False:
                    g("private.events.equipment_install_complete")
        elif rid == "ICAP-WIN-001":
            p_ = dd(g("private.events.icap_preliminary_filed"))
            if action(CMP(p_, "<=", date(2029, 3, 1)), dd(bs["as_of"]), date(2029, 3, 1)) is not False:
                if CMP(g("private.project.requires_dob_permit"), "==", False) is not True:
                    g("private.events.dob_first_permit_issued")
        elif rid in ("LL97-LIM-001", "LL97-LIM-002", "LL97-EMI-001", "LL97-EMI-002"):
            g("public.ll84.report_year")  # reached only when the known() gate passed
        elif rid == "FT-ELIG-001":
            g("private.building.sector_for_flextech")
        elif rid == "FT-ELIG-002":
            g("private.coned_account.sbc_paid")
        elif rid == "FT-ELIG-003":
            g("private.building.in_operation_more_than_1yr")
        elif rid == "FT-EXCL-001":
            g("private.building.customer_controls_hvac")
        elif rid == "FT-EXCL-002":
            g("private.study.service_type")
        elif rid == "FT-PAY-001":
            sec = g("private.building.sector_for_flextech")  # let sector
            # let rate: if-chain on sector: reads only params
            hosp = None if sec is None else sec in ("safety_net_hospital", "hospital")
            if hosp is True:  # is_true(first_time == true and if(sector == 'hospital', dac == true, true))
                if CMP(g("private.study.first_time_flextech_participant"), "==", True) is not False and sec == "hospital":
                    g("public.zones.nys_disadvantaged_community")
            if hosp is not None:  # either branch multiplies the study cost
                g("private.study.study_cost_usd")
            for k in ("FT-WIN-001", "FT-ELIG-001", "FT-ELIG-002", "FT-ELIG-003", "FT-EXCL-001", "FT-EXCL-002"):
                r.ref(k, None)
            g("private.building.annual_energy_expenditure_usd")
        elif rid == "FT-CAP-002":
            if g("private.study.entity_flextech_2yr_total_usd") is not None:
                r.ref("FT-PAY-001", None)
        elif rid == "CE-ELIG-001":
            _pre_list(lambda: IN(g("private.coned_account.account_class"), ["commercial", "industrial"]),
                      lambda: CMP(g("private.coned_account.directly_metered"), "==", True))
        elif rid == "CE-EXCL-001":
            g("private.building.is_multifamily_per_coned")
        elif rid == "CE-ELIG-002":
            _pre_list(lambda: CMP(dec(g("public.pluto.res_area")), ">", D(0)), lambda: CMP(dec(g("public.pluto.com_area")), ">", D(0)))
        elif rid == "CE-ELIG-003":
            g("private.coned_account.rolling12_avg_peak_kw")
        elif rid == "CE-INFO-001":
            _pre_list(lambda: CMP(dec(g("private.coned_account.rolling12_avg_peak_kw")), ">=", D(100)),
                      lambda: CMP(dec(g("private.coned_account.rolling12_avg_peak_kw")), "<=", D(300)),
                      lambda: CMP(g("private.coned_account.account_class"), "==", "commercial"))
        elif rid == "CE-ELIG-004":
            g("private.coned_account.gas_service_class")
        elif rid == "CE-ELIG-005":
            g("private.building.new_construction")
        elif rid == "CE-ELIG-006":
            _lazy_or(lambda: CMP(g("private.building.gut_renovation"), "==", True),
                     lambda: CMP(g("private.building.existing_equipment_fully_operational"), "==", True))
        elif rid == "CE-EXCL-002":
            L = "private.prior_incentives.applied_or_received_same_project"
            _lazy_or(*(lambda t=t: IN(t, g(L)) for t in ("NYSERDA_OTHER", "CONED_OTHER", "OTHER_UTILITY")))
        elif rid in ("CE-PAYE-001", "CE-PAYG-001"):
            grp = "elec" if rid == "CE-PAYE-001" else "gas"
            for _let in ("raw", "cost"):
                ms = g(MEAS)
                if ms is not None:
                    for i, m in enumerate(ms):
                        rid_ = r.el(MEAS, i, m, "rate_id")
                        if rid_ is None:
                            continue
                        if RATES[rid_][1] != grp:
                            continue
                        if gate_reads(r, i, m) is not True:  # lazy if: FALSE -> 0, UNKNOWN -> branch not read
                            continue
                        if _let == "raw":
                            r.el(MEAS, i, m, "quantity")
                        r.el(MEAS, i, m, "cost_usd")
                        if CMP(dec(g("public.pluto.res_area")), ">", D(0)) is True:
                            r.el(MEAS, i, m, "scope_share")
            for k in ("CE-WIN-001", "CE-ELIG-001", "CE-ELIG-005", "CE-ELIG-006", "CE-ELIG-003" if grp == "elec" else "CE-ELIG-004", "CE-EXCL-001", "CE-EXCL-002"):
                r.ref(k, None)
        elif rid == "CE-PAY-001":
            for k in ("CE-PAYE-001", "CE-PAYG-001"):  # lets eligible_cost and raw read both fires
                r.ref(k, None)
            r.ref("CE-TIME-001", None)
        elif rid == "CE-NWS-002":
            ms = g(MEAS)
            if ms is not None:
                for i, m in enumerate(ms):
                    rid_ = r.el(MEAS, i, m, "rate_id")
                    if rid_ is not None and RATES[rid_][2] == "custom" and gate_reads(r, i, m) is True:
                        r.el(MEAS, i, m, "peak_kw_saved")
        elif rid == "CE-NWS-001":
            ms = g(MEAS)
            if ms is not None:
                for i, m in enumerate(ms):
                    rid_ = r.el(MEAS, i, m, "rate_id")
                    if rid_ is None or RATES[rid_][2] == "none":
                        continue
                    if RATES[rid_][2] == "custom":
                        r.ref("CE-NWS-002", None)
                        if S["CE-NWS-002"] != "TRUE":
                            continue
                    if gate_reads(r, i, m) is not True:
                        continue
                    r.el(MEAS, i, m, "peak_kw_saved"); r.el(MEAS, i, m, "cost_usd")
            _pre_list(lambda: r.ref("CE-PAYE-001", F["CE-PAYE-001"]), lambda: r.ref("CE-PAY-001", F["CE-PAY-001"] is not False),
                      lambda: CMP(g("public.zones.coned_jamaica_network"), "==", True), lambda: r.ref("CE-NWS-004", F["CE-NWS-004"]))
            g("private.project.total_project_cost_usd"); r.ref("CE-PAYE-001", None); r.ref("CE-PAYG-001", None)  # D8 cap
        elif rid == "CE-NWS-003":
            g("public.zones.coned_jamaica_network")
        elif rid in ("ICAP-SEQ-001", "ICAP-SEQ-002"):
            want = rid == "ICAP-SEQ-001"
            thunks = [lambda: r.ref("ICAP-WIN-001", F["ICAP-WIN-001"]), lambda: CMP(g("private.project.requires_dob_permit"), "==", want)]
            if want:
                thunks += [lambda: r.ref("ICAP-EXCL-001", F["ICAP-EXCL-001"] is not True), lambda: r.ref("ICAP-EXCL-002", F["ICAP-EXCL-002"] is not True)]
            _pre_list(*thunks)
        elif rid in ("ICAP-SEQ-003", "ICAP-SEQ-004"):
            r.ref("ICAP-SEQ-001", None)
        elif rid == "ICAP-EXCL-001":
            a, c = dec(g("private.building.rentable_sf_residential")), dec(g("private.building.rentable_sf_total"))
            if a is None or c is None or c == 0:
                g("public.pluto.res_area"); g("public.pluto.gsf_total")
        elif rid == "ICAP-EXCL-002":
            _pre_list(lambda: CMP(g("public.borough"), "==", "MN"), lambda: CMP(g("public.zones.mn_south_of_96th_centerline"), "==", True),
                      lambda: CMP(g("public.zones.mn_south_of_59th_centerline"), "==", False))
        elif rid == "ICAP-EXCL-003":
            _pre_list(lambda: CMP(g("public.borough"), "==", "MN"), lambda: CMP(g("public.zones.mn_south_of_59th_centerline"), "==", True))
        elif rid == "ICAP-MIN-001":
            if g("private.building.taxable_assessed_value_usd") is None:
                g("public.pluto.assessed_total_usd")
            g("private.project.planned_capex_usd")
        elif rid == "ICAP-INFO-002":
            _pre_list(lambda: CMP(dec(g("public.pluto.exempt_total_usd")), ">=", dec(g("public.pluto.assessed_total_usd"))),
                      lambda: CMP(dec(g("public.pluto.assessed_total_usd")), ">", D(0)))
        elif rid == "STK-EXCL-001":
            _pre_list(lambda: r.ref("FT-PAY-001", F["FT-PAY-001"]), lambda: r.ref("CE-PAY-001", F["CE-PAY-001"]))
        elif rid == "STK-CAP-001":
            r.ref("CE-NWS-001", None)
        # every other rule is two-valued (known()/as_of/is_true guards) and can never be PENDING

    memo = {}

    def miss(rid):
        if rid in memo:
            return memo[rid]
        memo[rid] = []
        r = _Reads(bs)
        reads_of(rid, r)
        out = list(r.paths)
        for ref in r.refs:
            if S.get(ref) == "PENDING":
                out += miss(ref)
        memo[rid] = list(dict.fromkeys(out))
        return memo[rid]

    allm = []
    for rid, st_ in S.items():
        if st_ == "PENDING":
            allm += miss(rid)
    return sorted(set(allm))
