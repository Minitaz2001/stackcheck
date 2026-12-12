"""P6 live intake, public half: an address or BBL -> a BuildingState with `public` filled and `private` all UNKNOWN.

    GeoSearch (address -> BBL) -> PLUTO 64uk-42ks -> LL84 5zyy-y8am -> pinned LL97 CBL 2026 workbook
      -> the same raw-fixture shape tools/capture_fixtures.py records -> enrich.enrich() -> template(as_of).public

The raw responses are written beside the state (`<out>.fetch.json`) and the state's provenance points at that file, so
a fetched lot is as hermetic as a golden vector: re-running enrich on the recorded file reproduces `public` exactly.

Zones follow POL-ZONES: never guessed from zip or street. The Manhattan centerline zones come from --mn-zone (you looked
at the map) and are FALSE outside Manhattan by definition; coned_jamaica_network is FALSE outside Queens and otherwise
--jamaica or UNKNOWN; the ICAP special commercial abatement area and DAC are --icap-scaa / --dac or UNKNOWN.

Network access goes through one injectable `get(url, params) -> (json, full_url)` so tests replay recorded responses.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from .enrich import enrich

GEOSEARCH = "https://geosearch.planninglabs.nyc/v2/search"
PLUTO = "https://data.cityofnewyork.us/resource/64uk-42ks.json"
LL84 = "https://data.cityofnewyork.us/resource/5zyy-y8am.json"
# Explicit non-PII $select: the columns enrich.enrich() and this module read, never ownername or any other name field.
PLUTO_FIELDS = ["bbl", "version", "borough", "address", "zipcode", "bldgclass", "landuse", "bldgarea", "resarea",
                "comarea", "officearea", "retailarea", "numbldgs", "unitsres", "assesstot", "exempttot", "yearbuilt",
                "latitude", "longitude"]
PLUTO_PINNED = "26v3"  # the PLUTO release the corpus was captured against (handoff/v0.1 sources)

LL84_FIELDS = ["report_year", "property_id", "property_name", "nyc_borough_block_and_lot", "nyc_building_identification",
               "primary_property_type", "list_of_all_property_use", "largest_property_use_type", "largest_property_use_type_1",
               "_2nd_largest_property_use", "_2nd_largest_property_use_1", "_3rd_largest_property_use", "_3rd_largest_property_use_1",
               "property_gfa_self_reported", "property_gfa_calculated", "number_of_buildings",
               "electricity_use_grid_purchase", "electricity_use_grid_purchase_1", "natural_gas_use_kbtu",
               "fuel_oil_2_use_kbtu", "fuel_oil_4_use_kbtu", "district_steam_use_kbtu", "annual_maximum_demand_kw",
               "annual_maximum_demand_mm", "electric_distribution_utility", "total_location_based_ghg", "site_eui_kbtu_ft"]

MN_ZONES = {"south59": (True, True), "59to96": (True, False), "north96": (False, False)}  # (south of 96th, south of 59th)
BOROUGH_DIGIT = {"1": "MN", "2": "BX", "3": "BK", "4": "QN", "5": "SI"}
_BBL = re.compile(r"^([1-5])[-/ ](\d{1,5})[-/ ](\d{1,4})$")

Getter = Callable[[str, dict], tuple]


class FetchError(RuntimeError):
    pass


def http_get(url: str, params: dict, tries: int = 4, timeout: int = 90) -> tuple:
    """The live getter: JSON GET with backoff. No identifying headers beyond a generic client name."""
    import requests
    full = url + "?" + urllib.parse.urlencode(params)
    last = None
    for i in range(tries):
        try:
            r = requests.get(url, params=params, timeout=timeout, headers={"User-Agent": "stackcheck"})
            r.raise_for_status()
            return r.json(), full
        except Exception as ex:  # network, 5xx, bad JSON
            last = ex
            time.sleep(2 * (i + 1))
    raise FetchError(f"query failed after {tries} tries: {full} ({last})")


def parse_bbl(text: str) -> str | None:
    """A 10-digit BBL ('1012750050', '1-01275-0050', '1/1275/50') or None if the text is an address."""
    t = text.strip()
    if len(t) == 10 and t.isdigit() and t[0] in "12345":
        return t
    m = _BBL.match(t)
    if not m:
        return None
    b, block, lot = m.groups()
    return f"{b}{int(block):05d}{int(lot):04d}"


def geosearch(address: str, get: Getter) -> dict:
    data, url = get(GEOSEARCH, {"text": address, "size": 1})
    feats = data.get("features") or []
    if not feats:
        raise FetchError(f"GeoSearch found nothing for {address!r}")
    p = feats[0].get("properties", {})
    bbl = ((p.get("addendum") or {}).get("pad") or {}).get("bbl")
    if not bbl:
        raise FetchError(f"GeoSearch matched {p.get('label')!r} but returned no BBL (not a tax lot?)")
    return {"bbl": bbl, "label": p.get("label"), "borough": p.get("borough"), "confidence": p.get("confidence"),
            "match_type": p.get("match_type"), "bin": (p["addendum"]["pad"]).get("bin"), "query": url}


def cbl_rows(bbl: str, workbook: Path) -> list[dict]:
    import openpyxl
    # The 2026 publication formats nearly a million trailing rows. Its last populated BBL is on
    # row 61,149. Restrict only these exact bytes; later releases and replacement workbooks scan in full.
    with Path(workbook).open("rb") as src:
        digest = hashlib.sha256()
        for block in iter(lambda: src.read(1 << 20), b""):
            digest.update(block)
        last = 61149 if digest.hexdigest() == "5593fd422fa4688fb48c50263ade31215a8e671b33cdd119a46fe668a6dd780a" else None
        src.seek(0)
        wb = openpyxl.load_workbook(src, read_only=True)
        try:
            hdr, out = None, []
            for row in wb["Sustainability_CBL"].iter_rows(max_row=last, values_only=True):
                if row[0] == "BBL":
                    hdr = [str(h).strip() for h in row]
                elif hdr and row[0] is not None and str(row[0]) == bbl:
                    out.append(dict(zip(hdr, [str(v) if v is not None else None for v in row])))
            return out
        finally:
            wb.close()


def capture(bbl: str, get: Getter, workbook, captured_at: str | None = None) -> dict:
    """The raw fixture, same shape as handoff/v0.1/test_vectors/fixtures/<bbl>.json."""
    sel = ",".join(PLUTO_FIELDS)
    pluto, pu = get(PLUTO, {"$select": sel, "bbl": bbl + ".00000000"})
    if not pluto:
        pluto, pu = get(PLUTO, {"$select": sel, "$where": f"bbl={bbl}"})
    ll84, lu = get(LL84, {"$select": ",".join(LL84_FIELDS), "$where": f"nyc_borough_block_and_lot like '%{bbl}%'",
                          "$order": "report_year DESC", "$limit": 10})
    return {"bbl": bbl, "captured_at": captured_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "sources": {"pluto": {"doc_id": "opendata_pluto_meta", "query": pu, "rows": pluto},
                        "ll84": {"doc_id": "opendata_ll84_meta", "query": lu, "rows": ll84},
                        "cbl26": {"doc_id": "ll97_cbl26", "rows": workbook(bbl) if callable(workbook) else cbl_rows(bbl, workbook)}}}


def _yn(x):
    return None if x is None else {"yes": True, "no": False, "y": True, "n": False, "true": True, "false": False}[x.lower()]


def zones_for(borough: str | None, mn_zone: str | None = None, jamaica: str | None = None,
              dac: str | None = None, icap_scaa: str | None = None) -> dict:
    """POL-ZONES. Only definitional facts are derived (a non-Manhattan lot is not south of a Manhattan centerline;
    a lot outside Queens is not on the Jamaica network); everything else is the flag or UNKNOWN."""
    if mn_zone is not None and borough != "MN":
        raise FetchError(f"--mn-zone is for Manhattan lots; this lot is in {borough}")
    if jamaica is not None and borough not in ("QN", None):
        raise FetchError(f"--jamaica is for Queens lots; this lot is in {borough}")
    if borough == "MN":
        s96, s59 = MN_ZONES[mn_zone] if mn_zone else (None, None)
    else:
        s96, s59 = (False, False) if borough else (None, None)
    return {"mn_south_of_96th_centerline": s96, "mn_south_of_59th_centerline": s59,
            "icap_special_commercial_abatement_area": _yn(icap_scaa),
            "coned_jamaica_network": (_yn(jamaica) if borough == "QN" else (False if borough else None)),
            "nys_disadvantaged_community": _yn(dac)}


def fetch(target: str, as_of: str, template: Callable[[str], dict], workbook, get: Getter = http_get,
          fixture_rel: str = "lot.fetch.json", captured_at: str | None = None, **zone_flags) -> tuple[dict, dict, dict]:
    """-> (state, raw fixture, report). `template(as_of)` gives the blank state (private all null); `workbook` is the
    pinned CBL .xlsx, or a callable bbl -> rows (tests)."""
    report: dict = {"target": target}
    bbl = parse_bbl(target)
    if bbl is None:
        g = geosearch(target, get)
        bbl = g["bbl"]
        report["geosearch"] = g
    report["bbl"] = bbl
    fx = capture(bbl, get, workbook, captured_at)
    if "geosearch" in report:
        fx["sources"]["geosearch"] = {"doc_id": "geosearch_pad", "query": report["geosearch"]["query"],
                                      "match": {k: report["geosearch"][k] for k in ("label", "confidence", "match_type", "bin")}}
    pluto = (fx["sources"]["pluto"]["rows"] or [{}])[0]
    if not pluto:
        raise FetchError(f"PLUTO has no row for BBL {bbl}")
    report["pluto_version"] = pluto.get("version")
    if pluto.get("version") and pluto["version"] != PLUTO_PINNED:
        report.setdefault("warnings", []).append(
            f"PLUTO is release {pluto['version']}; the corpus is pinned to {PLUTO_PINNED}. Values may differ from the golden vectors.")
    borough = pluto.get("borough") or BOROUGH_DIGIT.get(bbl[0])
    zones = zones_for(borough, **zone_flags)
    unknown = [k for k, v in zones.items() if v is None]
    if unknown:
        report.setdefault("warnings", []).append("zones left UNKNOWN (POL-ZONES; pass the flag once verified): " + ", ".join(unknown))
    report["ll84_years"] = [r.get("report_year") for r in fx["sources"]["ll84"]["rows"]]
    report["on_cbl"] = any(r.get("On LL97 CBL (Y/N)") == "Y" for r in fx["sources"]["cbl26"]["rows"])
    state = template(as_of)
    state["public"] = enrich(fx, zones, fixture_rel)
    return state, fx, report


def summary(report: dict, state: dict) -> str:
    pub = state["public"]
    lines = [f"BBL {report['bbl']}  {pub.get('address')}  ({pub.get('borough')})"]
    if "geosearch" in report:
        g = report["geosearch"]
        lines.append(f"  geosearch: {g['label']}  confidence {g['confidence']}  match {g['match_type']}  — check this is the lot you meant")
    lines.append(f"  PLUTO {report.get('pluto_version')}  ·  LL84 years {report['ll84_years'] or 'none'}  ·  "
                 f"on LL97 CBL: {'yes' if report['on_cbl'] else 'no'}")
    for w in report.get("warnings", []):
        lines.append(f"  warning: {w}")
    lines.append("  private.* is UNKNOWN: fill it by hand, or `stackcheck ingest` a bill and a quote")
    return "\n".join(lines)


if __name__ == "__main__":  # pragma: no cover
    print(json.dumps(parse_bbl(sys.argv[1])))
