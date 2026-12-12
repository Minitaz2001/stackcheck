"""Curated v26 -> v27 ConEd calculator claims, one per cell.

Every entry names a workbook (file under build/audit/coned_tools/files/), a
sheet, a cell and what the cell holds. tools/xlsx_verify_claims.py re-opens
the raw .xlsx with openpyxl (independent of the decompiler JSON) and checks
each claim, plus the file's SHA-256 against MANIFEST.json.

kind:
  value     -- cell holds this constant (numeric compare at 1e-9, else ==)
  formula   -- cell's formula contains every string in `contains`
  noformula -- cell holds a constant (no formula); `value` optional

category: rate | cap | structure | bug | provenance

Nothing here is pinned. The live PY2027 program manual is not posted (page
notice: rates effective with the manual "scheduled for December 15, 2026");
the v27 workbooks cite a "C&I Program Email" as their rate source.
"""

V26 = {
    "bas": "prescriptive-bas-calculator.xlsx",
    "env": "building-envelope-calc.xlsx",
    "chiller": "chiller-calc.xlsx",
    "dcv": "demand-control-ventilation-tool.xlsx",
    "case": "ci-display-case-refrigeration-tool.xlsx",
    "booster": "domestic-water-booster-pump-tool.xlsx",
    "electric": "electric-tool.xlsx",
    "elevator": "elevator-modernization-calculator.xlsx",
    "valve": "energy-valve-savings-calculator.xlsx",
    "fuel": "fuel-switch-calculator.xlsx",
    "gems": "guest-room-ems-calculator.xlsx",
    "hrc": "heat-pump-chiller-calculator.xlsx",
    "pipe": "pipe-insulation.xlsx",
}
V27 = {
    "bas": "bas-calculator-v27.xlsx",
    "env": "building-envelope-calculator-v27.xlsx",
    "chiller": "chiller-calculator-v27.xlsx",
    "dcv": "dcv-calculator-v-27.xlsx",
    "case": "display-case-refrigeration-components-tool-v-27.xlsx",
    "booster": "domestic-water-booster-pump-calculator-v27.xlsx",
    "electric": "electric-measure-tool-v27.xlsx",
    "elevator": "elevator-drive-system-upgrade-v27.xlsx",
    "valve": "energy-valve-savings-calculator-v27.xlsx",
    "gems": "guest-room-ems-calculator-v27.xlsx",
    "hrc": "hrchpc-calculator-v2point6.xlsx",
    "pipe": "pipe-components-insulation-calc-v27.xlsx",
}


def _pair(cid, calc, cat, sheet26, cell26, v26, sheet27, cell27, v27, label, unit=None, note=None):
    """Two claims (v26 side, v27 side) for one constant that changed."""
    out = []
    if sheet26 is not None:
        out.append(dict(id=cid + ".v26", calc=calc, side="v26", file=V26[calc], sheet=sheet26,
                        cell=cell26, kind="value", value=v26, category=cat, label=label, unit=unit, note=note))
    out.append(dict(id=cid + ".v27", calc=calc, side="v27", file=V27[calc], sheet=sheet27,
                    cell=cell27, kind="value", value=v27, category=cat, label=label, unit=unit, note=note))
    return out


def _f(cid, calc, side, cat, sheet, cell, contains, label, note=None):
    f = V26[calc] if side == "v26" else V27[calc]
    return [dict(id=cid, calc=calc, side=side, file=f, sheet=sheet, cell=cell, kind="formula",
                 contains=list(contains), category=cat, label=label, note=note)]


def _c(cid, calc, side, cat, sheet, cell, value, label, note=None):
    f = V26[calc] if side == "v26" else V27[calc]
    return [dict(id=cid, calc=calc, side=side, file=f, sheet=sheet, cell=cell, kind="noformula",
                 value=value, category=cat, label=label, note=note)]


CLAIMS = []
A = CLAIMS.extend

