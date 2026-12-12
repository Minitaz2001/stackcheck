"""DOB NOW: Safety Boiler (52dp-yji6) as the oil-boiler fallback while DEP CATS (f4rp-2kvy) serves 0 rows.

    python -I build/audit/boiler_fetch.py fetch    # -> build/audit/boiler/raw/ (gitignored), sha256 in MANIFEST.json
    python -I build/audit/boiler_fetch.py count    # -> the "DOB Safety Boiler fallback" section of AMEEPE_COUNT.md

PII: the dataset carries applicant and owner first/last names and the applicant's license number. None of them is
requested: the SODA query names its columns ($select BOILER_COLS), so those fields never reach this machine. The
license number is left out too (it resolves to a person in DOB's license lookup). BIN -> BBL comes from Building
Footprints (5zhs-2jue), $select bin, base_bbl, mappluto_bbl only (no geometry, no name field).

License code reading: the dataset has codes BB / O / P / E / PR with no published code table that I could find.
DOB's Safety Boiler user manual lists the filers as Inspector, Master Plumber, Oil Burner Installer, High Pressure
Boiler Operator and Owner, so O = Oil Burner Installer is an inference from that list. An oil burner installer
filing the inspection is a strong oil proxy, not proof of an oil-only boiler (a dual-fuel burner is also theirs).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE / "boiler" / "raw"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

BOILER_URL = "https://data.cityofnewyork.us/resource/52dp-yji6.json"
BOILER_COLS = ["bin_number", "boiler_id", "applicant_license_type", "inspection_type", "defects_exist", "inspection_date"]
FOOT_URL = "https://data.cityofnewyork.us/resource/5zhs-2jue.json"
FOOT_COLS = ["bin", "base_bbl", "mappluto_bbl"]
BEGIN, END = "<!-- boiler:begin -->", "<!-- boiler:end -->"
MANUAL = "https://www.nyc.gov/assets/buildings/pdf/dob_now_safety_boiler_user_manual.pdf"


def _get(url, params, tries=5):
    import requests
    last = None
    for i in range(tries):
        try:
            r = requests.get(url, params=params, headers={"User-Agent": "stackcheck"}, timeout=300)
            r.raise_for_status()
            return r
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(3 * (i + 1))
    raise RuntimeError(f"{url}: {last}")


def _pages(url, params, page=50000):
    out, off = [], 0
    while True:
        rows = _get(url, dict(params, **{"$limit": page, "$offset": off})).json()
        for r in rows:  # belt and braces: only the requested columns are kept
            for k in list(r):
                if k not in params["$select"].split(","):
                    del r[k]
        out += rows
        print(f"  {url.rsplit('/', 1)[1]} {len(out):,}", flush=True)
        if len(rows) < page:
            return out
        off += page


def _write(name, rows, url, query, manifest):
    data = json.dumps(rows, separators=(",", ":")).encode()
    (RAW / name).write_bytes(data)
    manifest[name] = {"url": url, "query": query, "rows": len(rows), "bytes": len(data),
                      "sha256": hashlib.sha256(data).hexdigest(),
                      "retrieved": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def fetch():
    RAW.mkdir(parents=True, exist_ok=True)
    man = {}
    q = {"$select": ",".join(BOILER_COLS), "$order": "boiler_id,inspection_date"}
    _write("safety_boiler.json", _pages(BOILER_URL, q), BOILER_URL, q, man)
    q = {"$select": ",".join(FOOT_COLS), "$order": "bin"}
    _write("footprints_bin_bbl.json", _pages(FOOT_URL, q), FOOT_URL, q, man)
    (RAW / "MANIFEST.json").write_text(json.dumps(man, indent=1), encoding="utf-8")
    print(json.dumps({k: (v["rows"], v["sha256"][:16]) for k, v in man.items()}))


# ---------------------------------------------------------------------------------------------------------------------

def _date(s):
    s = str(s or "").strip()
    for f in ("%m/%d/%Y %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S", "%m/%d/%Y"):
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            pass
    return None


def boiler_by_bbl(rows, foot, since="2022-01-01"):
    """BBL -> per-boiler latest inspection (since `since`): license type, defects, date. A boiler's latest record wins."""
    from cats_join import bbl10
    bin2bbl = {}
    for f in foot:
        b = str(f.get("bin") or "").split(".")[0]
        bb = bbl10(f.get("mappluto_bbl")) or bbl10(f.get("base_bbl"))
        if b and bb and not re.fullmatch(r"[1-5]0{6}", b):   # x000000 is DOB's placeholder BIN
            bin2bbl.setdefault(b, bb)
    lim = datetime.strptime(since, "%Y-%m-%d").date()
    latest = {}
    unmapped = 0
    for r in rows:
        d = _date(r.get("inspection_date"))
        if not d or d < lim:
            continue
        b = str(r.get("bin_number") or "").split(".")[0]
        bb = bin2bbl.get(b)
        if not bb:
            unmapped += 1
            continue
        k = (bb, r.get("boiler_id") or f"bin{b}")
        if k not in latest or d > latest[k]["date"]:
            latest[k] = {"date": d, "lic": (r.get("applicant_license_type") or "").strip().upper(),
                         "defects": (r.get("defects_exist") or "").strip().lower() == "yes",
                         "type": r.get("inspection_type")}
    per = defaultdict(lambda: {"boilers": 0, "O": 0, "other": 0, "defects": 0, "O_defects": 0, "lics": Counter()})
    for (bb, _), v in latest.items():
        p = per[bb]
        p["boilers"] += 1
        p["lics"][v["lic"] or "?"] += 1
        if v["lic"] == "O":
            p["O"] += 1
            p["O_defects"] += v["defects"]
        else:
            p["other"] += 1
        p["defects"] += v["defects"]
    return dict(per), {"mapped_bins": len(bin2bbl), "unmapped_records_since": unmapped, "boilers_since": len(latest)}


