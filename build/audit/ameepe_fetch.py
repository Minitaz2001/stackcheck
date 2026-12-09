"""Fetch the public, BBL-level inputs for the AMEEP-E building count (FINDINGS open item 5) into build/audit/ameepe/raw/.

Building-level public data only. No owner, contact or person fields are requested or kept: every dataset is narrowed to
the columns the count needs (Socrata $select, or a column filter on the CSV). Raw files are gitignored;
raw/MANIFEST.json records source URL, retrieval time, rows and sha256 so a rerun can be compared byte for byte.

    python build/audit/ameepe_fetch.py            # everything
    python build/audit/ameepe_fetch.py --only shd

Sources:
  ll84    NYC LL84 2023-present (5zyy-y8am), report_year 2025 (calendar 2024 energy)
  pluto   PLUTO (64uk-42ks), lots with 5+ residential units
  hpd     HPD Affordable Housing Production by Building (hg8x-zxpr), 2014+ financed/preserved
  shd     NYU Furman Center Subsidized Housing Database, BBL file, 2026-05-05 release
  dac     NYS Final Disadvantaged Communities 2023 (data.ny.gov 2e6c-s6fp), NYC tracts, with polygons
  boro    NYC Borough Boundaries, shoreline-clipped (gthc-hcne), Manhattan
  cline   NYC Centerline (inkn-q76z), Manhattan 59th / 96th Street segments
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

RAW = Path(__file__).resolve().parent / "ameepe" / "raw"
UA = {"User-Agent": "stackcheck"}
NYC = "https://data.cityofnewyork.us/resource/"
NYS = "https://data.ny.gov/resource/"
LL84_YEAR = "2025"
LL84_COLS = ["report_year", "property_id", "nyc_borough_block_and_lot", "primary_property_type",
             "largest_property_use_type", "property_gfa_self_reported", "number_of_buildings", "year_built",
             "electric_distribution_utility", "natural_gas_use_kbtu", "district_steam_use_kbtu",
             "fuel_oil_1_use_kbtu", "fuel_oil_2_use_kbtu", "fuel_oil_4_use_kbtu", "fuel_oil_5_6_use_kbtu",
             "diesel_2_use_kbtu", "kerosene_use_kbtu", "propane_use_kbtu", "electricity_use_grid_purchase_1"]
PLUTO_COLS = ["bbl", "borough", "unitsres", "unitstotal", "numbldgs", "yearbuilt", "resarea", "bldgclass",
              "latitude", "longitude", "bct2020", "version"]
HPD_COLS = ["project_id", "building_id", "bbl", "borough", "project_completion_date", "building_completion_date",
            "reporting_construction_type", "extended_affordability_status", "counted_rental_units",
            "counted_homeownership_units", "all_counted_units", "total_units", "latitude", "longitude"]
SHD_URL = "https://www.furmancenter.org/files/CoreData/FC_SHD_bbl_analysis_2026-05-05.csv"
SHD_DICT = "https://www.furmancenter.org/files/CoreData/FC_SHD_bbl_analysis_data_dictionary_2026-05-05.xlsx"
SHD_DROP = {"owner_name", "standard_address"}  # person/entity names and addresses: not needed, never stored
HDFC = re.compile(r"HOUSING\s+DEV(ELOPMENT)?\.?\s+FUND|\bH\.?D\.?F\.?C\b", re.I)
NYC_COUNTIES = ("New York", "Bronx", "Kings", "Queens", "Richmond")
CLINE_NAMES = ("E  59 ST", "W  59 ST", "CENTRAL PARK S", "E  96 ST", "W  96 ST")  # Centerline pads with two spaces


def _get(url, params=None, tries=4):
    last = None
    for i in range(tries):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=180)
            r.raise_for_status()
            return r
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 * (i + 1))
    raise RuntimeError(f"{url}: {last}")


def socrata_rows(base, params, page=50000):
    out, off = [], 0
    while True:
        p = dict(params, **{"$limit": page, "$offset": off, "$order": params.get("$order", ":id")})
        rows = _get(base, p).json()
        out += rows
        if len(rows) < page:
            return out
        off += page


def _write(name, data: bytes, url, rows, manifest):
    (RAW / name).write_bytes(data)
    manifest[name] = {"url": url, "retrieved": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                      "rows": rows, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    print(f"{name}: {rows} rows, {len(data):,} bytes")


def _json(name, rows, url, manifest):
    _write(name, json.dumps(rows, separators=(",", ":")).encode(), url, len(rows), manifest)


def f_ll84(m):
    url = NYC + "5zyy-y8am.json"
    _json("ll84_2025.json", socrata_rows(url, {"$select": ",".join(LL84_COLS), "$where": f"report_year={LL84_YEAR}"}), url, m)


def f_pluto(m):
    url = NYC + "64uk-42ks.json"
    rows = socrata_rows(url, {"$select": ",".join(PLUTO_COLS + ["ownername"]), "$where": "unitsres >= 5"})
    for r in rows:  # the owner name becomes one boolean here and is never written
        r["hdfc_owner_flag"] = bool(HDFC.search(r.pop("ownername", "") or ""))
    _json("pluto_res5.json", rows, url, m)


def f_hpd(m):
    url = NYC + "hg8x-zxpr.json"
    _json("hpd_production.json", socrata_rows(url, {"$select": ",".join(HPD_COLS)}), url, m)


def f_shd(m):
    data = _get(SHD_URL).content
    src = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
    keep = [i for i, h in enumerate(src[0]) if h not in SHD_DROP]
    buf = io.StringIO()
    csv.writer(buf, lineterminator=chr(10)).writerows([[row[i] for i in keep] for row in src])
    _write("shd_bbl_2026-05-05.csv", buf.getvalue().encode(), SHD_URL, len(src) - 1, m)
    m["shd_bbl_2026-05-05.csv"].update(source_sha256=hashlib.sha256(data).hexdigest(), dropped=sorted(SHD_DROP))
    d = _get(SHD_DICT).content
    _write("shd_bbl_dictionary_2026-05-05.xlsx", d, SHD_DICT, None, m)


def f_dac(m):
    url = NYS + "2e6c-s6fp.geojson"
    where = "county in(" + ",".join(f"'{c}'" for c in NYC_COUNTIES) + ")"
    gj = _get(url, {"$select": "the_geom,geoid,dac_designation,county", "$where": where, "$limit": 10000}).json()
    _write("dac_2023_nyc.geojson", json.dumps(gj).encode(), url, len(gj["features"]), m)


def f_boro(m):
    url = NYC + "gthc-hcne.geojson"
    gj = _get(url, {"$limit": 10}).json()
    _write("borough_boundaries.geojson", json.dumps(gj).encode(), url, len(gj["features"]), m)


def f_cline(m):
    url = NYC + "inkn-q76z.geojson"
    where = "boroughcode='1' and full_street_name in(" + ",".join(f"'{n}'" for n in CLINE_NAMES) + ")"
    gj = _get(url, {"$select": "the_geom,full_street_name,physicalid,rw_type,l_low_hn,l_high_hn", "$where": where,
                    "$limit": 5000}).json()
    _write("centerline_59_96.geojson", json.dumps(gj).encode(), url, len(gj["features"]), m)


STEPS = {"ll84": f_ll84, "pluto": f_pluto, "hpd": f_hpd, "shd": f_shd, "dac": f_dac, "boro": f_boro, "cline": f_cline}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", choices=list(STEPS))
    a = ap.parse_args()
    RAW.mkdir(parents=True, exist_ok=True)
    mp = RAW / "MANIFEST.json"
    manifest = json.loads(mp.read_text(encoding="utf-8")) if mp.exists() else {}
    for k in a.only or STEPS:
        STEPS[k](manifest)
        mp.write_text(json.dumps(manifest, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
