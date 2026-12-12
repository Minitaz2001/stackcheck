"""Multi-year cap splitting (Track 2.2): phase a scope across 2027-2030 to work the per-account-year / per-project caps,
traded against LL97 penalties that keep accruing until each phase is done. HiGHS MILP proposes; solve.py disposes.

Objective (net, what the owner keeps): minimise  sum_t LL97 penalty_t  -  sum_y incentive_y   over t = 2026..2034.
A pure-penalty objective is also solved; it always puts the whole scope in the first year (delay only adds penalty),
so it is reported as the reference the split is measured against.

v0.3 can price: CE-PAY-001 (C&I: min(sum min(rate x qty, cost), 50% x eligible cost, $1M)), MF-PAYE-001 (AMEEP-E:
per DU, 85% and $1M caps), LL97-PEN-001 (calendar 2024-2029 limits/coefficients) and LL97-PEN-003 (2030-2034).
It cannot price: PY2027+ rates (none published; every phase is priced at v0.3's PY2026 rates and the phase year is a
label), 2035+ LL97 limits (not in v0.3: the horizon stops at 2034, not 2035 as asked), and the 2.5M cap (only as the
scratch variant "H-CAP-2.5M (not v0.3)", a copy of handoff/v0.3 with cap_per_account_year_usd = 2500000).

Readings carried (never resolved here):
  C&I  "per account per year" (manual p8): one phase per calendar year is one account-year, so each phase gets its own
       cap. Insulation phasing clause (manual, pipe insulation): an insulation project done in phases "would be
       considered complete only when all phases" are, at "cumulative costs": insulation scope is placed in ONE phase
       (hard constraint, binary), never spread.
  MF   H-MF-PHASE (NOT a logged A-MF entry; A-MF-CAP-BASE is the %-cap base, a different question): is AMEEP-E's
       $1M "per project" cap per phase (R1, each year's phase its own project) or for the
       building's whole electrification (R2, aggregated)? Both are solved; the floor is R2.
  FT   FT-CAP-002 ($1M per entity per two years, HUMAN_REVIEW soft cap): checked; with one FlexTech study it never binds.
  NTP/PCP: v0.3 has no multi-year clock. PREVIEW (PY2027 completion form, not v0.3): keeping "2027 multi-year incentive
       rates" needs completion by 2029-10-15, so variant "pcp" forbids a 2030 phase.

SCENARIO INPUTS (labelled in every output): the scenario building's LL84 usage and floor area, savings per dollar of
scope, insulation intensities, MF cost per DU and the heat-pump conversion.
"""
from __future__ import annotations

import copy
import json
import shutil
import tempfile
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import highspy
import yaml

from .cliff_arb import V03, certify_state

D0 = Decimal(0)
YEARS = (2027, 2028, 2029, 2030)
PEN_YEARS = tuple(range(2026, 2035))   # v0.3 has no 2035+ limits
GOLDEN = json.loads((V03 / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))["vectors"]


def _golden(vid):
    return copy.deepcopy(next(v for v in GOLDEN if v["id"] == vid)["building_state"])


def _p(handoff, f):
    return yaml.safe_load((Path(handoff) / "rules" / f).read_text(encoding="utf-8"))


def ll97_model(handoff=V03):
    P = _p(handoff, "ll97.yaml")["params"]
    F = yaml.safe_load((Path(handoff) / "rules" / "ll97_factors.yaml").read_text(encoding="utf-8"))["periods"]
    return {"price": Fraction(P["penalty_usd_per_tco2e"]),
            "coef": {"2024_2029": {k: Fraction(v) for k, v in P["coef_2024_2029"].items()},
                     "2030_2034": {k: Fraction(v) for k, v in P["coef_2030_2034"].items()}},
            "factor": {p: {k: Fraction(r["factor_tco2e_per_sf"]) for k, r in F[p]["rows"].items()} for p in F}}


def period(t):
    return "2024_2029" if t <= 2029 else "2030_2034"


# ---------------------------------------------------------------------------------------------------------------------
# scenario buildings (SCENARIO INPUTS) and their states
# ---------------------------------------------------------------------------------------------------------------------

