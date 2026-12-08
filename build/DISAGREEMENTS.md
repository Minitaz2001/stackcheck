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

## D6 — LL97 coverage windows: rules start 2026-03-01, oracle 2024-01-01 / none (widened vectors, 2026-12-08) — OPEN, human gate

- **Vectors:** B56 (as_of 2025-12-31), B57 (2026-01-01); both marked `disputed`, xfail in acceptance.
- **Field:** `rules[LL97-COV-003]`: golden TRUE, solver FALSE. (LL97-COV-001 has the same split, rules 2026-03-01 vs
  oracle 2024-01-01, but B56/B57 do not separate it.)
- **Solver follows:** `ll97.yaml` `effective_window: {start: 2026-03-01}` on COV-001 and COV-003, and rule_dsl §3a
  (outside the window the rule is FALSE). The window is the date of the cited source, CBL26.
- **Oracle follows:** coverage is the law's (LL97 covered since 2024), so no CBL-dated window; COV-003 has none at all.
- **Research agent's first pick (superseded):** the rules, because CBL26 does not speak before its own date.
- **Revised pick after W01–W19 (2026-12-08): split.** The window vectors show the cascade: before 2026-03-01 COV-001
  is FALSE, so LL97-PEN-001/002/003 are FALSE on a CBL-listed, LL84-reporting lot and the building shows no penalty
  exposure ($11,701.26 for 2030–34 and $20,000 late-report on W04–W07). The PEN windows (2024, 2025-05-01) become dead
  code (MUTATION.md). Coverage is the law's, not the list's: **COV-001 → start 2024-01-01** (oracle). **COV-003 keeps
  2026-03-01** (rules): it compares against CBL26 itself, which does not exist before that date; oracle gains the window.
- **Vectors now disputed D6:** B56, B57, W02–W07.

## D7 — STK-TOT-001 starts 2026-01-01, zeroing the stack total for earlier as_of (widened vectors, 2026-12-08) — OPEN, human gate

- **Vectors:** B56, W01–W05 (as_of before 2026-01-01; W01 is 2023-12-31, where FlexTech has no start window). `totals.conservative` and `totals.upside`: golden 25000, solver 0.
- **Solver follows:** `stacking.yaml` STK-TOT-001 `effective_window: {start: 2026-01-01}` plus precondition
  `as_of >= date('2026-01-01')`; FALSE ⇒ no payout ⇒ total 0, while FT-PAY-001 itself is TRUE with $25,000.
- **Oracle follows:** the total is arithmetic over the programs that fire; each program's own window already gates it.
- **Research agent's pick:** the oracle. The window on an arithmetic rule encodes "program year 2026" in the wrong
  place: it reports $0 beside a TRUE $25,000 payout. Fix = drop STK-TOT-001's window and as_of precondition.

## D8 — NWS bonus gated on the C&I rate guarantee (blind cross-family encoding, 2026-12-08) — OPEN, human gate

- **Found by:** the blind ConEd re-encoding (Gemini, `build/blind/`), not by any vector or the oracle.
- **Vectors:** O5 (Jamaica, as_of 2026-12-08), W08 (2026-12-31); probe: B69 lot with application 2026-11-01.
  Conservative total: mine $0, blind $52,000 (O5) / $40,000 (W08, probe).
- **Mine:** CE-NWS-001 requires `outputs.CE-PAY-001.fires == true`. After 2026-10-15 with no completion filed,
  CE-PAY-001 is PENDING (ruling: "incentives for projects completed after this date may be reduced"), so the bonus is
  PENDING too and counts only in UPSIDE.
- **Blind:** gates on `not is_false(CE-PAY-001.fires)` and bounds the project-cost cap with CE-PAY's full 2026 payout,
  so the bonus fires in CONSERVATIVE while the base stays PENDING.
- **Source:** manual p11 "a bonus incentive, in addition to C&I program incentives"; p15 (1.9.4) Jamaica: "submitted
  ... no later than December 31, 2026, and installed and ready for post-installation inspection no later than May 1,
  2027, to be eligible"; p9 the Oct-15 line guarantees *rates*.
- **Research agent's pick:** blind's reading. The Oct-15 rule speaks to the C&I rate, and 1.9.4 gives NWS its own
  clock. Residual doubt: whether "incentives ... may be reduced" also covers the NWS bonus; nothing says so.

## D9 — deadlines encoded as `as_of` windows (found in CE-NWS by the blind encoding, class confirmed by probes, 2026-12-08) — OPEN, research agent says rules defect

- **Probe:** Jamaica lot, application 2026-11-01, completion 2027-01-20, as_of 2027-02-01. Mine: CE-NWS-001 FALSE in
  **both** modes, upside total $77,500 → $37,500. Blind: TRUE $40,000.
- **Cause:** `effective_window.end: 2026-12-31` evaluates the as_of date, but the source deadlines (p15) are on the
  application date and the install-ready date, which CE-NWS-004 already encodes. CE-WIN-001 got this right (end null,
  application date checked in a precondition); the NWS rules did not.
- **Shared blind spot:** the oracle has the same windows and W09–W19 golden says FALSE, so rules, oracle and vectors
  agreed on the wrong answer. Mutation r4 listed CE-NWS-001 `window.end+1d` as DAG-equivalent; it is not, it is a
  defect masked by an oracle that shares it.
- **It is a class, not an instance** (advisor's prompt; probed 2026-12-08, every rule with a non-null `end`). Each
  source deadline sits on an event date or a reporting year; every encoding puts it on `as_of`. Filed on time,
  evaluated after:

  | probe | source deadline is on | mine, both modes |
  |---|---|---|
  | FlexTech app 2030-11-01, PO 2030-12-01, as_of 2031-02-01 | application ("accepted ... until December 31, 2030") | FT-WIN/PAY/TIME FALSE, $25,000 study cost-share gone |
  | ICAP prelim 2029-02-01, permit 2029-02-15, as_of 2029-06-01 | preliminary filing ("deadline ... March 1, 2029") | ICAP-WIN, ICAP-SEQ-001 FALSE: the trap rule vanishes |
  | Jamaica app 2026-11-01, ready 2027-04-15, as_of 2027-06-01 | application / install-ready dates | CE-NWS-004, CE-NWS-001 FALSE |
  | LL84 report_year 2025, as_of 2030-03-01 | the reporting calendar year ("for calendar years 2024-2029") | LIM-001, EMI-001, PEN-001 FALSE |

  Rules affected: FT-* (10), ICAP-WIN/SEQ-001/002, STK-SEQ-001, CE-NWS-001..004, STK-CAP-001, LL97-LIM-001/002/003,
  EMI-001/002, PEN-001/003. All inside PY2026 they behave; the defect bites only when as_of passes the deadline.
- **Fix (proposed, needs the gate because it touches ~25 rules and the oracle):** `effective_window` keeps meaning
  "the edition of the rule that is law" and loses every deadline. Each deadline becomes a precondition on its event
  date with `coalesce(event, as_of)`, as CE-WIN-001 already does; LL97 year ranges key on `ll84.report_year`, not
  as_of. Add the four probes as vectors. The blind encoding found the ConEd instance only because it was the only
  program re-encoded.
