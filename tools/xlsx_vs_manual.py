"""Excel_v26(s) vs Manual_v03(s): where do ConEd's own PY2026 calculators disagree with the v0.3 rules?

For each calculator the workbook's payout cell is translated to z3 (tools/xlsx_formula.translate) over a
small set of input cells (savings, cost, peak demand, territory), with the program fixed to C&I. The v0.3
side is the C&I payout as v0.3 encodes it (CE-PAYE/PAYG per-measure min(rate x qty, measure cost), then
CE-PAY-001 min(sum, 50% of eligible cost, $1M per account-year), CE-ELIG-003 peak > 100 kW for electric
accounts), with rates and caps read from handoff/v0.3/rules -- never retyped.

z3 maximises Excel - Manual and Manual - Excel inside stated bounds, then finds the smallest project
(by cost) with a gap of at least $1. Every witness is then certified on both sides:
  Excel side  -- xlsx_formula.evaluate() on the real workbook with the witness inputs (exact arithmetic;
                 the evaluator agrees with Excel's cached values on 100% of 849k formula cells);
  Manual side -- a concrete BuildingState run through solve.py (3 modes) + intake.py via
                 cliff_arb.certify_state; CE-PAY-001 must equal the z3 Manual value within $0.01.

  python -I tools/xlsx_vs_manual.py  ->  build/audit/coned_tools/xlsx_vs_manual.json
"""
from __future__ import annotations

import copy, json, os, sys, time, warnings
from decimal import Decimal
from fractions import Fraction

warnings.filterwarnings("ignore")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "build"))
import yaml  # noqa: E402
import z3  # noqa: E402
import xlsx_formula as X  # noqa: E402
from stackcheck.cliff_arb import certify_state  # noqa: E402

FILES = os.path.join(ROOT, "build", "audit", "coned_tools", "files")
V03 = os.path.join(ROOT, "handoff", "v0.3")
OUT = os.path.join(ROOT, "build", "audit", "coned_tools", "xlsx_vs_manual.json")

RATES = yaml.safe_load(open(os.path.join(V03, "rules", "coned_rates.yaml"), encoding="utf-8"))["rates"]
CI = yaml.safe_load(open(os.path.join(V03, "rules", "coned_ci.yaml"), encoding="utf-8"))
P = CI["params"]
CAP_SHARE = Fraction(P["cap_share_of_project_cost"])
CAP_ABS = Fraction(P["cap_per_account_year_usd"])
PEAK = Fraction(P["peak_kw_threshold"])
GOLDEN = json.load(open(os.path.join(V03, "test_vectors", "golden_bbls.json"), encoding="utf-8"))["vectors"]
TEMPLATE = next(v for v in GOLDEN if v["id"] == "O1-295madison-stack")["building_state"]

ELIGIBLE_PEAK = 650  # kW: clears every peak gate on both sides, so the eligible regime isolates rates and caps
BOUNDS = {"kwh": 20_000_000, "therm": 2_000_000, "mmbtu": 200_000, "hp": 5_000, "cost": 20_000_000, "peak": 5_000}


def rate(rid):
    return Fraction(RATES[rid]["usd_per_unit"])


def zmin(*xs):
    out = xs[0]
    for x in xs[1:]:
        out = z3.If(x < out, x, out)
    return out


def manual(rid, qty, cost, peak):
    """v0.3 single-measure C&I payout (z3): CE-PAYE/G per-measure cap, CE-PAY-001 caps, CE-ELIG-003 gate."""
    r = rate(rid)
    pay = zmin(r * qty, cost, CAP_SHARE * cost, CAP_ABS)
    if RATES[rid]["commodity"] in ("electric", "steam", "oil", "electrification"):
        return z3.If(peak > PEAK, pay, 0)
    return pay


def state_for(rid, qty, cost, peak):
    s = copy.deepcopy(TEMPLATE)
    s["private"]["project"]["measures"] = [{"measure_id": "m1", "rate_id": rid, "quantity": str(qty), "cost_usd": str(cost),
                                            "peak_kw_saved": None, "replaces": "operational"}]
    s["private"]["project"]["total_project_cost_usd"] = str(cost)
    s["private"]["project"]["planned_capex_usd"] = str(cost)
    s["private"]["coned_account"]["rolling12_avg_peak_kw"] = str(peak)
    return s


def num(model, v):
    x = model.eval(v, model_completion=True)
    if z3.is_rational_value(x):
        return Fraction(x.numerator_as_long(), x.denominator_as_long())
    return Fraction(str(x.as_decimal(12)).rstrip("?"))


