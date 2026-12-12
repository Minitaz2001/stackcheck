"""Point-stuffing / cliff sweep over the v0.3 multifamily menu with stackcheck.opt, every dollar certified by solve.py.

    python build/audit/point_stuffing.py      -> build/audit/POINT_STUFFING_ARB.md

Grid: units [6, 15, 25, 40, 75, 120, 250, 400] x {pre-1979 steam (HTE points count), no HTE} x {AMEEP rent roll (gas),
AMEEP-E regulated oil}; plus the 181 central-tier AMEEP-E candidates from ameepe/ameepe_candidates.csv (units and year
built only; steam distribution isn't public, so HTE measures are left out there). No measure costs are assumed: a
cliff's payout jump is the break-even cost of the scope added to cross it.
"""
from __future__ import annotations

import csv
import sys
import time
from decimal import Decimal as D
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from stackcheck.opt import Building, Menu, certify, cliffs, search  # noqa: E402
from stackcheck.solve import Solver  # noqa: E402

V03 = HERE.parents[1] / "handoff" / "v0.3"
DUS = [6, 15, 25, 40, 75, 120, 250, 400]


def money(x):
    return f"${x:,.0f}" if x == x.to_integral_value() else f"${x:,.2f}"


def fpu(cert):
    t = cert.totals
    return " / ".join(money(t[m]) for m in ("floor", "planning", "upside"))


def short(rids):
    return ", ".join(r.replace("mf_pts_", "").replace("mf_", "") for r in rids) or "—"


