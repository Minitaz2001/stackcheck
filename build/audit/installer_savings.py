"""Installer-side savings audit: what the tool is worth per job, as a band, and which parts of that band are engine
facts versus assumptions.

There is no history to backtest against (no installer's job ledger, no program rejection data). So this is a
scenario replay plus a Monte Carlo:

  1. ENGINE FACTS (deterministic, from the frozen v0.1 solver). A portfolio of jobs = 12 real NYC lots (golden-vector
     public data) x 6 retrofit archetypes (synthetic scopes). Each job is replayed three ways:
       bid time     as_of = start, nothing dated: floor / planning / upside, and a "brochure" figure
                    (rate x quantity per fact sheet, capped at 50% of project cost, + FlexTech 50% of study cost,
                    ignoring every eligibility gate) = what a contractor quoting off the fact sheet would promise;
       clean        every program event dated in a valid order, completion before 2026-10-15, as_of after close-out:
                    the floor here is the realised incentive when the job is run right;
       mistakes     the clean job with one real-world error injected: an event pulled ahead of its FATAL predecessors
                    (study work starts before the FlexTech application; install before the PIOL is signed; etc.), or
                    completion slipping past 2026-10-15. loss = clean floor - mistaken floor.
  2. ASSUMPTIONS (priors, stated, sampled): how often each mistake happens without the tool, how often the tool
     catches it, how much of a lost or mis-promised incentive lands on the installer, how often installers quote the
     brochure, and bid-labour hours saved. Each prior is a triangular (low, mode, high).

savings/job = forfeiture avoided + mis-promise avoided + labour saved. The report keeps the three channels apart and
shows how much of the band each prior carries (swing analysis), so the soft part is visible.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import random
import statistics as st
import sys
from decimal import Decimal
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from stackcheck import dossier as D  # noqa: E402
from stackcheck.solve import Solver  # noqa: E402

H = D.HANDOFF
RATES = yaml.safe_load((H / "rules" / "coned_rates.yaml").read_text(encoding="utf-8"))["rates"]
V = json.loads((H / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))["vectors"]

# ---------------------------------------------------------------- portfolio

LOTS = {}
for v in V:
    b = v["building_state"]["public"]["bbl"]
    if v.get("fixture") and b not in LOTS:
        LOTS[b] = v["building_state"]["public"]
# ConEd's C&I program excludes multifamily (manual p8, CE-ELIG-001); those lots go to its Multifamily program, which
# the engine does not model. Counting their $0 as a fact-sheet over-promise inflated the first run of this audit, so
# they are out of the portfolio (listed in the report).
RESIDENTIAL = {b: p.get("address") for b, p in LOTS.items() if (p["pluto"].get("bldgclass") or "")[:1] in "CDR"}
LOTS = {b: p for b, p in LOTS.items() if b not in RESIDENTIAL}


def sector(pub):
    c = (pub["pluto"].get("bldgclass") or "")[:1]
    return {"O": "commercial", "E": "industrial", "F": "industrial", "C": "multifamily_market_rate",
            "D": "multifamily_market_rate", "R": "multifamily_market_rate"}.get(c, "commercial")


def M(mid, rid, qty, cost, replaces="operational"):
    return {"measure_id": mid, "rate_id": rid, "quantity": str(qty), "cost_usd": str(cost), "peak_kw_saved": None,
            "replaces": replaces}


ARCHETYPES = {  # synthetic scopes, sized like mid-market NYC retrofits; peak kW is the account's 12-month average
    "A1 BAS+VFD office": dict(peak=650, study=60000, energy=900000, m=[M("bas", "bas_electric", 400000, 250000),
                                                       M("vfd", "vfd_prescriptive", 150000, 60000)]),
    "A2 gas controls": dict(peak=80, study=30000, energy=250000, m=[M("oar", "boiler_oar", 8000, 20000),
                                                    M("gas", "custom_gas", 15000, 70000),
                                                    M("pipe", "pipe_insul_le2in", 1200, 18000)]),
    "A3 electrification": dict(peak=300, study=80000, energy=450000, m=[M("dhw", "elec_dhw", 600, 150000),
                                                        M("heat", "elec_space_heat_phased", 2000, 450000)]),
    "A4 steam envelope": dict(peak=400, study=50000, energy=600000, m=[M("env", "envelope_steam", 900, 300000)]),
    "A5 mixed, one failed unit": dict(peak=250, study=40000, energy=300000, m=[M("vfd", "vfd_prescriptive", 120000, 50000, "failed"),
                                                               M("bas", "bas_gas", 10000, 90000)]),
    "A6 small account": dict(peak=70, study=25000, energy=120000, m=[M("vfd", "vfd_prescriptive", 60000, 30000),
                                                     M("oar", "boiler_oar", 3000, 9000)]),
}
SOFT = Decimal("1.18")  # non-install soft costs (design, bid/marketing, permits, QA) on installed cost: Cadmus 2024 VRF 18% (lighting ~31%)
START = dt.date(2026, 1, 5)
STEP = 10  # days between consecutive program events in the clean schedule
NWS_EVENTS = ("coned_nws_agreement_signed", "coned_nws_pre_mv_complete")


def private_for(pub, arch):
    a = ARCHETYPES[arch]
    cost = sum(Decimal(m["cost_usd"]) for m in a["m"])
    mf = sector(pub).startswith("multifamily")
    # mixed-use lot (PLUTO res_area > 0): CE-ELIG-002 scales each measure by the share serving the C&I portion and pays
    # $0 while it is unanswered. The first runs left it unanswered, which zeroed ConEd on 521 E 72 and 3119 Webster and
    # inflated the fact-sheet gap. Proxy: the lot's non-residential floor share from PLUTO.
    res, gsf = Decimal(pub["pluto"].get("res_area") or 0), Decimal(pub["pluto"].get("gsf_total") or 0)
    share = str((1 - res / gsf).quantize(Decimal("0.01"))) if res > 0 and gsf > 0 else None
    measures = copy.deepcopy(a["m"])
    if share:
        for m in measures:
            m["scope_share"] = share
    return {
        "coned_account": {"account_class": "multifamily" if mf else "commercial", "directly_metered": True,
                          "rolling12_avg_peak_kw": str(a["peak"]), "gas_service_class": "SC-2", "sbc_paid": True},
        "building": {"is_multifamily_per_coned": mf, "commercial_share_of_mixed_use": share, "in_operation_more_than_1yr": True,
                     "customer_controls_hvac": True, "existing_equipment_fully_operational": True, "gut_renovation": False,
                     "new_construction": False, "rentable_sf_total": None, "rentable_sf_residential": None,
                     "taxable_assessed_value_usd": None, "sector_for_flextech": sector(pub),
                     "annual_energy_expenditure_usd": str(a["energy"])},
        "study": {"planned": True, "study_cost_usd": str(a["study"]), "service_type": "ll97_decarbonization_plan",
                  "first_time_flextech_participant": None, "entity_flextech_2yr_total_usd": None},
        "project": {"total_project_cost_usd": str((cost * SOFT).quantize(Decimal(1))), "requires_dob_permit": True,
                    "planned_capex_usd": None, "measures": measures},
        "prior_incentives": {"applied_or_received_same_project": []},
        "events": {},
    }


def clean_events():
    seq = [e for e in D.SEQUENCE]
    # the NWS steps sit just before install start (they gate it)
    i = seq.index("equipment_install_start")
    seq[i:i] = list(NWS_EVENTS)
    return {e: (START + dt.timedelta(days=STEP * k)).isoformat() for k, e in enumerate(seq)}


def brochure(priv):
    """What a contractor promises off the fact sheet: rate x qty, 50% project-cost cap, FlexTech 50% of the study."""
    ce = sum(Decimal(RATES[m["rate_id"]]["usd_per_unit"]) * Decimal(m["quantity"]) for m in priv["project"]["measures"])
    ce = min(ce, Decimal(priv["project"]["total_project_cost_usd"]) * Decimal("0.5"))
    return ce + Decimal(priv["study"]["study_cost_usd"]) * Decimal("0.5")


# ---------------------------------------------------------------- engine replay

def totals(state, solver):
    a = D.analyse(state, solver)
    return a, {m: a["totals"][m] for m in ("floor", "planning", "upside")}


def replay(solver):
    jobs = []
    ev0 = clean_events()
    close = dt.date.fromisoformat(max(ev0.values())) + dt.timedelta(days=10)
    for bbl, pub in LOTS.items():
        for arch in ARCHETYPES:
            priv = private_for(pub, arch)
            bid = {"schema_version": "0.1", "as_of": START.isoformat(), "public": pub, "private": priv}
            _, tb = totals(bid, solver)
            clean = copy.deepcopy(bid)
            clean["as_of"] = close.isoformat()
            clean["private"]["events"] = dict(ev0)
            ac, tc = totals(clean, solver)
            job = {"bbl": bbl, "address": pub.get("address"), "arch": arch, "brochure": brochure(priv),
                   "bid": tb, "clean": tc, "violated_in_clean": [e["rule"] for e in ac["edges"] if e["status"] == "VIOLATED"],
                   "mistakes": {}}
            # one mistake at a time: pull an event ahead of all its FATAL predecessors
            preds = {}
            for e in ac["edges"]:
                if e["severity"] == "FATAL" and e["before"] in ev0 and e["after"] in ev0:
                    preds.setdefault(e["after"], set()).add(e["before"])
            for evt, ps in preds.items():
                bad = copy.deepcopy(clean)
                bad["private"]["events"][evt] = (min(dt.date.fromisoformat(ev0[p]) for p in ps) - dt.timedelta(days=1)).isoformat()
                _, tm = totals(bad, solver)
                job["mistakes"][f"early:{evt}"] = tc["floor"] - tm["floor"]
            # completion slips past the PY2026 deadline (2026-10-15)
            late = copy.deepcopy(clean)
            for e in ("equipment_install_complete", "coned_completion_submitted", "icap_final_filed"):
                late["private"]["events"][e] = "2026-11-02"
            late["as_of"] = "2026-11-20"
            _, tl = totals(late, solver)
            job["mistakes"]["late:completion_after_oct15"] = tc["floor"] - tl["floor"]
            jobs.append(job)
    return jobs


# ---------------------------------------------------------------- assumptions (priors)

PRIORS = {  # sources and reasoning per prior: audit/SOURCES.md
    # P(mistake happens on a job, no tool). Per mistake family; low / mode / high.
    "p_early_study": (0.005, 0.03, 0.08),     # study work starts before NYSERDA has the complete application (no data)
    # install before PIOL / pre-inspection / NTP. Floor = ConEd 2009-11 tracking: 25 of ~6,700 applications discontinued
    # as "Project Already Completed" (0.37%), a survivorship-biased lower bound (a forfeiter who knows rarely applies)
    "p_early_install": (0.0037, 0.015, 0.05),
    "p_early_other": (0.01, 0.03, 0.06),      # any other FATAL ordering slip
    "p_late": (0.05, 0.15, 0.30),             # completion slips past the program deadline
    "late_haircut": (0.0, 0.25, 0.60),        # ConEd "may reduce" a late project's incentive: unpublished, so a prior
    "catch": (0.60, 0.85, 0.95),              # share of those the checklist prevents
    "installer_share": (0.20, 0.50, 1.00),    # share of a lost/mis-promised incentive the installer eats
    "p_brochure": (0.20, 0.45, 0.70),         # share of bids priced off the fact sheet
    "dispute_share": (0.10, 0.30, 0.60),      # share of a brochure over-promise that becomes a concession
    "hours_saved": (1.0, 3.0, 6.0),           # of ~42 h commercial bid prep (Cadmus 2024: $4,228 mean, IQR $1.0-6.0k)
    "rate_usd_h": (75, 100, 120),             # Cadmus 2024 downstate burdened: admin $76, marketing/bid $101, design $109
}


def tri(rng, lo, mode, hi):
    return rng.triangular(lo, hi, mode)


def family(key):
    if key.startswith("late:"):
        return "p_late"
    if "flextech_study_work_start" in key:
        return "p_early_study"
    if "equipment_install_start" in key:
        return "p_early_install"
    return "p_early_other"


def job_savings(job, p):
    fam = {}
    for k, loss in job["mistakes"].items():
        fam.setdefault(family(k), []).append(float(loss))
    forfeit = 0.0
    for f, losses in fam.items():
        # a family's slip is one event; take the mean loss across its members as that slip's cost
        cut = p["late_haircut"] if f == "p_late" else 1.0  # engine floor drops a late line to $0; the real cut is unknown
        forfeit += p[f] * st.mean(losses) * cut * p["catch"] * p["installer_share"]
    over = max(0.0, float(job["brochure"] - job["clean"]["floor"]))
    mispromise = p["p_brochure"] * over * p["dispute_share"] * p["installer_share"]
    labour = p["hours_saved"] * p["rate_usd_h"]
    return forfeit, mispromise, labour


def monte_carlo(jobs, n=20000, seed=7, fixed=None):
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        p = {k: tri(rng, *v) for k, v in PRIORS.items()}
        if fixed:
            p.update(fixed)
        j = jobs[rng.randrange(len(jobs))]
        out.append(job_savings(j, p))
    return out


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))]


def money(x):
    return f"${x:,.0f}"


def main():
    solver = Solver(H)
    jobs = replay(solver)
    report = []
    W = report.append
    W("# installer savings audit (PY2026 rules, frozen v0.1 engine)\n")
    W(f"{len(jobs)} jobs = {len(LOTS)} real lots x {len(ARCHETYPES)} synthetic scopes. Engine facts first, then the band.\n")
    W("Excluded (residential class; ConEd C&I does not apply, its Multifamily program is out of scope): " + ", ".join(RESIDENTIAL.values()))

    # sanity: the clean schedule must violate nothing
    dirty = [(j["bbl"], j["arch"], j["violated_in_clean"]) for j in jobs if j["violated_in_clean"]]
    W(f"clean schedules with a violated edge: {len(dirty)} (must be 0)\n")

    W("## engine facts per archetype (means over the lots in the portfolio)\n")
    W("| scope | brochure promise | bid floor | bid planning | bid upside | realised (clean) | brochure over-promise | worst single mistake |")
    W("|---|---|---|---|---|---|---|---|")
    for arch in ARCHETYPES:
        js = [j for j in jobs if j["arch"] == arch]
        f = lambda key: st.mean(float(key(j)) for j in js)
        worst = st.mean(max(float(x) for x in j["mistakes"].values()) for j in js)
        W(f"| {arch} | {money(f(lambda j: j['brochure']))} | {money(f(lambda j: j['bid']['floor']))} | "
          f"{money(f(lambda j: j['bid']['planning']))} | {money(f(lambda j: j['bid']['upside']))} | "
          f"{money(f(lambda j: j['clean']['floor']))} | {money(f(lambda j: max(0, j['brochure'] - j['clean']['floor'])))} | {money(worst)} |")

    W("\n## dollars a single mistake forfeits (engine fact), across all jobs where it can happen\n")
    W("| mistake | jobs where it costs > $0 | mean loss when it bites | max |")
    W("|---|---|---|---|")
    keys = sorted({k for j in jobs for k in j["mistakes"]})
    for k in keys:
        ls = [float(j["mistakes"][k]) for j in jobs if k in j["mistakes"]]
        bite = [x for x in ls if x > 0]
        W(f"| {k.split(':', 1)[1]} ({k.split(':')[0]}) | {len(bite)}/{len(ls)} | {money(st.mean(bite)) if bite else '—'} | {money(max(ls))} |")

    W("\n## bid accuracy (engine fact): error of each bid figure against the realised clean incentive\n")
    W("| bid figure | mean abs error | mean over-promise | jobs over-promised by > $25k |")
    W("|---|---|---|---|")
    for name, get in (("brochure (fact sheet, no gates)", lambda j: j["brochure"]), ("engine upside", lambda j: j["bid"]["upside"]),
                      ("engine planning", lambda j: j["bid"]["planning"]), ("engine floor", lambda j: j["bid"]["floor"])):
        err = [float(get(j) - j["clean"]["floor"]) for j in jobs]
        W(f"| {name} | {money(st.mean(abs(e) for e in err))} | {money(st.mean(max(0, e) for e in err))} | "
          f"{sum(e > 25000 for e in err)}/{len(err)} |")

    sims = monte_carlo(jobs)
    tot = [sum(s) for s in sims]
    W("\n## the band: installer savings per job (Monte Carlo, 20k draws over jobs x priors)\n")
    W("| channel | p10 | median | mean | p90 |")
    W("|---|---|---|---|---|")
    for i, name in enumerate(("forfeiture avoided", "mis-promise avoided", "bid labour saved")):
        xs = [s[i] for s in sims]
        W(f"| {name} | {money(pct(xs, .1))} | {money(pct(xs, .5))} | {money(st.mean(xs))} | {money(pct(xs, .9))} |")
    W(f"| **total** | **{money(pct(tot, .1))}** | **{money(pct(tot, .5))}** | **{money(st.mean(tot))}** | **{money(pct(tot, .9))}** |")
    rng = random.Random(11)
    port = []
    for _ in range(5000):  # one installer-year: priors drawn ONCE (error rate, contract terms are the installer's), 20 jobs
        p = {k: tri(rng, *v) for k, v in PRIORS.items()}
        port.append(sum(sum(job_savings(jobs[rng.randrange(len(jobs))], p)) for _ in range(20)))
    W("\none installer-year of 20 jobs (priors shared across the year, 5k reps): "
      f"p10 {money(pct(port, .1))}, median {money(pct(port, .5))}, p90 {money(pct(port, .9))}")

    # size calibration: ConEd C&I Clean Energy Dashboard scorecard (Q3 2026 filing), programs CE-E/G-M-C-3N + 3N1,
    # 2021-2025: $193.2M incentives and services over 2,346 participants acquired = $82.4k per participant. The six
    # synthetic scopes realise a mean well above that, and forfeiture and mis-promise scale linearly with job size.
    ced_mean = 82400.0
    arch_mean = st.mean(float(j["clean"]["floor"]) for j in jobs)
    k = ced_mean / arch_mean
    cal = [(f * k, m * k, l) for f, m, l in sims]
    ctot = [sum(s) for s in cal]
    rng = random.Random(11)
    cport = []
    for _ in range(5000):
        p = {kk: tri(rng, *v) for kk, v in PRIORS.items()}
        cport.append(sum((lambda s: s[0] * k + s[1] * k + s[2])(job_savings(jobs[rng.randrange(len(jobs))], p))
                         for _ in range(20)))
    W(f"\n### scaled to ConEd's actual mean C&I incentive (${ced_mean/1000:.1f}k per participant, CED 2021-2025; "
      f"synthetic scopes realise {money(arch_mean)}, so x{k:.2f})\n")
    W(f"per job: p10 {money(pct(ctot, .1))}, median {money(pct(ctot, .5))}, mean {money(st.mean(ctot))}, "
      f"p90 {money(pct(ctot, .9))}. installer-year: p10 {money(pct(cport, .1))}, median {money(pct(cport, .5))}, "
      f"p90 {money(pct(cport, .9))}. The real book is right-skewed, so its median job is smaller than $82k and its "
      "tail larger; a flat scale keeps the synthetic shape.")

    W("\n## which prior carries the band (swing: mean total with that prior pinned at low vs high)\n")
    W("| prior | low | high | swing |")
    W("|---|---|---|---|")
    base = {k: v[1] for k, v in PRIORS.items()}
    rows = []
    for k, (lo, mo, hi) in PRIORS.items():
        m = lambda val: st.mean(sum(job_savings(j, {**base, k: val})) for j in jobs)
        rows.append((abs(m(hi) - m(lo)), k, m(lo), m(hi)))
    for sw, k, a, b in sorted(rows, reverse=True):
        W(f"| {k} | {money(a)} | {money(b)} | {money(sw)} |")

    (HERE / "INSTALLER_SAVINGS.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    (HERE / "jobs.json").write_text(json.dumps(jobs, default=str, indent=1), encoding="utf-8")
    print("\n".join(report))


if __name__ == "__main__":
    main()