# ---- cases ---------------------------------------------------------------
# Each: workbook, payout cell, fixed overrides, symbolic map {cell: var-name}, manual rate_id, quantity var,
#       cost expression (in var names), peak var used by the workbook (or None).
S_BAS = "'2026 Incentive Calc'!"
CASES = [
    dict(id="BAS-electric", book="prescriptive-bas-calculator.xlsx", cell=S_BAS + "D39",
         fixed={S_BAS + "C21": "Commercial & Industrial", S_BAS + "D21": "Gas", S_BAS + "D17": 0},
         sym={S_BAS + "D16": "kwh", S_BAS + "D35": "cost"}, rid="bas_electric", qty="kwh", excel_peak=None),
    dict(id="BAS-gas", book="prescriptive-bas-calculator.xlsx", cell=S_BAS + "D39",
         fixed={S_BAS + "C21": "Commercial & Industrial", S_BAS + "D21": "Gas", S_BAS + "D16": 0},
         sym={S_BAS + "D17": "therm", S_BAS + "D35": "cost"}, rid="bas_gas", qty="therm", excel_peak=None),
    dict(id="Chiller", book="chiller-calc.xlsx", cell="Chiller_Inputs!C48",
         fixed={"Chiller_Inputs!C5": "Commercial & Industrial", "Chiller_Inputs!C24": 0},
         sym={"Chiller_Inputs!C44": "kwh", "Chiller_Inputs!C23": "cost", "Chiller_Inputs!C10": "peak"},
         rid="custom_electric", qty="kwh", excel_peak="peak",
         map_note="v0.3 has no chiller row; the fact sheet's Custom Measures electric rate is the closest v0.3 rate"),
    dict(id="FuelSwitch", book="fuel-switch-calculator.xlsx", cell="Inputs!I13",
         fixed={"Inputs!C6": "Commercial & Industrial", "Inputs!F17": 0, "Inputs!C11": "N/A"},
         sym={"Inputs!I12": "mmbtu", "Inputs!F16": "cost", "Inputs!C8": "peak"},
         rid="hvac_fuel_switch", qty="mmbtu", excel_peak="peak"),
    dict(id="FuelSwitch-NWS-territory", book="fuel-switch-calculator.xlsx", cell="Inputs!I13",
         fixed={"Inputs!C6": "Commercial & Industrial", "Inputs!F17": 0, "Inputs!C11": "@NWS"},
         sym={"Inputs!I12": "mmbtu", "Inputs!F16": "cost", "Inputs!C8": "peak"},
         rid="hvac_fuel_switch", qty="mmbtu", excel_peak="peak",
         map_note="C11 set to the first non-'N/A' item of List_NWSTerritory"),
    dict(id="Electric-VFD", book="electric-tool.xlsx", cell="'Variable Frequency Drives'!AL8",
         fixed={"'Variable Frequency Drives'!B8": "Motors and Drives - VFD - Fan"},
         sym={"'Variable Frequency Drives'!AF8": "kwh", "'Variable Frequency Drives'!U8": "cost"},
         rid="vfd_prescriptive", qty="kwh", excel_peak=None),
    dict(id="Electric-AirCompressor", book="electric-tool.xlsx", cell="'Air Compressor'!S8",
         fixed={"'Air Compressor'!B8": "Air Compressor - VSD - GTE 15 LT 25 HP", "'Air Compressor'!E8": 1},
         sym={"'Air Compressor'!F8": "hp", "'Air Compressor'!N8": "cost"},
         rid="air_compressor", qty="hp", excel_peak=None),
]