CI_SCEN = {  # SCENARIO: a large gas-heated office; usage chosen so LL97 penalties are material in both periods
    "template": "O1-295madison-stack", "espm_type": "Office", "gfa_sf": 1_000_000,
    "elec_grid_kwh": 25_000_000, "natural_gas_kbtu": 120_000_000, "district_steam_kbtu": 0, "fuel_oil_2_kbtu": 0,
    "peak_kw": 5000,
    # savings per dollar of scope, from golden vector O1's own measures (bas_electric 400,000 kWh / $250,000;
    # custom_gas 20,000 therm / $60,000), with 80% of dollars on BAS and 20% on custom gas
    "mix": [("bas_electric", Fraction(4, 5), Fraction(400000, 250000), "kwh"),
            ("custom_gas", Fraction(1, 5), Fraction(20000, 60000), "therm")],
    # insulation variant: 10% of scope as bare-pipe insulation <= 2", $40 per linear foot, 3 therm/yr per foot
    "insul": ("pipe_insul_le2in", Fraction(1, 10), Fraction(1, 40), Fraction(3)),
}
MF_SCEN = {  # SCENARIO: golden MF-P03 (AMEEP-E, both end uses, comprehensive), scaled by DU
    "template": "MF-P03", "base_du": 80, "cost_per_du": 25_000,   # MF-P03's own $2,000,000 / 80 DU
    "gas_mult": 1,                                                 # variant 2.5: SCENARIO heavier gas use, so LL97 bites
    "boiler_eff": Fraction(4, 5), "hp_cop": Fraction(5, 2), "kbtu_per_kwh": Fraction(3412, 1000),
}


def ci_base(handoff=V03):
    s = _golden(CI_SCEN["template"])
    ll = s["public"]["ll84"]
    ll["property_uses"] = [{"espm_type": CI_SCEN["espm_type"], "gfa_sf": str(CI_SCEN["gfa_sf"])}]
    ll["property_gfa_sf"] = str(CI_SCEN["gfa_sf"])
    for k in ("elec_grid_kwh", "natural_gas_kbtu", "district_steam_kbtu", "fuel_oil_2_kbtu"):
        ll[k] = str(CI_SCEN[k])
    pl = s["public"]["pluto"]
    pl["gsf_total"] = pl["com_area"] = pl["office_area"] = str(CI_SCEN["gfa_sf"])
    pl["retail_area"] = "0"
    s["public"]["cbl"]["dof_gsf"] = str(CI_SCEN["gfa_sf"])
    s["private"]["coned_account"]["rolling12_avg_peak_kw"] = str(CI_SCEN["peak_kw"])
    return s


def ci_phase_state(cost: Fraction, insul_cost: Fraction = Fraction(0)):
    s = ci_base()
    ms = []
    for rid, share, per_usd, _u in CI_SCEN["mix"]:
        c = cost * share
        if c:
            ms.append({"measure_id": rid, "rate_id": rid, "quantity": dec(c * per_usd), "cost_usd": dec(c),
                       "peak_kw_saved": None, "replaces": "operational"})
    if insul_cost:
        rid, _q, lf_per_usd, _th = CI_SCEN["insul"]
        ms.append({"measure_id": "insul", "rate_id": rid, "quantity": dec(insul_cost * lf_per_usd), "cost_usd": dec(insul_cost),
                   "peak_kw_saved": None, "replaces": "operational"})
    s["private"]["project"]["measures"] = ms
    tot = cost + insul_cost
    s["private"]["project"]["total_project_cost_usd"] = s["private"]["project"]["planned_capex_usd"] = dec(tot)
    return s


def ci_usage_state(done_cost: Fraction, done_insul: Fraction = Fraction(0)):
    """Building after phases worth done_cost (+ insulation) are complete: LL84 usage minus their savings."""
    s = ci_base()
    ll = s["public"]["ll84"]
    kwh, kbtu = ci_savings(done_cost, done_insul)
    ll["elec_grid_kwh"] = dec(Fraction(CI_SCEN["elec_grid_kwh"]) - kwh)
    ll["natural_gas_kbtu"] = dec(Fraction(CI_SCEN["natural_gas_kbtu"]) - kbtu)
    return s


