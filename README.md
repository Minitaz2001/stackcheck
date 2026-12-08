# stackcheck

Formal verification of the NYC building-incentive stack for a real lot: which money is available (ConEd C&I,
NYSERDA FlexTech), what LL97 exposure sits beside it, which irreversible step (DOB permit, ConEd NTP, FlexTech
application) would forfeit something, and which ICAP traps apply. Every verdict traces to a cited sentence in a
hash-pinned source.

```
handoff/v0.1/      Stage 1 (research) output: the citation-pinned IR — start at handoff/v0.1/HANDOFF.md
tools/             fetch/parse/fixture/vector builders + the independent oracle (derive_expected.py)
build/             Stage 2 (Building Agent) — not started; created at the human gate
```

Status (2026-12-08): Stage 1 complete, all gates pass, **waiting at the human gate** for ambiguity triage
(`handoff/v0.1/ambiguity_log.md`).

```
cd handoff/v0.1 && ../../.venv/Scripts/python gates.py      # G0-G8
.venv/Scripts/python tools/build_vectors.py                  # regenerate golden vectors from fixtures + oracle
```
