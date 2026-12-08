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

## D3 — FlexTech hospital tier: study-cost bracket or cost-share cap (review, 2026-12-08) — RESOLVED at the gate (research agent's pick)

- **Found by:** the reviewer reading the D1 snippet against PON 4192 p3 footnote 6, not by any test. Solver and oracle
  share the reading, so 47/47 agreement was structurally blind to it.
- **Encoded:** `min(study_cost, 250000) × 0.75 + max(0, study_cost − 250000) × 0.50` → $262,500 on a $400k study.
- **Alternative:** $250,000 is cost-share (parallel to "capped at $500,000") → $283,333.33 on $400k; and the footnote
  also covers "Hospitals located in a Disadvantaged Community", which the schema cannot express.
- **Stakes:** hospitals only; no golden vector has a hospital sector. Logged as A-FT-HOSP-TIER; not flipped.

**Resolution (gate, 2026-12-08: travis, "keep running with your picks"):** cost-share reading, with the DAC branch on the existing `nys_disadvantaged_community` zone leaf. An unknown
first-time or DAC answer gets 50%, not PENDING. Written as `min(0.75 c, 0.5 c + 0.25 x 250000 / 0.75)`: the first
transcription (`250000 + 0.5 (c - 250000/0.75)`) rounded twice and T7 caught the Decimal value one ulp off the exact
rational (B46: ...334 vs ...333). B46 moved to $283,333.33; B82-B84 added.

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

## D6 — LL97 coverage windows: rules start 2026-03-01, oracle 2024-01-01 / none (widened vectors, 2026-12-08) — RESOLVED at the gate (research agent's pick)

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

**Resolution (gate, 2026-12-08: travis, "keep running with your picks"):** the split. COV-001 starts 2024-01-01 (rules changed), COV-003 keeps 2026-03-01 (oracle gained the window).
LL97-PATH-001 keeps 2026-03-01: its `fires` is not read by the penalty rules, which read its pure outputs. Disputes
cleared on B56, B57, W02-W07.

## D7 — STK-TOT-001 starts 2026-01-01, zeroing the stack total for earlier as_of (widened vectors, 2026-12-08) — RESOLVED at the gate (research agent's pick)

- **Vectors:** B56, W01–W05 (as_of before 2026-01-01; W01 is 2023-12-31, where FlexTech has no start window). `totals.conservative` and `totals.upside`: golden 25000, solver 0.
- **Solver follows:** `stacking.yaml` STK-TOT-001 `effective_window: {start: 2026-01-01}` plus precondition
  `as_of >= date('2026-01-01')`; FALSE ⇒ no payout ⇒ total 0, while FT-PAY-001 itself is TRUE with $25,000.
- **Oracle follows:** the total is arithmetic over the programs that fire; each program's own window already gates it.
- **Research agent's pick:** the oracle. The window on an arithmetic rule encodes "program year 2026" in the wrong
  place: it reports $0 beside a TRUE $25,000 payout. Fix = drop STK-TOT-001's window and as_of precondition.

**Resolution (gate, 2026-12-08: travis, "keep running with your picks"):** done; STK-TOT-001 has no window and precondition `true`. Disputes cleared on B56, W01-W05.

## D8 — NWS bonus gated on the C&I rate guarantee (blind cross-family encoding, 2026-12-08) — RESOLVED at the gate (research agent's pick)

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

**Resolution (gate, 2026-12-08: travis, "keep running with your picks"):** blind's reading, taken from `build/variants/d8_blind/coned_ci.yaml` (already run through every theorem,
identical results). The oracle matches. O5 conservative $0 -> $52,000; B89 (completion 2026-11-15) pins it. Read with
D11: once outcome deadlines wait for their dates, the bonus also needs CE-NWS-004's install-ready leg evidenced.

## D9 — deadlines encoded as `as_of` windows (found in CE-NWS by the blind encoding, class confirmed by probes, 2026-12-08) — RESOLVED at the gate (research agent's pick)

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
- **Restated under the revised D11 pick (2026-12-08 evening):** the fix no longer spreads `coalesce(event, as_of)`.
  Each deadline becomes an event precondition on its own event: TRUE when the event is dated on time, FALSE when it
  is dated late or a known lower bound (for example install complete) is already past the deadline. With no date:
  action windows (apply / file by) are TRUE while `as_of <= deadline`, a planning assumption allowlisted in T5a;
  outcome deadlines (complete / ready / PO by) are PENDING. LL97 keys on report_year as before. D11 decides the
  no-date branch, so D11 first, then D9.

