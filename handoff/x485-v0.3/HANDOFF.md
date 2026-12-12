> **x485-v0.3 (2026-12-10). An option beside v0.3, not a successor.** v0.3 unchanged (frozen), plus RPTL 485-x
> (ANNY) as an opt-in module: `rules/rptl_485x.yaml` (ANNY-WIN-001/002, APP-001, CLS-001, AFF-001, ELIG-001, WAGE-001,
> BSW-001, FEE-001, CLIFF-001, ZON-001) and the fusion notes `rules/stacking_x485.yaml` (STK-ANNYICAP-001: 485-x 11
> bars ICAP; STK-ANNYCONED-001: new construction is outside ConEd C&I/MF; STK-ANNYAMEEP-001: AMEEP rent roll after
> completion; STK-ANNYLL97-001: >35% rent-regulated -> Article 321, 1..<35% -> 2026 pathway, never 2035;
> STK-ANNYUAP-001: UAP double counting). Every rule first reads `is_true(private.residential.x485_project)`, so a state
> without a declared 485-x project evaluates exactly as v0.3 (tested on all 230 v0.3 vectors). No ANNY rule
> contributes dollars; STK-TOT-001 is untouched. Three pinned sources (`rptl_485x`, `zr_art2_ch3`, `zr_art2_ch7`),
> schema block `private.residential`, events `x485_commencement` / `x485_completion` / `x485_application_filed`,
> program `RPTL_485X` / prefix `ANNY` (the statute's own name; digits are not lexed in an `outputs.<rule>` prefix),
> nine ambiguities `A-X485-*`. Oracle `tools/derive_expected_x485.py`; vectors `tools/build_vectors_x485.py` (230
> re-derived + 41 `x485_boundary`). `stackcheck x485 prefill STATE` fills zone and zoned capacity from the uapcap
> database. Verify: `python -m stackcheck --handoff handoff/x485-v0.3 verify --full`. Not named v0.4: that name is
> held by the staged ConEd fixes (build/v04_staging); the two compose, and neither touches the other's files.

> **v0.3 (2026-12-09).** v0.2 unchanged (frozen), plus multifamily payouts and clocks in `rules/coned_mf.yaml`:
> MF-TIME-001, MF-CLK-001/002/003, MF-PAYP/PAYC/PAYE/PAYM-001; 53 fact-sheet rate/points records in
> `rules/coned_rates.yaml` (numeric fields are `usd_*` / `points_*`, see schema/rule_dsl.md); new
> `private.multifamily` leaves and event `mf_ntp_issued`; G4 requires the FATAL edge `mf_ntp_issued <=
> equipment_install_start`. Rates are PY2026 (October 2026 fact sheet); the 2027 tables replace them when filed.
> Oracle `tools/derive_expected_v03.py`; vectors `tools/build_vectors_v03.py` (203 re-derived + 27 `mf_payout`).
> `python -m stackcheck --handoff handoff/v0.3 verify --full` (outputs `*_v03.json` in build/).

> **v0.2 (2026-12-09).** v0.1 unchanged, plus `rules/coned_mf.yaml` (ConEd / National Grid multifamily: MFEEP / AMEEP /
> AMEEP-E eligibility and the MFEEP-vs-AMEEP routing trap; no payouts until the 2027 tables), three pinned sources
> (`coned_mf_manual_2026`, `coned_mf_factsheet_2026`, `lmi_joint_ip_2027`), schema block `private.multifamily`, program
> `CONED_MF` / prefix `MF`, ambiguity `A-MF-AMEEPE-SCOPE`. Oracle: `tools/derive_expected_v02.py` (imports the v0.1
> oracle unmodified); vectors: `tools/build_vectors_v02.py` (189 re-derived + 14 `mf_boundary`). Verify:
> `python -m stackcheck --handoff handoff/v0.2 verify --full` (outputs `*_v02.json` in build/).

# stackcheck v0.1 — handoff to the Building Agent

Program year **2026**. NYC commercial / mixed-use lots over 25k GSF. Four programs: **LL97** (penalty exposure),
**NYSERDA FlexTech PON 4192** (study cost-share), **Con Edison C&I EE&E 2026** (+ NWS Jamaica bonus), **NYC ICAP**
(trap/warning layer only, by scope decision). Out of scope: 467-m, 485-x, federal credits, ConEd Small Biz,
ICAP abatement amounts.

Read in this order: this file → `schema/rule_dsl.md` (the contract) → `schema/building_state.json` →
`schema/events.yaml` → `rules/*.yaml` → `ambiguity_log.md` → `test_vectors/golden_bbls.json`.

## closed world — non-negotiable

1. Implement `schema/rule_dsl.md` exactly. Do not add rules, edges, defaults, thresholds or "obvious" logic. If a rule
   needs something the grammar can't express, **stop and report**; that's a handoff defect, not a design choice.
2. `rules/`, `schema/`, `sources/`, `test_vectors/`, `gates.py`, `dsl_lint.py`, `../../tools/` are **read-only** for the
   Building Agent. Changes go through the human gate.
3. `python gates.py` (run from this directory) must pass before and after every phase.
4. If the solver disagrees with a golden vector: **do not edit the vector or the oracle.** Append to
   `../../build/DISAGREEMENTS.md`: vector id, field, solver value, golden value, the rule + source sentence each side
   relies on. Then stop the phase. The oracle (`tools/derive_expected.py`) is a second implementation written from
   the source documents (hand-transcribed constants, no rule-file imports), but by the same agent in the same session
   as the rules. A disagreement means the oracle, the rules, or the DSL semantics are wrong; it is evidence, not a verdict.
5. Money and tonnes are `decimal.Decimal` under Python's default context (precision 28, ROUND_HALF_EVEN) set
   explicitly; never float, never rounded before rendering; division by zero → UNKNOWN.
6. `as_of` is an input. Nothing reads the clock. Tests use recorded fixtures only; no network in tests.

## what is here

| path | what |
|---|---|
| `sources.lock.json`, `sources/raw`, `sources/text` | 31 documents, sha256-pinned; per-page text (`pNNNN.txt` layout, `pNNNN.raw.txt` reading order) |
| `rules/ll97.yaml`, `ll97_factors.yaml` | coverage, pathway, limits (60 ESPM types × 4 periods), emissions, penalties |
| `rules/flextech.yaml` | eligibility, exclusions, cost-share with caps, entity soft cap |
| `rules/coned_ci.yaml`, `coned_rates.yaml` | gates per account/commodity, per-measure payout, 50% / $1M caps, NWS bonus, sequence edges |
| `rules/icap.yaml` | traps only: preliminary-before-permit, residential bar, Manhattan areas, min expenditure, 115% base, exempt lots |
| `rules/stacking.yaml` | same-project warning (FlexTech study vs ConEd measures, distinct projects by gate decision), NWS stack cap, shared-PNR timeline, stack total |
| `rules/policy.yaml` | data-handling policies (not law), each tied to an ambiguity id |
| `ambiguity_log.md` | every open reading, its encoded default, and what flipping it changes |
| `test_vectors/` | 12 recorded fixtures + 189 golden vectors (12 real public-only, 5 real + synthetic owner answers, 132 boundary/cap/exclusion/equality/probe (B100-B115 from mutation r5; B116-B133 three-way `replaces`, strict floor and the mutation r7 gaps, 2026-12-08), 19 window-boundary W01–W19, 21 floor twins F* (a B vector with its filings dated and its FATAL sequence recorded, so the floor arithmetic is pinned)); `expect` covers every rule, edge and output (planning), totals in all three modes, `floor_rules` (the FLOOR verdicts of the 23 ConEd, FlexTech and ICAP-WIN rules the floor reading touches, added after mutation r7), missing inputs included, all oracle-derived; none disputed since the 2026-12-08 gate |

Gate summary (`gates_report.json`): G0 hashes · G1 schema · G2 every citation quote found verbatim on its page (171) ·
G3 every factor row and rate on its page (262) · G4 DAG: required points-of-no-return present, acyclic · G5 every
HUMAN_REVIEW rule and policy points at a logged ambiguity · G6/G8 every DSL string parses and every path resolves (168)
· G7 vectors validate, `public` re-derives from the fixture, `expect` re-derives from the oracle.

**Gate 2026-12-08 (travis: "keep running with your picks"), build/DISAGREEMENTS.md D3-D14.** Deadlines are event
preconditions in two forms (rule_dsl §2): an *action window* (apply / file by) is TRUE while open and PENDING after
it when undated, never FALSE for want of a date; an *outcome deadline* (complete / ready by) is TRUE only when dated in
time, FALSE when dated late or installation is dated past it. `effective_window` carries no deadline (every `end` is
null). LL97 periods key on the LL84 reporting year. Also: FlexTech hospital tier is a cost-share cap (D3); LL97
coverage from 2024 (D6); the stack total has no window (D7); the NWS bonus runs on its own clock (D8); a measure on
failed equipment earns nothing unless gut renovation (D12); `applied_or_received_same_project` excludes the
application under evaluation (D13); the solver result carries `intake` findings, measure costs above total project cost
(D14) and a ConEd completion dated before its install (post-gate, D11 x D14).

## build phases (each ends with a runnable check)

Work in `../../build/` (a subfolder of the stackcheck git repo; package `stackcheck`, pytest). One phase per OMP run.

**P1 — DSL core** (`stackcheck/dsl.py`): parser for the §2 grammar + Kleene evaluator (§3, §3a). Check:
`pytest tests/test_dsl.py` covering truth tables for and/or/not/if/is_true/is_false/known/coalesce/in (incl. `x in []`,
`x in UNKNOWN`), lazy `if`, `sum_over` empty/UNKNOWN, date ops; and every expression in `rules/` parses.

**P2 — bbl_enrichment** (`stackcheck/enrich.py`): fixture JSON → `building_state.public` per POL-LL84-ROW,
POL-LL84-FUEL (kWh column `electricity_use_grid_purchase_1`, never the kBtu column), POL-CBL-ABSENT, POL-ZONES. Check:
output equals each fixture vector's `building_state.public` (17 vectors over 12 fixtures). Live fetching stays in
`tools/capture_fixtures.py` for v0.1 (Socrata 64uk-42ks, 5zyy-y8am; CBL from `sources/raw/ll97_cbl26.xlsx`); porting it
into the package is deferred because no test can exercise it without the network.

**P3 — stack_solver** (`stackcheck/solve.py`): evaluate all rules in dependency order, three modes (FLOOR §5b,
CONSERVATIVE, UPSIDE §5a; two until 2026-12-08), effective windows, unknown-amount → PENDING, edge activation and FATAL forcing (§3a), payouts with caps,
`missing_critical_inputs` (UNKNOWN leaves of PENDING rules, with `missing_input_prompt`). Check: for all golden vectors,
every key present in `expect.rules`, `edges` (key `RULE:before<rel>after:SEV`), `outputs`, `payouts` and `totals`
matches exactly; `missing_inputs` equals the oracle's set exactly (oracle-derived since 2026-12-08). `expect` is a subset: the oracle omits output-only rules
(LL97-PATH-001, LL97-COV-002 report through `outputs`) and lists payouts only for TRUE rules. A solver key absent from
`expect` is not a disagreement.

**P4 — Z3 + verifier_suite** (`stackcheck/z3enc.py`, `tests/test_theorems.py`): encode each rule with leaves as
(value, is_known) and outcomes as (is_true, is_false) Bool pairs. Prove or property-test:

- **T1 sequencing:** for every event assignment, a rule reported TRUE has no live FATAL edge VIOLATED.
- **T2 caps:** every TRUE payout ≤ each of its caps; CE-PAY-001 + CE-NWS-001 ≤ total_project_cost; STK total ≤ sum of
  program payouts; conservative total ≤ upside total.
- **T3 consistency:** each rule has exactly one outcome; an exclusion that is TRUE forces its dependent payout FALSE;
  no TRUE rule has an UNKNOWN payout.
- **T4 traceability:** every dossier line maps to a rule_id (with ≥1 G2-verified citation) or a policy_id.
- **T5a pre-edge monotonicity (gate 2026-12-08, replaces T5):** per rule, before edges and FATAL forcing, filling an
  UNKNOWN leaf never flips TRUE↔FALSE; intentional collapses (e.g. CE-TIME-001) sit on an explicit allowlist built
  from counterexamples. **T5b edges are a one-way door:** filling an event date can move a rule TRUE/PENDING→FALSE,
  never FALSE→TRUE.
- **valid_state(s), mandatory (gate):** tiered: schema tier (types, enums, non-negative money, shares in [0,1],
  dates ordered where the schema says so) and domain tier (e.g. MN zone flags ⇒ borough MN, Σ measure cost ≤ total
  project cost where a theorem is stated under it). Every proof also checks sat(valid_state ∧ antecedent): a vacuous
  proof reports VACUOUS, never PROVED.
- **Encoding bounds (gate):** K=4 measures, K=6 property uses in Z3 (no golden lot exceeds 6); random property tests
  at K=10. scope_share: exact QF_NRA (nlsat, 5 s) on single-state ConEd slices; grid {0, .01, .25, .5, .6, .75, .99, 1}
  plus Hypothesis for two-copy relational theorems. Every query is sliced to the rule's cone of influence.
- **T8 blind invariants (travis, gate):** T8-1..T8-5 as written in build/BRIEF_P4.md; counterexamples are reported
  with the minimal added antecedent, never silently weakened.
- **Reporting buckets (gate):** "interpreter & encoding soundness" = T1, T2-caps, T2-STK, T3, T7; "specification &
  reading evidence" = T2-NWS, T2-cons≤upside, T5a/b, mutation kill rate (build/MUTATION.md), blind diff
  (build/BLIND_DIFF.md), T8.
- **T6 boundaries:** for every `operator_text` threshold, fuzz equality and ±ε (and ±1 day for date edges); outcomes
  follow §4.
- **T7 equivalence:** Python evaluator ≡ Z3 encoding on ≥ 10k random states + all golden and boundary states; a Z3
  rational rounded half-even to 28 significant digits equals the Decimal result (gate).

**P5 — dossier_generator** (`stackcheck/dossier.py`, BUILT 2026-12-08 with the `stackcheck` CLI; see the repo
README): per lot, a markdown/HTML/JSON dossier: floor, conservative (planning) and upside stack
(labelled with the upside assumptions each dollar rides on), LL97 exposure beside (never netted), a timeline of OPEN
FATAL edges as points of no return (permit, PIOL, NTP, FlexTech application), traps, owner questions from
`missing_input_prompt`, each line citing doc/page/section; any number depending on a policy is labelled
"policy-dependent". Check: render all golden vectors; missing inputs as rounds ("blocking now" + non-blocking "likely next", D1); T4 test passes on the output.

Dossier wording required by the gate (2026-12-08):
- STK-EXCL-001 TRUE or PENDING → "Get ConEd's written confirmation that the FlexTech study is a separate project before
  filing the FlexTech application" (ConEd's clause says "applied for").
- Any LL97 number → "from LL84 as reported; confirm the building has no unmetered fuel-oil deliveries" (A-LL84-NA-ZERO).
- CE-ELIG-003 PENDING → "Send 12 months of ConEd bills to unlock the electric-measure estimate" (A-CE-PEAK-ACCOUNT).
- An action window PENDING (undated, deadline passed) → "Did you file before <deadline>? Enter the date; until then
  this counts $0 in the conservative stack" (D11). Never "the window is closed" without a dated filing.
- `intake` non-empty → show each finding above the stack; with MEASURE_COST_EXCEEDS_PROJECT_COST, do not present
  ConEd + NWS as bounded by project cost (D14); with COMPLETION_BEFORE_INSTALL, mark the 10-15 guarantee and the NWS
  ready-by verdicts as unstable until the dates are corrected.
- CE-ELIG-003 FALSE or PENDING → name ConEd's Small and Medium Business program as an alternative this tool does not
  model, so a $0 C&I electric line never reads as $0 utility eligibility. No SMB figures until its source is pinned.

## known limits (say these in any demo)

- LL97 numbers use LL84 as reported (NA fuels read as 0, see A-LL84-NA-ZERO) and ESPM per-use GFA; 2030 figures assume
  today's energy use persists. Penalties are upper bounds ("not more than").
- ConEd's 100 kW test is per account; public data can only hint (POL-PEAK-HINT). Electric measures stay PENDING
  without bills.
- PY2026 only. ConEd's PY2027 manual (reported due 2026-12-15) changes the completion deadline and account cap; v0.1
  stays a strict PY2026 engine test and v0.2 swaps the corpus (`../../BACKLOG.md`).
- Zones are hand-set or UNKNOWN (no centerline / network polygons in the corpus).
- ICAP is warnings only; renovation-area schedule (489-bbbbbb(3)(d)) not captured. The no-permit path (preliminary
  application within 30 days of work start, DOF letter) is a RISK edge only: the grammar has no deadline-offset edge.
- ConEd C&I counts in the conservative stack only once a completion is dated on or before 2026-10-15 (outcome
  deadline, D11); undated or later, it is $0 conservative (completion "may be reduced", unpublished amount,
  A-CE-AFTER-OCT15) and the full rate in upside. The NWS bonus likewise needs its ready-by date (2027-05-01) dated in
  time for the conservative stack. For an as-of-today run that is most of the gap.
