"""AMEEP-E building count by borough (FINDINGS open item 5): LL84 oil-heated multifamily x regulated affordable / HDFC.

Reads build/audit/ameepe/raw/ (ameepe_fetch.py), writes:
  build/audit/AMEEPE_COUNT.md               the counts, readings and weak joints
  build/audit/ameepe/ameepe_candidates.csv  one row per LL84 property in the widest tier (BBL-level public data only)

The rule being counted is handoff/v0.3 MF-ELIG-003 (manual §5.3.4.1): 5+ dwelling units, regulated affordable or HDFC
co-op (rent roll alone not accepted), oil for heating; dual-fuel reads as not oil (rule notes, A-MF-AMEEPE-SCOPE).

    python build/audit/ameepe_count.py
"""
from __future__ import annotations

import csv
import json
import re
import sys
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE / "ameepe" / "raw"
sys.path.insert(0, str(HERE.parent))
from stackcheck.geo import Geo  # noqa: E402

BORO = {"1": "MN", "2": "BX", "3": "BK", "4": "QN", "5": "SI"}
OIL = ["fuel_oil_1_use_kbtu", "fuel_oil_2_use_kbtu", "fuel_oil_4_use_kbtu", "fuel_oil_5_6_use_kbtu", "diesel_2_use_kbtu",
       "kerosene_use_kbtu"]
# SHD programs that carry an affordability regulatory agreement (income-restricted units). Tax-only or
# mortgage-insurance-only programs (421-a market, J-51, 221(d), 223(f)) are not counted as "regulated affordable".
REG_PROGS = ["202_8", "420c", "421a_aff", "8a", "hpd_oth", "hud_fin_oth", "hud_proj_oth", "inclus_hous", "lamp", "lihtc4",
             "lihtc9", "lmsa", "mfp", "ml", "nep", "nrp", "plp", "prac_202", "proj8", "rad", "tpt", "year15", "nycha_mix"]
NYCHA_PH = "nycha_ph"
AMEEPE_BOTH_USD, CAP_USD = Decimal(14400), Decimal(1000000)  # fact sheet p6 (non-comprehensive, space + DHW); p5 cap
COUNTY = {"1": "061", "2": "005", "3": "047", "4": "081", "5": "085"}


def num(x) -> float:
    try:
        v = float(x)
        return v if v == v else 0.0
    except (TypeError, ValueError):
        return 0.0


def bbls(field: str) -> list[str]:
    out = []
    for tok in re.split(r"[;,]", field or ""):
        d = re.sub(r"\D", "", tok)
        m = re.match(r"^([1-5])-?(\d{1,5})-?(\d{1,4})$", tok.strip())
        if m:
            d = m.group(1) + m.group(2).zfill(5) + m.group(3).zfill(4)
        if len(d) == 10 and d[0] in BORO:
            out.append(d)
    return sorted(set(out))


def active(row: dict, prog: str, on: str = "20261209") -> bool:
    if row.get(f"prog_{prog}") != "1":
        return False
    end = row.get(f"end_{prog}") or ""
    return not end or end >= on  # an expired regulatory agreement doesn't count today


