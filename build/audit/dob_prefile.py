"""DOB NOW Build pre-permit mechanical filings x v0.3 multifamily stake: what a building forfeits if work starts before
the Notice to Proceed.

    python build/audit/dob_prefile.py fetch     # DOB NOW (w9ak-ipjd) into build/audit/dob/raw/ (gitignored)
    python -I build/audit/dob_prefile.py build  # join, certify, write the committed outputs

Inputs (all BBL-level, no PII): build/audit/dob/raw/ (this script's fetch), build/audit/ameepe/raw/ (ameepe_fetch.py:
PLUTO 5+ units, LL84 2025, Furman SHD, HPD production, DAC and Manhattan zone polygons), build/audit/cats/raw/
(cats_join.py: PLUTO floor area, CATS boilers). Only the columns in DOB_COLS are requested from DOB NOW: no applicant,
owner, filing representative, address, coordinates or job description.

Writes:
  build/audit/DOB_PREFILE_CLIFFS.md        counts, funnel, statuses used, ranked top table (anon ids only)
  build/audit/dob/dob_prefile_top100.csv   ranked by certified floor stake; anon_id, no BBL / BIN / address / names
  build/audit/dob/raw/salt.txt             random salt for anon_id (gitignored)
  build/audit/dob/raw/bbl_key.csv          anon_id -> BBL for every id in the committed outputs (gitignored)

The stake is certified under the S3 contract: opt.search proposes the comprehensive bundle, and the figure that leaves
this script is solve.py's (floor / planning / upside) for a concrete BuildingState that also went through intake.py,
via cliff_arb.certify_state. The pre-NTP counterfactual (install start before NTP) is certified the same way. The rule
that makes pre-NTP work ineligible is the FATAL chronological prerequisite mf_ntp_issued <= equipment_install_start on
MF-PAYC-001 and MF-PAYE-001 (handoff/v0.3/rules/coned_mf.yaml), citing the manual p7: "New equipment cannot be
installed before a Notice to Proceed is issued."
"""
from __future__ import annotations

import argparse
import copy
import csv
import dataclasses
import hashlib
import json
import secrets
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE / "dob" / "raw"
OUT = HERE / "dob"
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

URL = "https://data.cityofnewyork.us/resource/w9ak-ipjd.json"
DOB_COLS = ["job_filing_number", "filing_status", "borough", "block", "lot", "bin", "bbl", "building_type",
            "existing_stories", "existing_dwelling_units", "proposed_dwelling_units", "initial_cost", "filing_date",
            "current_status_date", "first_permit_date", "approved_date", "mechanical_systems_work_type_",
            "boiler_equipment_work_type_", "job_type", "census_tract", "nta", "council_district", "postcode",
            "filing_review_type"]
YEAR_START = "2026-01-01T00:00:00"
WHERE_2026_MECH = (f"filing_date >= '{YEAR_START}' AND "
                   "(mechanical_systems_work_type_ = 'YES' OR boiler_equipment_work_type_ = 'YES')")


# ---------------------------------------------------------------------------------------------------------- fetch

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


def _pages(url, params, page=20000):
    out, off = [], 0
    while True:
        rows = _get(url, dict(params, **{"$limit": page, "$offset": off})).json()
        out += rows
        if len(rows) < page:
            return out
        off += page