def ci_savings(cost: Fraction, insul: Fraction = Fraction(0)):
    kwh = kbtu = Fraction(0)
    for _rid, share, per_usd, unit in CI_SCEN["mix"]:
        q = cost * share * per_usd
        if unit == "kwh":
            kwh += q
        else:
            kbtu += q * 100          # 1 therm = 100 kBtu (definition)
    _rid, _q, lf_per_usd, th_per_lf = CI_SCEN["insul"]
    kbtu += insul * lf_per_usd * th_per_lf * 100
    return kwh, kbtu


def dec(x: Fraction) -> str:
    d = Decimal(x.numerator) / Decimal(x.denominator)
    return format(d.quantize(Decimal("0.000001")).normalize(), "f")


# ---------------------------------------------------------------------------------------------------------------------
# linear pieces read from v0.3 (rates, caps, LL97) -- the MILP's coefficients; solve.py re-derives every dollar
# ---------------------------------------------------------------------------------------------------------------------

def ci_pay_coeffs(handoff=V03):
    rates = _p(handoff, "coned_rates.yaml")["rates"]
    P = _p(handoff, "coned_ci.yaml")["params"]
    raw = sum(share * min(Fraction(rates[rid]["usd_per_unit"]) * per_usd, Fraction(1)) for rid, share, per_usd, _u in CI_SCEN["mix"])
    rid, _q, lf_per_usd, _t = CI_SCEN["insul"]
    raw_ins = min(Fraction(rates[rid]["usd_per_unit"]) * lf_per_usd, Fraction(1))
    return {"raw_per_usd": raw, "raw_insul_per_usd": raw_ins, "share": Fraction(P["cap_share_of_project_cost"]),
            "cap": Fraction(P["cap_per_account_year_usd"])}


def ci_emissions(L, kwh, kbtu, t):
    c = L["coef"][period(t)]
    return kwh * c["elec_kwh"] + kbtu * c["gas_kbtu"]


def ci_limit(L, t):
    return CI_SCEN["gfa_sf"] * L["factor"][period(t)][CI_SCEN["espm_type"]]


# ---------------------------------------------------------------------------------------------------------------------
# the MILP
# ---------------------------------------------------------------------------------------------------------------------