def count():
    from cats_join import eligibility, fuel_reading, load_ctx
    rows = json.loads((RAW / "safety_boiler.json").read_text(encoding="utf-8"))
    foot = json.loads((RAW / "footprints_bin_bbl.json").read_text(encoding="utf-8"))
    man = json.loads((RAW / "MANIFEST.json").read_text(encoding="utf-8"))
    per, stats = boiler_by_bbl(rows, foot)
    lic_all = Counter((r.get("applicant_license_type") or "?").strip().upper() for r in rows)
    ctx = load_ctx()

    def cls(b):
        p = per.get(b)
        if not p:
            return "none"
        if p["O"] and not p["other"]:
            return "O_only"
        if p["O"]:
            return "O_and_other"
        return "other_only"

    # universe 1: small (<25k sf) regulated / HDFC 5+ unit lots outside LL84 (AMEEPE_COUNT CATS section)
    small = []
    central_gas, wider = [], []
    for b in ctx["pluto"]:
        e = eligibility(ctx, b)
        if (e["units"] or 0) < 5 or e["nycha"] or not (e["regulated"] or e["hdfc"]):
            continue
        if e["small"] and not e["in_ll84"]:
            small.append(e)
        lf = e["ll84"]
        if lf and lf["oil_heat_central"] and lf["has_gas"]:
            central_gas.append(e)
    # universe 3: the 445 ranked DOB pre-permit lots (anon ids; key in dob/raw/bbl_key.csv)
    import csv
    keyp = HERE / "dob" / "raw" / "bbl_key.csv"
    pre = [r["bbl"] for r in csv.DictReader(open(keyp, encoding="utf-8"))] if keyp.exists() else []
    tracks = {}
    for r in csv.DictReader(open(HERE / "dob" / "dob_prefile_top100.csv", encoding="utf-8")):
        tracks[r["anon_id"]] = r["fuel_reading"]
    from dob_prefile import anon
    salt = (HERE / "dob" / "raw" / "salt.txt").read_text(encoding="utf-8").strip()

    def tab(es, keyf=lambda e: e["bbl"], by=lambda e: e["bbl"][0]):
        B = {"1": "MN", "2": "BX", "3": "BK", "4": "QN", "5": "SI"}
        agg = defaultdict(Counter)
        for e in es:
            b = keyf(e)
            c = cls(b)
            g = B[by(e)]
            agg[g]["lots"] += 1
            agg[g][c] += 1
            p = per.get(b)
            if p:
                agg[g]["O_defects"] += p["O_defects"] > 0
                agg[g]["any_defects"] += p["defects"] > 0
        tot = Counter()
        for v in agg.values():
            tot.update(v)
        rows = [[g, v["lots"], v["O_only"], v["O_and_other"], v["other_only"], v["none"], v["O_defects"], v["any_defects"]]
                for g, v in sorted(agg.items(), key=lambda kv: "MNBXBKQNSI".index(kv[0]))]
        rows.append(["**total**"] + [f"**{tot[k]:,}**" for k in ("lots", "O_only", "O_and_other", "other_only", "none", "O_defects", "any_defects")])
        return rows, tot

    head = "| borough | lots | O only | O + other | other only | no 2022+ record | lots with an O-filed defect | lots with any defect |\n|---|---|---|---|---|---|---|---|"
    r1, t1 = tab(small)
    r2, t2 = tab(central_gas)
    pre_e = [{"bbl": b} for b in pre]
    r3, t3 = tab(pre_e)
    # pre-permit lots: how many of the AMEEP-track (non-oil) ranked lots have O-only boilers
    pre_reclass = Counter()
    for b in pre:
        fr = fuel_reading(eligibility(ctx, b))
        c = cls(b)
        pre_reclass[(fr, c)] += 1
    md = [BEGIN, "## DOB Safety Boiler fallback: oil-burner filings on the CATS universe", "",
          "Generated by `build/audit/boiler_fetch.py count` from DOB NOW: Safety Boiler (data.cityofnewyork.us 52dp-yji6),"
          " joined to BBL through Building Footprints (5zhs-2jue). Only the six non-PII columns are requested"
          f" ({', '.join('`' + c + '`' for c in BOILER_COLS)}); applicant and owner names and the applicant license number"
          " never leave the API. Counts only; no BBL lists.", "",
          "**What `O` means here, and how far it goes.** The license codes in the data are " +
          ", ".join(f"`{k}` {v:,}" for k, v in lic_all.most_common()) + f" (all records). No published code table was found;"
          f" DOB's Safety Boiler user manual ({MANUAL}) lists the filers as Inspector, Master Plumber, Oil Burner Installer,"
          " High Pressure Boiler Operator and Owner, so `O` = Oil Burner Installer is an inference from that list. An"
          " oil-burner installer filing a boiler's inspection was taken as a strong oil-burner proxy going in; it is"
          " **not proof of an oil-only boiler**, and the calibration below shows it is much weaker than that: dual-fuel burners are also theirs to inspect, and a building that converted to gas can keep its"
          " installer of record for a cycle. Under A-MF-AMEEPE-SCOPE dual-fuel is not oil, so `O` cannot settle eligibility;"
          " it can only move a lot from \"unknown\" to \"probably oil\".", "",
          f"Each boiler's latest inspection since 2022-01-01 is used ({stats['boilers_since']:,} boilers on"
          f" {len(per):,} lots; {stats['unmapped_records_since']:,} records since 2022 have a BIN that Building Footprints"
          " does not map, often DOB's x000000 placeholder). \"O only\" = every boiler on the lot was last filed by an"
          " `O` licensee; \"O + other\" = mixed; `defects_exist = Yes` is counted per lot.", "",
          "### Small (<25,000 sf) regulated / HDFC lots outside LL84 (the 5,423 CATS could not test)", "", head]
    md += ["| " + " | ".join(str(x) for x in r) + " |" for r in r1]
    md += ["", f"**Read:** {t1['O_only']:,} of {t1['lots']:,} small off-LL84 regulated/HDFC lots have only oil-burner-installer"
           f" filings (candidates to ask about oil heat; on the calibration below this is a weak signal), {t1['O_and_other']:,} are mixed,"
           f" and {t1['none']:,} have no boiler filing since 2022 (small boilers below the inspection regime, or no boiler).", "",
           "### LL84 central-tier oil lots that also report gas (the 153: cooking gas or dual-fuel?)", "", head]
    md += ["| " + " | ".join(str(x) for x in r) + " |" for r in r2]
    md += ["", f"**Read:** {t2['O_only']:,} of {t2['lots']:,} have only `O` filings: consistent with oil heat and gas for cooking,"
           " but an `O` filing does not rule out a dual-fuel burner, so this does not settle the cooking-gas question CATS"
           " would have. `other only` says nothing about fuel: most of it is `BB` (the largest filer group, most likely"
           " insurance-company boiler inspectors, who inspect any fuel), plus `P` (plumbers, gas work).", "",
           "### The 445 ranked DOB NOW pre-permit lots (DOB_PREFILE_CLIFFS.md)", "", head]
    md += ["| " + " | ".join(str(x) for x in r) + " |" for r in r3]
    md += ["", "Fuel reading used in the ranking x boiler filing class (lots):", "", "| ranking fuel | O only | O + other | other only | none |",
           "|---|---|---|---|---|"]
    for fr in sorted({k[0] for k in pre_reclass}):
        md.append(f"| {fr} | " + " | ".join(str(pre_reclass[(fr, c)]) for c in ("O_only", "O_and_other", "other_only", "none")) + " |")
    moved = sum(v for (fr, c), v in pre_reclass.items() if fr != "oil" and c == "O_only")
    # calibration: the proxy against LL84's own fuel reading, on every regulated/HDFC LL84 lot with a 2022+ filing
    cal = defaultdict(Counter)
    for b in ctx["ll84"]:
        if b not in ctx["pluto"]:
            continue
        e = eligibility(ctx, b)
        if not (e["regulated"] or e["hdfc"]) or e["nycha"] or b not in per:
            continue
        lf = e["ll84"]
        t = ("oil, central, no gas" if lf["oil_heat_central"] and not lf["has_gas"] else
             "oil, central, with gas" if lf["oil_heat_central"] else
             "no oil" if lf["tier"] == "no_oil" else "oil, minor / wider")
        cal[t]["lots"] += 1
        cal[t][cls(b)] += 1
    md += ["", "Calibration: the `O`-only signal on regulated/HDFC LL84 lots that have a 2022+ boiler filing, by LL84's own"
           " fuel reading (LL84 is self-reported and has its own gaps, A-LL84-NA-ZERO):", "",
           "| LL84 fuel reading | lots | O only | O + other | other only | O-only share |", "|---|---|---|---|---|---|"]
    for t in ("oil, central, no gas", "oil, central, with gas", "oil, minor / wider", "no oil"):
        c = cal.get(t)
        if c:
            md.append(f"| {t} | {c['lots']:,} | {c['O_only']:,} | {c['O_and_other']:,} | {c['other_only']:,} | "
                      f"{c['O_only'] / c['lots']:.1%} |")
    oc, no = cal.get("oil, central, no gas") or Counter(), cal.get("no oil") or Counter()
    md += ["", f"**Read:** the proxy is a weak positive, not a classifier: `O`-only is {oc['O_only'] / max(oc['lots'], 1) / max(no['O_only'] / max(no['lots'], 1), 1e-9):.1f}x as common on LL84's clearest oil lots as on its no-oil lots, on a sample of {oc['lots']}."
           " On LL84's clearest oil lots (central, no gas) only"
           f" {oc['O_only'] / max(oc['lots'], 1):.0%} are `O`-only (the rest are inspected by `BB` / `P` filers), so a missing `O`"
           f" says little; and {no['O_only'] / max(no['lots'], 1):.1%} of LL84 no-oil lots are `O`-only, which is either"
           " LL84 missing oil or `O` licensees servicing gas burners. An `O`-only lot is worth a phone call, not a number."]
    md += ["", f"**Read:** {moved} ranked lots that the DOB ranking put on the AMEEP track (fuel gas / unknown / mixed) have"
           " only `O` boiler filings: if their oil heat is confirmed, AMEEP-E would apply and the stake changes. The"
           " ranking itself is not re-run on this proxy.", "",
           "| file | rows | sha256 (first 16) | url | retrieved |", "|---|---|---|---|---|"]
    md += [f"| {k} | {v['rows']:,} | {v['sha256'][:16]} | {v['url']} | {v['retrieved'][:10]} |" for k, v in man.items()]
    md.append(END)
    p = HERE / "AMEEPE_COUNT.md"
    t = p.read_text(encoding="utf-8")
    block = "\n".join(md)
    if BEGIN in t:
        t = t.split(BEGIN)[0] + block + t.split(END, 1)[1]
    else:
        t = t.rstrip() + "\n\n" + block + "\n"
    p.write_text(t, encoding="utf-8")
    print(block)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "count"])
    a = ap.parse_args()
    fetch() if a.cmd == "fetch" else count()