def main():
    t0 = time.time()
    menu, solver = Menu(V03), Solver(V03)
    n_cert, n_bad, bad = 0, 0, []

    def cert(c):
        nonlocal n_cert, n_bad
        r = certify(menu, c, solver)
        n_cert += 1
        if r.mismatches:  # this experiment deliberately runs intake-invalid counterfactuals
            n_bad += 1
            bad.append((c.building.label, r.mismatches))
        return r

    grid = [Building(du, tr, 1925 if hte else 1990, None, hte, label=f"{du} DU, {'AMEEP-E oil' if tr == 'ameepe' else 'AMEEP rent roll'}, {'pre-1979 steam' if hte else 'no HTE'}")
            for du, hte, tr in product(DUS, (True, False), ("ameep", "ameepe"))]
    rows, crossings, best = [], [], {}
    for b in grid:
        c = search(menu, b)
        bc = cert(c)
        best[b.label] = (c, bc)
        steps = cliffs(menu, b, solver)
        n_cert += sum(1 for s in steps if s["feasible"])
        for s in steps:
            if s["feasible"] and not s["certified"].ok:
                n_bad += 1
                bad.append((b.label + " " + s["step"], s["certified"].mismatches))
        feas = {s["step"]: s for s in steps if s["feasible"]}
        base = feas.get("no comprehensive")
        chain = [("no comprehensive", "Tier A"), ("Tier A", "Tier B"), ("Tier B", "Tier C"),
                 ("no comprehensive", "AMEEP-E comprehensive (50 pts, no fossil)")]
        for lo, hi in chain:
            if lo in feas and hi in feas:
                a, z = feas[lo]["candidate"], feas[hi]["candidate"]
                jump = feas[hi]["certified"].totals["floor"] - feas[lo]["certified"].totals["floor"]
                added = [r for r in z.measures if r not in a.measures]
                crossings.append({"b": b, "cross": f"{lo} → {hi}", "jump": jump, "mix": z.measures, "added": added,
                                  "pts": z.points, "cert": feas[hi]["certified"],
                                  "per_measure": jump / max(len(added), 1)})
        rows.append((b, c, bc))

    # alternatives at the most valuable cliffs (no-good cuts), so "fewest measures" isn't read as "cheapest"
    # one row per distinct cliff: the same (units, crossing) repeats across track / HTE variants with the same jump
    uniq = {}
    for x in crossings:
        k = (x["b"].du, x["cross"], x["jump"])
        if k not in uniq:
            uniq[k] = dict(x, variants=[])
        uniq[k]["variants"].append(x["b"].label.split(", ", 1)[1])
    top = sorted(uniq.values(), key=lambda x: (-x["jump"], -x["per_measure"]))[:15]
    alts = {}
    for x in top[:5]:
        b = x["b"]
        force = ({"tier": x["cross"].split("→ Tier ")[1][0], "ameepe_comp": False} if "Tier" in x["cross"].split("→")[1]
                 else {"payc": False, "ameepe_comp": True})
        ex, got = [x["mix"]], []
        for _ in range(3):
            c = search(menu, b, "min_measures", force=force, exclude_bundles=ex)
            if c is None:
                break
            r = cert(c)
            got.append((c, r))
            ex.append(c.measures)
        alts[id(x)] = got

    # unit-count cliffs (no measures involved): the 5-25 unit adder and the AMEEP-E $1M knee
    unit_cliffs = []
    for du in (25, 26):
        b = Building(du, "ameep", 1990, None, False, label=f"{du} DU")
        c = search(menu, b, "min_measures", force={"tier": "C"})
        unit_cliffs.append((du, cert(c)))
    knee = []
    for du in (69, 70):
        b = Building(du, "ameepe", 1990, None, False, label=f"{du} DU oil")
        comp = search(menu, b, "min_measures", force={"payc": False, "ameepe_comp": True})
        non = search(menu, b, "min_measures", force={"payc": False, "ameepe_comp": False})
        knee.append((du, cert(comp), cert(non)))

    # 181 BBLs (central tier)
    cand = [r for r in csv.DictReader(open(HERE / "ameepe" / "ameepe_candidates.csv", encoding="utf-8"))
            if r["eligible_central"] == "True"]
    bbl_rows = []
    for r in cand:
        du = int(r["dwelling_units"])
        yb = int(float(r["year_built"])) if r["year_built"] else None
        b = Building(du, "ameepe", yb, None, None, label=r["bbls"].split(";")[0])
        c = search(menu, b)
        cr = cert(c)
        compc = search(menu, b, "min_measures", force={"payc": False, "ameepe_comp": True})
        comp_cert = cert(compc) if compc else None
        bbl_rows.append((r, b, c, cr, comp_cert))

    # ---------------------------------------------------------------- report
    L = ["# Point-stuffing and cliff arbitrage (v0.3 multifamily, CP-SAT + certified)", "",
         "Generated by `build/audit/point_stuffing.py` with `stackcheck/opt.py`. Every dollar below is solve.py's",
         "(`handoff/v0.3`, floor / planning / upside), not the optimizer's: opt proposes a bundle, solve.py certifies it,",
         "and a mismatch over $0.01 is a failure.", "",
         f"**Certification:** {n_cert} bundles run through solve.py and intake.py; **{n_bad} mismatches**.", "",
         "**What this is and isn't.**",
         "- **No measure costs are assumed.** No program document gives them, and the 12-09 decision bars unverified",
         "  figures. A cliff's payout jump is the break-even cost of the scope added to cross it. Net arbitrage and",
         "  incentive per capex dollar need a cost table; `opt.search(..., objective=\"net\" | \"ratio\", costs=...)` takes one.",
         "- **\"Fewest measures\" is not \"cheapest\".** It leans toward heavy items like a chiller and cooling tower, which",
         "  many multifamily buildings don't have. opt doesn't know a building's plant, so a real run passes the measures",
         "  that fit. The alternatives table shows other mixes that cross the same cliff.",
         "- **Caps.** Without costs, each bundle is certified at the smallest project cost where neither 85% cap binds",
         "  (payout ÷ 0.85). Below that cost, the 85% cap governs.",
         "- **One record per Table 4 end use** (manual p16). The rules sum points over every listed measure, so a list",
         "  with two variants of one end use scores twice. See \"Stuffing the rules would pay\" below.", ""]

    L += ["## Top 15 cliff crossings by certified payout jump", "",
          "Jump = certified floor at the higher step minus the lower step. Each side is the fewest-measure bundle (CP-SAT),",
          "certified. Break-even per added measure = jump ÷ measures added.", "",
          "| # | building | crossing | bundle at the higher step | points (AMEEP / AMEEP-E) | added | jump | break-even per added measure | certified floor / planning / upside |",
          "|---|---|---|---|---|---|---|---|---|"]
    for i, x in enumerate(top, 1):
        var = "all 4 variants" if len(x["variants"]) == 4 else "; ".join(x["variants"])
        L.append(f"| {i} | {x['b'].du} DU ({var}) | {x['cross']} | {short(x['mix'])} | {x['pts']['ameep']} / {x['pts']['ameepe']} | "
                 f"{short(x['added'])} | **{money(x['jump'])}** | {money(x['per_measure'])} | {fpu(x['cert'])} |")
    L += ["", "### Other mixes that cross the five biggest cliffs", "",
          "| building | crossing | alternative bundle | points | certified floor |", "|---|---|---|---|---|"]
    for x in top[:5]:
        for c, r in alts[id(x)]:
            L.append(f"| {x['b'].label} | {x['cross']} | {short(c.measures)} | {c.points['ameep']} / {c.points['ameepe']} | {money(r.totals['floor'])} |")

    L += ["", "## Best certified bundle per grid cell", "",
          "| building | pathways | bundle | points (AMEEP / AMEEP-E) | tier | certified floor / planning / upside |",
          "|---|---|---|---|---|---|"]
    for b, c, bc in rows:
        L.append(f"| {b.label} | {c.paths['ameep_pathway'][:4]} AMEEP / {c.paths['ameepe_pathway'][:4] if b.track == 'ameepe' else '—'} AMEEP-E | "
                 f"{short(c.measures)} | {c.points['ameep']} / {c.points['ameepe']} | {c.points['tier'] or '—'} | {fpu(bc)} |")

    L += ["", "## Unit-count cliffs (no measures involved)", ""]
    (d25, c25), (d26, c26) = unit_cliffs
    L += [f"- **The 5-25 unit adder.** At Tier C, 25 units certify at {money(c25.totals['floor'])} and 26 units at "
          f"{money(c26.totals['floor'])}. Adding one unit loses {money(c25.totals['floor'] - c26.totals['floor'])} "
          "(Table 5 small-building adder).", ]
    for du, cc, cn in knee:
        L.append(f"- **AMEEP-E $1M knee, {du} units:** comprehensive {money(cc.totals['floor'])} vs non-comprehensive "
                 f"{money(cn.totals['floor'])}: the 50-point bonus is worth {money(cc.totals['floor'] - cn.totals['floor'])}.")
    L += ["- Above ~69 units (space + DHW), the $1M cap absorbs the comprehensive bonus. The better move for a large oil",
          "  building is non-comprehensive AMEEP-E plus AMEEP comprehensive; the two are exclusive only when AMEEP-E is",
          "  comprehensive.", ""]

    L += ["## MF-TRAP-001: AMEEP optimum vs MFEEP optimum, by unit tier", "",
          "MFEEP has no comprehensive pathway, so on a points bundle the routing trap forfeits the whole AMEEP",
          "comprehensive payout. The measure-by-measure part (affordable vs market rates, 85% vs 70% caps) needs",
          "quantities and costs, so it isn't priced here. The per-unit rate gaps are in `coned_rates.yaml` (`usd_aff`",
          "vs `usd_mr`).", "",
          "| units | AMEEP comprehensive optimum, pre-1979 steam | no HTE | MFEEP comprehensive | spread (no HTE) |",
          "|---|---|---|---|---|"]
    for du in DUS:
        h = best[f"{du} DU, AMEEP rent roll, pre-1979 steam"][1].totals["floor"]
        n = best[f"{du} DU, AMEEP rent roll, no HTE"][1].totals["floor"]
        L.append(f"| {du} | {money(h)} | {money(n)} | $0 | **{money(n)}** |")
    L += ["", "400 units is under the 500-unit line; above it MF-PAYC-001 is case by case (PENDING), and opt predicts nothing.", ""]

    gain = [(r, b, c, cr, cc) for r, b, c, cr, cc in bbl_rows if cc is not None]
    better = [g for g in gain if g[3].totals["floor"] > g[4].totals["floor"]]
    tot_best = sum((g[3].totals["floor"] for g in bbl_rows), D(0))
    tot_comp = sum((g[4].totals["floor"] for g in gain), D(0))
    big = [g for g in bbl_rows if g[1].du > 500]
    L += ["## The 181 central-tier AMEEP-E buildings", "",
          "Units and year built from PLUTO via `ameepe/ameepe_candidates.csv`; scope space + DHW. Steam distribution isn't",
          "public, so hard-to-electrify measures are excluded (opt won't predict a rule that would read PENDING).", "",
          f"- **Certified best-bundle total: {money(tot_best)}** across {len(bbl_rows)} buildings, vs {money(tot_comp)} if each",
          "  took AMEEP-E comprehensive alone.",
          f"- In **{len(better)}** buildings, non-comprehensive AMEEP-E + AMEEP comprehensive beats AMEEP-E comprehensive,",
          f"  by {money(sum((g[3].totals['floor'] - g[4].totals['floor'] for g in better), D(0)))} in all.",
          f"- {len(big)} buildings are over 500 units: AMEEP comprehensive is case by case there, and opt counts only AMEEP-E.",
          "- These totals sit on the same cap-neutral project costs, and the same plant-applicability caveat applies.", "",
          "| BBL | borough | units | pathways | bundle | certified floor | AMEEP-E comprehensive alone |", "|---|---|---|---|---|---|---|"]
    for r, b, c, cr, cc in sorted(bbl_rows, key=lambda g: -(g[3].totals["floor"] - (g[4].totals["floor"] if g[4] else 0)))[:25]:
        L.append(f"| {b.label} | {r['borough']} | {b.du} | {c.paths['ameep_pathway'][:4]} / {c.paths['ameepe_pathway'][:4]} | "
                 f"{short(c.measures)} | {money(cr.totals['floor'])} | {money(cc.totals['floor']) if cc else '—'} |")
    L += ["", "(Top 25 by gain over comprehensive-alone; all 181 are certified.)", ""]

    # stuffing demo: one end use (energy management), every rate record that represents it
    from stackcheck.intake import MF_END_USE
    b = Building(40, "ameep", 1990, None, False, label="40 DU")
    ems = set(MF_END_USE["ems"])
    honest = search(menu, b, "max", allowed=ems)
    stuffed = search(menu, b, "max", allowed=ems, end_use_groups=False)
    sh, ss = cert(honest), cert(stuffed)
    L += ["## Stuffing the rules would pay (and intake now catches)", "",
          f"One end use, an energy management system, on 40 units. Listed once it scores 15 points (Table 4), short of",
          f"Tier A's 80, so the honest optimum lists nothing and certifies {money(sh.totals['floor'])}. Listed as every record that represents it ({short(stuffed.measures)}), it",
          f"scores {stuffed.points['ameep']} points, Tier {stuffed.points['tier']}, and solve.py certifies {money(ss.totals['floor'])}.",
          f"intake.py flags: {', '.join(sorted({f['code'] for f in ss.intake})) or 'nothing'}.",
          "The rules (MF-PAYC-001, MF-PAYE-001) sum points over every listed measure, so duplicates score. The new",
          "`MF_MEASURE_SAME_END_USE` intake error is the guard. A rule-side fix would wait for v0.4, since handoff/v0.3",
          "stays untouched.", ""]
    if bad:
        L += ["## Certification failures", ""] + [f"- {lab}: {'; '.join(m)}" for lab, m in bad]
    L += [f"_Run time {time.time() - t0:.0f} s._", ""]
    (HERE / "POINT_STUFFING_ARB.md").write_text("\n".join(L), encoding="utf-8")
    print(f"certified {n_cert}, mismatches {n_bad}, {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