def solve_ci(scope: int, cap_override: int | None = None, insulation: bool = False, pcp: bool = False,
             objective: str = "net", handoff=V03):
    L = ll97_model(handoff)
    k = ci_pay_coeffs(handoff)
    cap = Fraction(cap_override) if cap_override else k["cap"]
    S = Fraction(scope)
    q = CI_SCEN["insul"][1] if insulation else Fraction(0)
    h = highspy.Highs()
    h.setOptionValue("output_flag", False)
    h.setOptionValue("mip_rel_gap", 1e-9)
    x = {y: h.addVariable(lb=0, ub=1) for y in YEARS}             # share of the non-insulation scope done in year y
    w = {y: h.addVariable(lb=0, ub=1, type=highspy.HighsVarType.kInteger) for y in YEARS}  # insulation year
    inc = {y: h.addVariable(lb=0) for y in YEARS}
    pen = {t: h.addVariable(lb=0) for t in PEN_YEARS}
    h.addConstr(sum(x.values()) == 1)
    if insulation:
        h.addConstr(sum(w.values()) == 1)
    else:
        for y in YEARS:
            h.addConstr(w[y] == 0)
    if pcp:
        h.addConstr(x[2030] == 0)
        h.addConstr(w[2030] == 0)
    base_s = S * (1 - q)
    ins_s = S * q
    for y in YEARS:
        cost_y = float(base_s) * x[y] + float(ins_s) * w[y]
        h.addConstr(inc[y] <= float(k["raw_per_usd"] * base_s) * x[y] + float(k["raw_insul_per_usd"] * ins_s) * w[y])
        h.addConstr(inc[y] <= float(k["share"]) * cost_y)
        h.addConstr(inc[y] <= float(cap))
    kwh0, kbtu0 = Fraction(CI_SCEN["elec_grid_kwh"]), Fraction(CI_SCEN["natural_gas_kbtu"])
    kwh_full, kbtu_full = ci_savings(base_s)
    _k_ins, kbtu_ins = ci_savings(Fraction(0), ins_s)
    for t in PEN_YEARS:
        done = [y for y in YEARS if y < t]            # a phase completed in year y counts from year y + 1
        c = L["coef"][period(t)]
        e0 = ci_emissions(L, kwh0, kbtu0, t) - ci_limit(L, t)
        de = kwh_full * c["elec_kwh"] + kbtu_full * c["gas_kbtu"]
        di = kbtu_ins * c["gas_kbtu"]
        h.addConstr(pen[t] >= float(L["price"]) * (float(e0) - float(de) * sum((x[y] for y in done), 0.0 * x[2027])
                                                   - float(di) * sum((w[y] for y in done), 0.0 * w[2027])))
    total_pen = sum(pen.values())
    total_inc = sum(inc.values())
    h.minimize(total_pen - total_inc if objective == "net" else total_pen - 1e-6 * total_inc)
    xs = {y: h.val(x[y]) for y in YEARS}
    ws = {y: round(h.val(w[y])) for y in YEARS}
    return {"x": xs, "w": ws, "milp_incentive": {y: h.val(inc[y]) for y in YEARS},
            "milp_penalty": {t: h.val(pen[t]) for t in PEN_YEARS}, "status": h.modelStatusToString(h.getModelStatus())}


def ci_model(cost: Fraction, ins: Fraction, done_c: Fraction | None = None, done_i: Fraction | None = None, t: int | None = None, handoff=V03):
    """The MILP's own linear model, evaluated exactly (Fractions) at a whole-dollar plan: a phase's incentive, or year t's
    penalty after done_c / done_i are complete. certify_* hands these to solve.py as predicted values (tol $0.01)."""
    if t is None:
        k = ci_pay_coeffs(handoff)
        return min(k["raw_per_usd"] * cost + k["raw_insul_per_usd"] * ins, k["share"] * (cost + ins), k["cap"])
    L = ll97_model(handoff)
    kwh, kbtu = ci_savings(done_c, done_i)
    e = ci_emissions(L, Fraction(CI_SCEN["elec_grid_kwh"]) - kwh, Fraction(CI_SCEN["natural_gas_kbtu"]) - kbtu, t) - ci_limit(L, t)
    return L["price"] * max(Fraction(0), e)


def fdec(x: Fraction) -> Decimal:
    return Decimal(x.numerator) / Decimal(x.denominator)


def _scratch_cap(cap: int) -> Path:
    d = Path(tempfile.mkdtemp(prefix="hcap_")) / "v0.3"
    shutil.copytree(V03, d, ignore=shutil.ignore_patterns("sources", "__pycache__"))
    p = d / "rules" / "coned_ci.yaml"
    txt = p.read_text(encoding="utf-8")
    assert txt.count('cap_per_account_year_usd: "1000000"') == 1
    p.write_text(txt.replace('cap_per_account_year_usd: "1000000"', f'cap_per_account_year_usd: "{cap}"'), encoding="utf-8")
    return d


