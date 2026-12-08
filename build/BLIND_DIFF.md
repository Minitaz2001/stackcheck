# Blind ConEd re-encoding: behavioural diff (travis Q9)

**Setup.** Gemini (`gemini-4-neon-xhigh` via the Antigravity CLI, sandboxed, run from a scratch bundle) re-encoded
the 18 ConEd rules from the raw manual / fact sheet / application text, `rule_dsl.md` with the §5a NWS example
redacted, the schemas, rates and rule skeletons (id, program, kind, citations, required output keys; no titles, no
expressions), plus the 8 human rulings. Prompt and bundle script: `blind/`. Output: `blind/coned_ci.gemini.yaml`,
its notes `blind/NOTES.gemini.md`. **Validation:** G1 schema, G2 citations (every quote verbatim in the source text),
G3, G4, G6, G8 DSL parse/path: zero errors, first try. G5 only flags missing ambiguity refs (it never saw the log).

**Leaks (what was not blind).** The citations point at the clauses; rule_dsl §4 maps "over 100 kW" to `> 100`; the
rulings encode 8 of my decisions; rule ids and kinds fix the decomposition. So this tests the reading of each clause
under my decomposition, not the decomposition.

**Diff** (mine vs blind, both modes, all 116 vectors, ConEd rules, payouts and totals; 2026-12-08):

| family | rules | vectors | dollars | class |
|---|---|---|---|---|
| NWS after Oct 15 fires on its own clock | CE-NWS-001, totals | O5, W08 (+probe) | conservative $0 vs $52,000 / $40,000 | **D8, reading** |
| NWS windows end by as_of | CE-NWS-001/002/003 | W09–W19, B19, B28, B29, B35 (+probe) | upside −$40,000 on the probe | **D9, defect in mine and oracle** |
| fires-at-$0 vs does-not-fire | CE-PAYG-001, CE-PAY-001, CE-NWS-001 | 25 + B05, B40, B10 | none (0 vs absent) | representation |
| gate placement | CE-ELIG-001/003/004 | B23, B62, B79 | none (payouts agree) | modularity |
| mixed-use share rule polarity | CE-ELIG-002 | 110 | none | decomposition (skeleton had no title) |
| unknown peak: info rule | CE-INFO-001 | 13 | none | blind used `known()` gate → FALSE where mine PENDING; mine is the §3a reading |
| payout scale | CE-PAYG-001 | O1, O4 | `60000` vs `60000.00` | none |

**Readings in the notes worth a second look, not yet behaviourally visible:** CE-INFO-001 read as `(100, 300]`;
no PIOL-before-pre-inspection edge (blind says manual p6 and application p1 give opposite orders); air compressors
grouped under the custom 15 kW threshold (schema cannot tell 1:1 from multi-compressor).

## Z3 diff (P4, 2026-12-08): `python -m stackcheck.blind_diff` → `BLIND_Z3.json`

Two encoders share leaf names and one string-code table. Every query runs under the domain valid_state of both.

**Chain diff** (the one that counts): dollars of CE-PAY-001, CE-NWS-001 and the stack total as functions of the state
alone, asked in both directions (mine > blind, mine < blind), both modes. All 12 queries are SAT, so on the full
state space the two encodings disagree in dollars both ways. Each witness was turned back into a BuildingState and
run through both Python interpreters (`trace` in blind_diff.py). The interpreters reproduce the Z3 dollars, and
the trace names the first rule that diverges. The 12 witnesses fall into five families, three of them new:

| family | first divergence | direction | class |
|---|---|---|---|
| **per-measure "replaces operational equipment" gate** | CE-PAYE/PAYG/NWS-002 | mine pays more | **D12: reading question** (manual p9; schema has the flag, nothing reads it; what `false` means is undefined) |
| **CONED_CI in prior-incentive list** | CE-EXCL-002 | blind $0 everything | **D13: schema question** (field undescribed, enum contains the program itself) |
| **install-complete as lower bound on completion** | CE-TIME-001, CE-NWS-004 | mine pays more (back-dated as_of) | **D11 addendum**: blind's bound is right; both share `coalesce(event, as_of)` |
| measure scope_share unknown → building share | CE-PAYE/PAYG, CE-NWS-002 (+CE-ELIG-002 polarity) | blind decides where mine is PENDING | reading; mine kept (§2: a building share is not a source for a measure share) |
| NWS cap basis | CE-NWS-001 | either | reading: mine caps at total_project_cost − C&I payout. Blind caps per measure at cost − allocated C&I payout, and overall at eligible cost − full-2026 payout. Blind is tighter when the project has non-eligible cost |

Also visible, already known: air compressor (`prescriptive_or_custom`) counted toward the 15 kW custom minimum by
the blind encoding (its notes flagged this; behaviour now confirmed); D8; D9.

**D14, exposed here and by T2-NWS / T8-1:** several witnesses have total_project_cost below the sum of the measures'
costs. Nothing in the solver forbids that input, and on it CE + NWS can exceed total project cost. It is logged as
D14 and carried as a named antecedent on the two theorems that need it, not folded into valid_state. (A run with it
folded in is how I first wrote this up. That turned "false as written" into a bare PROVED, which is the silent
weakening BRIEF_P4 forbids, so I reverted it.) Without the antecedent the chain diff shows the NWS-cap family and
D8 above.

**Local diff** (per rule, upstream outputs free and shared): attribution only. The free upstream inputs are Kleene-
consistent and non-negative but not jointly feasible: CE-PAY-001 can see CE-PAYE-001 TRUE while CE-WIN-001 is FALSE.
So local disagreements over-approximate. They confirm the gate-placement families in the table above (blind folds
CE-EXCL-001 into CE-ELIG-001 and reads CE-ELIG-001 from CE-ELIG-003/004/INFO). Per rule they also enumerate every
distinct (mine, blind) Kleene outcome pattern, up to 8. Equal under local diff: CE-WIN-001, CE-EXCL-001,
CE-ELIG-005, CE-ELIG-006.

**Independence check on the blind run.** It saw my decomposition (rule ids, kinds, citations), not my
expressions. It reproduced my D9/D11 deadline pattern on its own, so that pattern comes from the DSL contract and
the schema's "null = not yet / unknown", not from copying. Its disagreements are concentrated in the clauses where
my rules are silent (D12) or the schema is (D13). That is the profile you would expect from an independent reading
that inherits shared priors, not from a second copy of mine.

**Superseded note (pre-Z3):** the Z3 rule-by-rule diff with upstream outputs as free shared variables (P4) can only find more of the
first two classes; the representation classes need a normalisation (absent ≡ $0) before diffing.
