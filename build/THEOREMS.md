# P4 — what the Z3 layer proved, found, and could not settle (2026-12-08)

Reproduce: `python -m stackcheck.theorems --out THEOREMS.json` (about 15 min on 16 cores), `python -m stackcheck.t7
--n 10000 --out T7.json --workers 16`, `python -m stackcheck.blind_diff`, tables via `python -m stackcheck.report
THEOREMS.json`. This is the post-gate run: D3-D14 are adopted in the rules (DISAGREEMENTS.md). Tests: `pytest -q` (tests/test_theorems.py is the P4 layer).

## encoding, in one paragraph

`stackcheck/z3enc.py` encodes the same YAML rules the interpreter runs, as Z3 terms over the schema's leaves. Kleene
booleans are (t, f) pairs, numbers/dates/strings are (value, known). Lists are K slots plus a length and a known
flag. String codes are interned in a shareable table, dates are days since 1970-01-01, edges are Int codes, and in
UPSIDE `upside_assumptions` replace. Bounds: measures 4, property uses 6, compliance pathways 5, prior incentives 5,
CBL bins 2. Every golden lot fits (asserted). `valid_state` has two tiers. *Schema*: enums, integers, list bounds,
as_of known. *Domain* adds non-negative money/area/kW/quantities, shares in [0,1], and MN-zone ⇒ borough MN. An assumption the
solver does not enforce never goes in valid_state; a theorem that needs one carries it as a named antecedent and
also reports the result without it (D14). Every proof first checks `sat(valid_state ∧ antecedent)`: an
unsatisfiable antecedent reports **VACUOUS**, never PROVED. Queries are cone-sliced. Single-state ConEd queries run
exact (nlsat, 5 s; 30 s for T2-NWS and T8-1). Where exact times out on a share leaf, the query falls back to a share grid: the 8 diagonal assignments (every
share leaf set to the same value from {0, .01, .25, .5, .6, .75, .99, 1}) plus 24 seeded random mixes from those
values, with every other leaf symbolic. That is reported **PROVED (grid)**: a claim on 32 share assignments, not on
[0,1] and not on the full product. The off-grid backing is the K=10 property tests, which draw shares
continuously (below).

## T7: the encoding is the interpreter

The Z3 term DAG is evaluated exactly with Python Fractions (TermEval, cross-checked against `model.eval`: 20 vectors ×
602 terms, 0 disagreements). Each value is rounded half-even to 28 significant digits and must equal the
interpreter's Decimal, for every rule status, payout, output (lists included), edge and total, in both modes.
**150/150 golden vectors and 10,000 random states (6,928 perturbed-golden, 3,072 uniform): 0 mismatches** (post-gate rerun; 116/116 before). The first
10k run found D10 (a null list item read as a known value that matches nothing), an interpreter bug, now fixed. So
everything below is a statement about what the solver computes, not about a parallel model of it.

## results (THEOREMS.json, post-gate run 2026-12-08)

### soundness bucket

| theorem | obligations | result |
|---|---|---|
| T1 | 8 | PROVED 8 |
| T2-caps | 8 | PROVED 8 |
| T2-STK | 2 | PROVED 2 |
| T3-one-outcome | 116 | PROVED 116 |
| T3-known-payout | 18 | PROVED 18 |
| T3-exclusion | 12 | PROVED 12 |

### specification bucket

| theorem | obligations | result |
|---|---|---|
| T2-NWS | 4 | COUNTEREXAMPLE 2, PROVED (grid) 2 |
| T2-cons<=upside | 1 | PROVED 1 |
| T5a | 116 | COUNTEREXAMPLE 46, PROVED 70 |
| T5b | 40 | PROVED 36, COUNTEREXAMPLE 2, NOT APPLICABLE 2 |
| T8-1 | 10 | PROVED (grid) 3, PROVED 5, COUNTEREXAMPLE 2 |
| T8-2 | 10 | PROVED 10 |
| T8-3 | 3 | PROVED 2, WITNESS FOUND 1 |
| T8-4 | 2 | PROVED 2 |
| T8-5 | 6 | PROVED 6 |

#### specification counterexamples, with their labels

