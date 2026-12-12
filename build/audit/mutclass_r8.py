"""Classify r8 survivors (Track 3). Rate-record survivors by how the golden vectors touch the row; rule survivors by
rule and class. Reads MUTATION_v03_r8.json and the v0.3 golden vectors; writes MUTATION_v03_r8.class.json."""
import json, re, sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
M = json.loads((ROOT / "build/audit/MUTATION_v03_r8.json").read_text(encoding="utf-8"))
G = json.loads((ROOT / "handoff/v0.3/test_vectors/golden_bbls.json").read_text(encoding="utf-8"))["vectors"]

use = defaultdict(lambda: {"vectors": 0, "with_qty": 0, "with_cost": 0})
for v in G:
    p = v["building_state"].get("private", {})
    ms = (p.get("project") or {}).get("measures") or []
    ms += (p.get("multifamily") or {}).get("measures") or []
    seen = set()
    for m in ms:
        rid = m.get("rate_id")
        if not rid:
            continue
        u = use[rid]
        if rid not in seen:
            u["vectors"] += 1; seen.add(rid)
        u["with_qty"] += m.get("quantity") not in (None, "")
        u["with_cost"] += m.get("cost_usd") not in (None, "")

def rate_cat(r):
    rid = r["rule"]; f = r["mutant"].split(".")[2].split(" ")[0] if r["class"] != "rate_swap" else "usd_mr<->usd_aff"
    u = use.get(rid)
    if not u or u["vectors"] == 0:
        return "R1 row in no golden vector"
    if f.startswith("points"):
        return "R3 points field: +-1 / 0 crosses no tier threshold on any vector using the row"
    if u["with_qty"] == 0:
        return "R2 row used only with quantity null (payout PENDING, no dollar computed)"
    if f == "usd_mr<->usd_aff" or f == "usd_mr" or f == "usd_aff":
        return "R4 dollar field on a row with a quantity: the vector's track never reads this column, or a cap binds"
    return "R5 other (usd_per_unit with a quantity): a cap binds or the measure is outside the paying rule"

out = {"rate": Counter(), "rate_examples": defaultdict(list), "rule": Counter(), "rule_by_rule": Counter()}
for r in M["mutants"]:
    if r["status"] != "survived":
        continue
    if r["file"] == "coned_rates.yaml":
        c = rate_cat(r); out["rate"][c] += 1
        if len(out["rate_examples"][c]) < 4: out["rate_examples"][c].append(r["mutant"])
    else:
        out["rule"][(r["file"], r["class"])] += 1; out["rule_by_rule"][(r["file"], r["rule"])] += 1
rates_used = {k: v for k, v in use.items()}
res = {"rate_survivors_by_category": dict(out["rate"]), "rate_examples": dict(out["rate_examples"]),
       "rule_survivors_by_file_class": {f"{a}|{b}": n for (a, b), n in out["rule"].most_common()},
       "rule_survivors_by_rule": {f"{a}|{b}": n for (a, b), n in out["rule_by_rule"].most_common()},
       "rate_rows_in_vectors": {k: v for k, v in sorted(rates_used.items())},
       "rate_rows_total": None}
import yaml
rates = yaml.safe_load((ROOT / "handoff/v0.3/rules/coned_rates.yaml").read_text(encoding="utf-8"))["rates"]
res["rate_rows_total"] = len(rates)
res["rate_rows_never_in_vectors"] = sorted(set(rates) - set(rates_used))
res["rate_rows_with_qty"] = sorted(k for k, v in rates_used.items() if v["with_qty"])
(ROOT / "build/audit/MUTATION_v03_r8.class.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
print(json.dumps({k: res[k] for k in ("rate_survivors_by_category", "rate_rows_total")}, indent=1))
print("rows never in vectors:", len(res["rate_rows_never_in_vectors"]), " rows with qty:", res["rate_rows_with_qty"])
print("top rule survivors:", list(res["rule_survivors_by_rule"].items())[:25])


# ---- non-rate survivors: heuristic kinds (not an equivalence proof) -------------------------------------------------
def rule_kind(r):
    m, c, rule = r["mutant"], r["class"], r["rule"]
    if rule == "MF-TRAP-001" or rule.endswith("INFO-001"):
        return "K1 info / trap rule outputs, not in any stack total (no dollar effect by construction)"
    if c == "window":
        return "K2 effective_window shift: every vector's as_of sits inside the window, away from its edges"
    if c == "date":
        return "K2 effective_window shift: every vector's as_of sits inside the window, away from its edges"
    if c == "param":
        return "K3 param +1ulp on a value no vector reaches (vector gap; dollar-relevant)"
    if c in ("rel", "num") and re.search(r"(<=->< |>=->> |<-><= |>->>= )|num \d+->\d+", m) and not re.search(r"num 0->1", m):
        return "K4 threshold off-by-one (rel strictness / n -> n+1): no vector sits on the boundary (dollar-relevant at the edge)"
    if c == "num" and "num 0->1" in m:
        return "K5 0 -> 1 in a default / else branch / zero guard: unreached or masked by a cap"
    if c in ("drop_precondition", "drop_cap", "drop_floor"):
        return "K6 dropped guard, cap or floor assumption: implied by another precondition, or never binding on a vector"
    return "K7 other"


kinds = Counter()
ex = defaultdict(list)
for r in M["mutants"]:
    if r["status"] != "killed" and r["file"] != "coned_rates.yaml":
        k = rule_kind(r)
        kinds[k] += 1
        if len(ex[k]) < 5:
            ex[k].append(f"{r['rule']}: {r['mutant']} [{r['status']}]")
res["rule_survivor_kinds"] = dict(kinds.most_common())
res["rule_survivor_kind_examples"] = dict(ex)
(ROOT / "build/audit/MUTATION_v03_r8.class.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
print(json.dumps(res["rule_survivor_kinds"], indent=1))
