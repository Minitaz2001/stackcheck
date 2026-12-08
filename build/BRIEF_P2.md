# Phase P2 — bbl_enrichment (`stackcheck/enrich.py`)

One module: turn a recorded fixture (raw PLUTO, LL84 and CBL rows for one tax lot) into `building_state.public`.
Work alone; do not spawn task subagents. Do not commit. P1 (`stackcheck/dsl.py`) is done: do not modify it.

## read first

1. `../handoff/v0.1/HANDOFF.md` — closed-world rules.
2. `../handoff/v0.1/schema/building_state.json` — the `public` object you must produce (every leaf may be null).
3. `../handoff/v0.1/rules/policy.yaml` — POL-LL84-ROW, POL-LL84-FUEL, POL-CBL-ABSENT, POL-LL84-GFA, POL-ZONES. These
   are the spec for every judgement call.
4. One fixture, e.g. `../handoff/v0.1/test_vectors/fixtures/1012750050.json`, and its vector `R-1012750050` in
   `../handoff/v0.1/test_vectors/golden_bbls.json` (`building_state.public` is the exact expected output).
5. `tests/test_acceptance_p2.py` — **read-only** acceptance tests. Disagreements go to `DISAGREEMENTS.md`; then stop.

`../tools/build_vectors.py` contains the reference implementation (`enrich_public`, `ll84_select`, `ll84_one`, `num`,
`money`, `intval`). You may read it as a second spec. You may **not** import it, or anything else under `../tools/`.

## you may write

`stackcheck/enrich.py`, `tests/test_enrich.py` (at most ~10 tests of your own), `DISAGREEMENTS.md`. Nothing else.

## API (pinned)

```python
from stackcheck.enrich import enrich, load_fixture

load_fixture(path) -> dict                         # json.load with utf-8
enrich(fixture: dict, zones: dict, fixture_rel: str) -> dict   # building_state.public
```

- `zones` is passed in and copied through unchanged (POL-ZONES: zones are hand-set, never derived here).
- `fixture_rel` is written into every `provenance.fixture`; `provenance.retrieved_at` is the fixture's `captured_at`.
- Output is JSON-shaped exactly like the schema: decimals and money as **strings** (normalised, no exponent, `"0"` for
  zero), integers as ints, booleans, lists, null for unknown. Typed conversion to Decimal happens later (P3), not here.
- No network, no clock, standard library only.

## done when

```
cd build
../.venv/Scripts/python -m pytest -q
```

passes (all phases' tests). **As soon as it passes, write the `## result` section at the end of this file first**
(5 lines: what you built, test counts, anything unsure), then stop. Do not keep polishing tests.

## result

Built by the research agent directly (travis stopped the OMP run, which had written nothing). `stackcheck/enrich.py`
is the reference enrichment from `tools/build_vectors.py` restated as a package module with each policy named; the
same author wrote both, so the acceptance pass (24/24, all 17 fixture vectors exact) proves the port, not independence.
Enrichment is data handling, not law, so that is acceptable; the independence that matters is solver vs oracle (P3).