# ---- BAS ---------------------------------------------------------------
S26, S27 = "2026 Incentive Calc", "2027 Incentive Calc"
A(_pair("bas.ci.elec", "bas", "rate", S26, "D3", 0.35, S27, "D3", 0.45, "C&I electric", "$/kWh"))
A(_pair("bas.ci.gas", "bas", "rate", S26, "E3", 5, S27, "E3", 8, "C&I gas", "$/therm"))
A(_pair("bas.ci.steam", "bas", "rate", S26, "F3", 80, S27, "F3", 100, "C&I steam", "$/Mlb"))
A(_pair("bas.ci.oil", "bas", "rate", S26, "G3", 10, S27, "G3", 10, "C&I oil (unchanged)", "$/gal"))
A(_pair("bas.ci.capshare", "bas", "cap", S26, "J3", 0.5, S27, "J3", 0.5, "C&I cap % cost (unchanged)"))
A(_pair("bas.mfmr.elec", "bas", "rate", S26, "D4", 0.35, S27, "D4", 0.35, "MF market-rate electric (2026 rate carried)", "$/kWh"))
A(_pair("bas.ameep.elec", "bas", "rate", S26, "D5", 0.5, S27, "D5", 0.5, "MF AMEEP electric (2026 rate carried)", "$/kWh"))
A(_pair("bas.ci.abscap", "bas", "cap", None, None, None, S27, "K3", 2500000, "C&I absolute cap (new column)", "$"))
A(_pair("bas.mfmr.abscap", "bas", "cap", None, None, None, S27, "K4", 1000000, "MF market-rate absolute cap (new column)", "$"))
A(_pair("bas.ameep.abscap", "bas", "cap", None, None, None, S27, "K5", 1000000, "MF AMEEP absolute cap (new column)", "$"))
A(_pair("bas.smb.abscap", "bas", "cap", None, None, None, S27, "K6", 1000000, "Small Biz absolute cap (new column)", "$"))
A(_f("bas.total.v26", "bas", "v26", "structure", S26, "D39", ["MIN(D37,D38)"], "v26 total = MIN(cost cap, uncapped); no absolute cap"))
A(_f("bas.abscap.v27", "bas", "v27", "structure", S27, "D39", ["VLOOKUP(C21,C3:K6,9,FALSE)"], "v27 absolute cap lookup"))
A(_f("bas.total.v27", "bas", "v27", "structure", S27, "D40", ["MIN(D37,D38,D39)"], "v27 total adds absolute cap"))

# ---- Chiller -----------------------------------------------------------
A(_pair("chiller.ci.elec", "chiller", "rate", "Picklists & Lookups", "C51", 0.35, "Incentive Rate", "C2", 0.45, "C&I electric", "$/kWh"))
A(_pair("chiller.mfmr.elec", "chiller", "rate", "Picklists & Lookups", "C52", 0.35, "Incentive Rate", "C3", 0.35, "MF market-rate electric (2026 carried)", "$/kWh"))
A(_pair("chiller.ameep.elec", "chiller", "rate", "Picklists & Lookups", "C53", 0.5, "Incentive Rate", "C4", 0.5, "MF AMEEP electric (2026 carried)", "$/kWh"))
A(_pair("chiller.ci.capshare", "chiller", "cap", "Picklists & Lookups", "G51", 0.5, "Incentive Rate", "G2", 0.5, "C&I cap % cost"))
A(_f("chiller.total.v26", "chiller", "v26", "structure", "Chiller_Inputs", "C48",
     ["MIN($C$44*$C$6,$C$7*($C$23+$C$24),1000000)"], "v26 Estimated Total Incentive: MIN(kWh*rate, cap%*cost, $1M)"))
A(_c("chiller.total.v27", "chiller", "v27", "bug", "Chiller_Inputs", "C48", "`",
     "v27 Estimated Total Incentive is a stray backtick constant, not a formula"))
A(_f("chiller.msg.v27", "chiller", "v27", "bug", "Chiller_Inputs", "D48", ["$C$44*$C$6>1000000", "$1,000,000"],
     "v27 cap message still tests the $1M cap"))