def certify_ci(scope: int, plan: dict, insulation: bool, handoff=V03) -> dict:
    """Round the plan to whole dollars and certify every phase (CE-PAY-001) and every year's penalty (PEN-001/003)."""
    S = Fraction(scope)
    q = CI_SCEN["insul"][1] if insulation else Fraction(0)
    base_s, ins_s = S * (1 - q), S * q
    cost = {y: Fraction(round(plan["x"][y] * float(base_s))) for y in YEARS}
    drift = base_s - sum(cost.values())
    cost[max(cost, key=lambda y: cost[y])] += drift            # whole dollars, exact total
    ins = {y: (ins_s if plan["w"][y] else Fraction(0)) for y in YEARS}
    phases, pens, bad = {}, {}, []
    for y in YEARS:
        if cost[y] or ins[y]:
            want = fdec(ci_model(cost[y], ins[y], handoff=handoff))
            c = certify_state(ci_phase_state(cost[y], ins[y]), predicted={"floor": {"CE-PAY-001": want}}, handoff=handoff)
            phases[y] = {"cost": dec(cost[y] + ins[y]), "insulation_cost": dec(ins[y]),
                         "incentive": {m: str(c.payouts[m].get("CE-PAY-001", D0)) for m in c.payouts},
                         "status": c.status["floor"].get("CE-PAY-001"), "model": str(want), "ok": c.ok and not c.mismatches}
            bad += [] if (c.ok and not c.mismatches) else [f"phase {y}: {c.mismatches} {[f['code'] for f in c.intake_errors]}"]
    for t in PEN_YEARS:
        done_c = sum((cost[y] for y in YEARS if y < t), Fraction(0))
        done_i = sum((ins[y] for y in YEARS if y < t), Fraction(0))
        rid = "LL97-PEN-001" if t <= 2029 else "LL97-PEN-003"
        want = fdec(ci_model(Fraction(0), Fraction(0), done_c, done_i, t, handoff))
        c = certify_state(ci_usage_state(done_c, done_i), predicted={"planning": {rid: want}}, handoff=handoff)
        pens[t] = {"rule": rid, "penalty": str(c.payouts["planning"].get(rid, D0)), "model": str(want), "ok": c.ok and not c.mismatches}
        bad += [] if (c.ok and not c.mismatches) else [f"penalty {t}: {c.mismatches} {c.intake_errors}"]
    tot_inc = sum(Decimal(p["incentive"]["floor"]) for p in phases.values())
    tot_pen = sum(Decimal(p["penalty"]) for p in pens.values())
    gap = max([abs(Decimal(p["incentive"]["floor"]) - Decimal(p["model"])) for p in phases.values()] +
              [abs(Decimal(p["penalty"]) - Decimal(p["model"])) for p in pens.values()])
    return {"phases": phases, "penalties": pens, "max_model_vs_solve_usd": str(gap), "incentive_total_floor": str(tot_inc), "penalty_total": str(tot_pen.quantize(Decimal("0.01"))),
            "net_floor": str((tot_inc - tot_pen).quantize(Decimal("0.01"))), "certified": not bad, "failures": bad}


# ---------------------------------------------------------------------------------------------------------------------
# MF (AMEEP-E), two cap readings
# ---------------------------------------------------------------------------------------------------------------------

def mf_state(du: int, total_du: int, done_du: int | None = None, gas_mult=1):
    """A phase of `du` DUs (project), or, with done_du, the whole building after done_du DUs are electrified."""
    s = _golden(MF_SCEN["template"])
    k = Fraction(total_du, MF_SCEN["base_du"])
    ll = s["public"]["ll84"]
    gas0 = Fraction(str(ll["natural_gas_kbtu"])) * k * Fraction(gas_mult)
    elec0 = Fraction(str(ll["elec_grid_kwh"])) * k
    for u in ll["property_uses"]:
        u["gfa_sf"] = dec(Fraction(str(u["gfa_sf"])) * k)
    ll["property_gfa_sf"] = dec(Fraction(str(ll.get("property_gfa_sf") or ll["property_uses"][0]["gfa_sf"])) * (k if ll.get("property_gfa_sf") else 1))
    s["public"]["pluto"]["units_res"] = total_du
    for key in ("gsf_total", "res_area"):
        if s["public"]["pluto"].get(key):
            s["public"]["pluto"][key] = dec(Fraction(str(s["public"]["pluto"][key])) * k)
    if s["public"].get("cbl", {}).get("dof_gsf"):
        s["public"]["cbl"]["dof_gsf"] = dec(Fraction(str(s["public"]["cbl"]["dof_gsf"])) * k)
    if done_du is not None:
        f = Fraction(done_du, total_du)
        rem = gas0 * f
        ll["natural_gas_kbtu"] = dec(gas0 - rem)
        ll["elec_grid_kwh"] = dec(elec0 + rem * MF_SCEN["boiler_eff"] / MF_SCEN["hp_cop"] / MF_SCEN["kbtu_per_kwh"])
    else:
        ll["natural_gas_kbtu"], ll["elec_grid_kwh"] = dec(gas0), dec(elec0)
    s["private"]["multifamily"]["dwelling_units_in_project"] = du
    s["private"]["project"]["total_project_cost_usd"] = str(du * MF_SCEN["cost_per_du"])
    return s


