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

Without the window class: 337 of 364 killed (92.6%). With it: 72 of 124 (58%).

## the 78 that did not die (r4)

**Shadowed by D6 (4, unobserved).** LL97-COV-001 window start −1d, and dropping the COV-001 gate on PEN-001/002/003.
They change the result only in keys W02–W07 already dispute. They resolve when D6 does.

**Equivalent by redundant encoding (10).** The window boundary also appears as a date literal in a precondition
(FT-WIN-001, ICAP-WIN-001, CE-WIN-001, STK-TOT-001), so mutating either copy alone is invisible. Same shape: a rule
gated on a parent whose window equals its own (FT-PAY-001 drop FT-WIN gate, ICAP-SEQ-002 drop ICAP-WIN gate). Cosmetic,
but it means each window is tested as the AND of two encodings, never alone.

**Equivalent through the DAG (≈28 window mutants).** The rule's own window is never the binding constraint because
every path to it runs through a parent with the same or narrower window: CE-PAYE/PAYG/PAY/NWS-001 start (gated by
CE-WIN-001; CE-NWS-001's end is NOT in this class, see D9), FT-PAY-001 end, ICAP-SEQ-001/002 end, STK-EXCL/CAP/SEQ (gated by CE/FT/ICAP payouts), CE-NWS-001 drop
`CE-NWS-004 fires` (same window). **LL97-PEN-001/002/003, PATH-001 and STK-INFO-001 start windows are dead code under
the rules' D6 reading:** they open in 2024/2025 but sit behind COV-001, which the rules open only on 2026-03-01. That
is evidence for D6 independent of the vectors (see DISAGREEMENTS.md).

**Equivalent under valid_state only (2).** ICAP-EXCL-002/003 drop `borough == 'MN'`: every lot with a
south-of-96th/59th zone flag is in Manhattan. P4's valid_state should state that implication; then they are equivalent.

**Dead parameters (4).** `rate_commercial_max`, `piol_return_days`, `ntp_install_days`, `abatement_base_multiplier`
are declared and cited but read by no expression. Either the rule that should read them is missing or they are
documentation. Worth a look in P4 slicing (they fall out of every cone of influence).

**Encoding oddities (5).** LL97-PEN-002's 12-month cap never binds: the payout is one month, so the cap is
unreachable (drop cap, 12→13 survive). STK-CAP-001's cap is ignored because the rule has no payout_formula.
LL97-PEN-001/003 `first_penalty_year <= 2029` (rel and 2029→2030): only 2024, 2026 and 2035 occur as
first-year values in the pathway table, so 2029 vs 2030 is indistinguishable on any valid state; equivalent.

**Real input-coverage gaps (≈21, not chased).** Trap and exclusion rules whose window only matters when the trap
fires, and the W lot fires none: LL97-LIM-003 (2024–25 limit, no qualifying property use in the lot), FT-EXCL-001/002,
FT-CAP-002, FT-TIME-001, CE-EXCL-001/002, CE-ELIG-002, CE-INFO-001, CE-NWS-004 windows; CE-PAY-001 `eligible_cost`
0→1 (needs the 50% cap binding with exactly one commodity firing). Each wants one boundary vector on a lot where the
trap fires. Left for P4: the Z3 window lemmas (T1) cover them symbolically, which is the better instrument here.

**Correction after the blind encoding (D9).** CE-NWS-001/002/003 window `end` ±1d survivors are a defect, not
equivalents: the oracle shares the wrong window, so no vector could kill them. A mutant can survive because the
suite agrees with a wrong rule; mutation analysis cannot see that, by construction.

## what this does and does not show

A killed mutant proves the vectors pin that token. A survivor in the "equivalent" classes is an argument, not a proof
— P4 can turn each into one (sat-check the mutant against the original under valid_state). The gap class is the
honest residue. None of this says the rules read the sources right: all three of rules, oracle and vectors share an
author (see the blind ConEd re-encoding for the one independent check).