A(_f("chiller.rate.v27", "chiller", "v27", "structure", "Chiller_Inputs", "C6", ["'Incentive Rate'!$C$2:$C$4"], "v27 rate lookup moved to 'Incentive Rate'"))

# ---- Elevator ----------------------------------------------------------
A(_f("elev.row.v26", "elevator", "v26", "rate", "Summary", "J13", ["E13*0.3"], "v26 per-set rate 0.30 $/kWh"))
A(_f("elev.row.v27", "elevator", "v27", "rate", "Summary", "J13", ["E13*0.45"], "v27 per-set rate 0.45 $/kWh"))
A(_f("elev.total.v27", "elevator", "v27", "cap", "Summary", "J19", ["MIN(SUM(J13:J18),0.5*I19,2500000)"], "v27 total adds $2.5M cap"))

# ---- DCV ---------------------------------------------------------------
A(_f("dcv.cap.v26", "dcv", "v26", "cap", "DCV", "B12", ["1000000"], "v26 total cap $1M"))
A(_f("dcv.cap.v27", "dcv", "v27", "cap", "DCV", "B12", ["2500000"], "v27 total cap $2.5M"))
A(_f("dcv.rate.v26", "dcv", "v26", "rate", "DCV", "T17", ["0.35*", "80*", "5*"], "v26 row rate 0.35/kWh, 80/Mlb, 5/therm"))
A(_f("dcv.rate.v27", "dcv", "v27", "rate", "DCV", "T17", ["0.45*", "100*", "8*"], "v27 row rate 0.45/kWh, 100/Mlb, 8/therm"))

# ---- Energy valve ------------------------------------------------------
A(_pair("valve.ci.elec", "valve", "rate", "2026 Incentive Calc", "D3", 0.35, "2026-2027 Incentive Calc", "D3", 0.45, "C&I electric", "$/kWh"))
A(_pair("valve.ci.gas", "valve", "rate", "2026 Incentive Calc", "E3", 5, "2026-2027 Incentive Calc", "E3", 8, "C&I gas", "$/therm"))
A(_pair("valve.ci.steam", "valve", "rate", "2026 Incentive Calc", "F3", 80, "2026-2027 Incentive Calc", "F3", 100, "C&I steam", "$/Mlb"))
A(_f("valve.total.v27", "valve", "v27", "cap", "Project Summary", "E36", ["MIN(E34,E35*E30,2500000)"], "v27 total adds $2.5M cap (applies to every program row)"))

# ---- Booster pump ------------------------------------------------------
A(_f("booster.rate.v26", "booster", "v26", "structure", "Booster Pump Tool", "M9", ["Picklists!$M$8", "0.45,0.35"], "v26 rate: 0.45 inside [M8,M9] date window else 0.35"))
A(_f("booster.rate.v27", "booster", "v27", "bug", "Booster Pump Tool", "M9", ["C7=DATE(2027,1,1),0.45"], "v27 rate: 0.45 only if submission date is exactly 2027-01-01"))
A(_pair("booster.window.lo", "booster", "structure", "Picklists", "M8", "2024-12-01", "Picklists", "M8", "2024-12-01", "bonus window start"))
A(_pair("booster.window.hi", "booster", "structure", "Picklists", "M9", "2025-05-01", "Picklists", "M9", "2025-05-01", "bonus window end"))
A(_f("booster.cap.v27", "booster", "v27", "cap", "Booster Pump Tool", "L9", ["MIN($L$7*M9,$C$23*0.5,2500000)"], "v27 C&I branch adds $2.5M cap"))