def run_case(c, books, regime="gate-free"):
    t0 = time.time()
    book = books.setdefault(c["book"], X.load_book(os.path.join(FILES, c["book"])))
    fixed = dict(c["fixed"])
    if "Inputs!C11" in fixed and fixed["Inputs!C11"] == "@NWS":
        fixed["Inputs!C11"] = nws_choice(book)
    V = {n: z3.Real(n) for n in set(c["sym"].values()) | {"peak", c["qty"], "cost"}}
    inputs = {cell: V[n] for cell, n in c["sym"].items()}
    for cell, val in fixed.items():
        inputs[cell] = z3.StringVal(val) if isinstance(val, str) else z3.RealVal(val)
    try:
        zv = X.translate_full(book, c["cell"], inputs)
        # a non-numeric result ("-", "", an error) displays no incentive: count it as $0
        E = z3.If(zv.is_kind, zv.expr, 0) if zv.kind == "n" else z3.RealVal(0)
    except Exception as ex:  # noqa: BLE001
        return dict(id=c["id"], status="untranslatable", reason=f"{type(ex).__name__}: {ex}")
    M = manual(c["rid"], V[c["qty"]], V["cost"], V["peak"])
    dom = [V[n] >= 0 for n in V] + [V[n] <= BOUNDS[n] for n in V] + [z3.IsInt(V[n]) for n in V]
    if regime == "eligible":
        dom.append(V["peak"] == ELIGIBLE_PEAK)
    out = dict(id=c["id"], regime=regime, book=c["book"], cell=c["cell"], fixed=fixed, sym=c["sym"], rate_id=c["rid"],
               rate=str(rate(c["rid"])), map_note=c.get("map_note"), excel_z3=str(z3.simplify(E)),
               manual_z3=str(z3.simplify(M)), bounds={n: BOUNDS[n] for n in V}, witnesses=[])
    s = z3.Solver(); s.add(dom); s.add(E != M)
    out["sat_excel_ne_manual"] = str(s.check())
    if out["sat_excel_ne_manual"] != "sat":
        out["seconds"] = round(time.time() - t0, 2)
        return out
    probes = [("max Excel-Manual", E - M, "max"), ("max Manual-Excel", M - E, "max"),
              ("smallest project with Excel-Manual>=1", V["cost"], ("min", E - M >= 1)),
              ("smallest project with Manual-Excel>=1", V["cost"], ("min", M - E >= 1))]
    for name, obj, how in probes:
        o = z3.Optimize(); o.add(dom)
        if isinstance(how, tuple):
            o.add(how[1]); h = o.minimize(obj)
        else:
            o.add(obj > 0); h = o.maximize(obj)
        r = o.check()
        if r != z3.sat:
            out["witnesses"].append(dict(probe=name, result=str(r)))
            continue
        m = o.model()
        w = {n: num(m, V[n]) for n in V}  # integral by construction (IsInt)
        out["witnesses"].append(certify(c, book, fixed, w, name))
    out["seconds"] = round(time.time() - t0, 2)
    return out


def nws_choice(book):
    """First item of List_NWSTerritory ('Picklists & Lookups'!J5:J8) that is not 'N/A'."""
    for r in range(5, 9):
        v = X.evaluate(book, f"'Picklists & Lookups'!J{r}")
        if isinstance(v, str) and v.strip() and v.strip() != "N/A":
            return v
    raise RuntimeError("no NWS territory item found")


def certify(c, book, fixed, w, probe):
    ov = dict(fixed)
    for cell, n in c["sym"].items():
        ov[cell] = w[n]
    ex = X.evaluate(book, c["cell"], ov)
    shown = ex if not isinstance(ex, (int, float, Fraction)) else None
    excel = Fraction(ex) if shown is None else Fraction(0)  # non-numeric display ("-") = no incentive
    qty, cost, peak = w[c["qty"]], w["cost"], w.get("peak", Fraction(650))
    if c["excel_peak"] is None:
        peak = w.get("peak", Fraction(650))
    m_val = manual(c["rid"], z3.RealVal(qty), z3.RealVal(cost), z3.RealVal(peak))
    m_val = Fraction(str(z3.simplify(m_val)).replace("?", "")) if z3.is_rational_value(z3.simplify(m_val)) else None
    st = state_for(c["rid"], int(qty), int(cost), int(peak))
    cert = certify_state(st, predicted={"floor": {"CE-PAY-001": Decimal(m_val.numerator) / Decimal(m_val.denominator)}})
    solve_pay = cert.payouts["floor"].get("CE-PAY-001", Decimal(0))
    return dict(probe=probe, inputs={n: str(v) for n, v in w.items()}, excel=str(excel), excel_display=None if shown is None else repr(shown),
                manual_z3=str(m_val), manual_solve_floor=str(solve_pay),
                manual_solve_planning=str(cert.payouts["planning"].get("CE-PAY-001", Decimal(0))),
                gap_excel_minus_manual=str(excel - m_val),
                certified=cert.ok, intake_errors=[f["code"] for f in cert.intake_errors], mismatches=cert.mismatches,
                ce_status=cert.status["floor"].get("CE-PAY-001"))


def main():
    books, res = {}, []
    for regime in ("eligible", "gate-free"):
      for c in CASES:
        r = run_case(c, books, regime)
        res.append(r)
        print(f"[{regime}] {r['id']:26s} {r.get('status', r.get('sat_excel_ne_manual'))}  {r.get('seconds')}s")
        for w in r.get("witnesses", []):  # noqa
            if "excel" in w:
                print(f"   {w['probe']:40s} excel={float(Fraction(w['excel'])):>14} "
                      f"manual={w['manual_solve_floor']:>14} certified={w['certified']} {w['inputs']}")
            else:
                print("  ", w)
    json.dump(dict(generated_by="tools/xlsx_vs_manual.py", bounds=BOUNDS, cases=res), open(OUT, "w", encoding="utf-8"), indent=1, default=str)
    print("wrote", os.path.relpath(OUT, ROOT))


if __name__ == "__main__":
    main()
