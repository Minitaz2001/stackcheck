"""Capture hermetic public-data fixtures (PLUTO row, LL84 rows, CBL rows) for each golden BBL.
Output: handoff/v0.1/test_vectors/fixtures/<bbl>.json  (raw API responses + capture metadata).
"""
import json, sys, time, urllib.parse, urllib.request
from datetime import datetime, timezone
from pathlib import Path
import openpyxl

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "handoff/v0.1/test_vectors/fixtures"
PLUTO = "https://data.cityofnewyork.us/resource/64uk-42ks.json"
LL84 = "https://data.cityofnewyork.us/resource/5zyy-y8am.json"

GOLDEN = ["1011660020", "1012750050", "4097580041", "3059510008", "3011370019", "2027740152",
          "1006370081", "1002030002", "2033530005", "4003310008", "1014840014", "4101150045"]

LL84_FIELDS = ["report_year", "property_id", "property_name", "nyc_borough_block_and_lot", "nyc_building_identification",
               "primary_property_type", "list_of_all_property_use", "largest_property_use_type", "largest_property_use_type_1",
               "_2nd_largest_property_use", "_2nd_largest_property_use_1", "_3rd_largest_property_use", "_3rd_largest_property_use_1",
               "property_gfa_self_reported", "property_gfa_calculated", "number_of_buildings",
               "electricity_use_grid_purchase", "electricity_use_grid_purchase_1", "natural_gas_use_kbtu",
               "fuel_oil_2_use_kbtu", "fuel_oil_4_use_kbtu", "district_steam_use_kbtu", "annual_maximum_demand_kw",
               "annual_maximum_demand_mm", "electric_distribution_utility", "total_location_based_ghg", "site_eui_kbtu_ft"]


def q(url, params, tries=6):
    u = url + "?" + urllib.parse.urlencode(params)
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "stackcheck-research"}), timeout=120) as r:
                return json.loads(r.read()), u
        except Exception as ex:
            print("  retry", i + 1, ex, file=sys.stderr)
            time.sleep(6 * (i + 1))
    raise RuntimeError("query failed: " + u)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.load_workbook(ROOT / "handoff/v0.1/sources/raw/ll97_cbl26.xlsx", read_only=True)
    hdr, cbl = None, {}
    for row in wb["Sustainability_CBL"].iter_rows(values_only=True):
        if row[0] == "BBL":
            hdr = [str(h).strip() for h in row]
            continue
        if hdr and row[0] is not None and str(row[0]) in GOLDEN:
            cbl.setdefault(str(row[0]), []).append(dict(zip(hdr, [str(v) if v is not None else None for v in row])))
    for bbl in GOLDEN:
        p = OUT / f"{bbl}.json"
        if p.exists() and "--refresh" not in sys.argv:
            print("skip", bbl)
            continue
        pluto, pu = q(PLUTO, {"bbl": bbl + ".00000000"})
        if not pluto:
            pluto, pu = q(PLUTO, {"$where": f"bbl={bbl}"})
        ll84, lu = q(LL84, {"$select": ",".join(LL84_FIELDS), "$where": f"nyc_borough_block_and_lot like '%{bbl}%'",
                            "$order": "report_year DESC", "$limit": 10})
        fx = {"bbl": bbl, "captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "sources": {"pluto": {"doc_id": "opendata_pluto_meta", "query": pu, "rows": pluto},
                          "ll84": {"doc_id": "opendata_ll84_meta", "query": lu, "rows": ll84},
                          "cbl26": {"doc_id": "ll97_cbl26", "rows": cbl.get(bbl, [])}}}
        p.write_text(json.dumps(fx, indent=1), encoding="utf-8")
        r = pluto[0] if pluto else {}
        print(bbl, r.get("address"), "pluto", len(pluto), "ll84", len(ll84), [x.get("report_year") for x in ll84], "cbl", len(cbl.get(bbl, [])))
        time.sleep(1.5)


if __name__ == "__main__":
    main()