# ---- Building envelope -------------------------------------------------
A(_pair("env.ci.film", "env", "rate", "Results Summary", "AQ4", 1, "Results Summary", "AQ4", 1, "C&I window film (unchanged)", "$/sqft"))
A(_pair("env.ci.elec", "env", "rate", "Results Summary", "AQ5", 0.85, "Results Summary", "AQ5", 1.1, "C&I other envelope electric", "$/kWh"))
A(_pair("env.ci.steam", "env", "rate", "Results Summary", "AQ6", 150, "Results Summary", "AQ6", 250, "C&I other envelope steam", "$/Mlb"))
A(_pair("env.ci.gas", "env", "rate", "Results Summary", "AQ7", 25, "Results Summary", "AQ7", 32.5, "C&I other envelope gas", "$/therm"))
A(_pair("env.ci.oil", "env", "rate", "Results Summary", "AQ8", 15, "Results Summary", "AQ8", 15, "C&I other envelope oil (unchanged)", "$/gal"))
A(_pair("env.ci.abscap", "env", "cap", None, None, None, "Results Summary", "BF6", 2500000, "C&I absolute cap (new column)", "$"))
A(_pair("env.mfmr.abscap", "env", "cap", None, None, None, "Results Summary", "BF4", 1000000, "MF market-rate absolute cap (new column)", "$"))
A(_f("env.total.v26", "env", "v26", "structure", "Results Summary", "X10", ["Table9[Incentive Cap]", "1000000)"], "v26 total: MIN(sum, cost*cap%, $1M flat)"))
A(_f("env.total.v27", "env", "v27", "structure", "Results Summary", "X10", ["Table9[Incentive Cap % Cost]", "INDEX(Table9[Incentive Cap],MATCH("], "v27 total: absolute cap looked up per program"))
A(_c("env.mfsource.v27", "env", "v27", "provenance", "Results Summary", "AU2", "Based on 2026 Program Mannual", "MF rates explicitly still 2026"))

# ---- Pipe insulation ---------------------------------------------------
A(_pair("pipe.ci.le2.base", "pipe", "rate", "Incentive Structure", "G13", 7, "Incentive Structure", "G13", 12, "C&I prescriptive <=2\" base", "$/lf"))
A(_pair("pipe.ci.le2.bonus", "pipe", "rate", "Incentive Structure", "H13", 2, "Incentive Structure", "H13", 0, "C&I prescriptive <=2\" bonus", "$/lf"))
A(_pair("pipe.ci.gt2.base", "pipe", "rate", "Incentive Structure", "G14", 10, "Incentive Structure", "G14", 12, "C&I prescriptive >2\" base", "$/lf"))
A(_pair("pipe.ci.gt8.base", "pipe", "rate", None, None, None, "Incentive Structure", "G15", 12, "C&I prescriptive >8\" (new band)", "$/lf"))
A(_pair("pipe.ci.custom", "pipe", "rate", "Incentive Structure", "G15", 2, "Incentive Structure", "G16", 5, "C&I custom", "$/therm"))
A(_pair("pipe.mf.custom", "pipe", "rate", "Incentive Structure", "G18", 3, "Incentive Structure", "G19", 3, "MF market-rate custom (2026 carried; row shifted)", "$/therm"))
A(_pair("pipe.ci.abscap", "pipe", "cap", None, None, None, "Incentive Structure", "F3", 2500000, "C&I absolute project cap (new column)", "$"))

# ---- Guest room EMS ----------------------------------------------------
A(_c("gems.rate.v26", "gems", "v26", "rate", "Results Summary", "P9", 0.35, "v26 electric 0.35 $/kWh (constant)"))
A(_pair("gems.ci.elec", "gems", "rate", None, None, None, "2027 Incentive Rate", "B3", 0.45, "C&I electric", "$/kWh"))
A(_pair("gems.ci.gas", "gems", "rate", None, None, None, "2027 Incentive Rate", "C3", 8, "C&I gas", "$/therm"))
A(_pair("gems.ci.steam", "gems", "rate", None, None, None, "2027 Incentive Rate", "D3", 100, "C&I steam", "$/Mlb"))
A(_pair("gems.ci.abscap", "gems", "cap", None, None, None, "2027 Incentive Rate", "F3", 2500000, "C&I absolute cap", "$"))
A(_f("gems.total.v26", "gems", "v26", "structure", "Results Summary", "O9", ["MIN(N9+S9,0.5*E9,1000000)"], "v26 total"))
A(_f("gems.total.v27", "gems", "v27", "structure", "Results Summary", "O9", ["MIN((H9*$P9+I9*Q9+J9*R9),$S$9*$E$9,$T$9)"], "v27 total, caps from rate sheet"))