def mf_rate(handoff=V03):
    P = _p(handoff, "coned_mf.yaml")["params"]
    return Fraction(P["ameepe_both_comp_usd_per_du"]), Fraction(P["cap_share_affordable"]), Fraction(P["cap_electrification_project_usd"])


def mf_model(n: int, total_du: int, done: int | None = None, t: int | None = None, reading="R1", gas_mult=1, handoff=V03):
    """Exact MILP model: one phase's MF-PAYE-001 (n DU), or year t's penalty with `done` DU converted."""
    rate, share, cap = mf_rate(handoff)
    if t is None:
        v = min(rate * n, share * MF_SCEN["cost_per_du"] * n)
        return min(v, cap) if reading == "R1" else v
    L = ll97_model(handoff)
    ll = mf_state(total_du, total_du, 0, gas_mult)["public"]["ll84"]
    gas0, elec0 = Fraction(ll["natural_gas_kbtu"]), Fraction(ll["elec_grid_kwh"])
    gfa = sum(Fraction(u["gfa_sf"]) for u in ll["property_uses"])
    c = L["coef"][period(t)]
    rem = gas0 * Fraction(done, total_du)
    e = (elec0 + rem * MF_SCEN["boiler_eff"] / MF_SCEN["hp_cop"] / MF_SCEN["kbtu_per_kwh"]) * c["elec_kwh"] + (gas0 - rem) * c["gas_kbtu"] \
        - gfa * L["factor"][period(t)][ll["property_uses"][0]["espm_type"]]
    return L["price"] * max(Fraction(0), e)


def solve_mf(scope: int, reading: str, pcp: bool = False, gas_mult=1, handoff=V03):
    rate, share, cap = mf_rate(handoff)
    total_du = scope // MF_SCEN["cost_per_du"]
    L = ll97_model(handoff)
    tmpl = mf_state(total_du, total_du, 0, gas_mult)
    ll = tmpl["public"]["ll84"]
    gas0, elec0 = Fraction(ll["natural_gas_kbtu"]), Fraction(ll["elec_grid_kwh"])
    gfa = sum(Fraction(u["gfa_sf"]) for u in ll["property_uses"])
    espm = ll["property_uses"][0]["espm_type"]
    h = highspy.Highs(); h.setOptionValue("output_flag", False); h.setOptionValue("mip_rel_gap", 1e-12)
    h.setOptionValue("mip_abs_gap", 1e-7)
    n = {y: h.addVariable(lb=0, ub=total_du, type=highspy.HighsVarType.kInteger) for y in YEARS}
    z = {y: h.addVariable(lb=0, ub=1, type=highspy.HighsVarType.kInteger) for y in YEARS}
    for y in YEARS:   # a phase is a project: 0 DU or at least 5 (intake UNIT_COUNT_CONFLICTS_WITH_PLUTO below 5)
        h.addConstr(n[y] <= total_du * z[y])
        h.addConstr(n[y] >= 5 * z[y])
    inc = {y: h.addVariable(lb=0) for y in YEARS}
    pen = {t: h.addVariable(lb=0) for t in PEN_YEARS}
    h.addConstr(sum(n.values()) == total_du)
    if pcp:
        h.addConstr(n[2030] == 0)
    for y in YEARS:
        h.addConstr(inc[y] <= float(rate) * n[y])
        h.addConstr(inc[y] <= float(share * MF_SCEN["cost_per_du"]) * n[y])
        if reading == "R1":
            h.addConstr(inc[y] <= float(cap))
    if reading == "R2":
        h.addConstr(sum(inc.values()) <= float(cap))
    for t in PEN_YEARS:
        c = L["coef"][period(t)]
        lim = gfa * L["factor"][period(t)][espm]
        e0 = elec0 * c["elec_kwh"] + gas0 * c["gas_kbtu"] - lim
        per_du = (gas0 / total_du) * (c["gas_kbtu"] - MF_SCEN["boiler_eff"] / MF_SCEN["hp_cop"] / MF_SCEN["kbtu_per_kwh"] * c["elec_kwh"])
        done = [y for y in YEARS if y < t]
        h.addConstr(pen[t] >= float(L["price"]) * (float(e0) - float(per_du) * sum((n[y] for y in done), 0.0 * n[2027])))
    # tiebreak (1e-4 $ per DU-year of delay): among equal-net plans, finish earlier
    h.minimize(sum(pen.values()) - sum(inc.values()) + 1e-4 * sum((y - 2027) * n[y] for y in YEARS))
    return {"n": {y: round(h.val(n[y])) for y in YEARS}, "total_du": total_du, "gas_mult": gas_mult, "status": h.modelStatusToString(h.getModelStatus())}


