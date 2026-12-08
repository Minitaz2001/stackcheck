"""Candidate search for golden BBLs: query PLUTO + LL84 (Socrata) and the 2026 CBL.
Writes scratch candidates to tools/_candidates.json (not part of the handoff).
"""
import json, urllib.parse, urllib.request
from pathlib import Path
import openpyxl

ROOT = Path(__file__).resolve().parents[1]
PLUTO = "https://data.cityofnewyork.us/resource/64uk-42ks.json"
FIELDS = "bbl,address,borough,zipcode,bldgclass,landuse,bldgarea,resarea,comarea,officearea,retailarea,strgearea,factryarea,numbldgs,unitsres,assesstot,exempttot,yearbuilt,latitude,longitude"


def q(url, params, tries=5):
    import time
    u = url + "?" + urllib.parse.urlencode(params)
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "stackcheck-research"}), timeout=120) as r:
                return json.loads(r.read())
        except Exception as ex:
            print("  retry", i + 1, ex)
            time.sleep(5 * (i + 1))
    return []


SEARCHES = {
    "mn_office_59_96": "borough='MN' AND bldgclass like 'O%' AND zipcode in ('10021','10023','10024','10065','10075','10028') AND bldgarea between 40000 and 200000 AND numbldgs=1",
    "mn_office_midtown": "borough='MN' AND bldgclass like 'O%' AND zipcode in ('10017','10022') AND bldgarea between 300000 and 900000 AND numbldgs=1",
    "qn_jamaica_comm": "borough='QN' AND zipcode in ('11432','11433','11434','11435') AND landuse in ('05','06') AND bldgarea between 30000 and 150000 AND numbldgs=1",
    "bk_mixed_20pct": "borough='BK' AND landuse='04' AND bldgarea between 30000 and 120000 AND numbldgs=1 AND resarea > 0 AND resarea*100 between bldgarea*17 and bldgarea*23",
    "gsf_just_under": "bldgarea between 24000 and 25000 AND numbldgs=1 AND landuse='05'",
    "gsf_just_over": "bldgarea between 25001 and 26500 AND numbldgs=1 AND landuse='05'",
    "bx_qn_warehouse": "borough in ('BX','QN') AND bldgclass like 'E%' AND bldgarea between 40000 and 150000 AND numbldgs=1",
    "multifamily": "borough='MN' AND bldgclass like 'D%' AND bldgarea between 60000 and 150000 AND numbldgs=1 AND unitsres > 50",
    "two_bldg_lot": "numbldgs=2 AND bldgarea between 30000 and 48000 AND landuse in ('05','06')",
}


def main():
    out = {}
    for k, where in SEARCHES.items():
        rows = q(PLUTO, {"$select": FIELDS, "$where": where, "$limit": 25, "$order": "bldgarea"})
        out[k] = rows
        print(k, len(rows))
    # CBL lookup for all candidate BBLs
    bbls = {str(int(float(r["bbl"]))) for rows in out.values() for r in rows}
    wb = openpyxl.load_workbook(ROOT / "handoff/v0.1/sources/raw/ll97_cbl26.xlsx", read_only=True)
    cbl = {}
    for row in wb["Sustainability_CBL"].iter_rows(min_row=2, values_only=True):
        if row[0] is None or not str(row[0]).isdigit():
            continue
        b = str(row[0])
        if b in bbls:
            cbl.setdefault(b, []).append({"bin": row[1], "ll97": row[2], "cp": row[3], "ll84": row[4],
                                          "dof_bldg_count": row[10], "dof_gsf": row[11]})
    for rows in out.values():
        for r in rows:
            r["cbl"] = cbl.get(str(int(float(r["bbl"]))), [])
    (ROOT / "tools/_candidates.json").write_text(json.dumps(out, indent=1))
    for k, rows in out.items():
        print("\n==", k)
        for r in rows[:12]:
            c = r["cbl"][0] if r["cbl"] else {}
            print(f"  {r['bbl']:>12} {r.get('address','')[:28]:28} {r.get('zipcode','')} {r.get('bldgclass')} gsf={r.get('bldgarea')} res={r.get('resarea')} av={r.get('assesstot')} "
                  f"cbl97={c.get('ll97','-')} cp={c.get('cp','-')} dofgsf={c.get('dof_gsf','-')}")


if __name__ == "__main__":
    main()
