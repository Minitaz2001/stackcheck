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

**Next:** the Z3 rule-by-rule diff with upstream outputs as free shared variables (P4) can only find more of the
first two classes; the representation classes need a normalisation (absent ≡ $0) before diffing.
