"""Invisible AMEEP: market-rate pre-permit lots whose tax bills say a large share of units are rent-stabilized.

    python build/audit/stab_ameep.py fetch        # DOF stabilized-unit counts (nycdb rentstab_v2) -> rentstab/raw/
    python -I build/audit/stab_ameep.py build     # join, certify, write STAB_AMEEP_CANDIDATES.md
    python -I build/audit/stab_ameep.py build --no-ll97   # skip the per-lot LL97 fetch (offline)

The lots are DOB_PREFILE_CLIFFS.md's "market rate" pre-permit lots: 2026 DOB NOW mechanical / boiler filings with no
first permit, on a 5+ unit PLUTO lot that is not regulated (Furman SHD / HPD production), not HDFC and not NYCHA. For
those, ConEd's market-rate MFEEP track is the default reading. AMEEP is open to them only through the rent roll
(handoff/v0.3 MF-ELIG-002, manual p10): at least 25% of units with rents implying household income at or below 80% of
AMI. Rent stabilization is NOT that test (coned_mf.yaml MF-ELIG-002 notes: "Rent stabilization alone is not a proxy"),
but a lot whose tax bill registers a large stabilized share is where the rent-roll screener is most likely to pass.
So this ranks LEADS, not eligibility.

Stabilized counts: DOF property-tax statements of account, as scraped by JustFix into nycdb `rentstab_v2`
(https://s3.amazonaws.com/justfix-data/rentstab_counts_from_doffer_2024.csv; columns ucbbl + uc<year>; the `uc2024`
column is read from the June 2025 statement). Only ucbbl and the counts are kept. The counts are landlord
registrations as relayed by HCR, which undercount (late registrations, destabilized units still registered, etc.).

For each lead the routing stake is certified under the S3 contract: opt.search proposes the largest-paying AMEEP bundle
for the lot's unit count (rent-roll route, gas heat), and solve.py + intake.py price that concrete state filed under
AMEEP (rent roll at exactly 25%) and the same state filed under MFEEP. The stake is AMEEP minus MFEEP, per mode;
MF-TRAP-001's own forfeited_usd output is reported beside it. Bundle and costs are opt's (SCENARIO); unit count, lot and
stabilized share are public data. LL97's 2030 fine at current energy use (LL97-PEN-003, planning) is fetched per lot
(PLUTO + LL84 via stackcheck.fetch, CBL from the pinned workbook) and shown BESIDE the stake, never added to it
(STK-INFO-001). Owner fields are dropped from every fetched row before anything else reads it; no fetched row is
written to disk, only the three LL97 numbers per lot.

Writes:
  build/audit/STAB_AMEEP_CANDIDATES.md   counts, share bands, certified stakes, ranked table by anon_id
  build/audit/rentstab/stab_ameep_top.csv ranked leads, anon_id only (same salted ids as DOB_PREFILE_CLIFFS.md)
  build/audit/rentstab/raw/               counts csv, MANIFEST.json, ll97_cache.json, bbl_key.csv (gitignored)
"""
from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import json
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RAW = HERE / "rentstab" / "raw"
OUT = HERE / "rentstab"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

URL = "https://s3.amazonaws.com/justfix-data/rentstab_counts_from_doffer_2024.csv"
CSV = RAW / "rentstab_counts_from_doffer_2024.csv"
YEARS = ["2024", "2023", "2022", "2021", "2020", "2019", "2018"]  # newest first; uc2024 = June 2025 statement
STATEMENT = {"2024": "2025-06", "2023": "2024-06", "2022": "2023-06", "2021": "2022-06", "2020": "2021-06",
             "2019": "2020-06", "2018": "2019-06"}
BANDS = [(Decimal("0.5"), ">= 50%"), (Decimal("0.25"), "25-50%"), (Decimal("0.10"), "10-25%"),
         (Decimal("0.000001"), "> 0-10%"), (Decimal(0), "0 / not on a tax bill")]
