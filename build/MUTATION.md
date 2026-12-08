# Mutation analysis of the golden vectors (P4 step 0, travis Q8)

`python -m stackcheck.mutate --out MUTATION_rN.json`. 580 mutants over the five rule files at r7 (509 at the gate, 488 before): one change per mutant
(param +1ulp, drop a precondition / exception / cap / floor or upside assumption, edge relation or severity flip, effective_window ±1 day,
relational swap `<`↔`<=`, `and`↔`or`, numeric literal +1ulp, date literal ±1 day; literals inside an assumption's `with` count). **Killed** = some vector's compared
keys (the P3 acceptance comparison, `missing_inputs` by exact set) move off golden. **Unobserved** = some vector's
full result moves but only in keys golden does not compare. **Survived** = no vector's result moves at all.
Disputed vectors take part; the keys they already get wrong on the unmutated rules cannot witness a kill.

| round | change | vectors | killed | unobserved | survived | kill rate |
|---|---|---|---|---|---|---|
| r0 | hand-set golden subsets | 47 | 186 | 76 | 226 | 38.1% |
| r1 | oracle widened to all 58 rules, edges, outputs; missing inputs oracle-derived | 47 | 258 | 4 | 226 | 52.9% |
| r2 | +48 targeted vectors (B31–B79) | 95 (2 disputed, excluded) | 340 | 0 | 148 | 69.7% |
| r3 | +19 window-boundary vectors (W01–W19); disputed vectors join with their bad keys masked | 114 | 405 | 4 | 79 | 83.0% |
| r4 | +2 equality gaps (B80 pathway 1, B81 mixed 1 sf with measures) | 116 | 410 | 4 | 74 | 84.0% |
| r5 | gate D3–D14 adopted: new rule text (509 mutants), +18 gate vectors (B82–B99), every window end removed | 134 | 428 | 0 | 81 | 84.1% |
| r6 | +16 vectors from the r5 survivors (B100–B115: deadline-day event dates, gas/NWS measures on failed equipment, LL84 years 2029/2034/2035, NWS cap binding) | 150 | 466 | 0 | 43 | 91.6% |
| r7 | three-way `replaces` and the strict floor (580 mutants: `floor_assumptions`, the FATAL-edge hold); golden pins `floor_rules`; +B116–B133 and 21 floor twins | 189 | 535 | 0 | 45 | **92.2%** |

**Forecast miss, stated plainly:** I forecast ≥80% killed at p≈0.5 against the original 47 vectors. Actual was 38%.
The miss was mostly oracle coverage (76 mutants moved the result in keys nobody compared), then input coverage (no
vector sat on a window date). 84% is after adding 69 vectors aimed at the survivors, so it measures the suite I
built after looking, not the suite I predicted for.

Without the window class: 486 of 510 killed (95.3%, r7; 95.0% at r6, 92.9% at r4). The window class: 49 of 70 (70%), unchanged.

**What r5 found.** Adopting the gate moved deadlines out of `effective_window` and into preconditions. The new
action-window form writes the deadline twice, once on the event leg and once on the as_of leg. The W01–W19 boundary
vectors only exercise the as_of leg. So every deadline-literal and relation mutant on an event leg survived until
B100–B109 dated an event on the deadline and on the day after. The CE-PAYG/NWS replacement-gate mutants survived
because no vector put a gas or NWS measure on failed equipment, and the LL97 report-year mutants survived because
no vector sat on 2029, 2034 or 2035. All 16 new vectors agreed with the oracle on the first run.

**What r7 found.** The first r7 pass left the floor-assumption mutants *unobserved*: golden compared floor totals
but not floor verdicts, so a mutant that moved a FLOOR rule from PENDING to FALSE without moving dollars was
invisible. Golden now carries `floor_rules` (oracle, vectors, G7, the P3 test and the mutator all compare it), and
B126–B133 aim at the paths the three-way field opened: an application undated with the sequence recorded, unanswered
gas and NWS measures, the floor NWS cost cap binding, add-on and failed measures beside paid ones.

## the 45 that did not die (r7)

Each survivor carries `survivor_class` / `survivor_reason` in `MUTATION_r7.json`, written by
`python -m stackcheck.mutclass MUTATION_r7.json`. Automatic classes come from the rule files; the rest come from the
hand table in `mutclass.py`, whose D9-era entries were removed with the windows they described. Every "(unproven)"
class is an argument until it is checked against the original under valid_state. One argument of this kind already
turned out to be a defect (D9).

| class | mutants | what it means |
|---|---|---|
| gap | 12 | a vector could kill it and none does. 11 are window starts on trap/exclusion/info rules no window vector fires (LL97-COV-003, LL97-LIM-003, CE-EXCL-001/002, CE-ELIG-002, CE-INFO-001); also FT-PAY-001 without the sector gate. CE-PAY-001's single-commodity 50% cap, a gap at r6, is killed |
| DAG-equivalent (unproven) | 13 | 10 window starts gated by a parent whose start binds first; 3 LL97-PEN `drop COV-001 fires`, implied by `PATH-001.article_320 == true` |
| equivalent | 5 | CE-NWS-001's CE-PAYE-001 else-branch zeros in `ce_paid` / `ce_eligible_cost` and their two floor forms (CE-NWS-001 requires CE-PAYE-001 TRUE, so the branch is never read; the CE-PAYG-001 defaults beside them are killed by B115/B129/F115); STK-TOT-001 drop the literal `true` precondition (D7) |
| equivalent (unproven) | 4 | LL97-PEN `first_penalty_year <= 2029` (the year takes only 2024, 2026, 2035); the CE-NWS-001 cap's `max(0, ...)` (moves only below a $2 project under D14 intake) |
| dead parameter | 4 | `rate_commercial_max`, `piol_return_days`, `ntp_install_days`, `abatement_base_multiplier`: read by no expression |
| encoding oddity | 3 | LL97-PEN-002's 12-month cap is unreachable (payout is one month); STK-CAP-001 has a cap but no payout |
| redundant pair | 2 | CE-NWS-001's floor assumptions `ce_paid_known` / `ce_cost_known`: either one alone holds the NWS cap UNKNOWN while a sub-incentive is PENDING; dropping both is killed (B122/F122) |
| valid_state only | 2 | ICAP-EXCL-002/003 drop `borough == 'MN'`; the zone flags imply it |
| **total** | **45** | |

Gone since r4: the D9 defect and its masking (fixed at the gate), the 4 dispute-shadowed (no vector is disputed any
more), and the 12 "redundant" doubled windows (no window end is left to double).

## what this does and does not show

A mutant also survives when the suite agrees with a wrong rule: D9's window was shared by rules, oracle and
vectors, so its mutants looked DAG-equivalent until the blind encoding disagreed. Mutation analysis measures how
tightly the vectors pin the rules, never whether the rules are right.

A killed mutant proves the vectors pin that token. A survivor in the "equivalent" classes is an argument, not a proof
— P4 can turn each into one (sat-check the mutant against the original under valid_state). The gap class is the
honest residue. None of this says the rules read the sources right: all three of rules, oracle and vectors share an
author (see the blind ConEd re-encoding for the one independent check).
