# P4 — what the Z3 layer proved, found, and could not settle (2026-12-08)

Reproduce: `python -m stackcheck.theorems --out THEOREMS.json` (about 15 min on 16 cores), `python -m stackcheck.t7
--n 10000 --out T7.json --workers 16`, `python -m stackcheck.blind_diff`, tables via `python -m stackcheck.report
THEOREMS.json --d8 THEOREMS_D8blind.json`. Tests: `pytest -q` (tests/test_theorems.py is the P4 layer).

## encoding, in one paragraph

`stackcheck/z3enc.py` encodes the same YAML rules the interpreter runs, as Z3 terms over the schema's leaves. Kleene
booleans are (t, f) pairs, numbers/dates/strings are (value, known). Lists are K slots plus a length and a known
flag. String codes are interned in a shareable table, dates are days since 1970-01-01, edges are Int codes, and in
UPSIDE `upside_assumptions` replace. Bounds: measures 4, property uses 6, compliance pathways 5, prior incentives 5,
CBL bins 2. Every golden lot fits (asserted). `valid_state` has two tiers. *Schema*: enums, integers, list bounds,
as_of known. *Domain* adds non-negative money/area/kW/quantities, shares in [0,1], MN-zone ⇒ borough MN, and (new
this phase) Σ known measure cost ≤ total project cost. Every proof first checks `sat(valid_state ∧ antecedent)`: an
unsatisfiable antecedent reports **VACUOUS**, never PROVED. Queries are cone-sliced. Single-state ConEd queries run
exact (nlsat, 5 s; 30 s for T2-NWS and T8-1). Where exact times out on a share leaf, the query falls back to the grid
{0, .01, .25, .5, .6, .75, .99, 1}: reported **PROVED (grid)**, a weaker claim than PROVED.

## T7: the encoding is the interpreter

The Z3 term DAG is evaluated exactly with Python Fractions (TermEval, cross-checked against `model.eval`: 20 vectors ×
602 terms, 0 disagreements). Each value is rounded half-even to 28 significant digits and must equal the
interpreter's Decimal, for every rule status, payout, output (lists included), edge and total, in both modes.
**116/116 golden vectors and 10,000 random states (6,928 perturbed-golden, 3,072 uniform): 0 mismatches.** The first
10k run found D10 (a null list item read as a known value that matches nothing), an interpreter bug, now fixed. So
everything below is a statement about what the solver computes, not about a parallel model of it.

## results (THEOREMS.json, final run 2026-12-08)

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
| T2-NWS | 2 | PROVED (grid) 2 |
| T2-cons<=upside | 1 | PROVED (grid) 1 |
| T5a | 116 | COUNTEREXAMPLE 40, PROVED 76 |
| T5b | 38 | COUNTEREXAMPLE 18, PROVED 20 |
| T8-1 | 8 | PROVED (grid) 3, PROVED 5 |
| T8-2 | 10 | PROVED 10 |
| T8-3 | 3 | PROVED 2, WITNESS FOUND 1 |
| T8-4 | 2 | PROVED 2 |
| T8-5 | 6 | PROVED 6 |

#### specification counterexamples, with their labels

