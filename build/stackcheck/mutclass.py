"""Classify the mutants a mutation run did not kill, and print the MUTATION.md survivor table.

    python -m stackcheck.mutclass MUTATION_r6.json

Automatic classes come from the rule files (redundant date literal, parent gate with an equal or narrower window,
dead parameter, a disputed vector as the only witness). The rest is a hand-written table with one reason per mutant.
"Equivalent" classes are arguments, not proofs, until P4 checks each mutant against the original under valid_state.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

import yaml

HANDOFF = Path(__file__).resolve().parents[2] / "handoff" / "v0.1"
FILES = ["ll97.yaml", "flextech.yaml", "coned_ci.yaml", "icap.yaml", "stacking.yaml"]

# (rule, mutant) -> (class, reason); a mutant prefix ending in '*' matches any mutant starting with it
MANUAL = {
    # r5/r6 (2026-12-08, after gates D3-D14; every window end is null now, deadlines live in preconditions)
    ("LL97-PEN-001", "drop preconditions[0]"): ("DAG-equivalent (unproven)", "LL97-PATH-001 fires only when LL97-COV-001 fires, so article_320 == true already implies coverage"),
    ("LL97-PEN-002", "drop preconditions[0]"): ("DAG-equivalent (unproven)", "same: the article_320 precondition implies LL97-COV-001 TRUE"),
    ("LL97-PEN-003", "drop preconditions[0]"): ("DAG-equivalent (unproven)", "same: the article_320 precondition implies LL97-COV-001 TRUE"),
    ("STK-TOT-001", "drop preconditions[0]"): ("equivalent", "the precondition is the literal true (gate D7: the total always fires)"),
    ("CE-NWS-001", "caps.0.expr: num 0->1"): ("equivalent (unproven)", "five zeros share this label. max(0, ...) moves only when total project cost < $2 under intake (D14); both CE-PAYE-001 defaults are unreachable (CE-NWS-001 requires CE-PAYE-001 TRUE); the CE-PAYG-001 eligible-cost default cannot bind because each C&I payout is already <= 50% of its own eligible cost. B115 kills the CE-PAYG-001 payout default"),
    ("CE-NWS-001", "let.ce_paid: num 0->1"): ("equivalent", "the CE-PAYE-001 else-branch: CE-NWS-001 requires CE-PAYE-001 TRUE, so that 0 is never read (the CE-PAYG-001 default in the same let is killed by B115)"),
    ("CE-NWS-001", "let.ce_eligible_cost: num 0->1"): ("equivalent", "as let.ce_paid: the CE-PAYE-001 branch is unreachable; the CE-PAYG-001 default is killed by B129"),
    ("CE-NWS-001", "floor_assumptions.ce_paid_known.with: num 0->1"): ("equivalent", "the floor form of let.ce_paid, same unreachable CE-PAYE-001 branch (CE-PAYG-001 default killed by F115)"),
    ("CE-NWS-001", "floor_assumptions.ce_cost_known.with: num 0->1"): ("equivalent", "the floor form of let.ce_eligible_cost, same unreachable branch (CE-PAYG-001 default killed by B129)"),
    ("CE-NWS-001", "drop floor_assumptions.ce_paid_known"): ("redundant pair", "the cap is tpc - min(ce_paid, 50% x ce_eligible_cost, $1M); either Kleene term alone makes min UNKNOWN while a sub-incentive is PENDING, so dropping one is invisible; dropping both is not (B122/F122 hold NWS)"),
    ("CE-NWS-001", "drop floor_assumptions.ce_cost_known"): ("redundant pair", "as ce_paid_known: the other term still holds the cap"),
    ("LL97-PEN-001", "preconditions.2:*"): ("equivalent (unproven)", "first_penalty_year takes only 2024, 2026, 2035; <=2029 vs <2029 vs <=2030 agree on all three"),
    ("LL97-PEN-003", "preconditions.2:*"): ("equivalent (unproven)", "same first_penalty_year domain"),
    ("LL97-PEN-002", "drop caps[0]"): ("encoding oddity", "12-month cap is unreachable: the payout is one month"),
    ("LL97-PEN-002", "caps.0.expr:*"): ("encoding oddity", "same unreachable cap"),
    ("STK-CAP-001", "drop caps[0]"): ("encoding oddity", "rule has no payout_formula, so its cap is never applied"),
    ("FT-PAY-001", "drop preconditions[0]"): ("redundant (unproven)", "FT-WIN gate; FT-PAY-001's own window is the same"),
    ("ICAP-SEQ-002", "drop preconditions[0]"): ("redundant (unproven)", "ICAP-WIN gate; ICAP-SEQ-002's own window is the same"),
    ("FT-PAY-001", "drop preconditions[1]"): ("gap", "no vector with a FlexTech sector outside the eligible list"),
    ("ICAP-EXCL-002", "drop preconditions[0]"): ("valid_state only", "south-of-96th flag implies borough MN"),
    ("ICAP-EXCL-003", "drop preconditions[0]"): ("valid_state only", "south-of-59th flag implies borough MN"),
    ("CE-PAY-001", "let.eligible_cost:*"): ("gap", "needs the 50% cap binding with exactly one commodity firing"),
}


def _manual(rule, mutant):
    for (r, m), v in MANUAL.items():
        if r == rule and (mutant == m or (m.endswith("*") and mutant.startswith(m[:-1]))):
            return v
    return None


def _rules():
    out = {}
    for f in FILES:
        for r in yaml.safe_load((HANDOFF / "rules" / f).read_text(encoding="utf-8"))["rules"]:
            out[r["rule_id"]] = r
    return out


def classify(m, rules, disputed):
    """(class, reason) for one non-killed mutant record."""
    hit = _manual(m["rule"], m["mutant"])
    if hit:
        return hit
    if m["status"] == "unobserved" and m["by"] in disputed:
        return "shadowed by a dispute", f"moves only keys {m['by']} already disputes ({disputed[m['by']]})"
    if m["class"] == "param":
        return "dead parameter", "declared and cited, read by no expression"
    if m["class"] == "window":
        r = rules[m["rule"]]
        side = "start" if ".start" in m["mutant"] else "end"
        bound = str(r["effective_window"][side])
        pre = " ".join(map(str, r.get("preconditions") or []))
        if bound in pre:
            return "redundant (unproven)", f"window {side} duplicated by a date literal in a precondition"
        for p in sorted(set(re.findall(r"outputs\.([A-Z0-9-]+)\.fires", pre))):
            pw = rules[p].get("effective_window") or {}
            pv = pw.get(side)
            if pv is None:
                continue
            if (side == "start" and str(pv) >= bound) or (side == "end" and str(pv) <= bound):
                return "DAG-equivalent (unproven)", f"gated by {p}, whose window {side} {pv} binds first"
        return "gap", "window matters only when the rule fires; no boundary vector makes it fire"
    return "unclassified", ""


def main(path):
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    vecs = json.loads((HANDOFF / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))["vectors"]
    disputed = {v["id"]: v["disputed"] for v in vecs if v.get("disputed")}
    rules = _rules()
    for m in d["mutants"]:
        if m["status"] != "killed":
            m["survivor_class"], m["survivor_reason"] = classify(m, rules, disputed)
    Path(path).write_text(json.dumps(d, indent=1, default=str), encoding="utf-8")
    c = Counter(m["survivor_class"] for m in d["mutants"] if m["status"] != "killed")
    print("| class | mutants |\n|---|---|")
    for k, n in c.most_common():
        print(f"| {k} | {n} |")
    print(f"| **total** | **{sum(c.values())}** |")
    for k in c:
        print(f"\n{k}:")
        for m in d["mutants"]:
            if m["status"] != "killed" and m["survivor_class"] == k:
                print(f"  {m['rule']} {m['mutant']} -- {m['survivor_reason']}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "MUTATION.json")
