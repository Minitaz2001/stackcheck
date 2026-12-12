"""Independent rate oracle: v0.3 rate rows vs ConEd's own PY2026 calculators.

The golden vectors pin only 14 of 75 rate rows (mutation r8: 652 of 720 surviving rate mutants sit on rows no vector
references), and T7/T9 compare two readers of the same YAML, so a typo in a rate value is invisible to every gate.
ConEd's PY2026 workbooks are a second, independently produced copy of many of those numbers. This script reads each
mapped cell from the raw xlsx (tools/xlsx_formula.evaluate, exact), compares it to the v0.3 YAML, and then re-scores
r8: a surviving rate mutant on an AGREEING mapping is killed by the oracle (the mutated value != the workbook value).

mapping strength: "same measure" (the workbook row names the v0.3 measure) or "inference" (the workbook's custom /
chiller / pipe-custom row read as v0.3's custom row; listed so a reader can discount them).

  python -I tools/rate_oracle_v26.py  ->  build/audit/RATE_ORACLE_v26.json
"""
import json, os, re, sys, warnings
from decimal import Decimal
from fractions import Fraction

warnings.filterwarnings("ignore")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import yaml  # noqa: E402
import xlsx_formula as X  # noqa: E402

FILES = os.path.join(ROOT, "build", "audit", "coned_tools", "files")
RATES = yaml.safe_load(open(os.path.join(ROOT, "handoff", "v0.3", "rules", "coned_rates.yaml"), encoding="utf-8"))["rates"]
R8 = os.path.join(ROOT, "build", "audit", "MUTATION_v03_r8.json")
OUT = os.path.join(ROOT, "build", "audit", "RATE_ORACLE_v26.json")

BAS, ENV, CHI, FS = "prescriptive-bas-calculator.xlsx", "building-envelope-calc.xlsx", "chiller-calc.xlsx", "fuel-switch-calculator.xlsx"
EL, ELV, HRC, PIPE = "electric-tool.xlsx", "elevator-modernization-calculator.xlsx", "heat-pump-chiller-calculator.xlsx", "pipe-insulation.xlsx"
CASE, BOOST = "ci-display-case-refrigeration-tool.xlsx", "domestic-water-booster-pump-tool.xlsx"
B = "'2026 Incentive Calc'!"
RS, PL, MP, IS = "'Results Summary'!", "'Picklists & Lookups'!", "'Measure&Incentive Picklist'!", "'Incentive Structure'!"

# (rate_id, field, workbook, cell or (cell, regex on its formula), strength)
MAP = [
    ("bas_electric", "usd_per_unit", BAS, B + "D3", "same measure"),
    ("bas_gas", "usd_per_unit", BAS, B + "E3", "same measure"),
    ("bas_steam", "usd_per_unit", BAS, B + "F3", "same measure"),
    ("envelope_electric", "usd_per_unit", ENV, RS + "AQ5", "same measure"),
    ("envelope_steam", "usd_per_unit", ENV, RS + "AQ6", "same measure"),
    ("envelope_gas", "usd_per_unit", ENV, RS + "AQ7", "same measure"),
    ("envelope_oil", "usd_per_unit", ENV, RS + "AQ8", "same measure"),
    ("hvac_fuel_switch", "usd_per_unit", FS, PL + "C139", "same measure"),
    ("vfd_prescriptive", "usd_per_unit", EL, MP + "I158", "same measure"),
    ("air_compressor", "usd_per_unit", EL, MP + "I169", "same measure"),
    ("anti_sweat_control", "usd_per_unit", EL, MP + "I162", "same measure"),
    ("elevator_modernization", "usd_per_unit", ELV, ("Summary!J13", r"E13\*([0-9.]+)"), "same measure"),
    ("refrig_case_replace", "usd_per_unit", CASE, ("'Refrigeration Components'!BR7", r'"C&I",MIN\([^*]+\*([0-9.]+)'), "same measure"),
    ("elec_space_heat_full", "usd_per_unit", HRC, PL + "E73", "same measure"),
    ("elec_dhw", "usd_per_unit", HRC, PL + "E76", "same measure"),
    ("elec_space_heat_phased", "usd_per_unit", HRC, PL + "E77", "same measure"),
    ("pipe_insul_le2in", "usd_per_unit", PIPE, IS + "G13", "same measure"),
    ("custom_electric", "usd_per_unit", CHI, PL + "C51", "inference (chiller tool's C&I rate)"),
    ("mf_window", "usd_mr", ENV, RS + "AU4", "same measure"),
    ("mf_window", "usd_aff", ENV, RS + "AV4", "same measure"),
    ("mf_wall_cavity", "usd_mr", ENV, RS + "AU7", "near measure ('Opaque Shell: Wall')"),
    ("mf_wall_cavity", "usd_aff", ENV, RS + "AV7", "near measure ('Opaque Shell: Wall')"),
    ("mf_pipe_lt2", "usd_mr", PIPE, IS + "G16", "same measure"),
    ("mf_pipe_ge2", "usd_mr", PIPE, IS + "G17", "same measure"),
    ("mf_pipe_lt2", "usd_aff", PIPE, IS + "G19", "same measure"),
    ("mf_pipe_ge2", "usd_aff", PIPE, IS + "G20", "same measure"),
    ("mf_custom_gas", "usd_mr", PIPE, IS + "G18", "inference (pipe tool's MF custom $/therm)"),
    ("mf_custom_gas", "usd_aff", PIPE, IS + "G21", "inference (pipe tool's AMEEP custom $/therm)"),
    ("mf_fuel_switch_hvac", "usd_mr", FS, PL + "C140", "same measure"),
    ("mf_fuel_switch_hvac", "usd_aff", FS, PL + "C141", "same measure"),
    ("mf_bas_secondary_steam", "usd_mr", BAS, B + "H4", "same measure"),
    ("mf_bas_secondary_steam", "usd_aff", BAS, B + "H5", "same measure"),
    ("mf_bas_secondary_oil", "usd_mr", BAS, B + "I4", "same measure"),
    ("mf_bas_secondary_oil", "usd_aff", BAS, B + "I5", "same measure"),
    ("mf_custom_electric", "usd_mr", CHI, PL + "C52", "inference (chiller tool's MF rate)"),
    ("mf_custom_electric", "usd_aff", CHI, PL + "C53", "inference (chiller tool's AMEEP rate)"),
    ("mf_vfd_booster", "usd_mr", BOOST, "Picklists!N16", "same measure"),
    ("mf_vfd_booster", "usd_aff", BOOST, "Picklists!N15", "same measure"),
]


