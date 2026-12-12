"""DEP CATS boiler records x PLUTO / Furman SHD / HPD / LL84: oil boilers in small regulated or HDFC buildings that LL84
misses, and the LL84 gas-in-oil-building reconciliation (cooking gas vs dual-fuel boiler).

    python build/audit/cats_join.py fetch         # CATS (f4rp-2kvy) + PLUTO floor area into build/audit/cats/raw/
    python -I build/audit/cats_join.py count      # writes the cats section of build/audit/AMEEPE_COUNT.md

Inputs: build/audit/cats/raw/ (this script's fetch; gitignored) and build/audit/ameepe/raw/ (ameepe_fetch.py). Only
non-PII columns are requested ($select CATS_COLS): never ownername, premisename, house or street. PLUTO is narrowed to
floor-area columns; its owner name was already reduced to one boolean (hdfc_owner_flag) by ameepe_fetch.py.

The section between <!-- cats:begin --> and <!-- cats:end --> holds counts and aggregate tables only, no BBL lists.

The join helpers here (BBL normalisation, CATS fuel classes, the eligibility flags ameepe_count.py uses) are imported by
dob_prefile.py, so both reports read one definition.

Rule read: handoff/v0.3 MF-ELIG-003 (5+ units, regulated affordable or HDFC co-op, oil for heating). The A-MF-AMEEPE-SCOPE
reading (handoff/v0.3/ambiguity_log.md) treats dual-fuel (oil + gas) as not oil, so a CATS boiler permitted for oil
with gas as the other fuel is not eligible; an oil-only boiler in a building that also reports LL84 gas is read as oil
heat with gas for cooking.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE / "cats" / "raw"
AM = HERE / "ameepe" / "raw"
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

CATS_URL = "https://data.cityofnewyork.us/resource/f4rp-2kvy.json"
CATS_COLS = ["requestid", "applicationid", "requesttype", "borough", "bin", "block", "lot", "expirationdate", "make",
             "model", "burnermake", "burnermodel", "primaryfuel", "secondaryfuel", "quantity", "issuedate", "status"]
PLUTO_URL = "https://data.cityofnewyork.us/resource/64uk-42ks.json"
PLUTO_AREA_COLS = ["bbl", "bldgarea", "lotarea", "resarea", "numfloors", "unitsres", "numbldgs", "version"]
TODAY = "2026-12-09"
LL84_SF = 25000  # LL84 covers buildings over 25,000 gross sq ft (and lots with over 100,000 sq ft combined)
# CATS coverage, from DEP's own filing-requirements sheet (fetched and read 2026-12-09; verbatim quotes)
DEP_APPLIC = {
    "url": "https://www.nyc.gov/assets/dep/downloads/pdf/air/cats/cats-boiler-filing-applicability.pdf",
    "rev": "Rev. 2/2022", "fetched": "2026-12-09",
    "q_reg1": "Boiler Registration I – 350,000 BTU/hr to less than 2.8 million BTU/hr heat input",
    "q_permit": "Boiler Work Permit / Certificate of Operation – 4.2 million BTU/hr and above",
    "q_exception": "less than 350,000 BTU/hr each but combined have a heat input equal to 350,000 BTU/hr or greater "
                   "must be registered in a single registration",
}

BORO = {"1": "MN", "2": "BX", "3": "BK", "4": "QN", "5": "SI"}
BORO_CODE = {"MANHATTAN": "1", "MN": "1", "NEW YORK": "1", "BRONX": "2", "BX": "2", "BROOKLYN": "3", "BK": "3",
             "KINGS": "3", "QUEENS": "4", "QN": "4", "STATEN ISLAND": "5", "SI": "5", "RICHMOND": "5"}
OIL_FUELS = {"NO2FUEL", "NO2FUELB2", "NO4FUEL", "NO6FUEL"}
GAS_FUELS = {"NATURALGAS"}
DEAD = re.compile(r"cancel|withdraw|reject|deni|void|expired|inactive|revoked|disapprov", re.I)


# ------------------------------------------------------------------------------------------------------- join keys

def norm_bbl(borough, block, lot) -> str | None:
    """Ten-digit BBL from a borough (code or name) and block / lot, or None."""
    b = str(borough or "").strip().upper()
    code = b if b in BORO else BORO_CODE.get(b)
    blk = re.sub(r"\D", "", str(block or ""))
    lt = re.sub(r"\D", "", str(lot or ""))
    if not code or not blk or not lt or len(blk) > 5 or len(lt) > 4 or int(blk) == 0:
        return None
    return code + blk.zfill(5) + lt.zfill(4)


def bbl10(x) -> str | None:
    d = str(x or "").split(".")[0].strip()
    return d if len(d) == 10 and d.isdigit() and d[0] in BORO else None


# ------------------------------------------------------------------------------------------------------ CATS fuels

def fuel_token(x) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(x or "").upper())


def cats_record_class(row: dict) -> str:
    """One CATS record: oil_only | dual | gas_only | other (no fuel, or a fuel outside oil / gas)."""
    p, s = fuel_token(row.get("primaryfuel")), fuel_token(row.get("secondaryfuel"))
    po, pg, so, sg = p in OIL_FUELS, p in GAS_FUELS, s in OIL_FUELS, s in GAS_FUELS
    if (po and sg) or (pg and so):
        return "dual"
    if po and (not s or so):
        return "oil_only"
    if pg and (not s or sg):
        return "gas_only"
    return "other"


def cats_current(row: dict, today: str = TODAY) -> bool:
    """Not cancelled / withdrawn / rejected and not past its expiration date (no expiration date counts as current)."""
    if DEAD.search(str(row.get("status") or "")):
        return False
    exp = str(row.get("expirationdate") or "")[:10]
    return not exp or exp >= today


def cats_by_bbl(rows: list, today: str = TODAY) -> dict:
    """BBL -> {"class": oil | dual | gas | mixed | other, "n_current", "n_all", counts by record class}.
    oil = only oil-only boilers among current records; dual = any current dual-fuel boiler; gas = only gas-only;
    mixed = separate oil-only and gas-only boilers; other = current records without a classifiable fuel."""
    per = defaultdict(lambda: {"n_all": 0, "n_current": 0, "oil_only": 0, "dual": 0, "gas_only": 0, "other": 0})
    for r in rows:
        b = norm_bbl(r.get("borough"), r.get("block"), r.get("lot"))
        if not b:
            continue
        d = per[b]
        d["n_all"] += 1
        if cats_current(r, today):
            d["n_current"] += 1
            d[cats_record_class(r)] += 1
    for d in per.values():
        if d["dual"]:
            d["class"] = "dual"
        elif d["oil_only"] and d["gas_only"]:
            d["class"] = "mixed"
        elif d["oil_only"]:
            d["class"] = "oil"
        elif d["gas_only"]:
            d["class"] = "gas"
        else:
            d["class"] = "other" if d["n_current"] else "none_current"
    return dict(per)


# ------------------------------------------------------------------------------------------------------ context

def num(x) -> float:
    try:
        v = float(x)
        return v if v == v else 0.0
    except (TypeError, ValueError):
        return 0.0


def ll84_fuel(oil: float, gas: float, prop: float, steam: float) -> dict:
    """ameepe_count.py's tiers for one property (or BBL): oil_only / oil_dominant / oil_minor, and the central reading
    (oil heat when >= 90% of combustion fuel is oil and the tier isn't oil_minor)."""
    if oil <= 0:
        return {"tier": "no_oil", "oil_share": 0.0, "oil_heat_central": False, "has_gas": gas > 0}
    comb = oil + gas + prop
    tier = "oil_only" if gas <= 0 and prop <= 0 and steam <= 0 else ("oil_dominant" if oil / comb >= 0.5 else "oil_minor")
    share = oil / comb
    return {"tier": tier, "oil_share": round(share, 3), "oil_heat_central": tier != "oil_minor" and share >= 0.9,
            "has_gas": gas > 0}


def load_ctx(am: Path = AM, cats_raw: Path = RAW) -> dict:
    """Everything the joins need, keyed on ten-digit BBL. No names or addresses are read."""
    from ameepe_count import OIL, bbls  # the LL84 oil columns and multi-BBL parser, one definition
    pluto = {bbl10(r["bbl"]): r for r in json.loads((am / "pluto_res5.json").read_text(encoding="utf-8"))}
    pluto.pop(None, None)
    area = {}
    ap = cats_raw / "pluto_area.json"
    if ap.exists():
        area = {bbl10(r["bbl"]): r for r in json.loads(ap.read_text(encoding="utf-8"))}
        area.pop(None, None)
    shd = {r["bbl"]: r for r in csv.DictReader(open(am / "shd_bbl_2026-05-05.csv", encoding="utf-8"))}
    hpd = defaultdict(int)
    for r in json.loads((am / "hpd_production.json").read_text(encoding="utf-8")):
        b = bbl10(r.get("bbl"))
        if b:
            hpd[b] += 1
    ll84 = defaultdict(lambda: {"oil": 0.0, "gas": 0.0, "prop": 0.0, "steam": 0.0, "n": 0, "gfa": 0.0})
    for r in json.loads((am / "ll84_2025.json").read_text(encoding="utf-8")):
        if "Long Island" in (r.get("electric_distribution_utility") or ""):
            continue
        for b in bbls(r.get("nyc_borough_block_and_lot")):
            d = ll84[b]
            d["oil"] += sum(num(r.get(k)) for k in OIL)
            d["gas"] += num(r.get("natural_gas_use_kbtu"))
            d["prop"] += num(r.get("propane_use_kbtu"))
            d["steam"] += num(r.get("district_steam_use_kbtu"))
            d["gfa"] = max(d["gfa"], num(r.get("property_gfa_self_reported")))
            d["n"] += 1
    cats_rows = []
    cp = cats_raw / "cats_permits.json"
    if cp.exists():
        cats_rows = json.loads(cp.read_text(encoding="utf-8"))
    return {"pluto": pluto, "area": area, "shd": shd, "hpd": dict(hpd), "ll84": dict(ll84),
            "cats": cats_by_bbl(cats_rows), "cats_rows": len(cats_rows)}


def eligibility(ctx: dict, b: str) -> dict:
    """The flags ameepe_count.py uses, for one BBL: regulated (active SHD affordability program or any HPD production
    record), HDFC (PLUTO owner-name flag), NYCHA public housing, plus fuel from LL84 and CATS."""
    from ameepe_count import NYCHA_PH, REG_PROGS, active
    p = ctx["pluto"].get(b)
    s = ctx["shd"].get(b)
    reg_progs = sorted(x for x in REG_PROGS if s and active(s, x))
    hpd_hit = b in ctx["hpd"]
    l = ctx["ll84"].get(b)
    lf = ll84_fuel(l["oil"], l["gas"], l["prop"], l["steam"]) if l else None
    c = ctx["cats"].get(b)
    a = ctx["area"].get(b) or {}
    bldgarea = num(a.get("bldgarea")) if a else None
    return {
        "bbl": b, "in_pluto_res5": p is not None,
        "units": int(num(p.get("unitsres"))) if p else None,
        "numbldgs": int(num(p.get("numbldgs"))) if p else None,
        "year_built": int(num(p.get("yearbuilt"))) or None if p else None,
        "res_area": int(num(p.get("resarea"))) if p else None,
        "bldgclass": p.get("bldgclass") if p else None,
        "bldgarea": int(bldgarea) if bldgarea is not None else None,
        "small": bldgarea is not None and 0 < bldgarea < LL84_SF,
        "regulated": bool(reg_progs) or hpd_hit, "reg_programs": reg_progs, "hpd_production": hpd_hit,
        "hdfc": bool(p.get("hdfc_owner_flag")) if p else False,
        "nycha": bool(s and active(s, NYCHA_PH)),
        "in_ll84": l is not None, "ll84": lf,
        "cats": c["class"] if c else None, "cats_n_current": c["n_current"] if c else 0,
    }


def fuel_reading(e: dict) -> str:
    """oil | dual | gas | mixed_ll84 | unknown. CATS decides when it has a current classifiable record (dual-fuel is
    not oil, A-MF-AMEEPE-SCOPE); otherwise LL84's central tier; otherwise unknown."""
    c = e.get("cats")
    if c in ("dual", "mixed"):
        return "dual"
    if c == "oil":
        return "oil"
    if c == "gas":
        return "gas"
    lf = e.get("ll84")
    if lf:
        if lf["oil_heat_central"]:
            return "oil"
        if lf["tier"] == "no_oil":
            return "gas"
        return "mixed_ll84"
    return "unknown"


# ------------------------------------------------------------------------------------------------------- fetch

def _get(url, params, tries=4):
    import requests
    last = None
    for i in range(tries):
        try:
            r = requests.get(url, params=params, headers={"User-Agent": "stackcheck"}, timeout=180)
            r.raise_for_status()
            return r
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 * (i + 1))
    raise RuntimeError(f"{url}: {last}")