- T5b `CE-WIN-001` CONSERVATIVE: **COUNTEREXAMPLE** — D11: coalesce(event, as_of) reads an unreported event as 'not yet, today'
- T5b `CE-TIME-001` CONSERVATIVE: **COUNTEREXAMPLE** — D11: coalesce(event, as_of) reads an unreported event as 'not yet, today'
- T5b `CE-PAYE-001` CONSERVATIVE: **COUNTEREXAMPLE** — D11: coalesce(event, as_of) reads an unreported event as 'not yet, today'
- T5b `CE-PAYG-001` CONSERVATIVE: **COUNTEREXAMPLE** — D11: coalesce(event, as_of) reads an unreported event as 'not yet, today'
- T5b `CE-PAY-001` CONSERVATIVE: **COUNTEREXAMPLE** — D11: coalesce(event, as_of) reads an unreported event as 'not yet, today'
- T5b `CE-NWS-004` CONSERVATIVE: **COUNTEREXAMPLE** — D11: coalesce(event, as_of) reads an unreported event as 'not yet, today'
- T5b `FT-TIME-001` CONSERVATIVE: **COUNTEREXAMPLE** — relevance gate known(flextech_po_issued): the two-year note appears once a PO date exists (rule_dsl §2 allows known() for this)
- T5b `STK-EXCL-001` CONSERVATIVE: **COUNTEREXAMPLE** — D11: coalesce(event, as_of) reads an unreported event as 'not yet, today'
- T5b `STK-SEQ-001` CONSERVATIVE: **COUNTEREXAMPLE** — D11: coalesce(event, as_of) reads an unreported event as 'not yet, today'
- T5b `CE-WIN-001` UPSIDE: **COUNTEREXAMPLE** — D11: coalesce(event, as_of) reads an unreported event as 'not yet, today'
- T5b `CE-TIME-001` UPSIDE: **COUNTEREXAMPLE** — D11: coalesce(event, as_of) reads an unreported event as 'not yet, today'
- T5b `CE-PAYE-001` UPSIDE: **COUNTEREXAMPLE** — D11: coalesce(event, as_of) reads an unreported event as 'not yet, today'
- T5b `CE-PAYG-001` UPSIDE: **COUNTEREXAMPLE** — D11: coalesce(event, as_of) reads an unreported event as 'not yet, today'
- T5b `CE-PAY-001` UPSIDE: **COUNTEREXAMPLE** — D11: coalesce(event, as_of) reads an unreported event as 'not yet, today'
- T5b `CE-NWS-004` UPSIDE: **COUNTEREXAMPLE** — D11: coalesce(event, as_of) reads an unreported event as 'not yet, today'
- T5b `FT-TIME-001` UPSIDE: **COUNTEREXAMPLE** — relevance gate known(flextech_po_issued): the two-year note appears once a PO date exists (rule_dsl §2 allows known() for this)
- T5b `STK-EXCL-001` UPSIDE: **COUNTEREXAMPLE** — D11: coalesce(event, as_of) reads an unreported event as 'not yet, today'
- T5b `STK-SEQ-001` UPSIDE: **COUNTEREXAMPLE** — D11: coalesce(event, as_of) reads an unreported event as 'not yet, today'
- T5a `CE-WIN-001` CONSERVATIVE: **COUNTEREXAMPLE** — D11: coalesce(event, as_of): the outcome flips when the unreported event is filled with a date on the other side of the deadline from as_of
- T5a `CE-TIME-001` CONSERVATIVE: **COUNTEREXAMPLE** — D11: coalesce(event, as_of): the outcome flips when the unreported event is filled with a date on the other side of the deadline from as_of
- T5a `CE-NWS-004` CONSERVATIVE: **COUNTEREXAMPLE** — D11: coalesce(event, as_of): the outcome flips when the unreported event is filled with a date on the other side of the deadline from as_of
- T5a `FT-CAP-002` CONSERVATIVE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it (the soft cap is 'may be limited', a warning)
- T5a `FT-TIME-001` CONSERVATIVE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it
- T5a `ICAP-WIN-001` CONSERVATIVE: **COUNTEREXAMPLE** — D11: coalesce(event, as_of): the outcome flips when the unreported event is filled with a date on the other side of the deadline from as_of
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
- T5a `CE-WIN-001` UPSIDE: **COUNTEREXAMPLE** — D11: coalesce(event, as_of): the outcome flips when the unreported event is filled with a date on the other side of the deadline from as_of
- T5a `CE-TIME-001` UPSIDE: **COUNTEREXAMPLE** — D11: coalesce(event, as_of): the outcome flips when the unreported event is filled with a date on the other side of the deadline from as_of
- T5a `CE-NWS-004` UPSIDE: **COUNTEREXAMPLE** — D11: coalesce(event, as_of): the outcome flips when the unreported event is filled with a date on the other side of the deadline from as_of
- T5a `FT-CAP-002` UPSIDE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it (the soft cap is 'may be limited', a warning)
- T5a `FT-TIME-001` UPSIDE: **COUNTEREXAMPLE** — known() relevance gate on a warning/info rule: FALSE means 'nothing to report yet', no payout reads it
- T5a `ICAP-WIN-001` UPSIDE: **COUNTEREXAMPLE** — D11: coalesce(event, as_of): the outcome flips when the unreported event is filled with a date on the other side of the deadline from as_of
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

- T8-4 point: {'FT-PAY-001': 'TRUE', 'payout': '262500.00', 'bracket reading': '262500.00', 'cost-share-cap reading': '283333.33', 'DAC hospital': 'not expressible: the schema has public.zones.nys_disadvantaged_community but FT-PAY-001 reads no DAC leaf'}

### under the D8 blind reading (`variants/d8_blind`; T8-1 there is the earlier total-measure-cost form)

| theorem | obligations | result |
|---|---|---|
| T3-one-outcome | 116 | PROVED 116 |
| T3-known-payout | 18 | PROVED 18 |
| T3-exclusion | 12 | PROVED 12 |
| T2-NWS | 2 | PROVED (grid) 2 |
| T8-1 | 8 | PROVED (grid) 6, PROVED 2 |
| T8-2 | 10 | PROVED 10 |