- T2-NWS `CE-NWS-001 (as written)` CONSERVATIVE: **COUNTEREXAMPLE** — D14: false of the rules as written. CE-PAY-001 is capped by eligible measure cost, CE-NWS-001 by total project cost, and nothing ties the two inputs together. Holds under the antecedent sum(measure cost) <= total project cost (the next result)
- T2-NWS `CE-NWS-001 (as written)` UPSIDE: **COUNTEREXAMPLE** — D14: false of the rules as written. CE-PAY-001 is capped by eligible measure cost, CE-NWS-001 by total project cost, and nothing ties the two inputs together. Holds under the antecedent sum(measure cost) <= total project cost (the next result)
- T8-1 `NWS fires => CE + NWS <= total project cost (as written)` CONSERVATIVE: **COUNTEREXAMPLE** — D14: false of the rules as written. CE-PAY-001 is capped by eligible measure cost, CE-NWS-001 by total project cost, and nothing ties the two inputs together. Holds under the antecedent sum(measure cost) <= total project cost (the next result)
- T8-1 `NWS fires => CE + NWS <= total project cost (as written)` UPSIDE: **COUNTEREXAMPLE** — D14: false of the rules as written. CE-PAY-001 is capped by eligible measure cost, CE-NWS-001 by total project cost, and nothing ties the two inputs together. Holds under the antecedent sum(measure cost) <= total project cost (the next result)
- T5b `FT-TIME-001` CONSERVATIVE: **COUNTEREXAMPLE** — relevance gate known(flextech_po_issued): the two-year note appears once a PO date exists (rule_dsl §2 allows known() for this)
- T5b `FT-TIME-001` UPSIDE: **COUNTEREXAMPLE** — relevance gate known(flextech_po_issued): the two-year note appears once a PO date exists (rule_dsl §2 allows known() for this)
- T5a `CE-WIN-001` CONSERVATIVE: **COUNTEREXAMPLE** — D9/D11 action window: an undated filing reads TRUE while as_of is on or before the deadline (there is still time to file); dating the filing after the deadline flips it to FALSE
- T5a `CE-TIME-001` CONSERVATIVE: **COUNTEREXAMPLE** — D11 outcome deadline: not is_true(install > deadline) passes an undated install; adding an install date after the deadline to a completion dated on or before it flips TRUE to FALSE (an inconsistent pair, completion before install, that intake flags as COMPLETION_BEFORE_INSTALL)
- T5a `CE-NWS-002` CONSERVATIVE: **COUNTEREXAMPLE** — D12 per-measure gate: coalesce(m.replaces_operational_equipment, building answer) reads an unanswered measure flag as the building's answer; answering it the other way moves that measure in or out
- T5a `CE-NWS-004` CONSERVATIVE: **COUNTEREXAMPLE** — D11 outcome deadline: not is_true(install > deadline) passes an undated install; adding an install date after the deadline to a completion dated on or before it flips TRUE to FALSE (an inconsistent pair, completion before install, that intake flags as COMPLETION_BEFORE_INSTALL); its application leg is an action window as above
- T5a `CE-NWS-001` CONSERVATIVE: **COUNTEREXAMPLE** — D8: not is_false(outputs.CE-PAY-001.fires) lets a PENDING base incentive through (the bonus keeps its own clock); the base resolving to FALSE withdraws the bonus. Also carries the D12 measure gate
- T5a `FT-WIN-001` CONSERVATIVE: **COUNTEREXAMPLE** — D9/D11 action window: an undated filing reads TRUE while as_of is on or before the deadline (there is still time to file); dating the filing after the deadline flips it to FALSE
- T5a `FT-CAP-002` CONSERVATIVE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it (the soft cap is 'may be limited', a warning)
- T5a `FT-TIME-001` CONSERVATIVE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it
- T5a `ICAP-WIN-001` CONSERVATIVE: **COUNTEREXAMPLE** — D9/D11 action window: an undated filing reads TRUE while as_of is on or before the deadline (there is still time to file); dating the filing after the deadline flips it to FALSE (ICAP is trap-only, no dollars, but the trap's armed/sprung reading follows it)
- T5a `ICAP-EXCL-001` CONSERVATIVE: **COUNTEREXAMPLE** — coalesce(private, public proxy): better data replaces the PLUTO/DOF proxy by design; ICAP is trap-only, no payout
- T5a `ICAP-SEQ-001` CONSERVATIVE: **COUNTEREXAMPLE** — not is_true / not is_false of an upstream rule: a warning shown while still possible, withdrawn once ruled out
- T5a `ICAP-EXCL-004` CONSERVATIVE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it
- T5a `ICAP-MIN-001` CONSERVATIVE: **COUNTEREXAMPLE** — coalesce(private, public proxy): better data replaces the PLUTO/DOF proxy by design; ICAP is trap-only, no payout
- T5a `ICAP-INFO-001` CONSERVATIVE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it
- T5a `LL97-COV-002` CONSERVATIVE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it
- T5a `LL97-COV-003` CONSERVATIVE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it (CBL-vs-statute disagreement note)
- T5a `LL97-ESPM-001` CONSERVATIVE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it
- T5a `LL97-LIM-001` CONSERVATIVE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it (limit is computed only once LL84 uses are known; penalty never netted)
- T5a `LL97-LIM-002` CONSERVATIVE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it (as LL97-LIM-001)
- T5a `LL97-EMI-001` CONSERVATIVE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it (emissions computed only once LL84 is known)
- T5a `LL97-EMI-002` CONSERVATIVE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it (as LL97-EMI-001)
- T5a `STK-SEQ-001` CONSERVATIVE: **COUNTEREXAMPLE** — not is_true / not is_false of an upstream rule: a warning shown while still possible, withdrawn once ruled out
- T5a `STK-INFO-001` CONSERVATIVE: **COUNTEREXAMPLE** — not is_true / not is_false of an upstream rule: a warning shown while still possible, withdrawn once ruled out
- T5a `CE-WIN-001` UPSIDE: **COUNTEREXAMPLE** — D9/D11 action window: an undated filing reads TRUE while as_of is on or before the deadline (there is still time to file); dating the filing after the deadline flips it to FALSE
- T5a `CE-TIME-001` UPSIDE: **COUNTEREXAMPLE** — D11 outcome deadline: not is_true(install > deadline) passes an undated install; adding an install date after the deadline to a completion dated on or before it flips TRUE to FALSE (an inconsistent pair, completion before install, that intake flags as COMPLETION_BEFORE_INSTALL)
- T5a `CE-NWS-002` UPSIDE: **COUNTEREXAMPLE** — D12 per-measure gate: coalesce(m.replaces_operational_equipment, building answer) reads an unanswered measure flag as the building's answer; answering it the other way moves that measure in or out
- T5a `CE-NWS-004` UPSIDE: **COUNTEREXAMPLE** — D11 outcome deadline: not is_true(install > deadline) passes an undated install; adding an install date after the deadline to a completion dated on or before it flips TRUE to FALSE (an inconsistent pair, completion before install, that intake flags as COMPLETION_BEFORE_INSTALL); its application leg is an action window as above
- T5a `CE-NWS-001` UPSIDE: **COUNTEREXAMPLE** — D8: not is_false(outputs.CE-PAY-001.fires) lets a PENDING base incentive through (the bonus keeps its own clock); the base resolving to FALSE withdraws the bonus. Also carries the D12 measure gate
- T5a `FT-WIN-001` UPSIDE: **COUNTEREXAMPLE** — D9/D11 action window: an undated filing reads TRUE while as_of is on or before the deadline (there is still time to file); dating the filing after the deadline flips it to FALSE
- T5a `FT-CAP-002` UPSIDE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it (the soft cap is 'may be limited', a warning)
- T5a `FT-TIME-001` UPSIDE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it
- T5a `ICAP-WIN-001` UPSIDE: **COUNTEREXAMPLE** — D9/D11 action window: an undated filing reads TRUE while as_of is on or before the deadline (there is still time to file); dating the filing after the deadline flips it to FALSE (ICAP is trap-only, no dollars, but the trap's armed/sprung reading follows it)
- T5a `ICAP-EXCL-001` UPSIDE: **COUNTEREXAMPLE** — coalesce(private, public proxy): better data replaces the PLUTO/DOF proxy by design; ICAP is trap-only, no payout
- T5a `ICAP-SEQ-001` UPSIDE: **COUNTEREXAMPLE** — not is_true / not is_false of an upstream rule: a warning shown while still possible, withdrawn once ruled out
- T5a `ICAP-EXCL-004` UPSIDE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it
- T5a `ICAP-MIN-001` UPSIDE: **COUNTEREXAMPLE** — coalesce(private, public proxy): better data replaces the PLUTO/DOF proxy by design; ICAP is trap-only, no payout
- T5a `ICAP-INFO-001` UPSIDE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it
- T5a `LL97-COV-002` UPSIDE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it
- T5a `LL97-COV-003` UPSIDE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it (CBL-vs-statute disagreement note)
- T5a `LL97-ESPM-001` UPSIDE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it
- T5a `LL97-LIM-001` UPSIDE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it (limit is computed only once LL84 uses are known; penalty never netted)
- T5a `LL97-LIM-002` UPSIDE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it (as LL97-LIM-001)
- T5a `LL97-EMI-001` UPSIDE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it (emissions computed only once LL84 is known)
- T5a `LL97-EMI-002` UPSIDE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it (as LL97-EMI-001)
- T5a `STK-SEQ-001` UPSIDE: **COUNTEREXAMPLE** — not is_true / not is_false of an upstream rule: a warning shown while still possible, withdrawn once ruled out
- T5a `STK-INFO-001` UPSIDE: **COUNTEREXAMPLE** — not is_true / not is_false of an upstream rule: a warning shown while still possible, withdrawn once ruled out

#### notes

- T8-4 point: {'FT-PAY-001': 'TRUE', 'payout': '283333.3333333333333333333333', 'bracket reading': '262500.00', 'cost-share-cap reading': '283333.33', 'reading adopted': 'cost-share cap (gate D3)', 'DAC hospital': "expressible since D3: FT-PAY-001 reads public.zones.nys_disadvantaged_community for sector 'hospital' (B82)"}

## reading the specification bucket

**T2-NWS / T8-1 clause 3 (CE + NWS ≤ total project cost): false as written, PROVED (grid) under an antecedent
(D14).** The first run after the D2 clamp gave a counterexample: CE-PAY-001 $1,000,000 on a project whose total cost
is $999,999 but whose measures sum to $4,000,009. CE-PAY-001 is capped by measure costs and CE-NWS-001 by total
project cost, and nothing ties the two inputs together. I first put Σ measure cost ≤ total project cost into
valid_state, which made both theorems read PROVED. That was the silent weakening the brief forbids, and it also
cost cons ≤ upside its exact proof, so it is reverted. Now each theorem reports twice: as written
(COUNTEREXAMPLE, labelled D14) and given the antecedent. The intake question (validate the input, or cap CE-PAY-001
at total cost) is D14.

**T8-1 eligible cost.** Restated directly over the leaves (manual p8 "project cost for eligible measure(s)") rather
than read from the rules' outputs. But it is the same formula as the rules' `cost` lets: every commodity in the rate
table is a C&I commodity, and the scope share applies on mixed-use lots. So the exact proof checks the cap plumbing,
not the reading of "eligible". CE-PAY-001 ≤ min($1M, 0.5 × eligible cost) proves exactly.

**T5a (pre-edge monotonicity: filling an UNKNOWN never flips TRUE↔FALSE).** 46 counterexamples, all labelled.
- 32 sit on rules no payout reads (`T5A_ALLOW`, and a test checks each one feeds no incentive total). 22 are
  `known()` relevance gates on warning/info rules, 4 are coalesce(private, PLUTO/DOF proxy) on trap-only ICAP rules,
  and 6 are "warning shown while still possible".
- 14 move dollars, and every one is a reading the gate adopted (`T5A_GATE`, each label pattern-checked against the
  rule text). The action windows CE-WIN-001, FT-WIN-001 and ICAP-WIN-001 (D9/D11) read an undated filing as in
  time while there is still time; dating it late flips TRUE to FALSE. The outcome deadlines CE-TIME-001 and
  CE-NWS-004 (D11) pass an undated install. An install dated after the deadline flips them, but only next to a
  completion dated before its own install, a pair intake now flags (`COMPLETION_BEFORE_INSTALL`). CE-NWS-002 (D12) reads a null
  per-measure flag as the building's answer. CE-NWS-001 (D8) lets a PENDING base incentive through. **What that
  means for the totals:** conservative is "what pays if the dates still open land in time", not a floor over every
  future fact. Before the gate the same was true of D11's coalesce form, which had 8 such flips. The picks moved the
  flips onto the clauses the sources leave open, and they cover more of them.

**T5b (edges are a one-way door: filling an event never moves FALSE→TRUE).** 36 PROVED; was 18 counterexamples.
Every deadline now keys on its event with a `not is_true` lower bound, so filling an event is monotone everywhere.
The only counterexample left is FT-TIME-001's allowlisted `known()` gate (both modes). STK-TOT-001 is NOT
APPLICABLE: it can never be FALSE (D7 makes it fire unconditionally), and the encoder proves that by finding the
antecedent unsatisfiable.

**T8-2..T8-5.** All PROVED. T8-3's existence half found its witness: a non-SC-14 gas customer at ≤100 kW with a
positive gas payout. T8-4's point value is $283,333.33 under D3's cost-share-cap reading (it was $262,500 under the
bracket reading). Since D3, FT-PAY-001 reads the DAC zone for sector `hospital`, so the DAC-hospital case can be
stated. B82 pins it.

**D8 is adopted.** The `variants/d8_blind` run reproduced the blind numbers and left T3, T2-NWS, T8-1 and T8-2
unchanged. D8 is now in the main rules, gated on `not is_false(CE-PAY-001.fires)`, with the cap reading the full 2026
C&I payout. Those theorems hold in the main run above, and the variant section is retired.

## mutation analysis (ran before P4, decision 8; rerun after the gate)

91.6% kill rate at r6 (r0 38.1%, r4 84.0%, r5 84.1% on the post-gate rules). Non-window mutants: 95.0%. The 43
survivors are each classified in MUTATION.md: 13 gap, 13 DAG-equivalent, 7 equivalent (unproven), 4 dead param, 3
oddity, 2 valid_state, 1 equivalent. r5's lesson: the action-window form writes each deadline twice, and the
window vectors only reached the as_of leg (B100–B109 now date events on the deadline). My forecast was ≥80% on the
first round; the actual was 38%. That miss is why the suite grew from 47 vectors to 150.

## blind cross-family diff (decision 9)

Gemini re-encoded the 18 ConEd rules blind (BLIND_DIFF.md). In Z3, with shared leaves and codes, the encodings
disagree in dollars in both directions in both modes. Every witness was replayed through both Python interpreters,
which reproduced the dollars and named the first divergent rule. New findings: **D12** (a per-measure
"replaces operational equipment" gate my rules and oracle both omit: mine overpays), **D13** (CONED_CI in the
prior-incentive list), and **D11's missing lower bound** (an install date after the deadline already decides
completion). Known findings confirmed: D8, D9, compressors counted toward the 15 kW custom minimum, and the
scope-share fallback (a reading; mine kept).

**After the gate** the chain diff is still SAT both ways. Every witness's first divergence is an adopted reading
where Gemini took the other branch: D13 (all six mine-pays-more witnesses), D11's undated completion, scope share,
or D14-invalid input. No new family (BLIND_DIFF.md, "after the gate").

## what this phase does not establish

- Proofs are relative to K. Lots with more than 4 measures or 6 property uses are covered only by the K=10
  interpreter property tests. These grow the 27 paying golden lots to up to 10 measures, are mixed-use 30% of the
  time, and draw shares continuously in [0,1]. They check conservative ≤ upside, payouts ≥ 0, the CE-PAY caps, and
  CE + NWS ≤ total cost under D14's antecedent. A test pins the generator's reach (on 300 states: CE-PAY fires ≥50%,
  NWS ≥15%, >4 measures ≥40%, mixed-use ≥15%). The first version drew uniform random states, which never fire
  CE-PAY-001 (0 of 2,000), so those checks were vacuous until the generator was replaced.
- PROVED (grid) is a claim on 32 share assignments (see the encoding section), backed off-grid only by those
  property tests.
- Every theorem is relative to the rules' reading of the sources. The blind diff and the mutation run are the only
  checks on the reading, and D9/D12 show that a reading shared by rules, oracle and vectors passes all of them.
- Conservative totals are not a floor over future facts: the 14 `T5A_GATE` flips (action windows, outcome
  deadlines, D8, D12) can lower them when a date or flag is filled in. That is the gate's reading, stated, not a defect.
- The local blind diff over-approximates: free upstream inputs are not jointly feasible. Treat it as attribution,
  not findings.
