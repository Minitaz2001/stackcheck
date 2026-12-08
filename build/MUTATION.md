# Mutation analysis of the golden vectors (P4 step 0, travis Q8)

`python -m stackcheck.mutate --out MUTATION_rN.json`. 488 mutants over the five rule files: one change per mutant
(param +1ulp, drop a precondition / exception / cap, edge relation or severity flip, effective_window ±1 day,
relational swap `<`↔`<=`, `and`↔`or`, numeric literal +1ulp, date literal ±1 day). **Killed** = some vector's compared
keys (the P3 acceptance comparison, `missing_inputs` by exact set) move off golden. **Unobserved** = some vector's
full result moves but only in keys golden does not compare. **Survived** = no vector's result moves at all.
Disputed vectors take part; the keys they already get wrong on the unmutated rules cannot witness a kill.

| round | change | vectors | killed | unobserved | survived | kill rate |
|---|---|---|---|---|---|---|
| r0 | hand-set golden subsets | 47 | 186 | 76 | 226 | 38.1% |
| r1 | oracle widened to all 58 rules, edges, outputs; missing inputs oracle-derived | 47 | 258 | 4 | 226 | 52.9% |
| r2 | +48 targeted vectors (B31–B79) | 95 (2 disputed, excluded) | 340 | 0 | 148 | 69.7% |
| r3 | +19 window-boundary vectors (W01–W19); disputed vectors join with their bad keys masked | 114 | 405 | 4 | 79 | 83.0% |
| r4 | +2 equality gaps (B80 pathway 1, B81 mixed 1 sf with measures) | 116 | 410 | 4 | 74 | **84.0%** |

**Forecast miss, stated plainly:** I forecast ≥80% killed at p≈0.5 against the original 47 vectors. Actual was 38%.
The miss was mostly oracle coverage (76 mutants moved the result in keys nobody compared), then input coverage (no
vector sat on a window date). 84% is after adding 69 vectors aimed at the survivors, so it measures the suite I
built after looking, not the suite I predicted for.

Without the window class: 338 of 364 killed (92.9%). With it: 72 of 124 (58%).

## the 78 that did not die (r4)

Each survivor carries `survivor_class` / `survivor_reason` in `MUTATION_r4.json`, written by
`python -m stackcheck.mutclass MUTATION_r4.json` (automatic classes from the rule files, the rest from a hand table in
`mutclass.py`). Every "(unproven)" class is an argument until P4 checks the mutant against the original under
valid_state: one of them already turned out to be a defect (D9).

| class | mutants | what it means |
|---|---|---|
| gap | 25 | a vector could kill it and none does: trap/exclusion windows (the W lot fires no trap), LL97-LIM-003, FT-PAY-001 without the sector gate, CE-PAY-001 single-commodity 50% cap |
| DAG-equivalent (unproven) | 22 | gated by a parent whose window binds first; the LL97-PEN/PATH/STK-INFO ones exist only because D6 opens COV-001 on 2026-03-01 |
| redundant (unproven) | 12 | the window boundary is written twice (window and an as_of precondition, or a parent gate with the same window) |
| shadowed by a dispute | 4 | the only witness moves keys a disputed vector already gets wrong (D6) |
| dead parameter | 4 | `rate_commercial_max`, `piol_return_days`, `ntp_install_days`, `abatement_base_multiplier`: read by no expression |
| equivalent (unproven) | 3 | LL97-PEN `first_penalty_year <= 2029`: the year takes only 2024, 2026, 2035 |
| encoding oddity | 3 | LL97-PEN-002's 12-month cap is unreachable (payout is one month); STK-CAP-001 has a cap but no payout |
| defect (D9) | 2 | CE-NWS-001 / STK-CAP-001 window end by as_of |
| valid_state only | 2 | ICAP-EXCL-002/003 drop `borough == 'MN'`; the zone flags imply it |
| masked by D9 | 1 | CE-NWS-001 drop the CE-NWS-004 gate |
| **total** | **78** | |

The gap class is left for P4 on purpose: window lemmas over a symbolic as_of cover all 25 at once, where vectors
would need a firing lot per trap.

## what this does and does not show

A mutant also survives when the suite agrees with a wrong rule: D9's window was shared by rules, oracle and
vectors, so its mutants looked DAG-equivalent until the blind encoding disagreed. Mutation analysis measures how
tightly the vectors pin the rules, never whether the rules are right.

A killed mutant proves the vectors pin that token. A survivor in the "equivalent" classes is an argument, not a proof
— P4 can turn each into one (sat-check the mutant against the original under valid_state). The gap class is the
honest residue. None of this says the rules read the sources right: all three of rules, oracle and vectors share an
author (see the blind ConEd re-encoding for the one independent check).