def _write(name, rows, url, query, manifest):
    data = json.dumps(rows, separators=(",", ":")).encode()
    (RAW / name).write_bytes(data)
    manifest[name] = {"url": url, "query": query, "retrieved": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                      "rows": len(rows), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    print(f"{name}: {len(rows)} rows")


def fetch():
    RAW.mkdir(parents=True, exist_ok=True)
    mp = RAW / "MANIFEST.json"
    manifest = json.loads(mp.read_text(encoding="utf-8")) if mp.exists() else {}
    q = {"$select": "filing_status,count(job_filing_number) as n", "$group": "filing_status", "$order": "n DESC"}
    _write("filing_status_values.json", _get(URL, dict(q, **{"$limit": 1000})).json(), URL, q, manifest)
    q = {"$select": "filing_status,count(job_filing_number) as n,count(first_permit_date) as n_permitted",
         "$where": WHERE_2026_MECH, "$group": "filing_status", "$order": "n DESC"}
    _write("filing_status_2026_mech.json", _get(URL, dict(q, **{"$limit": 1000})).json(), URL, q, manifest)
    q = {"$select": "boiler_equipment_work_type_,mechanical_systems_work_type_,count(job_filing_number) as n",
         "$group": "boiler_equipment_work_type_,mechanical_systems_work_type_"}
    _write("work_type_values.json", _get(URL, dict(q, **{"$limit": 1000})).json(), URL, q, manifest)
    q = {"$select": ",".join(DOB_COLS), "$where": WHERE_2026_MECH, "$order": "job_filing_number"}
    _write("dob_2026_mech.json", _pages(URL, q), URL, q, manifest)
    mp.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    fetch_pluto_other(manifest)
    mp.write_text(json.dumps(manifest, indent=1), encoding="utf-8")


def fetch_pluto_other(manifest):
    """PLUTO land use for the filing BBLs that aren't on a 5+ unit lot (pluto_res5.json), so the counted-not-ranked
    rows can say what they are (1-4 family, commercial, mixed). Non-PII columns only, by BBL batches."""
    from cats_join import AM, bbl10
    res5 = {bbl10(r["bbl"]) for r in json.loads((AM / "pluto_res5.json").read_text(encoding="utf-8"))}
    want = sorted({b for b in (filing_bbl(r) for r in json.loads((RAW / "dob_2026_mech.json").read_text(encoding="utf-8")))
                   if b and b not in res5})
    out = []
    for i in range(0, len(want), 150):
        chunk = want[i:i + 150]
        q = {"$select": ",".join(PLUTO_OTHER_COLS), "$where": "bbl in(" + ",".join(chunk) + ")",
             "$limit": 1000}
        out += _get(PLUTO_URL, q).json()
    _write("pluto_dob_other.json", out, PLUTO_URL,
           {"$select": ",".join(PLUTO_OTHER_COLS), "$where": f"bbl in (<{len(want)} filing BBLs not in pluto_res5>)"},
           manifest)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "build"])
    a = ap.parse_args()
    if a.cmd == "fetch":
        fetch()
    else:
        build()


DEAD_FILING = ("withdrawn", "denied")
TRACK_NOTE = {"ameepe": "AMEEP-E (regulated / HDFC, oil heat by CATS or LL84 central tier): MF-PAYE-001",
              "ameep": "AMEEP comprehensive via the documented-affordability proxy (regulated / HDFC, not oil): MF-PAYC-001"}


def filing_bbl(r):
    from cats_join import bbl10, norm_bbl
    return bbl10(r.get("bbl")) or norm_bbl(r.get("borough"), r.get("block"), r.get("lot"))


def pre_permit(r) -> bool:
    st = str(r.get("filing_status") or "").lower()
    return not r.get("first_permit_date") and not any(w in st for w in DEAD_FILING)


def anon(salt: str, bbl: str) -> str:
    import hmac
    return "D" + hmac.new(salt.encode(), bbl.encode(), hashlib.sha256).hexdigest()[:10].upper()


def _stake(track: str, du: int, hdfc: bool, cache: dict):
    """Certified floor / planning / upside MF payout for opt's max bundle, compliant vs install-before-NTP."""
    key = (track, du, hdfc)
    if key in cache:
        return cache[key]
    from stackcheck import opt
    from stackcheck.cliff_arb import certify_state, V03
    menu = cache.setdefault("_menu", opt.Menu(V03))
    c = opt.search(menu, opt.Building(du=du, track=track, steam=None), "max", time_limit=10.0)
    if c is None:
        cache[key] = None
        return None
    s = opt.to_state(menu, c)
    mf = s["private"]["multifamily"]
    if track == "ameep":   # regulated / HDFC on gas: eligible through the proxy, not a rent roll
        mf.update(affordable_proxy_documented=True, rent_roll_share_units_le_80ami=None)
    mf["hdfc_coop"] = hdfc
    pre = copy.deepcopy(s)
    ev = pre["private"]["events"]
    ntp = datetime.fromisoformat(ev["mf_ntp_issued"])
    ev["equipment_install_start"] = (ntp.date().fromordinal(ntp.date().toordinal() - 1)).isoformat()
    a, b = certify_state(s), certify_state(pre)
    pay = ("MF-PAYP-001", "MF-PAYC-001", "MF-PAYE-001", "MF-PAYM-001")
    tot = lambda cert, m: sum((cert.payouts[m].get(r, Decimal(0)) for r in pay), Decimal(0))
    out = {"bundle": sorted(c.measures), "paths": c.paths, "certified": a.ok and b.ok,
           "rules": {m: {r: str(v) for r, v in a.payouts[m].items() if r in pay} for m in a.payouts},
           "compliant": {m: tot(a, m) for m in ("floor", "planning", "upside")},
           "pre_ntp": {m: tot(b, m) for m in ("floor", "planning", "upside")}}
    out["stake"] = {m: out["compliant"][m] - out["pre_ntp"][m] for m in out["compliant"]}
    cache[key] = out
    return out


