"""V03_R9_MUTATION.md from MUTATION_v03_r9.json, the r9 stress vectors and the rate oracle.

    python -I build/audit/r9_report.py

Every non-killed mutant is put in exactly one class, with the argument written next to it:
  EQUIV      no BuildingState distinguishes it from the original (argument from the rule text)
  DOMAIN     distinguishable only by an intake-invalid state (a repeated end use, MF_MEASURE_SAME_END_USE)
  ORACLE     not killed by a vector, but the rate oracle (ConEd's own PY2026 calculators) pins the field
  ORACLE-GAP killable only on keys the v0.3 oracle gets wrong (the MF window gap), so vectors are disputed there
  OPEN       none of the above: a real vector gap
Kills whose first killing vector is a repetition-device vector are reported as DOMAIN kills (the repetition vectors run
last, so no intake-valid vector killed them).
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
V03 = ROOT / "handoff" / "v0.3"
M8 = json.loads((HERE / "MUTATION_v03_r8.json").read_text(encoding="utf-8"))
M9 = json.loads((HERE / "MUTATION_v03_r9.json").read_text(encoding="utf-8"))
VEC = json.loads((ROOT / "build" / "tests" / "vectors_v03_r9.json").read_text(encoding="utf-8"))["vectors"]
ORC = json.loads((HERE / "RATE_ORACLE_v26.json").read_text(encoding="utf-8"))
RATES = yaml.safe_load((V03 / "rules" / "coned_rates.yaml").read_text(encoding="utf-8"))["rates"]
REP = {v["id"] for v in VEC if "repetition" in v["tags"]}
PINNED = {(m["rate_id"], m["field"]) for m in ORC["mappings"]}
GOLD = len(json.loads((V03 / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))["vectors"])

MF_WINDOW_MASKED = {"MF-ELIG-002", "MF-ELIG-003", "MF-TRAP-001", "MF-INFO-001", "MF-PAYP-001", "MF-PAYC-001",
                    "MF-PAYE-001", "MF-PAYM-001"}
RULE_EQUIV = {
    ("MF-PAYM-001", "drop caps[1]"): "the $1M cap cannot bind: du <= 100 x ($5,000 + $1,000) = $600,000 max",
    ("MF-PAYM-001", "payout_formula: num 0->1"): "max(1, x) = max(0, x) when TRUE: du >= 5, so x >= $5,000",
    ("MF-PAYP-001", "let.n_paid: num 1->2"): "n_paid is read only as n_paid > 0",
    ("MF-PAYE-001", "drop preconditions[1]"): "electrification_scope's enum is exactly [space_heat, dhw, both] (or null, which the payout formula reads as UNKNOWN anyway): dropping the test changes only the missing-input list, never a status or a dollar",
    ("MF-PAYM-001", "drop preconditions[4]"): "electrification_scope's enum is exactly [space_heat, dhw, both] (or null, which the payout formula reads as UNKNOWN anyway): dropping the test changes only the missing-input list, never a status or a dollar",
    ("LL97-PEN-001", "preconditions.2: rel <=->< @41"): "LL97-PATH-001.first_penalty_year is one of 2024 / 2026 / 2035 / null; nothing sits at 2029",
    ("LL97-PEN-001", "preconditions.2: num 2029->2030"): "LL97-PATH-001.first_penalty_year is one of 2024 / 2026 / 2035 / null; nothing sits at 2029-2030",
    ("LL97-PEN-003", "preconditions.2: rel <=->< @41"): "LL97-PATH-001.first_penalty_year is one of 2024 / 2026 / 2035 / null; nothing sits on the edge",
}


def rate_class(m):
    """(class, reason) for a non-killed coned_rates.yaml mutant."""
    rid, rest = m["mutant"].split(".", 2)[1:3] if m["mutant"].startswith("rates.") else (None, None)
    field, op = rest.split(" ", 1)
    x = RATES[rid]
    if x.get("commodity") == "mf_points" and field in ("usd_mr", "usd_aff"):
        return "EQUIV", "usd field of a points-only row: MF-PAYP-001 reads usd_* only for commodity 'mf'"
    if field == "points_hte_only":
        v = Decimal(str(x.get("points_hte_only") or 0))
        if v == 0 and op == "-1ulp":
            return "EQUIV", "points_hte_only is read only as == 1; 0 and -1 behave the same"
        if Decimal(str(x.get("points_ameep") or 0)) == 0:
            return "EQUIV", "the asterisk gates only points_ameep, which is 0 on this row"
    if field in ("points_ameep", "points_ameepe") and op == "+1ulp":
        return "DOMAIN", ("+1 point on a row whose points are a multiple of 5 in a points table of multiples of 5: "
                          "crossing a 50/80/100/130 edge needs five copies, an intake-invalid repeated end use")
    if (rid, field) in PINNED:
        return "ORACLE", "pinned by ConEd's PY2026 calculator (RATE_ORACLE_v26.json)"
    return "OPEN", "no vector reaches it"


def rule_class(m):
    if (m["rule"], m["mutant"]) in RULE_EQUIV:
        return "EQUIV", RULE_EQUIV[(m["rule"], m["mutant"])]
    if m["mutant"] == "window.start-1d" and m["rule"] in MF_WINDOW_MASKED:
        return "EQUIV", ("as_of 2025-12-31 would wake the rule, but it reads MF-ELIG-001 (directly or through a payout "
                         "line), which is out of its own window and FALSE, so the outcome is the same FALSE")
    if m["mutant"] == "window.start-1d" and m["rule"] == "MF-ELIG-001":
        return "ORACLE-GAP", "visible only on as_of 2025-12-31, where the v0.3 oracle ignores the MF window (disputed keys)"
    if m["rule"] == "MF-TRAP-001" and "num 0->1" in m["mutant"]:
        return "EQUIV", "an else-branch 0 of an informational output that is not in any stack total, read only when the trap is FALSE"
    return "OPEN", "no vector reaches it"


def rates(ms, fname):
    tot = [m for m in ms if m["file"] == fname]
    k = [m for m in tot if m["status"] == "killed"]
    krep = [m for m in k if m.get("by") in REP]
    return tot, k, krep


def pct(a, b):
    return f"{100 * a / b:.1f}%" if b else "n/a"


def main():
    r8 = defaultdict(Counter)
    for m in M8["mutants"]:
        r8[m["file"]][m["status"]] += 1
        r8[m["file"]]["n"] += 1
    files = list(dict.fromkeys(m["file"] for m in M9["mutants"]))
    rows, classes, detail = [], defaultdict(Counter), defaultdict(list)
    for f in files:
        tot, k, krep = rates(M9["mutants"], f)
        nk = [m for m in tot if m["status"] != "killed"]
        for m in nk:
            c, why = rate_class(m) if f == "coned_rates.yaml" else rule_class(m)
            classes[f][c] += 1
            detail[f].append((c, m, why))
        classes[f]["DOMAIN_KILL"] = len(krep)
        eq = classes[f]["EQUIV"]
        orc = classes[f]["ORACLE"]
        n = len(tot)
        rows.append([f, r8[f]["n"], pct(r8[f]["killed"], r8[f]["n"]), n, len(k), pct(len(k), n), pct(len(k), n - eq),
                     pct(len(k) - len(krep), n - eq - classes[f]["DOMAIN"] - len(krep)), pct(len(k) + orc, n - eq),
                     eq, classes[f]["DOMAIN"] + len(krep), classes[f]["ORACLE-GAP"], classes[f]["OPEN"]])
    allk = sum(1 for m in M9["mutants"] if m["status"] == "killed")
    L = ["# V03_R9_MUTATION: frozen v0.3 under mutation with the r9 stress vectors", "",
         "Generated by `build/audit/r9_report.py` from `MUTATION_v03_r9.json`. Run:",
         f"`python -m stackcheck.mutate --handoff handoff/v0.3 --all --vectors build/tests/vectors_v03_r9.json`, with "
         f"{GOLD} golden vectors plus the r9 stress vectors ({len(VEC)} for coned_mf.yaml, which was re-run after the last five "
         f"were added; {len(VEC) - 5} for the other files, which those five do not reach). The stress vectors are oracle-derived "
         "(`tools/derive_expected_v03.py`) and live in `build/tests/vectors_v03_r9.json`; `golden_bbls.json` and the "
         "rules are untouched.", "",
         f"Overall: **{allk}/{len(M9['mutants'])} killed ({pct(allk, len(M9['mutants']))})**, up from r8's "
         f"{sum(1 for m in M8['mutants'] if m['status'] == 'killed')}/{len(M8['mutants'])}.", "",
         "## Kill rates", "",
         "| file | r8 mutants | r8 kill | r9 mutants | killed | kill rate | excl. equivalent | intake-valid only* | + rate oracle | equivalent | domain-only | oracle gap | open |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    L += ["| " + " | ".join(str(x) for x in r) + " |" for r in rows]
    L += ["", "*Intake-valid only: kills by the repetition-device vectors (which list one end use five times, an "
          "intake MF_MEASURE_SAME_END_USE error) are taken out of both the numerator and the denominator, as are the "
          "mutants only such a state could kill.", "",
          "**How to read the targets.** The ask was coned_mf.yaml >= 90% and coned_rates.yaml >= 85%. Raw kill rate "
          "counts mutants no state can kill (equivalent) in the denominator; the rate-file ceiling with them in is "
          "the raw rate plus every open survivor. The 'excl. equivalent' column is the meaningful one, and the "
          "intake-valid column is the honest one.", ""]
    for f in ("coned_mf.yaml", "coned_rates.yaml", "ll97.yaml", "coned_ci.yaml", "stacking.yaml"):
        d = detail.get(f)
        if not d:
            continue
        L += [f"## Survivors in {f}", ""]
        by = defaultdict(list)
        for c, m, why in d:
            by[(c, why)].append(m)
        L += ["| class | count | argument | examples |", "|---|---|---|---|"]
        for (c, why), ms in sorted(by.items(), key=lambda kv: ("EQUIV DOMAIN ORACLE ORACLE-GAP OPEN".split().index(kv[0][0]), -len(kv[1]))):
            ex = ", ".join(f"`{m['rule']}: {m['mutant']}`" if f != "coned_rates.yaml" else f"`{m['mutant']}`" for m in ms[:4])
            L.append(f"| {c} | {len(ms)} | {why} | {ex}{' …' if len(ms) > 4 else ''} |")
        L.append("")
    L += ["## Discrepancies the r9 vectors exposed", "",
          "1. **Oracle gap: the MF effective window.** `tools/derive_expected_v03.py` (through v0.2's `mf()`) does not apply "
          "the 2026-01-01 window to MF-ELIG-001/002/003, MF-TRAP-001 and MF-INFO-001; the solver does. On five "
          "`R9-WIN-*-2025-12-31` vectors the oracle says TRUE where the solver says FALSE. The solver is right under rule_dsl "
          "window semantics. No dollar moves (every payout line reads MF-ELIG-001 and the payout rules' own windows are "
          "applied by both). Those vectors are kept, marked `disputed` on exactly those keys.",
          "2. **'Once per end use' is enforced only by intake.** The points rules add every listed measure; ConEd scores "
          "each Table 4 end use once. v0.3's intake already catches it (MF_MEASURE_SAME_END_USE), and that is why the "
          "+1-point mutants are domain-only: on intake-valid states they are unkillable, because every points value "
          "is a multiple of 5.",
          "3. **MF-PAYM-001's $1M cap cannot bind** (du <= 100 caps the line at $600,000). Harmless; the fact sheet's $1M "
          "never applies to MFEEP-E prescriptive.",
          "4. **The prompt's MF-PAYC thresholds.** The comprehensive tiers are 80 / 100 / 130 points (the rule reads "
          "`pts >= 80`), not 25 / 100 / 130; the 25 is the 5-25 DU small adder and the HTE unit test. The vectors pin all "
          "of them (80, 100, 130 and 5 below each; DU 20 / 25 / 26 / 40; HTE at 24 / 25 DU, 24,999 / 25,000 sf, built 1978 / 1979).",
          "4b. **The prompt's LL97-PEN-001 '2029 year'.** Two edges carry 2029. `public.ll84.report_year <= 2029` was already "
          "killed in r8 and is pinned again by R9-K4-ll97-ry2029/2030. The survivor is `first_penalty_year <= 2029`, "
          "and that one is equivalent: LL97-PATH-001 only ever outputs 2024, 2026, 2035 or null.",
          "4c. **Intake accepts 0 dwelling units on a multi-building lot.** MF-ELIG-001 reads the smallest building's "
          "count there, and intake's unit check runs only on one-building lots, so `dwelling_units_in_project = 0` is "
          "intake-valid; MF-PAYC-001 and MF-PAYE-001 then go TRUE at $0 (R9-PAYC-du0, R9-PAYE-du0). No dollar is "
          "overstated, but a TRUE $0 line on a bid sheet is noise: a v0.4 intake check (DU in project >= 5 whenever a "
          "multifamily payout is requested) would close it.",
          "5. **Rate rows.** All 75 rows are now in a vector with a quantity, with both MR and AFF columns run for every "
          "multifamily paid row (61 were in none before). No rate value disagreed between the rules and the oracle on any "
          "of them: the oracle's independent transcription matches coned_rates.yaml everywhere r9 reaches.", ""]
    (HERE / "V03_R9_MUTATION.md").write_text("\n".join(L), encoding="utf-8")
    print("\n".join(L[:30]))


if __name__ == "__main__":
    main()
