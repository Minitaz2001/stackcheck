"""Render the two reporting buckets of THEOREMS.json (travis decision 7) as markdown tables.

    python -m stackcheck.report THEOREMS.json [--d8 THEOREMS_D8blind.json] > THEOREMS_tables.md
"""
from __future__ import annotations

import argparse
import json
from collections import OrderedDict

SOUNDNESS = ["T1", "T2-caps", "T2-STK", "T3-one-outcome", "T3-known-payout", "T3-exclusion"]
SPEC = ["T2-NWS", "T2-cons<=upside", "T2-floor<=conservative", "T9-sum", "T9", "T5a", "T5b", "T8-1", "T8-2", "T8-3", "T8-4", "T8-5"]


def counts(rs):
    out = OrderedDict()
    for r in rs:
        out.setdefault(r["theorem"], OrderedDict())
        out[r["theorem"]][r["status"]] = out[r["theorem"]].get(r["status"], 0) + 1
    return out


def table(rs, names):
    c = counts(rs)
    lines = ["| theorem | obligations | result |", "|---|---|---|"]
    for n in names:
        if n in c:
            lines.append(f"| {n} | {sum(c[n].values())} | " + ", ".join(f"{k} {v}" for k, v in c[n].items()) + " |")
    return "\n".join(lines)


def cex_list(rs, names):
    lines = []
    for r in rs:
        if r["theorem"] in names and r["status"] in ("COUNTEREXAMPLE", "UNKNOWN", "VACUOUS"):
            lines.append(f"- {r['theorem']} `{r['name']}` {r['mode']}: **{r['status']}** — {r.get('detail') or '(unlabelled)'}")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("theorems")
    ap.add_argument("--d8", default=None)
    a = ap.parse_args()
    d = json.load(open(a.theorems, encoding="utf-8"))
    rs = d["results"]
    print("### soundness bucket\n")
    print(table(rs, SOUNDNESS))
    print("\n### specification bucket\n")
    print(table(rs, SPEC))
    print("\n#### specification counterexamples, with their labels\n")
    print(cex_list(rs, SPEC))
    if d.get("notes"):
        print("\n#### notes\n")
        for k, v in d["notes"].items():
            print(f"- {k}: {v}")
    if a.d8:
        d8 = json.load(open(a.d8, encoding="utf-8"))["results"]
        print("\n### under the D8 blind reading (`variants/d8_blind`)\n")
        print(table(d8, SOUNDNESS + SPEC))
        print()
        print(cex_list(d8, SOUNDNESS + SPEC))


if __name__ == "__main__":
    main()
