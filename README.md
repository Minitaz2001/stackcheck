# stackcheck

Formal verification of the NYC building-incentive stack for a real lot: which money is available (ConEd C&I,
NYSERDA FlexTech), what LL97 exposure sits beside it, which irreversible step (DOB permit, ConEd NTP, FlexTech
application) would forfeit something, and which ICAP traps apply. Every verdict traces to a cited sentence in a
hash-pinned source.

```
handoff/v0.1/      Stage 1 (research) output: the citation-pinned IR — start at handoff/v0.1/HANDOFF.md
tools/             fetch/parse/fixture/vector builders + the independent oracle (derive_expected.py)
build/             Stage 2 (Building Agent): one phase per OMP run, brief + acceptance tests committed first
```

Status (2026-12-08): Stage 1 gated and triaged; Stage 2 P1 (DSL core) built by OMP and reviewed, 269 tests pass. Next: P2 enrichment.
(`handoff/v0.1/ambiguity_log.md`).

```
cd handoff/v0.1 && ../../.venv/Scripts/python gates.py      # G0-G8
.venv/Scripts/python tools/build_vectors.py                  # regenerate golden vectors from fixtures + oracle
```
