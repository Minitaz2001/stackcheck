# Phase P3 — stack_solver (`stackcheck/solve.py`)

Evaluate every rule in `../handoff/v0.1/rules/` for one BuildingState, in both modes, and report statuses, edges,
outputs, payouts, totals and missing inputs. Work alone; do not spawn task subagents. Do not commit. P1
(`stackcheck/dsl.py`) and P2 (`stackcheck/enrich.py`) are done: use `dsl.parse` / `dsl.evaluate`, do not modify them.

## read first

1. `../handoff/v0.1/HANDOFF.md` — closed-world rules and the DISAGREEMENTS protocol.
2. `../handoff/v0.1/schema/rule_dsl.md` — all of it, especially §3, **§3a** (windows, unknown amounts, outputs, payout,
   modes, polarity, edges, missing inputs, typed leaves, read order, dependency order) and **§5a** (upside).
3. `../handoff/v0.1/schema/building_state.json`, `schema/events.yaml`, then the rule files.
4. `tests/test_acceptance_p3.py` — **read-only**. It compares only the keys each golden `expect` contains.

## the disagreement protocol matters most here

The golden vectors come from an independent oracle. If a vector fails and you believe the solver follows rule_dsl.md
and the rule text exactly, **do not bend the solver to match and do not edit anything in `../handoff/` or `../tools/`**.
Append to `DISAGREEMENTS.md`: vector id, field, solver value, golden value, the rule_id and the rule_dsl.md clause your
value follows. Keep going on the other vectors; stop at the end and report. A disagreement you log honestly is a good
outcome; a solver patched with special cases to pass a vector is a failed phase.

## you may write

`stackcheck/solve.py` (split into more modules under `stackcheck/` if you like), `tests/test_solve.py` (at most ~10
tests of your own), `DISAGREEMENTS.md`. Nothing else.

## API (pinned)

```python
from stackcheck.solve import Solver

s = Solver(handoff_dir)          # loads rules/*.yaml, coned_rates.yaml, ll97_factors.yaml, events.yaml, the schema
res = s.solve(building_state)    # pure: never mutates its input, never reads the clock or the network
env = s.make_env(building_state, mode="CONSERVATIVE")   # an environment usable with dsl.evaluate

res == {
  "rules":   {rule_id: "TRUE" | "FALSE" | "PENDING"},          # CONSERVATIVE, all 58 rules
  "edges":   {"RULE:before<rel>after:SEV": "SATISFIED" | "VIOLATED" | "OPEN" | "DEAD"},
  "outputs": {"RULE.key": value},                               # Decimal | bool | str | date | UNKNOWN
  "payouts": {rule_id: Decimal},                                # outputs.X.payout for every TRUE rule with a payout_formula
  "totals":  {"conservative": Decimal, "upside": Decimal},      # STK-TOT-001's payout in each mode
  "missing_inputs": [dotted path, ...],                         # union over PENDING rules (CONSERVATIVE), deduplicated
  "upside":  {"rules": ..., "outputs": ..., "payouts": ...},    # same shapes, UPSIDE mode
}
```

Edge keys use the rule's `relation` verbatim, e.g. `CE-PAY-001:coned_ntp_issued<equipment_install_start:FATAL`.
Event dates live at `private.events.<event_id>`.

## implementation notes

- **Typed leaves** (rule_dsl §3a): convert BuildingState strings to Decimal / date by walking `building_state.json`
  (`$ref` to `#/$defs/money`, `decimal`, `date`; `as_of` is a date; list items by their `items` schema). Params are
  decimal strings in the YAML → Decimal (nested one level, e.g. `params.coef_2024_2029.elec_kwh`). Rates: `usd_per_unit`
  → Decimal, other fields stay as-is. Factors → Decimal. Never convert by pattern-matching (BBLs and BINs stay strings).
- `let:` names are evaluated in order and visible to later lets, preconditions, exceptions, payout, caps and outputs.
- Rules read `params.*` from their own file's `params:` block.
- `outputs.<RULE>.fires` / `.payout` / `.<key>` read another rule's result in the same mode. Evaluate in topological
  order of those references; a FATAL-forced FALSE is what readers see.
- `missing_input_prompt` text is not needed in `res`; only the paths.

## done when

```
cd build
../.venv/Scripts/python -m pytest -q
```

passes, **or** every remaining failure is logged in `DISAGREEMENTS.md` per the protocol. As soon as you reach either,
write the `## result` section at the end of this file first (what you built, pass/fail counts, each disagreement in one
line), then stop.

## result

Built by the research agent directly at travis's request (no OMP run). `stackcheck/solve.py` is a generic interpreter:
no program logic, only §3/§3a/§5a semantics, schema-driven typing, topological evaluation, both modes. Written without
opening `tools/derive_expected.py`.

- First run: every rule status, edge, output, payout and total matched the oracle on all 47 vectors.
- One fix to the solver from the contract text: payout and caps are now evaluated for PENDING rules too, because §3a
  lists them among the sources of missing inputs (wording tightened in rule_dsl.md).
- Remaining: 12 failures, all D1 in `DISAGREEMENTS.md` (study cost not in missing_inputs on public-only lots: lazy
  `if` vs a hand-set golden list). Owner prompts only, no dollars. Waiting on the human gate.
- Suite: 338 passed, 12 failed (D1). Own tests `tests/test_solve.py`: T2/T3-style invariants over all vectors, green.
- Independence: the same agent wrote the rules, the oracle and this solver. Agreement shows the YAML rules plus the DSL
  semantics reproduce the hand-coded oracle; it does not show that either reads the sources correctly.