def main():
    ll84 = json.loads((RAW / "ll84_2025.json").read_text(encoding="utf-8"))
    pluto = {r["bbl"].split(".")[0]: r for r in json.loads((RAW / "pluto_res5.json").read_text(encoding="utf-8"))}
    shd = {r["bbl"]: r for r in csv.DictReader(open(RAW / "shd_bbl_2026-05-05.csv", encoding="utf-8"))}
    hpd = defaultdict(list)
    for r in json.loads((RAW / "hpd_production.json").read_text(encoding="utf-8")):
        b = (r.get("bbl") or "").split(".")[0]
        if len(b) == 10:
            hpd[b].append(r)
    geo = Geo(RAW)
    manifest = json.loads((RAW / "MANIFEST.json").read_text(encoding="utf-8"))

    funnel = Counter()
    props = []
    for r in ll84:
        funnel["LL84 2025 properties"] += 1
        util = (r.get("electric_distribution_utility") or "")
        if "Long Island" in util:
            funnel["dropped: LIPA (not ConEd)"] += 1
            continue
        bs = [b for b in bbls(r.get("nyc_borough_block_and_lot")) if b in pluto]
        if not bs:
            continue  # no lot with 5+ residential units: not multifamily for MF-ELIG-001
        funnel["on a PLUTO lot with 5+ units"] += 1
        oil = sum(num(r.get(k)) for k in OIL)
        gas = num(r.get("natural_gas_use_kbtu"))
        prop = num(r.get("propane_use_kbtu"))
        steam = num(r.get("district_steam_use_kbtu"))
        if oil <= 0:
            continue
        funnel["any oil"] += 1
        comb = oil + gas + prop
        tier = "oil_only" if gas <= 0 and prop <= 0 and steam <= 0 else ("oil_dominant" if oil / comb >= 0.5 else "oil_minor")
        reg_progs, nycha, hdfc, hpd_hit = set(), False, False, False
        for b in bs:
            s = shd.get(b)
            if s:
                reg_progs |= {p for p in REG_PROGS if active(s, p)}
                nycha |= active(s, NYCHA_PH)
            hdfc |= bool(pluto[b].get("hdfc_owner_flag"))
            hpd_hit |= b in hpd
        regulated = bool(reg_progs) or hpd_hit
        units = sum(int(num(pluto[b].get("unitsres"))) for b in bs)
        p0 = pluto[bs[0]]
        lon, lat = num(p0.get("longitude")), num(p0.get("latitude"))
        z = geo.mn_zones(lon, lat, "Manhattan" if bs[0][0] == "1" else "other") if lon and lat else {}
        d = geo.dac(lon, lat) if lon and lat else {}
        bct = str(p0.get("bct2020") or "").split(".")[0]
        tract20 = ("36" + COUNTY[bct[0]] + bct[1:].zfill(6)) if len(bct) >= 2 and bct[0] in COUNTY else None
        props.append({
            "property_id": r.get("property_id"), "bbls": ";".join(bs), "borough": BORO[bs[0][0]],
            "dwelling_units": units, "year_built": p0.get("yearbuilt"), "gfa_sf": int(num(r.get("property_gfa_self_reported"))),
            "oil_kbtu": round(oil), "gas_kbtu": round(gas), "steam_kbtu": round(steam), "oil_share": round(oil / comb, 3),
            "fuel_tier": tier, "regulated": regulated, "reg_programs": ";".join(sorted(reg_progs)) + (";hpd_production" if hpd_hit else ""),
            "hdfc_owner": hdfc, "nycha_public_housing": nycha,
            "south_of_59th": z.get("south_of_59th"), "south_of_96th": z.get("south_of_96th"), "zone_margin_m": z.get("margin_m"),
            "dac": d.get("dac"), "dac_tract": d.get("geoid"), "pluto_tract_2020": tract20,
            "shd_tract_2010": next((shd[b]["tract_10"] for b in bs if b in shd), None),
        })

    def eligible(p, fuel):
        return fuel(p) and (p["regulated"] or p["hdfc_owner"]) and not p["nycha_public_housing"]

    TIERS = {  # fuel predicates; the 90% tier is the central reading (gas <= 10% of combustion fuel is the size of
               # building-metered cooking gas; LL84 can't tell cooking gas from a dual-fuel boiler)
        "strict (oil only: no gas, propane or steam)": lambda p: p["fuel_tier"] == "oil_only",
        "central: oil heat (>= 90% of combustion fuel is oil)": lambda p: p["fuel_tier"] != "oil_minor" and p["oil_share"] >= 0.9,
        "oil-dominant (>= 50% of combustion fuel)": lambda p: p["fuel_tier"] in ("oil_only", "oil_dominant"),
        "any oil": lambda p: True}
    T = list(TIERS.values())
    out = HERE / "ameepe"
    cols = list(props[0])
    with open(out / "ameepe_candidates.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols + ["eligible_strict", "eligible_central", "eligible_oil_dominant"])
        w.writeheader()
        for p in sorted(props, key=lambda p: (p["borough"], p["bbls"])):
            w.writerow(dict(p, eligible_strict=eligible(p, T[0]), eligible_central=eligible(p, T[1]),
                            eligible_oil_dominant=eligible(p, T[2])))

    # DAC vintage cross-check: does the polygon's geoid match the 2020 (PLUTO) or 2010 (SHD) tract id?
    m20 = sum(1 for p in props if p["dac_tract"] and p["dac_tract"] == p["pluto_tract_2020"])
    m10 = sum(1 for p in props if p["dac_tract"] and p["shd_tract_2010"] and p["dac_tract"] == p["shd_tract_2010"])
    n10 = sum(1 for p in props if p["dac_tract"] and p["shd_tract_2010"])
    nd = sum(1 for p in props if p["dac_tract"])

    L = ["# AMEEP-E building count (FINDINGS open item 5)", "",
         "Generated by `build/audit/ameepe_count.py` from public BBL-level data (`ameepe_fetch.py`). No owner, contact or",
         "address fields are stored: the SHD names and addresses are dropped at fetch, and PLUTO's owner name becomes one",
         "boolean (`hdfc_owner`) before anything is written.", "",
         "**Rule counted:** handoff/v0.3 MF-ELIG-003: 5+ dwelling units, regulated affordable or HDFC co-op, oil for",
         "heating. Dual-fuel reads as not oil (A-MF-AMEEPE-SCOPE), but LL84 can't tell a dual-fuel boiler from",
         "building-metered cooking gas, so \"no gas at all\" (strict) undercounts. The central tier allows gas up to 10%",
         "of combustion fuel; strict and the wider tiers bound it.", "",
         "## Funnel", "", "| step | properties |", "|---|---|"]
    L += [f"| {k} | {v:,} |" for k, v in funnel.items()]
    L += ["", "## Eligible LL84 properties by borough", "",
          "Regulated = an active affordability program in Furman SHD (list in the script), or any HPD production record",
          "since 2014. HDFC = PLUTO owner name matches \"Housing Development Fund\" / HDFC. NYCHA public housing is",
          "excluded and shown separately.", ""]
    for tname, tiers in TIERS.items():
        el = [p for p in props if eligible(p, tiers)]
        L += [f"### {tname}", "", "| borough | properties | dwelling units | regulated | HDFC only | AMEEP-E ceiling |",
              "|---|---|---|---|---|---|"]
        tot = Counter()
        for b in ("MN", "BX", "BK", "QN", "SI"):
            e = [p for p in el if p["borough"] == b]
            u = sum(p["dwelling_units"] for p in e)
            ceil = sum(min(AMEEPE_BOTH_USD * p["dwelling_units"], CAP_USD) for p in e)
            reg = sum(p["regulated"] for p in e)
            ho = sum(1 for p in e if p["hdfc_owner"] and not p["regulated"])
            tot.update(n=len(e), u=u, reg=reg, ho=ho)
            tot["c"] += int(ceil)
            L.append(f"| {b} | {len(e):,} | {u:,} | {reg:,} | {ho:,} | ${int(ceil):,} |")
        L += [f"| **total** | **{tot['n']:,}** | **{tot['u']:,}** | {tot['reg']:,} | {tot['ho']:,} | **${tot['c']:,}** |", ""]
    nycha = [p for p in props if p["nycha_public_housing"] and p["fuel_tier"] in ("oil_only", "oil_dominant")]
    L += [f"NYCHA public housing on oil (oil-only or oil-dominant, excluded above): {len(nycha)} properties, "
          f"{sum(p['dwelling_units'] for p in nycha):,} units.", ""]

    strict = [p for p in props if eligible(p, T[1])]
    mn = [p for p in strict if p["borough"] == "MN"]
    L += ["## Zones (central tier)", "",
          f"- Manhattan: {sum(p['south_of_59th'] is True for p in mn)} south of 59th, "
          f"{sum(p['south_of_96th'] is True and p['south_of_59th'] is False for p in mn)} between 59th and 96th, "
          f"{sum(p['south_of_96th'] is False for p in mn)} north of 96th, "
          f"{sum(p['south_of_96th'] is None for p in mn)} unknown (off the main island). "
          f"Closest to a line: {min((p['zone_margin_m'] for p in mn if p['zone_margin_m'] is not None), default='n/a')} m.",
          f"- NYS DAC (Final 2023): {sum(p['dac'] is True for p in strict)} in a designated tract, "
          f"{sum(p['dac'] is False for p in strict)} not, {sum(p['dac'] is None for p in strict)} unknown.",
          f"- DAC vintage check: the polygon's tract id equals PLUTO's 2020 tract for {m20}/{nd} properties and SHD's 2010",
          f"  tract for {m10}/{n10} that have one.", ""]
    L += ["## Weak joints", "",
          "- **LL84 covers buildings over 25,000 sq ft** (and lots over 100,000 sq ft combined). Small walk-ups, where many",
          "  HDFC co-ops sit, are invisible here, so this is a floor on the building count, not the count.",
          "- **Fuel is self-reported in Portfolio Manager**, calendar 2024 (report year 2025). Oil-to-gas conversions since",
          "  then are not seen; estimated-data flags are not filtered.",
          "- **\"Regulated affordable\" is a reading.** ConEd's manual doesn't list qualifying programs. The program list is",
          "  this script's; expired agreements (SHD end date before today) don't count.",
          "- **HDFC by owner name** catches HDFC-owned rentals as well as co-ops. Both qualify under the rule as written",
          "  (regulated affordable or HDFC co-op), but a rental HDFC without an agreement would be a false positive.",
          "- **The ceiling** is units x $14,400 (non-comprehensive, space + DHW) capped at $1M per project. It ignores the",
          "  85%-of-cost cap and assumes one project per property. It's an upper bound, not a forecast.", "",
          "## Sources", "", "| file | rows | sha256 (first 16) | url |", "|---|---|---|---|"]
    L += [f"| {k} | {v.get('rows')} | {v['sha256'][:16]} | {v['url']} |" for k, v in manifest.items()]
    (HERE / "AMEEPE_COUNT.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L[:80]))


if __name__ == "__main__":
    main()
