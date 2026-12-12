# Rule DSL v0.1 — the contract between rules/*.yaml and the solver

The Building Agent implements exactly this. Anything a rule needs that this grammar cannot express is
a defect in the handoff, not something to improvise: stop and report it.

## 1. Values

| kind | literal form | notes |
|---|---|---|
| decimal | `25000`, `0.5`, `268` | exact `decimal.Decimal`, never float. Money is decimal USD. Round half-up to cents **only** when rendering. |
| bool | `true`, `false` | |
| UNKNOWN | `null` / a missing or null BuildingState leaf | three-valued; see §3 |
| string | `'commercial'` | single quotes |
| date | `date('2026-10-15')` | ISO; `as_of` is the BuildingState field, never the clock |
| list | `['MN','BK']` | for `in` only; a list-valued BuildingState path also works (`0 in public.cbl.compliance_pathways`). `x in UNKNOWN` → UNKNOWN |

## 2. Grammar (Python-expression subset; anything else is a parse error)

```
expr    := or
or      := and ('or' and)*
and     := not ('and' not)*
not     := 'not' not | cmp
cmp     := sum (('<'|'<='|'>'|'>='|'=='|'!=') sum)? | sum 'in' (list | path)   # path must be list-valued
sum     := term (('+'|'-') term)*
term    := unary (('*'|'/') unary)*
unary   := '-' unary | atom
atom    := literal | path | call | '(' expr ')'
path    := ident ('.' ident)*          # rooted at BuildingState: public.*, private.*, as_of, or a
                                        # name bound in the rule's `let:` block, or `params.<name>`
call    := 'min(' args ')' | 'max(' args ')' | 'known(' path ')' | 'coalesce(' expr ',' expr ')'
         | 'if(' expr ',' expr ',' expr ')' | 'is_true(' expr ')' | 'is_false(' expr ')'
         | 'days_between(' expr ',' expr ')' | 'add_days(' expr ',' expr ')' | 'date(' string ')'
         | 'sum_over(' path ',' ident ',' expr ')' | 'factor(' string ',' expr ')'
         | 'rate(' expr ')' ('.' ident)?          # field of a coned_rates.yaml record
# params paths may nest one level: params.coef_2024_2029.elec_kwh
# string literals are allowed as values (e.g. an output that names a program); compare only with == / != / in
```

* `known(p)` → true iff p is not UNKNOWN (always two-valued). Use it, never `== null`: any comparison with UNKNOWN is UNKNOWN.
* `if(c, a, b)` → a if c is TRUE, b if c is FALSE, UNKNOWN if c is UNKNOWN. **Lazy**: the branch not selected is not
  evaluated, so an UNKNOWN in it does not leak (this is what lets `sum_over` skip measures of another commodity).
* `is_true(x)` / `is_false(x)` → two-valued: TRUE iff x evaluates to TRUE (resp. FALSE); otherwise FALSE. Use these to
  turn a three-valued outcome into a guard, e.g. `not is_false(outputs.X.fires)` = "possibly fires".
* **Do not use `known()` as an eligibility test.** It is two-valued, so a missing input makes the rule FALSE (and kills
  its edges) instead of PENDING. Use it only for relevance gates ("show this note once capex is known") and to compare
  two sources only when both exist (LL97-COV-003).
* `coalesce(a,b)` → a unless UNKNOWN, else b. Allowed only to fall back from one **data source** to another
  (e.g. `coalesce(public.cbl.dof_gsf, public.pluto.gsf_total)`), never to supply a literal default for an
  unknown fact. Literal defaults exist only in `upside_assumptions` / `floor_assumptions`, and in the one deadline form
  below.
* **Deadlines (gates D9/D11, 2026-12-08).** A deadline is a precondition on the event it is about, never an
  `effective_window` end and never `coalesce(event, as_of)` (which reads an unreported event as "not yet, today").
  Two forms, chosen by who controls the event:
  * *action window* (apply / file by D): `coalesce(private.events.E <= date(D), if(as_of <= date(D), true, null))`.
    Dated → judged on its date whenever the run is. Undated → TRUE while `as_of <= D` (a planning assumption: you can
    still do it), UNKNOWN after D (did you, in time?). Never FALSE for want of a date. This is the only literal default
    outside `upside_assumptions`; T5a lists it as a planning assumption.
  * *outcome deadline* (complete / ready by D): `private.events.E <= date(D) and not is_true(private.events.L > date(D))`,
    where L is a known lower bound on E (installation complete before completion paperwork). TRUE only when E is dated
    in time; FALSE when E is dated late or L already is; otherwise UNKNOWN, whatever `as_of` is.
  LL97 compliance periods key on `public.ll84.report_year`, not on `as_of`.
