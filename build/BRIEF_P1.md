# Phase P1 — DSL core (`stackcheck/dsl.py`)

You are building one module: a parser and three-valued (Kleene) evaluator for the rule DSL. Work alone; do not
spawn task subagents. Do not commit.

## read first

1. `../handoff/v0.1/HANDOFF.md` — the closed-world rules (read-only directories, DISAGREEMENTS protocol).
2. `../handoff/v0.1/schema/rule_dsl.md` — §1 values, §2 grammar, §3 Kleene semantics, and the "Typed leaves" and
   "Read order" bullets in §3a. This is the contract. Implement exactly it.
3. `tests/test_acceptance_p1.py` — the acceptance tests. **Read-only.** If one looks wrong, do not edit it: append the
   case and your reasoning to `DISAGREEMENTS.md` (in this folder) and stop.

## you may write

`stackcheck/dsl.py`, `stackcheck/__init__.py`, `tests/test_dsl.py` (your own extra tests), `DISAGREEMENTS.md`.
Nothing else. Never touch `../handoff/`, `../tools/`, `tests/test_acceptance_p1.py`, `pyproject.toml`.

## constraints

- No `eval`, `exec`, `compile` or `ast` of the expression text: write a tokenizer and recursive-descent parser for
  the §2 grammar. Anything outside it raises `DSLSyntaxError`.
- Do not import `dsl_lint`, `gates`, anything under `../tools/`, or any network library.
- Standard library only (plus `pyyaml` in tests). Numbers are `decimal.Decimal`, never float. Evaluate arithmetic
  inside `decimal.localcontext(decimal.Context())` (precision 28, ROUND_HALF_EVEN).

## API (pinned — tests import exactly these names)

```python
from stackcheck.dsl import parse, evaluate, UNKNOWN, DSLSyntaxError, DSLTypeError, MapEnv

UNKNOWN                 # singleton; repr "UNKNOWN"; bool(UNKNOWN) raises TypeError
parse(text) -> node     # raises DSLSyntaxError outside the §2 grammar
evaluate(node, env)     # -> Decimal | bool | str | datetime.date | list | dict | UNKNOWN
DSLTypeError            # raised for type misuse, e.g. a non-bool operand of and/or/not/if condition

class MapEnv:           # reference environment; P3 will provide its own with the same three methods
    def __init__(self, root: dict, rates: dict | None = None, factors: dict | None = None): ...
    unknown_reads: list[str]          # dotted paths of UNKNOWN leaves actually reached, in read order
    def lookup(self, path: tuple[str, ...]):   # walk nested dicts; missing key or None -> UNKNOWN
    def rate(self, rate_id: str):              # rates[rate_id] (a dict of typed fields) or UNKNOWN
    def factor(self, period: str, espm_type: str):  # factors[period][espm_type] or UNKNOWN
```

- The evaluator resolves a path by first checking `sum_over` loop variables (innermost first), then calling
  `env.lookup(path)`. Every time a path read yields UNKNOWN, append the dotted path to `env.unknown_reads`
  (for a loop variable `m.cost_usd`, record `m.cost_usd`). Values from the env are already typed; never convert strings.
- `outputs.<RULE-ID>.<key>`: only the segment right after `outputs` may contain hyphens
  (`[A-Z][A-Z0-9]*(-[A-Z0-9]+)+`). `outputs.CE-PAY-001.payout - 1` is a subtraction.
- `rate(expr).field` returns that field of the record; UNKNOWN if the record or field is missing.
- `and`/`or`: left to right, stop once decided. `if`: only the selected branch is evaluated. `coalesce(a, b)`:
  `b` is evaluated only if `a` is UNKNOWN.
- Comparisons and arithmetic with any UNKNOWN operand → UNKNOWN (so `null == null` is UNKNOWN). Division by zero →
  UNKNOWN. `min`/`max` with any UNKNOWN argument → UNKNOWN.
- `x in []` → false; `x in UNKNOWN` → UNKNOWN; `UNKNOWN in [..]` → UNKNOWN. `not in` is not in the grammar.
- `days_between(a, b)` → Decimal days b − a; `add_days(d, n)` → date.

## done when

```
cd build
../.venv/Scripts/python -m pytest -q
```

passes with every test in `tests/test_acceptance_p1.py` green (your own tests too). Then write a 5-line summary
at the end of this file under `## result`: what you built, test counts, anything you were unsure of.

## result

(Written by the research agent at review: OMP ran out its 60-minute cap before writing this section.)

- `stackcheck/dsl.py` (826 lines): tokenizer + recursive-descent parser for §2, Kleene evaluator, `MapEnv`. No eval/ast,
  Decimal only, explicit default decimal context.
- Acceptance 227/227, held-out 14/14 (never shown to OMP; now added as tests/test_heldout_p1.py), OMP's own `tests/test_dsl.py` 28/28.
- OMP's `test_dsl.py` was left mid-edit by the timeout: two syntax-breaking stray lines, lines shuffled between tests,
  and nine expectations that contradicted the contract or each other. The reviewer corrected the tests; `dsl.py` needed
  no change (each disputed case was checked against rule_dsl.md directly).
- Choices the contract leaves open, recorded for P3: `min`/`max` need ≥2 arguments; `x in null` is a parse error;
  `2 in [null, 1]` is UNKNOWN; `==` across kinds raises DSLTypeError; `known(x)` records an UNKNOWN read.