def certify_mf(plan: dict, reading: str, handoff=V03) -> dict:
    total = plan["total_du"]
    gm = plan.get("gas_mult", 1)
    gaps = []
    phases, bad = {}, []
    for y in YEARS:
        if plan["n"][y]:
            # solve.py prices each phase as its own project, i.e. reading R1; R2 is applied to the sum below
            want = fdec(mf_model(plan["n"][y], total, reading="R1", handoff=handoff))
            c = certify_state(mf_state(plan["n"][y], total, None, gm), predicted={"floor": {"MF-PAYE-001": want}}, handoff=handoff)
            gaps.append(abs(c.payouts["floor"].get("MF-PAYE-001", D0) - want))
            phases[y] = {"du": plan["n"][y], "incentive": {m: str(c.payouts[m].get("MF-PAYE-001", D0)) for m in c.payouts}, "model": str(want), "ok": c.ok and not c.mismatches}
            bad += [] if (c.ok and not c.mismatches) else [f"phase {y}: {[f['code'] for f in c.intake_errors]} {c.mismatches}"]
    inc = sum(Decimal(p["incentive"]["floor"]) for p in phases.values())
    if reading == "R2":   # aggregated: solve.py prices one project; the building's whole electrification is that project
        whole = certify_state(mf_state(total, total, None, gm), handoff=handoff)
        inc = min(inc, whole.payouts["floor"].get("MF-PAYE-001", D0))
    pens = {}
    for t in PEN_YEARS:
        done = sum(plan["n"][y] for y in YEARS if y < t)
        rid = "LL97-PEN-001" if t <= 2029 else "LL97-PEN-003"
        want = fdec(mf_model(0, total, done, t, gas_mult=gm, handoff=handoff))
        c = certify_state(mf_state(total, total, done, gm), predicted={"planning": {rid: want}}, handoff=handoff)
        gaps.append(abs(c.payouts["planning"].get(rid, D0) - want))
        bad += [] if (c.ok and not c.mismatches) else [f"penalty {t}: {c.mismatches}"]
        pens[t] = str(c.payouts["planning"].get(rid, D0))
    pen = sum(Decimal(v) for v in pens.values())
    return {"phases": phases, "max_model_vs_solve_usd": str(max(gaps)), "incentive_total_floor": str(inc), "penalties": pens, "penalty_total": str(pen.quantize(Decimal("0.01"))),
            "net_floor": str((inc - pen).quantize(Decimal("0.01"))), "certified": not bad, "failures": bad}


# ---------------------------------------------------------------------------------------------------------------------

CI_SCOPES = (1_500_000, 3_000_000, 5_000_000, 10_000_000)
MF_SCOPES = (1_000_000, 2_000_000, 4_000_000, 6_000_000)