def _pages(url, params, page=50000):
    out, off = [], 0
    while True:
        rows = _get(url, dict(params, **{"$limit": page, "$offset": off})).json()
        out += rows
        if len(rows) < page:
            return out
        off += page


def _write(name, rows, url, query, manifest, **extra):
    data = json.dumps(rows, separators=(",", ":")).encode()
    (RAW / name).write_bytes(data)
    manifest[name] = dict({"url": url, "query": query,
                           "retrieved": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                           "rows": len(rows), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}, **extra)
    print(f"{name}: {len(rows)} rows")


def fetch():
    RAW.mkdir(parents=True, exist_ok=True)
    mp = RAW / "MANIFEST.json"
    manifest = json.loads(mp.read_text(encoding="utf-8")) if mp.exists() else {}
    probe = _get(CATS_URL, {"$select": "count(requestid) as n"}).json()
    # the same resource through its CSV and OData v4 views, one non-PII column each, and the dataset metadata (no rows)
    csv_probe = _get(CATS_URL.replace(".json", ".csv"), {"$select": "requestid", "$limit": 1}).text.strip()
    odata = _get("https://data.cityofnewyork.us/api/odata/v4/f4rp-2kvy", {"$select": "requestid", "$top": 1}).json()
    meta = _get("https://data.cityofnewyork.us/api/views/f4rp-2kvy.json", {}).json()
    col = next((c for c in meta.get("columns", []) if c.get("fieldName") == "requestid"), {})
    probes = {"csv_lines": len(csv_probe.splitlines()), "odata_rows": len(odata.get("value", [])),
              "metadata_requestid_non_null": (col.get("cachedContents") or {}).get("non_null"),
              "metadata_rows_updated": datetime.fromtimestamp(meta.get("rowsUpdatedAt", 0), timezone.utc).date().isoformat()}
    q = {"$select": ",".join(CATS_COLS), "$order": "requestid"}
    _write("cats_permits.json", _pages(CATS_URL, q), CATS_URL, q, manifest, count_probe=probe, probes=probes,
           note="SODA2 resource endpoint; $select excludes ownername, premisename, house, street")
    q = {"$select": ",".join(PLUTO_AREA_COLS), "$where": "unitsres >= 5", "$order": "bbl"}
    _write("pluto_area.json", _pages(PLUTO_URL, q), PLUTO_URL, q, manifest)
    mp.write_text(json.dumps(manifest, indent=1), encoding="utf-8")