* `sum_over(list_path, var, expr)` → Σ expr for each element bound to `var`; UNKNOWN if any term is UNKNOWN; 0 for an
  empty list; UNKNOWN if the list itself is UNKNOWN. `x in []` is FALSE.
* `factor('2030_2034', espm_type)` → decimal from rules/ll97_factors.yaml; UNKNOWN if the type is not in the table.
* `rate(rate_id)` → record from rules/coned_rates.yaml. Fields named `usd_*` or `points_*` are numbers (v0.3: `usd_mr`, `usd_aff`, `points_ameep`,
  `points_ameepe`, `points_hte_only` join v0.1's `usd_per_unit`); every other field is a string.
* `days_between(a, b)` → b − a in days (UNKNOWN if either is UNKNOWN). `add_days(d, n)` → date.
* `outputs.<rule_id>.<key>` → a named output of another rule; `outputs.<rule_id>.fires` → that rule's
  three-valued outcome; `outputs.<rule_id>.payout` → its capped payout. Path segments may contain hyphens
  only in this position. Rules are evaluated in dependency order; a cycle is a handoff defect.

## 3. Three-valued (Kleene) semantics — mandatory

* Any arithmetic or comparison with an UNKNOWN operand → UNKNOWN.
* `false and X` → false; `true or X` → true; otherwise UNKNOWN propagates. `not UNKNOWN` → UNKNOWN.
* A rule's **preconditions** are AND-ed. Outcome:
  * TRUE → rule fires (eligible / applies / trap armed)
  * FALSE → rule does not fire
  * UNKNOWN → rule is `PENDING`; the solver must emit the UNKNOWN leaf paths as `missing_critical_inputs`
    (with the rule's `missing_input_prompt`). A PENDING eligibility rule contributes **0** to the conservative
    stack and its formula value to the upside stack only if every UNKNOWN leaf is covered by an `upside_assumption`.
* `exceptions` are evaluated with the same logic; an exception that is TRUE disqualifies; UNKNOWN makes the rule PENDING.
* The Python evaluator and the Z3 encoding MUST agree on every input (property test, see HANDOFF.md T7). In Z3,
  encode each leaf as (value, is_known) and each boolean as a pair of Bools (is_true, is_false).

## 3a. Rule evaluation, outputs, payouts and edges — mandatory

* **effective_window** is when the rule's *text* is in force: the edition of the source that is law. It carries no
  deadline (gates D9/D11: deadlines are event preconditions, §2), so in v0.1 every `end` is null. `as_of` outside [start, end] (null = open) → the rule is FALSE with reason
  `WINDOW_CLOSED`, and the dossier says so. LL97 2030-34 rules are in force now and project forward.
* **Unknown amounts.** A rule whose preconditions and exceptions resolve to fire, but whose `payout_formula` or any cap
  evaluates UNKNOWN, is PENDING (its missing inputs are the UNKNOWN leaves of those expressions). TRUE always carries a
  known payout.
* **Outputs are pure.** Every `outputs:` expression is evaluated whether or not the rule fires (with `let:` bindings in
  scope). Readers that only want an output when the rule fires must guard it with `is_true(outputs.X.fires)`.
* **payout.** `outputs.X.payout` = min(payout_formula, every cap) when X is TRUE; `0` when X is FALSE; UNKNOWN when X is
  PENDING. Stack totals (STK-TOT-001) only add payouts behind `is_true(...)` guards, so PENDING contributes $0.
* **Modes (2026-12-08: three).** Every rule is evaluated three times, each a whole-stack pass:
  * FLOOR (strict, §5b): every `floor_assumptions` replacement applied, and a rule with an OPEN FATAL edge cannot be
    TRUE (it is PENDING). Claim, proved as T9: no fact still to be learned lowers the floor.
  * CONSERVATIVE (as written; the dossier calls it *planning*).
  * UPSIDE (every `upside_assumptions` replacement applied, §5a).
  All three are reported; nothing else differs between them. floor <= planning <= upside at every state (T2).
* **fires polarity.** TRUE always means "the thing the title says is the case": eligibility/window/coverage = satisfied;
  payout = money is due; penalty = exposure exists; **exclusion = the exclusion applies (disqualifies)**; trap = the
  warning applies; info = the note is relevant; cap = the cap is relevant. Payout rules list disqualifying exclusions as
  `exceptions: ["outputs.<EXCL>.fires == true"]`.
* **Edge activation.** A rule's `chronological_prerequisites` are **live** when the rule is TRUE or PENDING, and dead
  when it is FALSE. For a live edge:
  * both dates known and the relation holds → `SATISFIED`;
  * both dates known and the relation fails → `VIOLATED`. FATAL: the owning rule's outcome is forced to FALSE with
    reason `EDGE_VIOLATED:<before>-><after>` (payout 0; for a trap rule, the trap is reported as `SPRUNG`). RISK: the
    outcome is unchanged and the violation is reported;
  * either date unknown → `OPEN`. Open FATAL edges are the points of no return the dossier puts on the timeline. In
    FLOOR mode an OPEN FATAL edge holds a TRUE rule at PENDING (its unknown endpoint dates are its missing inputs),
    because a date still to be learned could violate it.
  Edges with the same (before, after) pair but different severities (ICAP-SEQ-001) are evaluated independently.
* **missing_critical_inputs** of a PENDING rule = every UNKNOWN BuildingState leaf read while evaluating its
  preconditions, exceptions, `let`, payout_formula and caps (payout and caps are evaluated whenever the rule is
  not FALSE, so a PENDING rule's amount inputs are asked for too; respecting lazy `if`), plus, transitively, the missing
  inputs of every PENDING rule it references through `outputs.<rule>`. Each is reported once with the rule's
  `missing_input_prompt`. Reads made while evaluating `outputs:` are not missing inputs. A leaf read through a
  `sum_over` variable is named by its element: `private.project.measures[0].cost_usd`.
* **Arithmetic.** `decimal` context = Python's default (precision 28, ROUND_HALF_EVEN), set explicitly; never round
  before rendering. Division by zero → UNKNOWN (so `coalesce` falls back to the next source).
* **mutual_exclusions** is documentation of which claims conflict; it has no evaluation semantics of its own.
  Enforcement lives only in `exceptions`; STK-TOT-001 sums ConEd and FlexTech in both modes (gate decision 2026-12-08).
* **Typed leaves.** The evaluator works on typed values only (Decimal, bool, str, date, list, UNKNOWN). BuildingState
  and params carry decimals and dates as JSON strings; converting them is the resolver's job, driven by
  `building_state.json` (leaves that `$ref` `#/$defs/money`, `decimal` or `date`; `as_of` is a date) and, for `params`, by
  their being decimal strings in the YAML, never by pattern-matching strings (BBLs and BINs are digit strings, not numbers). Numeric literals in expressions parse straight to Decimal.
* **Read order.** `and` / `or` evaluate left to right and stop once the result is decided (`false and X` and
  `true or X` never read X); `if` reads only the selected branch. An UNKNOWN leaf counts as "read" for
  missing_critical_inputs only if evaluation actually reached it.
* **Dependency order.** Rules are evaluated in topological order of their `outputs.<rule>` references; a FATAL-forced
  FALSE propagates to readers. A reference cycle is a handoff defect (gate G6/G8).

## 4. Thresholds are written exactly as the source words them

Each threshold rule carries `operator_text` (verbatim) and the operator it maps to:
"exceeds 25,000" → `> 25000`; "over 100 kW" → `> 100`; "twenty percent or more" → `>= 0.20`;
"15 kW or greater" → `>= 15`; "on or before the date of issuance" → `<=` on dates; "no later than" → `<=`;
where two sources word one threshold differently, the rule encodes the statute/manual operator on the FATAL edge and
the other source's operator on a RISK edge (or a `conflicts:` entry), and logs the difference;
"after" → `>`; "prior to" → `<`. The equality point is always a test vector.

## 5. Rule object (validated by schema/rule.schema.json)

```yaml
- rule_id: CE-ELIG-004                # PROGRAM-KIND-NNN, unique
  program: CONED_CI                   # LL97 | FLEXTECH | CONED_CI | ICAP | STACK
  kind: eligibility                   # eligibility | exclusion | payout | cap | sequence | penalty | coverage | window | info | trap (warning only; never contributes $)
  title: short human title
  effective_window: {start: 2026-01-01, end: null}    # dates the rule text is in force for applications/filings
  preconditions: ["..."]              # DSL strings, AND-ed
  exceptions: ["..."]                 # DSL strings; TRUE disqualifies
  let: {name: "DSL expr"}             # optional named sub-expressions (evaluated in order)
  payout_formula: "DSL expr" | null   # USD; for payout/penalty kinds
  caps: [{expr: "DSL", basis: "text", citation_ref: 0}]   # each cap is min()-ed into the payout
  mutual_exclusions: [rule_id | program]                  # cannot both be claimed in one stack
  chronological_prerequisites:        # DAG edges; ONLY edges a source states
    - {before: event_id, after: event_id, relation: "<" | "<=", severity: FATAL | RISK, effect: "text"}
  operator_text: "verbatim threshold wording"             # required when a threshold appears
  citation:                           # >=1; every entry verified by gates.py
    - {doc_id: ..., page: 9, section: "1.5 Project Eligibility", quote: "verbatim text on that page"}
  conflicts:                          # optional: a second source that says something different
    - {doc_id: ..., page: 1, section: ..., quote: ..., resolution: "stricter reading applied; see A-ICAP-RES"}
  determinism_flag: DETERMINISTIC | HUMAN_REVIEW_REQUIRED
  ambiguity_refs: [A-...]             # ids in ambiguity_log.md (required when HUMAN_REVIEW_REQUIRED)
  missing_input_prompt: "what to ask the owner for"
  outputs: {key: "DSL expr"}          # named values the dossier may render
```

`page` is the 1-based PDF page index (= `sources/text/<doc_id>/pNNNN.txt`), **not** the printed page label.
HTML/JSON/manual-text sources have a single page 1.

## 5a. Upside assumptions

```yaml
upside_assumptions:
  <name>: {replace: "<params.x | let-name | BuildingState leaf | outputs.<rule>.fires>", with: "<DSL expr or literal>", basis: "text"}
```

The CONSERVATIVE stack evaluates rules as written. The UPSIDE stack re-evaluates with every `replace` substituted by
its `with`; that substitution is the whole of UPSIDE mode (no other check runs). Each upside dollar in the dossier lists
the assumption names it depends on. No other literal defaults exist.

UPSIDE is a whole-stack evaluation: a `replace` applies only inside the rule that declares it (other rules reading the
same reference see its normal value), and every `outputs.<rule>` reference read during the UPSIDE pass returns that
rule's UPSIDE result. So CE-NWS-001's precondition and cap read CE-PAY-001's upside outcome and payout, and STK-TOT-001
reads the upside payouts it sums.

## 5b. Floor assumptions and the strict floor (2026-12-08)

```yaml
floor_assumptions:
  <name>: {replace: "<let-name | BuildingState leaf | outputs.<rule>.fires>", with: "<DSL expr>", basis: "text"}
```

Same mechanics as §5a (declared per rule, whole-stack pass, `outputs.<rule>` returns FLOOR results), opposite
direction. A floor assumption exists wherever the rules as written read an unknown favourably and a later fact could
take the money back. Each must be written so the FLOOR verdict and amount are monotone in information: once known,
they stay. The v0.1 set:

* *undated filings*: every action-window deadline (§2) is replaced by its strict form, judged on the event date only
  (CE-WIN-001, CE-NWS-004, FT-WIN-001, ICAP-WIN-001). "You can still apply" is a planning reading.
* *readers of PENDING upstream rules*: CE-NWS-001 needs CE-PAY-001 TRUE (not "possible"), and its cap reads the C&I
  payout Kleene-style, so a PENDING sub-incentive that could still shrink the cap holds the bonus.
* *open FATAL edges*: not an assumption but a mode rule (§3a): a FATAL edge counts only once both dates are recorded in
  order.
* *unanswered measure fields*: `replaces: null` (§ building_state) is UNKNOWN in FLOOR and CONSERVATIVE; only UPSIDE
  assumes `operational`.

T9 states the claim on the Z3 encoding (per program line, under the intake antecedents of gate D14; the total is their
sum, T9-sum); `stackcheck.t9fuzz` samples it on the interpreter. A rule edit that adds a new favourable reading of an
unknown without a floor assumption shows up as a T9 counterexample.

## 6. Policies

Data-handling choices that are not law (LL84 row selection, proxies, conservative defaults) live in
`rules/policy.yaml`. They cite an ambiguity_log id instead of a document, and the dossier must label any
number that depends on one as "policy-dependent".