def run(out: Path):
    res = {"scenario": {"ci": {k: (str(v) if not isinstance(v, (list, tuple)) else [[str(a) for a in t] if isinstance(t, tuple) else str(t) for t in v]) for k, v in CI_SCEN.items()},
                        "mf": {k: str(v) for k, v in MF_SCEN.items()}},
           "ci": [], "mf": []}
    hcap = _scratch_cap(2_500_000)
    try:
        for scope in CI_SCOPES:
            for cap_label, cap, hd in (("v0.3 $1M", None, V03), ("H-CAP-2.5M (not v0.3)", 2_500_000, hcap)):
                for insul in (False, True):
                    for pcp in (False, True):
                        row = {"scope": scope, "cap": cap_label, "insulation_variant": insul, "pcp_preview": pcp}
                        net = solve_ci(scope, cap, insul, pcp, "net", hd)
                        ref = solve_ci(scope, cap, insul, pcp, "penalty", hd)
                        row["plan_net"] = {"x": net["x"], "insulation_year": [y for y in YEARS if net["w"][y]], "status": net["status"]}
                        row["cert_net"] = certify_ci(scope, net, insul, hd)
                        row["plan_penalty_only"] = {"x": ref["x"], "insulation_year": [y for y in YEARS if ref["w"][y]]}
                        row["cert_penalty_only"] = certify_ci(scope, ref, insul, hd)
                        res["ci"].append(row)
                        print(f"CI {scope:>10,} {cap_label:22s} ins={insul!s:5} pcp={pcp!s:5} split={ {y: round(v, 3) for y, v in net['x'].items()} } "
                              f"net={row['cert_net']['net_floor']} vs one-shot={row['cert_penalty_only']['net_floor']} cert={row['cert_net']['certified'] and row['cert_penalty_only']['certified']} "
                              f"gap={row['cert_net']['max_model_vs_solve_usd']}", flush=True)
        for scope in MF_SCOPES:
            for gm in (1, Fraction(5, 2)):
                for reading in ("R1", "R2"):
                    plan = solve_mf(scope, reading, gas_mult=gm)
                    one = {"n": {y: (plan["total_du"] if y == 2027 else 0) for y in YEARS}, "total_du": plan["total_du"], "gas_mult": gm}
                    row = {"scope": scope, "gas_mult": str(gm), "reading": reading, "plan": plan, "cert": certify_mf(plan, reading), "one_shot": certify_mf(one, reading)}
                    res["mf"].append(row)
                    print(f"MF {scope:>10,} gas x{gm} {reading} du/yr={plan['n']} net={row['cert']['net_floor']} vs one-shot={row['one_shot']['net_floor']} "
                          f"cert={row['cert']['certified'] and row['one_shot']['certified']} gap={row['cert']['max_model_vs_solve_usd']}")
    finally:
        shutil.rmtree(hcap.parent, ignore_errors=True)
    out.write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    return res


def run_mf_only(out: Path):
    res = json.loads(out.read_text(encoding="utf-8"))
    res["mf"] = []
    for scope in MF_SCOPES:
        for gm in (1, Fraction(5, 2)):
            for reading in ("R1", "R2"):
                plan = solve_mf(scope, reading, gas_mult=gm)
                one = {"n": {y: (plan["total_du"] if y == 2027 else 0) for y in YEARS}, "total_du": plan["total_du"], "gas_mult": gm}
                row = {"scope": scope, "gas_mult": str(gm), "reading": reading, "plan": plan, "cert": certify_mf(plan, reading), "one_shot": certify_mf(one, reading)}
                res["mf"].append(row)
                print(f"MF {scope:>10,} gas x{gm} {reading} du/yr={plan['n']} net={row['cert']['net_floor']} vs one-shot={row['one_shot']['net_floor']} "
                      f"cert={row['cert']['certified'] and row['one_shot']['certified']} gap={row['cert']['max_model_vs_solve_usd']}", flush=True)
    out.write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    import sys
    import time
    t0 = time.time()
    o = Path(__file__).resolve().parents[1] / "audit" / "arb" / "split.json"
    run_mf_only(o) if "--mf-only" in sys.argv else run(o)
    print(f"{round(time.time() - t0, 1)} s -> {o}")