**Resolution (gate, 2026-12-08: travis, "keep running with your picks"):** the restated fix, landed with D11. Every `effective_window` end is gone (25 rules); `effective_window` now
means only the edition of the source that is law (rule_dsl §3a). Each deadline is a precondition on its own event, in
one of the two forms now written into rule_dsl §2: FT-WIN-001 (application by 2030-12-31), CE-WIN-001 (application
in 2026), CE-NWS-004 (application by 2026-12-31, ready by 2027-05-01), ICAP-WIN-001 (preliminary by 2029-03-01, permit by
2029-04-01; work that needs no permit cannot fail the permit leg, which the old encoding got wrong after April 2029).
LL97-LIM/EMI/PEN key on `public.ll84.report_year` (<= 2029 for the 2024-2029 rules, <= 2034 for 2030-2034). The four
probes are vectors B90-B93 and all behave: FlexTech TRUE $25,000; ICAP window and trap TRUE; Jamaica NWS TRUE $40,000;
LL84 2025 judged under 2024-2029 limits in 2030. B97 is the converse (a 2030 report is not judged under 2024-2029
limits). The oracle carried the same windows, so it changed in step; MUTATION.md predates this and still lists the
window-end mutants, which no longer exist.

## D2 — CE-NWS-001 cap goes negative when CE-PAY-001 exceeds total project cost (T8-1, 2026-12-08) — FIXED per gate decision 11

