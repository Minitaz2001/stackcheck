# Phase P4 — Z3 encoding and verifier suite (`stackcheck/z3enc.py`, `tests/test_theorems.py`)

Built by the research agent directly (travis, 2026-12-08: "you keep running, not omp"). Read HANDOFF.md P4 for the
theorem list as amended by the gate. This brief pins the order, the T8 invariants as travis wrote them, and what
"done" means.

## order (advisor, 2026-12-08)

0. Mutation analysis first (done: build/MUTATION.md, 84% killed, survivors classified).
1. `z3enc` takes a rules directory, so gate outcomes (D3, D6–D9) and the blind Gemini file re-run for free.
2. `valid_state` in tiers (schema, domain), including MN zone flags ⇒ borough MN.
3. **T7 before any theorem:** Z3 encoding ≡ the Python interpreter on all golden vectors plus ≥10k random states;
   Z3 rational rounded half-even to 28 significant digits equals the Decimal result. Nothing else means anything
   until this holds.
4. Non-vacuity wrapper: every proof also checks sat(valid_state ∧ antecedent); vacuous ⇒ VACUOUS, never PROVED.
5. Theorems. T2-NWS runs **unclamped** on the current rules first (decision 11): report whether the counterexample
   needs an invalid total_project_cost, log D2, then clamp with `max(0, …)` before P5. Do not apply D9 first.
6. T8-1 and T8-2 reported under both NWS readings (D8), since D8 is what moves them.

## T8 — invariants written blind by travis (check type in brackets)

- **T8-1** [universal] CE-PAY-001 and CE-NWS-001 payouts ≥ 0; CE-PAY-001 ≤ min($1M, 0.5 × eligible cost); when
  CE-NWS-001 fires, CE-PAY-001 + CE-NWS-001 ≤ total_project_cost.
- **T8-2** [universal] fatal forfeiture (install on/before NTP, pre-inspection or PIOL), excluded multifamily, or a
  competing NYSERDA capital incentive ⇒ CE-PAY-001 and CE-NWS-001 both FALSE with $0, even in UPSIDE.
- **T8-3** [universal + existence] peak ≤ 100 kW or UNKNOWN ⇒ electric never TRUE in CONSERVATIVE; and there exists
  a non-SC-14 gas customer with peak ≤ 100 whose gas payout is > 0.
- **T8-4** [universal + point] standard commercial study ⇒ FT payout ≤ min(0.5 × study, $500k, 0.2 × spend).
  Point: first-time safety-net hospital, study $400k, spend $5M: $283,333.33 vs $262,500 forces adjudication of PON
  footnote 6 (D3 / A-FT-HOSP-TIER). Also a DAC-hospital check (the schema cannot express DAC: report as a gap).
- **T8-5** [universal + point] residential share ≥ 0.20 (total > 0) ⇒ ICAP disqualified. prelim == permit ⇒ the
  statutory edge SATISFIED and the DOF RISK edge VIOLATED. prelim > permit ⇒ both VIOLATED.

Counterexamples are reported with the minimal added antecedent that makes the invariant hold; an invariant is never
silently weakened.

## bounds

K=4 measures and K=6 property uses in Z3 (no golden lot exceeds 6: asserted by a test); random property tests at
K=10. scope_share: exact QF_NRA (nlsat, 5 s timeout) for single-state ConEd slices; grid
{0, 0.01, 0.25, 0.5, 0.6, 0.75, 0.99, 1} plus Hypothesis for two-copy relational theorems (cons ≤ upside, T5a,
blind diff). Every query sliced to the cone of influence of the rules it names.

## done when

`pytest -q` green (theorem tests report PROVED / VACUOUS / COUNTEREXAMPLE explicitly, a counterexample is a logged
finding, not a red test), `build/THEOREMS.md` written with the two reporting buckets, and the blind Z3 diff run.

## result (2026-12-08)

Done-when met: `pytest -q` green (421 passed, 9 xfailed), THEOREMS.md written with both buckets, blind Z3 diff run
(BLIND_DIFF.md, BLIND_Z3.json).

- **Soundness bucket all PROVED:** T1 8, T2-caps 8, T2-STK 2, T3 146. T7: 116 vectors + 10,000 random states, 0
  mismatches at 28 digits (the first run found D10, an interpreter bug, now fixed).
- **Specification bucket:** T2-NWS and cons ≤ upside PROVED (grid); T8-1 PROVED (eligible-cost cap exactly, the rest on
  the grid); T8-2 10, T8-3 2 + witness, T8-4 2 (point $262,500; D3 decides it), T8-5 6. T5a 40 and T5b 18
  counterexamples, every one labelled: 32 by-design allowlist entries, the rest D11.
- **Findings this phase:** D2 (NWS cap negative, clamped), D10 (fixed), D11, D12, D13, and a valid_state gap (Σ measure
  cost ≤ total project cost, added to the domain tier; it was producing witnesses no real project has).
- **D8 under both readings:** T3/T2-NWS/T8-1/T8-2 hold under either, so D8 stays a reading question
  (`variants/d8_blind`, `THEOREMS_D8blind.json`).
- **Not established:** beyond K (covered only by the K=10 Hypothesis properties), off the share grid, or about the
  reading itself, which only the blind diff and mutation run test.
