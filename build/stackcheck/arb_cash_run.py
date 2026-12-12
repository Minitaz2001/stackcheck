"""Driver for Track 2.3 (arb_cash): undiscounted project balances and cost frontiers through 2032, families (a) and (b).

(a) C&I office in the Jamaica network: ConEd C&I prescriptive (CE-PAY-001) + NWS bonus (CE-NWS-001) + FlexTech study
    (FT-PAY-001) + 3 years of avoided 2030 LL97 penalty. Measures exclude hvac_fuel_switch on purpose: v0.3 pays it
    inside an NWS area where ConEd's own calculator pays $0 and the manual (p20) forbids it (CONED_XLSX_BUGS A6), so a
    witness built on it would be an engine bug, not an arbitrage.
(b) AMEEP-E (regulated, oil -> heat pumps; MF-PAYE-001) + avoided LL97; and an AMEEP rent-roll gas building
    (MF-PAYP-001 envelope) for comparison.

Every figure in the output JSON is a solve.py / intake.py figure for a concrete state (arb_cash.certify_pair).

  cd build && python -I -m stackcheck.arb_cash_run   ->  audit/arb/cash/*.json + audit/arb/cash/summary.json
"""
from __future__ import annotations

import json
import time
from decimal import Decimal
from pathlib import Path

from .arb_cash import (CIMeasure, CIScenario, MFScenario, Synth, ci_states, frontier, frontier_record, mf_states,
                       record, witness, _s)

OUT = Path(__file__).resolve().parents[1] / "audit" / "arb" / "cash"
D = Decimal


def ci_scenarios():
    base = dict(gfa_sf=D("100000"), elec_kwh=D("2200000"), gas_kbtu=D("4000000"), peak_kw=D("500"),
                study_cost_usd=D("40000"), annual_energy_expenditure_usd=D("600000"))
    return [
        CIScenario("a1-bas-gas-envelope", [CIMeasure("bas_electric", D("300000"), D("60")),
                                           CIMeasure("custom_gas", D("15000")),
                                           CIMeasure("envelope_gas", D("5000"))], **base),
        CIScenario("a2-bas-only", [CIMeasure("bas_electric", D("400000"), D("90"))], **base),
        CIScenario("a3-no-study", [CIMeasure("bas_electric", D("300000"), D("60")),
                                   CIMeasure("custom_gas", D("15000"))], **{**base, "study_cost_usd": None,
                                                                            "annual_energy_expenditure_usd": None}),
    ]


def mf_scenarios():
    return [
        MFScenario("b1-ameepe-noncomp-60du", 60),
        MFScenario("b2-ameepe-noncomp-150du", 150),
        MFScenario("b3-ameepe-comp-80du", 80, ameepe_pathway="comprehensive",
                   measures=[{"rate_id": "mf_window", "quantity": None, "cost_usd": None},
                             {"rate_id": "mf_wall_cavity", "quantity": None, "cost_usd": None}]),
        MFScenario("b4-ameep-rentroll-gas-60du", 60, track="ameep", ameep_pathway="non_comprehensive",
                   measures=[{"rate_id": "mf_window", "quantity": "600", "cost_usd": None},
                             {"rate_id": "mf_wall_cavity", "quantity": "500", "cost_usd": None}],
                   envelope_mmbtu_saved=D("1100")),
    ]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    sy = Synth()
    print(f"encoder ready {time.time() - t0:.1f}s", flush=True)
    summary = []
    jobs = [("a", sc, ci_states) for sc in ci_scenarios()] + [("b", sc, mf_states) for sc in mf_scenarios()]
    for fam, sc, build in jobs:
        t = time.time()
        b, a = build(sc)
        row = {"family": fam, "id": sc.label}
        try:
            fr = frontier(sy, b, a, "floor", "full")
            if fr is None:
                row.update(status="no outlay holds in floor")
            else:
                json.dump(frontier_record(f"{sc.label}-frontier", fam, "largest outlay that still holds (floor, full)",
                                          sc.inputs(), fr, {}), open(OUT / f"{sc.label}-frontier.json", "w", encoding="utf-8"),
                          indent=1, default=str)
                row.update(frontier_tpc=_s(fr.tpc), frontier_certified=fr.certified)
                w = witness(sy, b, a, "floor", (), "full")
                if w:
                    rec = record(sc.label, fam, "witness at 90% of the floor frontier, rounded down to $1,000", sc.inputs(), w)
                    json.dump(rec, open(OUT / f"{sc.label}.json", "w", encoding="utf-8"), indent=1, default=str)
                    c = rec["certificate"]
                    row.update(witness_tpc=_s(w["tpc"]), certified=c["certified"], holds=c["holds_in_modes"],
                               totals=c["totals"], avoided_3yr={m: v["avoided_3yr"] for m, v in c["ll97_penalty_2030_2034"].items()},
                               incentives_alone=c["incentives_alone_cover_full_outlay"],
                               margin_floor=c["inequality"]["floor"]["full"]["margin"], mismatches=c["mismatches"],
                               consistency=c["consistency"])
        except Exception as ex:  # noqa: BLE001
            row.update(status=f"error {type(ex).__name__}: {ex}")
        row["seconds"] = round(time.time() - t, 1)
        summary.append(row)
        print(json.dumps(row, default=str), flush=True)
    json.dump(summary, open(OUT / "summary.json", "w", encoding="utf-8"), indent=1, default=str)
    print(f"{time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