- **Found by:** T8-1 "CE-NWS-001 payout ≥ 0" (travis's blind invariant), run unclamped first as decision 11 asked.
  Counterexample (both modes): measure cost $2,000,000, total_project_cost $999,999, CE-PAY-001 $1,000,000 (account
  cap), NWS cap `total_project_cost − CE-PAY-001.payout` = −$1, so CE-NWS-001 TRUE with payout −$1.
- **Does it need an invalid total_project_cost?** Yes. Under "Σ known live measure cost ≤ total_project_cost" the
  invariant is PROVED (grid) in both modes; the first attempt at that assumption was vacuous on unknown gas-measure
  costs and had to be tightened to known costs only. T2-NWS (CE + NWS ≤ project cost) was PROVED unclamped: the `min`
  already enforces the sum; the defect is the sign of the bonus alone.
- **Fix:** cap is now `max(0, total_project_cost − CE-PAY-001.payout)` in `coned_ci.yaml` and the oracle; no golden
  vector moved; T8-1 NWS ≥ 0 PROVED (exact) in both modes after the clamp.

## D10 — a null item inside a list was read as a known value that matches nothing (T7 random states, 2026-12-08) — FIXED

- **Found by:** T7, 11 of 10,000 random states, all with a null *inside* a scalar list (`compliance_pathways: [null]`,
  `applied_or_received_same_project: [null]`). Schema-invalid input (items are non-null), produced by my generator.
- **Interpreter:** `dsl.In` skipped `None` items as non-matching, so `[null]` meant "no competing incentive" and
  CE-EXCL-002 went FALSE; `0 in [null]` made LL97 PATH/PEN rules FALSE. **Encoding:** UNKNOWN item, so PENDING.
- **Contract:** null is UNKNOWN (§3a). The interpreter was wrong; fixed in `dsl.py` (`it is None` → UNKNOWN). The
  deeper gap: the solver does not validate input against `building_state.json`, so schema-invalid states get answers.

## D11 — `coalesce(private.events.X, as_of)` defaults an unreported event to "today" (T5b, 2026-12-08) — RESOLVED at the gate (research agent's pick)

- **Found by:** T5b (edges/events are a one-way door: filling an event date may move a rule TRUE/PENDING→FALSE, never
  FALSE→TRUE). 18 counterexamples = 9 rules × 2 modes. One is by design (FT-TIME-001, a `known()` relevance gate,
  allowlisted). Eight are this:
- **Shape:** CE-WIN-001 `coalesce(coned_application_submitted, as_of) <= 2026-12-31`; as_of 2027-01-01 with no
  application date → FALSE ("too late to apply"); fill in an application date of 2026-12-31 → TRUE. Same in
  CE-TIME-001 (completion), CE-NWS-004 (application), and downstream in CE-PAYE/PAYG/PAY, STK-EXCL, STK-SEQ.
- **Contract:** rule_dsl §2 allows coalesce "only to fall back from one data source to another ... never to supply a
  literal default for an unknown fact". `as_of` is not a source for a filing date; it is a default meaning "not filed
  yet, so at the earliest today". The rules break their own contract, and T5b is how it surfaced.
- **Stakes:** an owner who filed on time but did not enter the date is told, confidently, that the window is closed.
  In CONSERVATIVE, PENDING and FALSE both count $0, so the totals do not move; the dossier sentence and the owner
  question do.
- **Interaction with D9:** my proposed D9 fix spreads `coalesce(event, as_of)` to FT, ICAP and NWS. D11 says that
  pattern is itself the problem, so D11 has to be decided first.
- **Research agent's pick (SUPERSEDED by the revised pick in the addendum below):** PENDING with an owner question. Encode the deadline as
  `coalesce(event <= deadline, if(as_of <= deadline, true, null))` (a fallback between two
  readings of the same fact, no literal default, no `known()`): still open today → TRUE; past the deadline
  with no date → PENDING ("did you file before 2026-12-31?"). Alternative: keep the closed-world reading ("an event
  with no date has not happened") but write it into events.yaml and §2, and restate T5b to exempt it.

**D11 addendum (blind Z3 diff + T5a, 2026-12-08 evening).**
- *The schema itself says the two meanings are one:* `building_state.json` events: "null = not yet / unknown". D11 is that
  conflation, and the rules picked "not yet".
- *The blind encoding wrote the same pattern* (`coalesce(event, as_of)` in CE-TIME-001, CE-NWS-004) without seeing mine.
  So the DSL contract and the schema teach it; it is not one author's slip.
- *But the blind encoding adds a lower bound I lack:* completion cannot precede installation, so
  `coalesce(completion_submitted, coalesce(equipment_install_complete, as_of))`. Witness: as_of 2026-01-01,
  install complete (scheduled) 2026-10-16, completion unknown → mine CE-TIME-001 TRUE (full 2026 rates in
  CONSERVATIVE), blind FALSE. Mine is wrong there: a known install date after the deadline already decides it.
- *T5a says my D11 pick is not monotone either:* "still open today → TRUE" flips to FALSE when a late date is filled
  (CE-WIN-001, CE-TIME-001, CE-NWS-004, ICAP-WIN-001: all 4 are T5a counterexamples, labelled D11).
- **Revised pick:** split the deadlines by who controls them. *Action windows* (apply by: CE-WIN-001, CE-NWS-004's
  application leg, ICAP-WIN-001's permit leg) stay TRUE while `as_of <= deadline`. That is a planning assumption
  ("you can still do this"). Allowlist it in T5a with that wording. *Outcome deadlines* (complete / ready by:
  CE-TIME-001, CE-NWS-004's install leg) are PENDING until the event or a known lower bound decides them, using the
  blind encoding's install-complete bound. **Dollar effect:** only for as_of before 2026-10-16. In CONSERVATIVE, the
  full-rate C&I payout then waits for a completion date. For live use (as_of today, 2026-12-08) the two readings
  agree, because the Oct 15 deadline has passed.

**Resolution (gate, 2026-12-08: travis, "keep running with your picks"):** the revised split, implemented as two DSL forms (rule_dsl §2):
- *Action windows* `coalesce(event <= D, if(as_of <= D, true, null))`: CE-WIN-001, CE-NWS-004's application leg,
  ICAP-WIN-001's two legs, FT-WIN-001. Undated: TRUE while open, PENDING after; never FALSE for want of a date. The one
  literal default outside upside assumptions, named in the contract as a planning assumption.
- *Outcome deadlines* `event <= D and not is_true(lower_bound > D)`: CE-TIME-001 (completion by 2026-10-15) and
  CE-NWS-004's install-ready leg (completion paperwork by 2027-05-01), lower bound `equipment_install_complete` (the
  blind encoding's catch). TRUE only when dated in time. Written with `and not is_true(...)` rather than `coalesce`, so
  filling in a date can only move it TRUE/PENDING -> FALSE or PENDING -> TRUE, never FALSE -> TRUE (T5b).
- *Added beyond the pick:* CE-NWS-004 gets the upside assumption `install_ready_not_known_late` (ready in time unless a
  date already says otherwise), parallel to CE-PAY-001's `completion_reduction_not_applied`. Without it O5's upside
  dropped the bonus ($112,100 -> $60,100) because the ready-by date is undated in both modes.
- *Dollar effect, as forecast:* CONSERVATIVE C&I waits for a dated completion before 2026-10-16 (B96: $0 conservative,
  $35,000 upside). O5 conservative is $0 again: D8 lets the bonus run on its own clock, but that clock's ready-by date
  is undated. B89 and B92 carry the dates and show D8's $40,000. The synthetic owner base now plans completion on
  2026-09-30, and O1-O3 carry dated install and completion, so the boundary vectors keep pinning C&I arithmetic.
- New vectors: B94 (install dated after 10-15 decides CE-TIME FALSE with no completion date), B95 (undated application
  after the program year: PENDING), B96, B98 (permit undated past the cutoff: PENDING), B99 (no permit needed).

## D12 — per-measure `replaces_operational_equipment` is never read (blind Z3 diff, 2026-12-08) — RESOLVED at the gate (research agent's pick)

- **Found by:** blind chain-dollar diff, CONSERVATIVE CE-PAY-001 mine > blind. In the witness, mine's CE-PAYE-001 pays
  $999,999.69 and blind's pays $0 for the same measures. Traced through both interpreters (Z3 and Python agree to
  the cent).
- **Source:** ConEd C&I manual p9: "All incentives provided are for replacement of existing fully operational systems
  unless the project is a gut renovation."
- **Mine:** a building-level gate only (CE-ELIG-006: `gut_renovation or existing_equipment_fully_operational`). The
  per-measure flag exists in the schema (`project.measures[].replaces_operational_equipment`), and my own
  CE-ELIG-006 note names it as the sequence-trap flag. **No rule, and not the oracle, reads it.** A project whose
  building is "fully operational" but where one measure replaces a dead chiller gets that measure paid.
- **Blind:** each payout sums only measures with
  `coalesce(m.replaces_operational_equipment, building.existing_equipment_fully_operational) == true or gut_renovation`.
  It applies this in CE-PAYE-001, CE-PAYG-001, CE-NWS-002 and CE-NWS-001.
- **Why the suite missed it:** no golden vector sets the per-measure flag to false while the building flag is true;
  the oracle shares the omission. This is the mutation lesson again: a shared wrong reading is invisible to
  vectors.
- **What `false` means is undefined.** The schema gives the flag no description. "Does not replace operational
  equipment" is also true of add-on measures that replace nothing (BAS, envelope, controls, anti-sweat controls).
  Read literally, p9 would then exclude listed measures, which cannot be the intent. So adopting the blind gate as
  written could zero legitimate add-ons. That makes this a reading question, not yet a defect.
- **Research agent's pick:** define the flag as "the equipment this measure replaces was fully operational";
  null / not applicable for add-ons, which fall back to the building flag. Then adopt the blind gate: `false`
  excludes the measure unless gut renovation. Write that into the schema, the rules and the oracle, and add two
  vectors (one measure on failed equipment with the building flag true; the same with gut renovation). **Moves
  conservative dollars, down**, for every measure with the flag false. On the adversarial witness that is $999,999.69
  vs $0. On a real lot it is that measure's whole incentive.

**Resolution (gate, 2026-12-08: travis, "keep running with your picks"):** adopted as picked: the definition is in `building_state.json`, the gate in CE-PAYE-001, CE-PAYG-001, CE-NWS-001
and CE-NWS-002 and in the oracle. Not adopted from the blind encoding: its `coalesce(scope_share, eligible_scope_share)`
and its per-measure NWS netting. Vectors B85 (failed-equipment measure excluded), B86 (gut renovation pays it), B87
(add-on with null flag falls back), B88 (failed-equipment kW do not count toward 15 kW).

## D13 — `applied_or_received_same_project` containing CONED_CI (blind Z3 diff, 2026-12-08) — RESOLVED at the gate (research agent's pick)

- **Found by:** blind diff, CE-EXCL-002. The blind encoding treats CONED_CI in the list as a disqualifying prior
  incentive. That zeroes every ConEd dollar, NWS included (chain witnesses, both modes). Mine ignores CONED_CI there.
- **Cause:** the schema field has no description, and its enum includes the program being evaluated. "Applied for
  CONED_CI for this project" is true of every applicant, or it means an earlier award for the same measures.
- **Research agent's pick:** keep mine. Write the description: "incentives other than the application being
  evaluated; CONED_CI only for an earlier, separate C&I award for these measures." Leave duplicate-award detection out
  of scope. The blind reading turns an honest checkbox into a $0 dossier, which is the worse error.

**Resolution (gate, 2026-12-08: travis, "keep running with your picks"):** mine kept; the description is in `building_state.json` and CE-EXCL-002's note. No outcome moves.

## D14 — CE + NWS can exceed total project cost when measure costs exceed it (T2-NWS / T8-1, blind diff, 2026-12-08) — RESOLVED at the gate (research agent's pick)

- **Found by:** T2-NWS and T8-1 clause 3 (travis's blind invariant "when CE-NWS-001 fires, CE-PAY-001 + CE-NWS-001 ≤
  total_project_cost"), first run after the D2 clamp. Also in the blind chain diff.
- **Witness:** measures summing to $4,000,009 and total_project_cost $999,999. CE-PAY-001 pays $1,000,000 (capped
  by 50% of *eligible measure cost* and $1M); the clamped NWS pays $0; the sum is $1,000,000 > $999,999.
- **Cause:** CE-PAY-001 is capped by measure costs, CE-NWS-001 by total project cost, and nothing ties the two inputs
  together. The invariant is false of the rules as written. It holds under the antecedent Σ measure cost ≤
  total project cost: PROVED (grid) under that antecedent, and checked off the grid at K=10 with continuous shares.
- **Options:** (a) the intake rejects or flags a total project cost below the measure costs (input validation; the
  invariant then carries the antecedent explicitly); (b) cap CE-PAY-001 at total project cost as well; (c) accept,
  documenting that the two cost fields are independent.
- **Research agent's pick:** (a). The witness is an inconsistent input, not a program reading, and (b) would invent a
  cap the manual does not state. **Does not move dollars on any consistent input.**

**Resolution (gate, 2026-12-08: travis, "keep running with your picks"):** (a), as a flag. `stackcheck/intake.py` reports `MEASURE_COST_EXCEEDS_PROJECT_COST` (severity error) in the
solver result's new `intake` list; it never changes an outcome, and the dossier must not present the ConEd + NWS sum as
bounded by project cost while it is raised. The theorems keep both rows: as written (counterexample, labelled D14) and
under the antecedent, which the intake now enforces. Every golden vector passes the check (tests/test_intake.py).

## after the gate — what re-verification found (2026-12-08)

All twelve picks are in the rules, the oracle and the vectors. What the re-run turned up, none of it a new dispute:

- **D11 × D14, closed the D14 way.** CE-TIME-001 and CE-NWS-004 can flip TRUE → FALSE when an install date after the
  deadline is added to a completion dated before it, a physically impossible pair. Following the D14 pick (flag, never
  change an outcome), intake now reports `COMPLETION_BEFORE_INSTALL`. The theorems still range over the pair, so T5a
  keeps the flip, labelled.
- **D12's null fallback is a non-monotone default.** A null per-measure flag reads as the building's answer, so
  answering the flag can move a measure in or out (T5a CE-NWS-002). That is the pick as written (null = "replaces
  nothing, use the building answer"), but it cannot tell "add-on" from "not answered". A three-way enum
  (`replaces | addon | failed`) would. **Adopted the same day, D15.**
- **T5b is clean** (36 PROVED, was 18 counterexamples); T5a's dollar-moving flips are exactly the gate readings
  (`T5A_GATE`, 14). THEOREMS.md, "reading the specification bucket".
- **Mutation r5 → B100-B115**: deadline-day event dates (the deadline literal sits in both legs of an action window,
  so as_of-only boundary vectors left the event leg untested), gas and NWS measures on failed equipment, LL84 report
  years 2029/2034/2035, and the NWS cap binding with no gas program. All agree with the oracle on the first run.

## D15 — three-way `replaces` and a strict floor (travis, 2026-12-08: "three way schema is probably optimal. strict floor is optimal")

**Three-way field.** `project.measures[].replaces_operational_equipment` (bool, null = fall back to the building) is
replaced by `replaces: operational | failed | nothing | null`:

- `operational`: eligible (the p9 case);
- `failed`: no C&I and no NWS unless gut renovation;
- `nothing`: an add-on (BAS, envelope, controls), which falls back to `building.existing_equipment_fully_operational`;
- `null`: **not answered**, so it is UNKNOWN. The measure's commodity sub-rule goes PENDING in planning and floor ($0).
  Upside assumes `operational` (`unanswered_measure_replaces_operational`, on CE-PAYE/PAYG-001 and CE-NWS-001/002).

This removes the D12 non-monotone default: answering the field can no longer move a measure from paid to unpaid in
planning. The CE-NWS-002 flip that T5a carried under `T5A_GATE` goes away. Vectors: B116 (unanswered beside a paid
measure), B117 (add-on on a non-operational building), and B87 renamed to `B87-addon-measure-replaces-nothing`.

**Strict floor.** This is a third whole-stack mode, FLOOR (rule_dsl §3a, §5b). Its claim is that no fact you can still
learn lowers it. That is the number a lender or a CFO can book. Three changes make the claim true:

1. *Undated filings count $0.* Each action-window deadline has a `floor_assumptions` entry that replaces it with the
   strict form (CE-WIN-001, CE-NWS-004, FT-WIN-001, ICAP-WIN-001).
2. *Readers of PENDING rules wait.* CE-NWS-001 needs CE-PAY-001 TRUE, not just possible. Its cap reads the C&I payout
   Kleene-style, so a PENDING gas sub-incentive that could still shrink the cap holds the bonus. B119, B120, B122.
3. *Open FATAL edges hold.* **Found by T9 on its first run, not by design.** Counterexamples, all of one shape:
   FT-PAY-001 counted with `flextech_study_work_start` unknown, then dated before the application, and the floor went
   $499,999 → $0. Likewise CE-PAY-001 with `coned_ntp_issued` / `coned_pre_inspection_complete` unknown, then dated
   after install ($1,000,000 → $0). The rules as written read an OPEN edge as "not yet violated". That is right for
   planning and wrong for a floor. Fix: in FLOOR, a TRUE rule with an OPEN FATAL edge is PENDING. Its unknown endpoint
   dates become its missing inputs, so the dossier asks for them. Implemented identically in the solver, the Z3
   encoder and the oracle. Vectors: B123 (NTP not recorded, floor $0 / planning $35k), B124 and B125 (FlexTech study
   start unknown vs recorded).

**Consequence worth knowing.** A project that has not yet started has a floor of $0 for ConEd and FlexTech, and it
rises step by step as the sequence gets recorded. That is the claim working, not a bug: before NTP is dated nothing
guarantees the ConEd money. The dossier's "what to find out next" table ranks those dates by the dollars they release.
The 21 floor twins (`F*`) now also record a full FATAL sequence, so the floor arithmetic stays pinned on each of them.

**Verification.**
- T2-floor<=conservative: PROVED.
- T9, per program line, under the intake antecedents: **PROVED for all three lines** (FT-PAY-001 exact; CE-PAY-001
  and CE-NWS-001 by lemma abstraction, because the exact two-copy query times out at 300 s). The total is their sum
  (T9-sum, PROVED). As written, without intake, the two CE lines have one labelled counterexample: a completion dated
  before its own install (COMPLETION_BEFORE_INSTALL). Details in THEOREMS.md.
- `stackcheck.t9fuzz`: 0 violations in 20,000 refinement pairs. Mutation-checked: with the edge hold disabled it finds
  83 violations in 3,000.