# ---- Heat recovery / pump chiller --------------------------------------
for r, v26, lab in [(73, 120, "Cat 4 full-load space heat"), (74, 120, "Cat 4a full-load space heat"),
                    (75, 150, "Cat 4a (2nd row) full-load space heat"), (77, 70, "Cat 10 partial-load space heat")]:
    A(_pair(f"hrc.ci.E{r}", "hrc", "rate", "Picklists & Lookups", f"E{r}", v26, "Picklists & Lookups", f"E{r}", 200, "C&I " + lab, "$/MMBtu-equivalent (per sheet)"))
A(_pair("hrc.ci.lto77", "hrc", "rate", "Picklists & Lookups", "F77", 70, "Picklists & Lookups", "F77", 70, "C&I LTO Cat 10 (unchanged)"))
A(_pair("hrc.ver", "hrc", "provenance", "Project Info", "B82", 2.5, "Project Info", "B82", 2.6, "declared tool version cell"))

# ---- Display case ------------------------------------------------------
A(_f("case.rate.v26", "case", "v26", "rate", "Refrigeration Components", "BR7", ["*0.19", "*0.65"], "v26 C&I 0.19 $/kWh, Small Biz 0.65"))
A(_f("case.rate.v27", "case", "v27", "rate", "Refrigeration Components", "CE7", ["*0.45", "*1.45", "2500000"], "v27 C&I 0.45 + $2.5M (per row), Small Biz 1.45"))

# ---- Electric measure tool ---------------------------------------------
P = "Measure&Incentive Picklist"
for (r26, r27, mid) in [(158, 162, "VFD chilled water pump"), (159, 163, "VFD condenser water pump"),
                        (160, 164, "VFD hot water pump"), (161, 165, "VFD fan"), (163, 167, "evaporator fan control")]:
    A(_pair("elec.kwh." + mid.replace(" ", "_"), "electric", "rate", P, f"I{r26}", 0.19, P, f"I{r27}", 0.45, mid, "$/kWh saved"))
for (r26, r27, mid) in [(169, 173, "AC000003"), (170, 174, "AC000004"), (171, 175, "AC000006"), (172, 176, "AC000007"), (173, 177, "AC000005")]:
    A(_pair("elec.aircomp." + mid, "electric", "rate", P, f"I{r26}", 250, P, f"I{r27}", 300, "air compressor " + mid, "v26 $/compressor -> v27 $/HP"))
    A(_pair("elec.aircomp_unit." + mid, "electric", "structure", P, f"J{r26}", "Per Compressor", P, f"J{r27}", "Per Horsepower", "air compressor unit basis " + mid))
A(_pair("elec.ecm_blower", "electric", "rate", P, "I182", 0.35, P, "I186", 0.35, "EC motor HVAC blower fan (not raised)", "$/kWh saved"))
A(_f("elec.ecm.v26", "electric", "v26", "structure", "EC Motors - HVAC Blower Fan", "AA8", ["INDEX(Table14[Incentive ($)]"], "v26 EC motor incentive lookup"))
A(_f("elec.ecm.v27", "electric", "v27", "bug", "EC Motors - HVAC Blower Fan", "AA8", ["INDEX(#REF!,MATCH($B8,#REF!,0))"], "v27 EC motor incentive lookup broken (#REF!, Table14 deleted)"))
A(_f("elec.evap.v26", "electric", "v26", "bug", "Evaporator Fan Control", "Y8", ["#REF!>0"], "v26 (pre-existing) row-active flag references #REF!"))