## reading the specification bucket

**T2-NWS / T8-1 (CE + NWS ≤ total project cost).** The first run, after the D2 clamp, gave counterexamples: CE-PAY-001
$1,000,000 on a project whose total cost was $999,999 but whose measures summed to $4M. No real project has that.
It was a gap in valid_state, not in the rules, so the domain tier now requires Σ measure cost ≤ total project cost.
All 116 vectors satisfy it, and both theorems prove (grid). Recorded rather than quietly fixed: a witness no real
project has is still worth reading before calling it a defect, and here reading it is what saved the rules from a
wrong fix.

**T8-1 eligible cost.** Restated from the manual (p8 "project cost for eligible measure(s)"), not from the rules' lets.
Every C&I commodity counts; on a mixed-use lot the measure's C&I scope share counts. CE-PAY-001 ≤ min($1M, 0.5 ×
that) proves *exactly*, not just on the grid.

**T5a (pre-edge monotonicity: filling an UNKNOWN never flips TRUE↔FALSE).** 40 counterexamples, all labelled.
- 22 are `known()` relevance gates on warning/info rules (FALSE = "nothing to report yet"; no payout reads them).
- 4 are coalesce(private, PLUTO/DOF proxy) on trap-only ICAP rules.
- 6 are "warning shown while still possible" (`not is_true` / `not is_false` of an upstream rule).
- 8 are **D11**: CE-WIN-001, CE-TIME-001, CE-NWS-004 and ICAP-WIN-001, both modes. These are the only T5a flips that
  move incentive dollars. The allowlist is `T5A_ALLOW` in theorems.py, each entry with its reason.

**T5b (edges are a one-way door).** 18 counterexamples: FT-TIME-001 (allowlisted `known()` gate) and 8 rules × 2 modes
of D11.

**T8-2..T8-5.** All PROVED. T8-3's existence half found its witness: a non-SC-14 gas customer at ≤100 kW with a
positive gas payout. T8-4's point value is $262,500 under the rules as written. Travis's alternative reading is
$283,333.33, which is D3. T8-4's DAC-hospital clause cannot be stated: the schema has no DAC field (a schema gap,
reported, not encoded).

**Under the D8 blind reading** (CE-NWS-001 gated on `not is_false(CE-PAY-001)`, project-cost cap bounded by the full
2026 C&I payout; `variants/d8_blind`): it reproduces the blind numbers on O5 ($52,000 conservative vs mine $0) and
W08 ($40,000 bonus). T3, T2-NWS, T8-1 and T8-2 all hold under it (table above), so the theorems do not choose
between the readings. D8 is a reading question, not a soundness one.

## mutation analysis (ran before P4, decision 8)

84.0% kill rate after five rounds (r0 38.1%). Non-window mutants: 92.9%. The 78 survivors are each classified in
MUTATION.md: 25 gap, 22 DAG-equivalent, 12 redundant, 4 shadowed, 4 dead param, 3 equivalent, 3 oddity, 2 the D9
defect, 2 valid_state, 1 masked by D9. My forecast was ≥80% on the first round; the actual was 38%. That miss is
why the suite grew 30 vectors.

## blind cross-family diff (decision 9)

Gemini re-encoded the 18 ConEd rules blind (BLIND_DIFF.md). In Z3, with shared leaves and codes, the encodings
disagree in dollars in both directions in both modes. Every witness was replayed through both Python interpreters,
which reproduced the dollars and named the first divergent rule. New findings: **D12** (a per-measure
"replaces operational equipment" gate my rules and oracle both omit: mine overpays), **D13** (CONED_CI in the
prior-incentive list), and **D11's missing lower bound** (an install date after the deadline already decides
completion). Known findings confirmed: D8, D9, compressors counted toward the 15 kW custom minimum, and the
scope-share fallback (a reading; mine kept).

## what this phase does not establish

- Proofs are relative to K. Lots with more than 4 measures or 6 property uses are covered only by the K=10
  interpreter property tests (Hypothesis, 300 examples: conservative ≤ upside, payouts ≥ 0, CE-PAY caps).
- PROVED (grid) is a claim on eight share values, not on [0,1].
- Every theorem is relative to the rules' reading of the sources. The blind diff and the mutation run are the only
  checks on the reading, and D9/D12 show that a reading shared by rules, oracle and vectors passes all of them.
- The local blind diff over-approximates: free upstream inputs are not jointly feasible. Treat it as attribution,
  not findings.
