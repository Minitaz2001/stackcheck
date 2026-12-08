# Disagreements (solver vs golden)

## D1 — FlexTech study cost missing from missing_inputs on public-only lots (P3, 2026-12-08) — RESOLVED

- **Vectors:** all 12 `R-*` (real_public), field `missing_inputs` lacks `private.study.study_cost_usd`.
- **Solver value:** missing_inputs has `private.building.sector_for_flextech`,
  `private.study.first_time_flextech_participant`, `private.building.annual_energy_expenditure_usd`, … but not the
  study cost.
- **Golden value:** `missing_includes` lists `private.study.study_cost_usd`.
- **Solver follows:** rule_dsl.md §3a missing_critical_inputs, "respecting lazy `if`". FT-PAY-001's payout is
  `hospital_tier = if(sector == 'safety_net_hospital' and …, <hospital tier on study_cost>, <study_cost × rate>)`.
  With the sector UNKNOWN the condition is UNKNOWN, `if` returns UNKNOWN, and neither branch (the only places
  study_cost is read) is reached.
- **Golden follows:** not the oracle. `tools/build_vectors.py` sets `missing_includes` for real_public vectors by hand,
  from the product intuition that an owner with no answers should be asked for the study cost.
- **Stakes:** owner questions only; no status, payout or total differs. Every other field matches on all 47 vectors.
- **Resolution options (human gate):**
  1. Contract: when an `if` condition is UNKNOWN, also walk both branches *for reads only* (value stays UNKNOWN). Leaks
     nothing into values, and asks the owner for everything either branch could need. (Research agent's pick.)
  2. Keep the contract; drop `study_cost_usd` from the hand-set `missing_includes`.

**Resolution (travis, 2026-12-08): option 2+3.** Contract unchanged (lazy `if`). Study cost removed from the hand-set
`missing_includes` in `tools/build_vectors.py`; P5 renders missing inputs as rounds ("blocking now", plus a
non-blocking "likely next" preview). Missing inputs move to the oracle (see D-ORACLE-MISSING below once built).
Suite after the fix: 350/350.

## D3 — FlexTech hospital tier: study-cost bracket or cost-share cap (review, 2026-12-08) — OPEN, human gate

- **Found by:** the reviewer reading the D1 snippet against PON 4192 p3 footnote 6, not by any test. Solver and oracle
  share the reading, so 47/47 agreement was structurally blind to it.
- **Encoded:** `min(study_cost, 250000) × 0.75 + max(0, study_cost − 250000) × 0.50` → $262,500 on a $400k study.
- **Alternative:** $250,000 is cost-share (parallel to "capped at $500,000") → $283,333.33 on $400k; and the footnote
  also covers "Hospitals located in a Disadvantaged Community", which the schema cannot express.
- **Stakes:** hospitals only; no golden vector has a hospital sector. Logged as A-FT-HOSP-TIER; not flipped.

## D4 — solver counted reads from `outputs:` as missing inputs (oracle-derived missing inputs, 2026-12-08) — FIXED

- **Vectors:** 40 of 47; solver extra `private.events.dob_first_permit_issued`, `private.events.construction_start`.
- **Cause:** `_eval_rule` evaluated `outputs:` with the same environment and returned every UNKNOWN read, so ICAP
  deadline outputs (ICAP-MIN-001, ICAP-SEQ-002/003) asked the owner for permit and construction dates whenever those
  rules were PENDING. rule_dsl §3a lists preconditions, exceptions, let, payout and caps only.
- **Fix:** solver snapshots reads before outputs; contract now says outputs are not a source.

## D5 — solver dropped leaves read through a `sum_over` variable (oracle-derived missing inputs, 2026-12-08) — FIXED

- **Vectors:** 11; solver lacks `private.project.measures[i].peak_kw_saved`.
- **Cause:** the evaluator recorded loop reads as `m.peak_kw_saved`; the solver keeps only reads rooted at the state,
  so a measure with no kW figure never produced an owner question.
- **Fix:** loop reads are recorded by element path (`private.project.measures[0].peak_kw_saved`); contract states the
  naming; two P1 tests that pinned the old `m.q` naming updated.

Both found only because missing inputs became oracle-derived (travis, Q2). Every status, edge, output, payout and total
already matched on all 58 rules after the oracle was widened to cover them.