AS_OF = "2026-12-10"
PAY = ("MF-PAYP-001", "MF-PAYC-001", "MF-PAYE-001", "MF-PAYM-001")
BORO = {"1": "MN", "2": "BX", "3": "BK", "4": "QN", "5": "SI"}


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch():
    import urllib.request
    RAW.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(URL, timeout=300) as r:
        CSV.write_bytes(r.read())
    (RAW / "MANIFEST.json").write_text(json.dumps({
        "rentstab_counts_from_doffer_2024.csv": {"url": URL, "sha256": sha256(CSV), "bytes": CSV.stat().st_size,
                                                  "fetched": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                                  "kept_columns": ["ucbbl"] + [f"uc{y}" for y in YEARS]}}, indent=1),
        encoding="utf-8")
    print(f"wrote {CSV} sha256 {sha256(CSV)}")


def load_counts() -> dict[str, tuple[int, str]]:
    """BBL -> (latest stabilized-unit count, tax-year column it came from). Statement links are never read."""
    out = {}
    with open(CSV, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            b = (r.get("ucbbl") or "").strip()
            if len(b) != 10:
                continue
            for y in YEARS:
                v = (r.get(f"uc{y}") or "").strip()
                if v not in ("", "NULL"):
                    try:
                        out[b] = (int(float(v)), y)
                    except ValueError:
                        continue
                    break
    return out


def market_rate_lots():
    """The DOB_PREFILE_CLIFFS.md market-rate pre-permit lots, recomputed with dob_prefile's own filters."""
    from cats_join import eligibility, load_ctx
    from dob_prefile import RAW as DOB_RAW, filing_bbl, pre_permit
    rows = json.loads((DOB_RAW / "dob_2026_mech.json").read_text(encoding="utf-8"))
    by_bbl = defaultdict(list)
    for r in rows:
        if pre_permit(r):
            b = filing_bbl(r)
            if b:
                by_bbl[b].append(r)
    ctx = load_ctx()
    lots, funnel = [], Counter()
    for b, rs in by_bbl.items():
        e = eligibility(ctx, b)
        if not e["in_pluto_res5"] or (e["units"] or 0) < 5:
            continue
        funnel["pre-permit 5+ unit lots"] += 1
        if e["nycha"]:
            funnel["NYCHA"] += 1
            continue
        if e["regulated"] or e["hdfc"]:
            funnel["regulated or HDFC (DOB_PREFILE_CLIFFS ranks these)"] += 1
            continue
        funnel["market rate"] += 1
        e["filings"] = len(rs)
        e["first_filing_month"] = min(str(r.get("filing_date") or "")[:7] for r in rs)
        lots.append(e)
    return lots, funnel


def staged_handoff(cache: dict) -> Path:
    """v0.3 + the v0.4 staging edits (build/v04_staging/apply.py), built once into a temp dir. S4 is the one that
    matters here: MF-PAYC-001 requires applying_program == 'AMEEP'."""
    if "_v04" not in cache:
        import tempfile
        sys.path.insert(0, str(ROOT / "v04_staging"))
        import apply
        cache["_v04"] = apply.build(Path(tempfile.mkdtemp(prefix="stab_v04_")) / "v0.4-staged")
    return cache["_v04"]


def stake(du: int, cache: dict):
    """Certified AMEEP (rent roll) vs MFEEP filing for opt's max AMEEP bundle at this unit count, under v0.3 as
    written and under the staged v0.4 rules (S4)."""
    if du in cache:
        return cache[du]
    from stackcheck import opt
    from stackcheck.cliff_arb import V03, certify_state
    from stackcheck.solve import Solver
    menu = cache.setdefault("_menu", opt.Menu(V03))
    c = opt.search(menu, opt.Building(du=du, track="ameep", steam=None), "max", time_limit=10.0)
    if c is None:
        cache[du] = None
        return None
    s = opt.to_state(menu, c, as_of=AS_OF)
    s["private"]["multifamily"].update(affordable_proxy_documented=False, hdfc_coop=False,
                                       rent_roll_share_units_le_80ami="0.25", applying_program="AMEEP")
    m = copy.deepcopy(s)
    m["private"]["multifamily"]["applying_program"] = "MFEEP"
    tot = lambda cert, md: sum((cert.payouts[md].get(r, Decimal(0)) for r in PAY), Decimal(0))
    v04 = staged_handoff(cache)
    out = {"bundle": sorted(c.measures), "intake": []}
    ok = True
    for tag, h in (("v03", V03), ("v04", v04)):
        a, b = certify_state(s, handoff=h), certify_state(m, handoff=h)
        ok &= a.ok and b.ok
        out["intake"] += [f["code"] for f in a.intake_errors + b.intake_errors]
        out[tag] = {"ameep": {md: tot(a, md) for md in ("floor", "planning", "upside")},
                    "mfeep": {md: tot(b, md) for md in ("floor", "planning", "upside")},
                    "mfeep_payc": b.status["planning"].get("MF-PAYC-001"),
                    "mfeep_payp": b.status["planning"].get("MF-PAYP-001")}
        out[tag]["stake"] = {md: out[tag]["ameep"][md] - out[tag]["mfeep"][md] for md in ("floor", "planning", "upside")}
    out["certified"] = ok
    trap = cache.setdefault("_solver_v04", Solver(v04)).solve(m)
    out["trap_status"] = trap["rules"].get("MF-TRAP-001")
    cache[du] = out
    return out


def _cbl_index(workbook: Path) -> dict[str, list[dict]]:
    import openpyxl
    wb = openpyxl.load_workbook(workbook, read_only=True)
    idx = defaultdict(list)
    try:
        hdr = None
        for row in wb["Sustainability_CBL"].iter_rows(values_only=True):
            if row[0] == "BBL":
                hdr = [str(h).strip() for h in row]
                continue
            if hdr and row[0] is not None:
                idx[str(row[0])].append(dict(zip(hdr, [str(v) if v is not None else None for v in row])))
    finally:
        wb.close()
    return idx


def _no_owner_get():
    """stackcheck.fetch.http_get with every owner / name / contact field dropped from each row on ingest."""
    from stackcheck.fetch import http_get
    DROP = ("owner", "name", "phone", "email", "contact", "address")  # incl. LL84 property_name; nothing here is priced

    def get(url, params, **kw):
        rows, q = http_get(url, params, **kw)
        return [{k: v for k, v in r.items() if not any(d in k.lower() for d in DROP)} for r in rows], q
    return get


def ll97_for(bbls: list[str], cache_path: Path) -> dict:
    """bbl -> {status, usd, on_cbl} for LL97-PEN-003 in planning (2030 limits at current use). Cached, numbers only."""
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
    todo = [b for b in bbls if b not in cache]
    if todo:
        from stackcheck import dossier as D
        from stackcheck import fetch as F
        from stackcheck.cliff_arb import V03
        from stackcheck.solve import Solver
        cat, sol = D.Catalogue(V03), Solver(V03)
        idx = _cbl_index(V03 / "sources" / "raw" / "ll97_cbl26.xlsx")
        get = _no_owner_get()
        for i, b in enumerate(todo, 1):
            try:
                st, _fx, rep = F.fetch(b, AS_OF, cat.template, lambda x: idx.get(x, []), get=get)
                res = sol.solve(st)
                s = res["rules"].get("LL97-PEN-003")
                usd = res["payouts"].get("LL97-PEN-003") if s == "TRUE" else None
                cache[b] = {"status": s, "usd": str(usd) if usd is not None else None, "on_cbl": rep.get("on_cbl"),
                            "ll84_years": rep.get("ll84_years")}
            except Exception as ex:  # a lot PLUTO / LL84 cannot serve: recorded, not fatal
                cache[b] = {"status": "FETCH_ERROR", "usd": None, "error": type(ex).__name__}
            if i % 25 == 0:
                cache_path.write_text(json.dumps(cache, indent=1), encoding="utf-8")
                print(f"  ll97 {i}/{len(todo)}", flush=True)
        cache_path.write_text(json.dumps(cache, indent=1), encoding="utf-8")
    return cache


def fuel(e) -> str:
    l = e.get("ll84")
    return (l.get("tier") if isinstance(l, dict) else l) or "—"


def band(share):
    for lo, name in BANDS:
        if share >= lo:
            return name
    return BANDS[-1][1]


def ll97_cell(l97: dict) -> str:
    st = l97.get("status")
    if st == "TRUE":
        return money(l97.get("usd"))
    if st == "FALSE":
        return "$0" if l97.get("on_cbl") else "not on CBL"
    if st == "PENDING":
        return "pending"
    return "—"


def money(x) -> str:
    return "—" if x is None else f"${Decimal(str(x)):,.0f}"


def build(with_ll97: bool = True):
    from dob_prefile import RAW as DOB_RAW, anon
    t0 = time.time()
    salt = (DOB_RAW / "salt.txt").read_text(encoding="utf-8").strip()  # same ids as DOB_PREFILE_CLIFFS.md
    counts = load_counts()
    lots, funnel = market_rate_lots()
    rows = []
    for e in lots:
        n, yr = counts.get(e["bbl"], (0, None))
        share = (Decimal(n) / Decimal(e["units"])) if e["units"] else Decimal(0)
        rows.append({**e, "stab_units": n, "stab_year": yr, "share": share, "band": band(share)})
    bands = Counter(r["band"] for r in rows)
    units_by_band = Counter()
    for r in rows:
        units_by_band[r["band"]] += r["units"]
    over = [r for r in rows if r["share"] > 1]
    leads = sorted([r for r in rows if r["share"] >= Decimal("0.25")], key=lambda r: (-r["units"], r["bbl"]))
    cache = {}
    for r in leads:
        r["st"] = stake(r["units"], cache)
    if with_ll97:
        ll = ll97_for([r["bbl"] for r in leads], RAW / "ll97_cache.json")
        for r in leads:
            r["ll97"] = ll.get(r["bbl"])
    leads = [r for r in leads if r["st"]]
    leads.sort(key=lambda r: (-r["st"]["v04"]["stake"]["planning"], -r["units"], r["bbl"]))
    for r in leads:
        r["anon_id"] = anon(salt, r["bbl"])

    OUT.mkdir(parents=True, exist_ok=True)
    with open(RAW / "bbl_key.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["anon_id", "bbl"])
        for r in leads:
            w.writerow([r["anon_id"], r["bbl"]])
    cols = ["rank", "anon_id", "borough", "units", "stab_units", "stab_share", "count_from_statement", "in_ll84",
            "fuel_ll84", "filings", "first_filing_month", "ameep_planning", "mfeep_planning_v03", "stake_planning_v03",
            "mfeep_planning_staged", "stake_floor_staged", "stake_planning_staged", "stake_upside_staged", "certified",
            "ll97_2030_status", "ll97_2030_usd_per_yr"]
    with open(OUT / "stab_ameep_top.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for i, r in enumerate(leads, 1):
            st, l97 = r["st"], r.get("ll97") or {}
            w.writerow([i, r["anon_id"], BORO[r["bbl"][0]], r["units"], r["stab_units"], f"{r['share']:.2f}",
                        STATEMENT.get(r["stab_year"]), r["in_ll84"], fuel(r), r["filings"], r["first_filing_month"],
                        st["v03"]["ameep"]["planning"], st["v03"]["mfeep"]["planning"], st["v03"]["stake"]["planning"],
                        st["v04"]["mfeep"]["planning"], st["v04"]["stake"]["floor"], st["v04"]["stake"]["planning"],
                        st["v04"]["stake"]["upside"], st["certified"], l97.get("status"), l97.get("usd")])

    cert_n = sum(r["st"]["certified"] for r in leads)
    n_units = sum(r["units"] for r in leads)
    odd = [(i, r["share"], r["stab_units"], r["units"]) for i, r in enumerate(leads, 1) if r["share"] > Decimal("1.05")]
    tot = {(t, md): sum((r["st"][t]["stake"][md] for r in leads), Decimal(0)) for t in ("v03", "v04")
           for md in ("floor", "planning", "upside")}
    l97_true = [r for r in leads if (r.get("ll97") or {}).get("status") == "TRUE"]
    l97_sum = sum((Decimal(r["ll97"]["usd"]) for r in l97_true), Decimal(0))
    L = ["# Invisible AMEEP: market-rate pre-permit lots with a high stabilized share (2026)", "",
         "Generated by `build/audit/stab_ameep.py build`. Leads, not eligibility: see the script docstring for every "
         "assumption. Ids are the same salted `anon_id`s as DOB_PREFILE_CLIFFS.md; the key stays in the gitignored "
         "`build/audit/rentstab/raw/`.", "",
         "**The test that matters is not the one measured here.** AMEEP's rent-roll route (MF-ELIG-002, manual p10) needs "
         "25% of units with rents implying household income at or below 80% of AMI. A stabilized share is a proxy for "
         "that, and v0.3 says outright that stabilization alone is not a proxy for eligibility. A stabilized unit in a "
         "high-rent neighbourhood can fail the 80% AMI test; a market-rate unit in a low-rent one can pass it. What this "
         "table does is put the rent-roll screener in front of the lots where it is most likely to pass, before the "
         "owner files under market-rate MFEEP by default.", "",
         "**Stabilized counts** come from DOF tax-bill statements (nycdb `rentstab_v2`, JustFix's scrape), the latest "
         "column per lot, mostly the June 2025 statement. They are landlord registrations relayed by HCR and they undercount. "
         "Shares above 100% (registrations above PLUTO's unit count) are capped in the band but kept in the count below.", "",
         "## Funnel", "", "| step | lots |", "|---|---|"]
    for k, v in funnel.items():
        L.append(f"| {k} | {v:,} |")
    L += ["", "## Market-rate lots by stabilized share (latest tax-bill count / PLUTO residential units)", "",
          "| stabilized share | lots | units |", "|---|---|---|"]
    for _, name in BANDS:
        L.append(f"| {name} | {bands[name]:,} | {units_by_band[name]:,} |")
    L += ["", f"{len(over)} lots register more stabilized units than PLUTO lists residential units (a PLUTO / DOF "
          "mismatch, usually a condo or multi-building lot); they are kept and read as >= 50%. "
          + (f"{len(odd)} of them exceed 105% (ranks {', '.join(f'#{i} ({sh:.0%}: {su} registered vs {u} PLUTO units)' for i, sh, su, u in odd[:4])}"
             f"{', …' if len(odd) > 4 else ''}). **Check the unit count by hand before quoting any of these:** the stake "
             "is priced at PLUTO's unit count, and either source can be the wrong one." if odd else ""), "",
          "## Certified routing stake on the leads (share >= 25%)", "",
          "For each lead: opt's largest AMEEP bundle at the lot's unit count, priced by solve.py + intake.py filed under "
          "AMEEP (rent roll at exactly 25%) and filed under MFEEP. The stake is what filing market-rate gives up.", "",
          "**v0.3 as written cannot price it.** MF-PAYC-001 checks only that the building is AMEEP-eligible "
          "(MF-ELIG-002), never which program it filed under, so v0.3 pays the comprehensive tiers to the MFEEP filing "
          "too and the stake comes out at $0. That contradicts MF-TRAP-001's own title (filing MFEEP \"gives up ... "
          "comprehensive pathway\") and MF-PAYP-001, which does read the program. The staged v0.4 rules add the check "
          "(V04_STAGING_SPEC.md S4, `build/v04_staging/apply.py`, test_s4_comprehensive_tiers_need_ameep); the staged "
          "column is certified against that scratch handoff, not against frozen v0.3.", "",
          "The MFEEP side omits what MFEEP would still pay on the bundle's window and wall-cavity records at the "
          "market-rate per-unit column: opt's comprehensive bundle carries no quantities for them (PAYC pays per dwelling "
          "unit), so MF-PAYP-001 is PENDING and counts $0. The staged stake is therefore an upper bound by that amount.", "",
          "| leads | certified (both filings, both rule sets) | stake v0.3 as written, planning | staged stake, floor | staged stake, planning | staged stake, upside |",
          "|---|---|---|---|---|---|",
          f"| {len(leads):,} | {cert_n:,} | {money(tot[('v03', 'planning')])} | {money(tot[('v04', 'floor')])} | "
          f"{money(tot[('v04', 'planning')])} | {money(tot[('v04', 'upside')])} |", "",
          "The staged column runs on v0.4 staging S5 (MF manual p6): the comprehensive 85% cap is on the sum of measure "
          "costs. opt has no cost table, so it sets each bundle's costs to the smallest total at which no cap binds, "
          "split over the measures. So floor = planning here, and that holds only if the real measure costs are at "
          "least that large. Below it, the 85% cap binds and the stake shrinks.", "",
          f"**A ceiling, not a forecast.** The staged planning stake averages {money(tot[('v04', 'planning')] / max(n_units, 1))} "
          f"per unit across the leads (up to $2,200 on the largest buildings): opt's maximal comprehensive bundle on every "
          f"lead. AMEEP's actual spend was $33.1M in 2025 (~$260 per unit on ~126k units; ~$390 per unit over 2023-25, "
          f"CED scorecard, GAP_SIZING.md), and ConEd's 2026 AMEEP plan is $53.04M (joint LMI plan). "
          f"{money(tot[('v04', 'planning')])} is {tot[('v04', 'planning')] / Decimal('33100000'):.0%} of the 2025 actual and "
          f"{tot[('v04', 'planning')] / Decimal('53040000'):.0%} of the 2026 plan: the typical AMEEP job is a fraction of "
          f"this bundle. What a lead can actually capture is bounded by the scope the owner is really doing and by funding "
          f"(MF manual: \"Incentive availability is contingent on funding authorized by the New York State Public Service "
          f"Commission (PSC).\").", ""]
    if with_ll97:
        L += [f"LL97 2030 fine at current energy use, beside (never netted, STK-INFO-001): {len(l97_true)} of "
              f"{len(leads)} leads carry a positive LL97-PEN-003 in planning, {money(l97_sum)} / yr between them. "
              f"{sum(1 for r in leads if (r.get('ll97') or {}).get('status') == 'FALSE' and (r['ll97'] or {}).get('on_cbl'))} "
              f"are covered and under their 2030 limit at current use ($0); "
              f"{sum(1 for r in leads if (r.get('ll97') or {}).get('status') == 'FALSE' and not (r['ll97'] or {}).get('on_cbl'))} "
              f"are not on the LL97 covered-buildings list; "
              f"{sum(1 for r in leads if (r.get('ll97') or {}).get('status') == 'PENDING')} are pending (no usable LL84 year); "
              f"{sum(1 for r in leads if (r.get('ll97') or {}).get('status') not in ('TRUE', 'FALSE', 'PENDING'))} could not be fetched. "
              f"The fine is what the lot owes regardless of filing; the stake is what filing MFEEP gives up. They are "
              f"different money and are not added.", ""]
    L += ["## Ranked leads", "",
          "| rank | anon_id | boro | units | stabilized | share | count from | fuel (LL84) | filings | first filed | "
          "AMEEP filing | MFEEP (v0.3) | MFEEP (staged) | staged stake | LL97 2030 / yr |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for i, r in enumerate(leads[:60], 1):
        st, l97 = r["st"], r.get("ll97") or {}
        L.append(f"| {i} | {r['anon_id']} | {BORO[r['bbl'][0]]} | {r['units']} | {r['stab_units']} | {min(r['share'], Decimal(9)):.0%} | "
                 f"{STATEMENT.get(r['stab_year'], '—')} | {fuel(r)} | {r['filings']} | {r['first_filing_month']} | "
                 f"{money(st['v04']['ameep']['planning'])} | {money(st['v03']['mfeep']['planning'])} | "
                 f"{money(st['v04']['mfeep']['planning'])} | {money(st['v04']['stake']['planning'])} | "
                 f"{ll97_cell(l97)} |")
    distinct = len([k for k in cache if not str(k).startswith("_")])
    L += ["", f"The full ranked list is `build/audit/rentstab/stab_ameep_top.csv` ({len(leads)} rows). Built in "
          f"{time.time() - t0:.0f} s; {distinct} distinct unit counts certified.", "",
          "## What would make a lead wrong", "",
          "- The rent roll fails the 80% AMI test (stabilized rents above the 80% AMI rent line).",
          "- The owner already files under AMEEP (nothing to recover) or files no ConEd application at all.",
          "- The DOB filing is not the kind of work AMEEP pays for (a boiler repair, not a retrofit).",
          "- The tax-bill count is stale: units deregulated since the June 2025 statement, or registered late.",
          "- opt's bundle is a ceiling for the unit count, not this building's scope; the stake scales with the real scope."]
    (HERE / "STAB_AMEEP_CANDIDATES.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L[:60]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "build"])
    ap.add_argument("--no-ll97", action="store_true")
    a = ap.parse_args()
    fetch() if a.cmd == "fetch" else build(with_ll97=not a.no_ll97)


if __name__ == "__main__":
    main()