def build():
    from cats_join import eligibility, fuel_reading, load_ctx
    t0 = time.time()
    rows = json.loads((RAW / "dob_2026_mech.json").read_text(encoding="utf-8"))
    salt_p = RAW / "salt.txt"
    if not salt_p.exists():
        salt_p.write_text(secrets.token_hex(32), encoding="utf-8")
    salt = salt_p.read_text(encoding="utf-8").strip()
    funnel = Counter()
    funnel["2026 mechanical / boiler filings"] = len(rows)
    by_bbl = defaultdict(list)
    for r in rows:
        if not pre_permit(r):
            continue
        funnel["pre-permit (no first permit, not withdrawn / denied)"] += 1
        b = filing_bbl(r)
        if b:
            by_bbl[b].append(r)
        else:
            funnel["  no usable BBL"] += 1
    funnel["pre-permit lots (distinct BBL)"] = len(by_bbl)
    ctx = load_ctx()
    ranked, cache, other = [], {}, Counter()
    for b, rs in by_bbl.items():
        e = eligibility(ctx, b)
        if not e["in_pluto_res5"] or (e["units"] or 0) < 5:
            other[(rs[0].get("building_type") or "unknown")] += 1
            continue
        funnel["  on a 5+ unit lot"] += 1
        if e["nycha"]:
            funnel["    NYCHA (excluded)"] += 1
            continue
        if not (e["regulated"] or e["hdfc"]):
            funnel["    market rate (counted, not ranked: opt has no MFEEP track)"] += 1
            continue
        funnel["    regulated or HDFC (ranked)"] += 1
        fuel = fuel_reading(e)
        track = "ameepe" if fuel == "oil" else "ameep"
        st = _stake(track, e["units"], bool(e["hdfc"] and not e["regulated"]), cache)
        if st is None:
            funnel["    no bundle found"] += 1
            continue
        ranked.append({"bbl": b, "anon_id": anon(salt, b), "borough": {"1": "MN", "2": "BX", "3": "BK", "4": "QN", "5": "SI"}[b[0]],
                       "units": e["units"], "track": track, "fuel_reading": fuel, "hdfc": e["hdfc"], "regulated": e["regulated"],
                       "small_lt_25k_sf": e["small"], "in_ll84": e["in_ll84"], "filings": len(rs),
                       "first_filing_month": min(str(r.get("filing_date") or "")[:7] for r in rs),
                       "statuses": "; ".join(sorted({str(r.get("filing_status")) for r in rs})),
                       "stake_floor": st["stake"]["floor"], "stake_planning": st["stake"]["planning"],
                       "stake_upside": st["stake"]["upside"], "compliant_floor": st["compliant"]["floor"],
                       "pre_ntp_floor": st["pre_ntp"]["floor"], "certified": st["certified"],
                       "bundle": "+".join(st["bundle"]), "pathways": json.dumps(st["paths"], sort_keys=True)})
    ranked.sort(key=lambda r: (-r["stake_floor"], -r["units"], r["anon_id"]))
    top = ranked[:100]
    cols = ["rank", "anon_id", "borough", "units", "track", "fuel_reading", "hdfc", "regulated", "small_lt_25k_sf", "in_ll84",
            "filings", "first_filing_month", "statuses", "stake_floor", "stake_planning", "stake_upside", "compliant_floor",
            "pre_ntp_floor", "certified", "bundle", "pathways"]
    with open(OUT / "dob_prefile_top100.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for i, r in enumerate(top, 1):
            w.writerow({k: (i if k == "rank" else r[k]) for k in cols})
    with open(RAW / "bbl_key.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["anon_id", "bbl"])
        for r in ranked:
            w.writerow([r["anon_id"], r["bbl"]])
    tot = lambda rs, k: sum((r[k] for r in rs), Decimal(0))
    md = ["# DOB NOW pre-permit mechanical filings x v0.3 multifamily stake (2026)", "",
          "Generated by `build/audit/dob_prefile.py build`. Source: DOB NOW Build job filings (data.cityofnewyork.us w9ak-ipjd),",
          "non-PII columns only (see the script's DOB_COLS), filings dated 2026-01-01 on with mechanical-systems or boiler work.",
          "Ids are salted HMACs of the BBL (`anon_id`); the salt and the id -> BBL key stay in the gitignored `build/audit/dob/raw/`.", "",
          "**What the stake is.** v0.3 makes MF-PAYC-001 and MF-PAYE-001 FATAL if equipment install starts before the ConEd",
          "Notice to Proceed (manual p7: \"New equipment cannot be installed before a Notice to Proceed is issued.\"). For each",
          "ranked lot, opt.search (CP-SAT) proposes the largest-paying bundle for its unit count and track; the figure",
          "reported is solve.py's for that concrete state (cliff_arb.certify_state, three modes, intake.py), minus solve.py's",
          "for the same state with install start one day before NTP. A DOB filing is not a ConEd application, and a",
          "pre-permit filing is not a started install: this ranks **exposure** (what pre-NTP work would forfeit), not",
          "forfeitures that have happened. Bundle and costs are opt's, i.e. SCENARIO; the unit count, track and lot are",
          "from public data. Steam distribution is unknown for every lot, so hard-to-electrify points are not used.",
          "Fuel: CATS returned no rows (see AMEEPE_COUNT.md), so fuel is LL84's central tier where the lot is in LL84. Lots",
          "with fuel `unknown` (not in LL84) or `mixed_ll84` are put on the AMEEP track; any of them that is in fact oil-heated",
          "would be priced under AMEEP-E instead, at a different stake.", "",
          "## Funnel", "", "| step | count |", "|---|---|"]
    md += [f"| {k} | {v:,} |" for k, v in funnel.items()]
    md += ["", "Pre-permit filings on lots that are not 5+ unit residential, by DOB building type (counted, not ranked):", "",
           "| building type | lots |", "|---|---|"] + [f"| {k} | {v:,} |" for k, v in other.most_common()]
    by_tr = defaultdict(list)
    for r in ranked:
        by_tr[r["track"]].append(r)
    md += ["", "## Ranked lots by track", "", "| track | lots | units | certified floor stake | of which certified |", "|---|---|---|---|---|"]
    for tr, rs in sorted(by_tr.items()):
        md.append(f"| {TRACK_NOTE[tr]} | {len(rs):,} | {sum(r['units'] for r in rs):,} | ${tot(rs, 'stake_floor'):,.0f} | {sum(r['certified'] for r in rs):,} |")
    md += [f"| **total** | **{len(ranked):,}** | **{sum(r['units'] for r in ranked):,}** | **${tot(ranked, 'stake_floor'):,.0f}** | **{sum(r['certified'] for r in ranked):,}** |",
           "", f"## Top 20 of the top 100 (full list: `build/audit/dob/dob_prefile_top100.csv`)", "",
           "| rank | anon_id | boro | units | track | fuel | filings | first filed | floor stake | compliant | pre-NTP |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for i, r in enumerate(top[:20], 1):
        md.append(f"| {i} | {r['anon_id']} | {r['borough']} | {r['units']} | {r['track']} | {r['fuel_reading']} | {r['filings']} | "
                  f"{r['first_filing_month']} | ${r['stake_floor']:,.0f} | ${r['compliant_floor']:,.0f} | ${r['pre_ntp_floor']:,.0f} |")
    man = json.loads((RAW / "MANIFEST.json").read_text(encoding="utf-8"))
    md += ["", "## Inputs", "", "| file | rows | sha256 (first 16) | retrieved |", "|---|---|---|---|"]
    md += [f"| {k} | {v.get('rows')} | {v.get('sha256', '')[:16]} | {str(v.get('retrieved', ''))[:10]} |" for k, v in man.items()]
    md += ["", f"Built in {time.time() - t0:.0f} s; {len([k for k in cache if k != '_menu'])} distinct (track, units, hdfc) states certified."]
    (HERE / "DOB_PREFILE_CLIFFS.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md[:60]))


if __name__ == "__main__":
    main()