# ------------------------------------------------------------------------------------------------------- count

BEGIN, END = "<!-- cats:begin -->", "<!-- cats:end -->"


def _boro_table(rows, cols):
    """rows: list of (borough, dict of counters); cols: [(header, key)]."""
    L = ["| borough | " + " | ".join(h for h, _ in cols) + " |", "|---" * (len(cols) + 1) + "|"]
    tot = Counter()
    for b in ("MN", "BX", "BK", "QN", "SI"):
        c = rows.get(b, Counter())
        tot.update(c)
        L.append(f"| {b} | " + " | ".join(f"{c[k]:,}" for _, k in cols) + " |")
    L.append("| **total** | " + " | ".join(f"**{tot[k]:,}**" for _, k in cols) + " |")
    return L


def section(ctx: dict, manifest: dict) -> list[str]:
    n_cats = ctx["cats_rows"]
    probe = (manifest.get("cats_permits.json") or {}).get("count_probe")
    retrieved = (manifest.get("cats_permits.json") or {}).get("retrieved", "never")
    # the universe CATS would be searched in: 5+ unit lots, regulated or HDFC, not NYCHA public housing
    uni = defaultdict(Counter)
    oil_small = defaultdict(Counter)
    for b, p in ctx["pluto"].items():
        e = eligibility(ctx, b)
        if not (e["regulated"] or e["hdfc"]) or e["nycha"]:
            continue
        bo = BORO[b[0]]
        u = uni[bo]
        u["lots"] += 1
        u["units"] += e["units"] or 0
        if e["bldgarea"] is None:
            u["no_area"] += 1
        if e["small"]:
            u["small"] += 1
            u["small_units"] += e["units"] or 0
            if not e["in_ll84"]:
                u["small_not_ll84"] += 1
                u["small_not_ll84_units"] += e["units"] or 0
                if e["hdfc"]:
                    u["small_not_ll84_hdfc"] += 1
                if e["cats"] is not None:
                    u["small_not_ll84_cats"] += 1
                f = fuel_reading(e)
                oil_small[bo][f] += 1
                if f == "oil":
                    oil_small[bo]["oil_units"] += e["units"] or 0
        elif not e["in_ll84"] and e["bldgarea"] and e["bldgarea"] >= LL84_SF:
            u["large_not_ll84"] += 1
    # LL84 gas in oil buildings (regulated / HDFC, central or wider tier), and what CATS says about them
    rec = defaultdict(Counter)
    for b, l in ctx["ll84"].items():
        if b not in ctx["pluto"]:
            continue
        e = eligibility(ctx, b)
        if not (e["regulated"] or e["hdfc"]) or e["nycha"]:
            continue
        lf = e["ll84"]
        if lf["tier"] == "no_oil":
            continue
        bo = BORO[b[0]]
        key = "central" if lf["oil_heat_central"] else "wider"
        rec[bo][f"{key}_lots"] += 1
        if lf["has_gas"]:
            rec[bo][f"{key}_gas"] += 1
            c = e["cats"]
            rec[bo][f"{key}_gas_cats_{c or 'none'}"] += 1

    L = [BEGIN, "## CATS boilers: small buildings LL84 misses, and gas in oil buildings", "",
         "Generated by `build/audit/cats_join.py` (DEP Clean Air Tracking System permits, data.cityofnewyork.us",
         "f4rp-2kvy, non-PII columns only). Counts and aggregates only; no BBL lists.", ""]
    pr = (manifest.get("cats_permits.json") or {}).get("probes") or {}
    if n_cats == 0:
        L += ["**CATS returned no rows.** On " + retrieved[:10] + " the SODA2 resource endpoint answered "
              f"`count(requestid)` = {(probe or [{}])[0].get('n', 'n/a')} and an empty page for the column list "
              f"below; the CSV view returned {pr.get('csv_lines', 'n/a')} line (the header) and the OData v4 view "
              f"{pr.get('odata_rows', 'n/a')} rows. The dataset's metadata still lists "
              f"{int(pr.get('metadata_requestid_non_null') or 0):,} non-null request ids, rows last updated "
              f"{pr.get('metadata_rows_updated', 'n/a')}, so the published table looks",
              "mid-reload rather than retired. The full export (`rows.csv`) can't take a column list and carries owner",
              "name, premise name and street address, so it is not used. Everything below that needs a boiler fuel",
              "is therefore **not computable today**; the join is written and tested (`build/tests/test_bbl_ext.py`)",
              "and a rerun of `cats_join.py fetch && cats_join.py count` fills it in.", ""]
    else:
        L += [f"CATS rows fetched: {n_cats:,} ({retrieved[:10]}); BBLs with a CATS record: {len(ctx['cats']):,}.", ""]
    L += ["### The universe CATS would be searched in", "",
          "PLUTO lots with 5+ residential units that are regulated (active Furman SHD affordability program or an HPD",
          "production record) or HDFC-owned (PLUTO owner-name flag), NYCHA public housing excluded. Small = PLUTO",
          f"building area under {LL84_SF:,} sq ft (LL84's single-building threshold). \"Not in LL84\" = no LL84 2025",
          "property lists the BBL.", ""]
    L += _boro_table(uni, [("lots", "lots"), ("units", "units"), ("small", "small"), ("small, not in LL84", "small_not_ll84"),
                           ("their units", "small_not_ll84_units"), ("of which HDFC", "small_not_ll84_hdfc"),
                           ("with a CATS record", "small_not_ll84_cats")])
    big = sum(c["large_not_ll84"] for c in uni.values())
    noa = sum(c["no_area"] for c in uni.values())
    L += ["", f"{big:,} lots at or over {LL84_SF:,} sq ft are also absent from LL84 2025 (non-filers, or multi-building",
          f"lots whose buildings each fall under the threshold). {noa:,} lots have no PLUTO building area and are",
          "counted in neither group.", ""]
    L += ["### Small regulated / HDFC buildings outside LL84 with an oil boiler", ""]
    if n_cats == 0:
        L += ["Not computable: the oil-boiler test is the CATS fuel, and CATS returned no rows. The ceiling is the",
              "\"small, not in LL84\" column above (every one of those lots, if every one burned oil).", ""]
    else:
        L += _boro_table(oil_small, [("CATS oil only", "oil"), ("their units", "oil_units"), ("dual-fuel", "dual"),
                                     ("gas", "gas"), ("no CATS fuel", "unknown")])
        L += [""]
    L += ["### LL84 gas use in regulated / HDFC oil buildings", "",
          "Central = ameepe_count.py's central tier (oil >= 90% of combustion fuel). Wider = any other LL84 oil use.",
          "LL84 can't tell building-metered cooking gas from a dual-fuel boiler; CATS can: an oil-only boiler means",
          "the gas is cooking (oil heat, AMEEP-E eligible), an oil + gas boiler means dual-fuel (not eligible under",
          "A-MF-AMEEPE-SCOPE).", ""]
    cols = [("central lots", "central_lots"), ("central with gas", "central_gas"),
            ("CATS oil-only", "central_gas_cats_oil"), ("CATS dual-fuel", "central_gas_cats_dual"),
            ("no CATS record", "central_gas_cats_none"), ("wider lots", "wider_lots"), ("wider with gas", "wider_gas")]
    L += _boro_table(rec, cols)
    L += ["", "Counts are lots (BBLs), not LL84 properties, so they don't tie exactly to the property tables above.", ""]
    L += ["### CATS coverage limits", "",
          f"- **What is registered.** DEP's filing-requirements sheet ({DEP_APPLIC['url']}, {DEP_APPLIC['rev']},",
          f"  fetched {DEP_APPLIC['fetched']}) starts registration at \"{DEP_APPLIC['q_reg1']}\", registrations run",
          f"  three years, and \"{DEP_APPLIC['q_permit']}\" need a work permit. Smaller boilers enter CATS only when one",
          f"  owner's boilers in one building sum past the threshold (\"{DEP_APPLIC['q_exception']}\"). A walk-up's",
          "  single small boiler may simply be absent, so absence from CATS is not evidence of gas.",
          "- **Expired and cancelled records.** A record counts as current only if its status doesn't read as",
          "  cancelled / withdrawn / rejected / expired and its expiration date is today or later (or blank). An",
          "  oil boiler whose registration lapsed is not counted as current oil.",
          "- **Fuel is as permitted, not as burned.** A dual-fuel permit doesn't say how much of each fuel is used.",
          "- **Join key is borough + block + lot** (CATS also carries BIN). Condo and multi-building lots join at",
          "  the lot.",
          "", "| file | rows | sha256 (first 16) | url | retrieved |", "|---|---|---|---|---|"]
    L += [f"| {k} | {v.get('rows')} | {v['sha256'][:16]} | {v['url']} | {v['retrieved'][:10]} |" for k, v in manifest.items()]
    L += [END]
    return L


def count():
    ctx = load_ctx()
    mp = RAW / "MANIFEST.json"
    manifest = json.loads(mp.read_text(encoding="utf-8")) if mp.exists() else {}
    block = "\n".join(section(ctx, manifest))
    path = HERE / "AMEEPE_COUNT.md"
    text = path.read_text(encoding="utf-8")
    if BEGIN in text and END in text:
        pre, rest = text.split(BEGIN, 1)
        post = rest.split(END, 1)[1]
        text = pre + block + post
    elif "\n## Sources" in text:
        pre, post = text.split("\n## Sources", 1)
        text = pre + "\n" + block + "\n\n## Sources" + post
    else:
        text = text.rstrip("\n") + "\n\n" + block + "\n"
    path.write_text(text, encoding="utf-8")
    print(block)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "count"])
    a = ap.parse_args()
    fetch() if a.cmd == "fetch" else count()


if __name__ == "__main__":
    main()