def read(books, wb, where):
    book = books.setdefault(wb, X.load_book(os.path.join(FILES, wb)))
    if isinstance(where, tuple):
        import openpyxl
        cell, rx = where
        sheet, coord = cell.rsplit("!", 1)
        wbx = books.setdefault(("openpyxl", wb), openpyxl.load_workbook(os.path.join(FILES, wb)))
        text = str(wbx[sheet.strip("'")][coord].value)
        m = re.search(rx, text)
        return (Fraction(m.group(1)) if m else None), f"{cell} formula /{rx}/"
    v = X.evaluate(book, where)
    return (Fraction(v) if isinstance(v, (int, float, Fraction)) else v), where


def main():
    books, rows = {}, []
    for rid, field, wb, where, strength in MAP:
        try:
            got, at = read(books, wb, where)
        except Exception as ex:  # noqa: BLE001
            got, at = None, f"{where}: {type(ex).__name__}: {ex}"
        want = Fraction(str(RATES[rid][field]))
        rows.append({"rate_id": rid, "field": field, "v03": str(want), "workbook": wb, "cell": at, "workbook_value":
                     None if got is None else str(got), "agree": got == want, "strength": strength})
    agree = {(r["rate_id"], r["field"]): r for r in rows if r["agree"]}
    m = json.load(open(R8, encoding="utf-8"))["mutants"]
    rm = [x for x in m if x["file"] == "coned_rates.yaml"]
    newly, by_strength = [], {}
    for x in rm:
        if x["status"] == "killed" or x["class"] == "rate_swap":
            continue
        field = x["mutant"].split(".")[2].split(" ")[0]
        key = (x["rule"], field)
        if key in agree:
            newly.append(x["mutant"])
            s = agree[key]["strength"].split(" (")[0]
            by_strength[s] = by_strength.get(s, 0) + 1
    # swaps: killed when both columns are pinned and differ
    for x in rm:
        if x["class"] == "rate_swap" and x["status"] != "killed" and (x["rule"], "usd_mr") in agree and (x["rule"], "usd_aff") in agree:
            newly.append(x["mutant"]); by_strength["swap"] = by_strength.get("swap", 0) + 1
    k0 = sum(x["status"] == "killed" for x in rm)
    res = {"mappings": rows, "agree": sum(r["agree"] for r in rows), "total": len(rows),
           "disagree": [r for r in rows if not r["agree"]],
           "r8_rate_mutants": len(rm), "r8_rate_killed_by_vectors": k0,
           "r8_rate_survivors_killed_by_oracle": len(newly), "by_strength": by_strength,
           "rate_kill_rate_vectors": f"{100 * k0 / len(rm):.1f}%",
           "rate_kill_rate_vectors_plus_oracle": f"{100 * (k0 + len(newly)) / len(rm):.1f}%",
           "rows_pinned_by_oracle": sorted({r["rate_id"] for r in rows if r["agree"]})}
    json.dump(res, open(OUT, "w", encoding="utf-8"), indent=1)
    print(f"mappings agree {res['agree']}/{res['total']}; disagree: {[(r['rate_id'], r['field'], r['v03'], r['workbook_value']) for r in res['disagree']]}")
    print(f"r8 rate kill rate: vectors {res['rate_kill_rate_vectors']} -> vectors + oracle {res['rate_kill_rate_vectors_plus_oracle']} "
          f"({len(newly)} more; {by_strength})")


if __name__ == "__main__":
    main()
