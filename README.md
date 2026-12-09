# stackcheck

A formally verified calculator for the NYC building-incentive stack, for one tax lot on one date. It answers four
questions:

- What money is available? ConEd C&I, the ConEd Jamaica NWS bonus, and the NYSERDA FlexTech cost-share.
- What LL97 exposure sits beside it?
- Which irreversible step would forfeit something? The DOB permit, ConEd's NTP, or the FlexTech application.
- Which ICAP traps apply?

Every verdict traces to a quoted sentence in one of 31 hash-pinned sources, and the rule engine is checked three ways:
against an independent oracle, against a Z3 encoding of itself, and against a blind re-encoding by a second model
family.

Program year 2026 only (see [known limits](#known-limits)).

## Three numbers, not one

| | what it is | guarantee |
|---|---|---|
| **floor** | strict: only what the recorded facts already secure. Undated filings, unanswered measure fields and FATAL sequence steps whose dates are not both recorded count $0 | no fact you can still learn lowers it (T9) |
| **planning** | the rules as written: a deadline you can still meet counts as met; anything PENDING counts $0 | the reading a careful analyst would plan on |
| **upside** | the looser reading of each open ambiguity, only where a named `upside_assumption` covers it | every dollar lists the assumption it rides on |

floor ≤ planning ≤ upside at every state (T2, proved). The floor is the lender's number. The gap between floor and
upside is what you don't know yet, and the dossier ranks the inputs that close it.

A project that hasn't started has a floor of $0 for ConEd and FlexTech. The floor rises as the sequence is recorded
(application, PIOL, pre-inspection, NTP, install start), because before then a date still to come could void the
incentive.

## Quick start

```
python -m venv .venv && .venv/Scripts/pip install pyyaml jsonschema z3-solver pytest
cd build && ../.venv/Scripts/pip install -e .            # optional: puts `stackcheck` on PATH
```

From `build/` (or anywhere, with the package installed):

```
python -m stackcheck fetch "295 Madison Ave, Manhattan" -o lot.json --mn-zone south59
                                                         # public records -> BuildingState, private UNKNOWN
python -m stackcheck ingest lot.json --bill bill.pdf --quote quote.pdf -o draft.json
                                                         # candidate private.* fields + a review table
python -m stackcheck review draft.json --approve         # sign the extracted fields off (bound to the file's bytes)
python -m stackcheck solve draft.json --audience contractor -f pdf -o bid.pdf
                                                         # the two-page contractor bid sheet
python -m stackcheck template -o lot.json                # or start blank: every leaf null (= UNKNOWN)
python -m stackcheck check lot.json                      # schema + intake consistency (exit 1 on findings)
python -m stackcheck solve lot.json                      # the dossier, markdown
python -m stackcheck solve lot.json -f html -o lot.html  # ... or a standalone page, or -f json
python -m stackcheck whatif lot.json --set private.events.coned_ntp_issued=2026-03-10
python -m stackcheck explain lot.json CE-PAY-001         # every expression of one rule, evaluated, all three modes
python -m stackcheck diff before.json after.json
python -m stackcheck rules --program CE                  # the rule catalogue
python -m stackcheck verify                              # gates + tests; --full adds theorems and T7
```

`--set PATH=VALUE` works on `solve`, `explain` and `whatif`. Paths are dotted, with list indices
(`private.project.measures[0].replaces=operational`). VALUE is JSON when it parses (`true`, `null`), otherwise a
string. Money stays a decimal string: `--set 'private.study.study_cost_usd="50000"'`.

## From an address to a bid sheet

**`fetch`** takes an address (GeoSearch finds the BBL) or a BBL, pulls the PLUTO row (pinned release 26v3; it warns
on drift), the LL84 rows and the lot's rows of the pinned CBL 2026 workbook, and runs them through the same `enrich`
the golden vectors use. The raw responses land beside the state (`lot.fetch.json`) and provenance points at them, so a
fetched lot replays like a fixture. Zones are never guessed (POL-ZONES): `--mn-zone south59|59to96|north96` once you
have looked at the map, `--jamaica yes|no` for Queens, `--dac`, `--icap-scaa`; outside Manhattan or Queens the
definitional ones are FALSE, the rest stay UNKNOWN and are listed. Live on 295 Madison it reproduces golden vector O4's
`public` block field for field.

**`ingest`** reads a utility bill and a contractor quote (PDF text layer) and writes only candidate fields:
`account_class`, `rolling12_avg_peak_kw` (mean of exactly 12 monthly kW readings), `gas_service_class`, the quote's
line items as `measures[]` (`rate_id` by keyword, `quantity` only when it is in the rate's unit, `cost_usd`,
`replaces`), and `total_project_cost_usd`. Every field keeps a page and a verbatim quote and is dropped unless the quote
is on that page and the evidence for the value is in the quote. Two sources that disagree write neither. It never
computes an incentive. The sidecar `draft.extract.json` holds the provenance, the dropped candidates, unmapped lines
and the schema + intake check. `--extractor llm` lets a local model (the Qwen on :8096; `--spawn-llm` starts it for the
pass and tears it down after) propose fields, which then face the same checks at confidence 0.5.

**The review gate.** `solve --audience contractor` refuses an ingested state until `stackcheck review STATE --approve`
has signed it; the approval is bound to the file's sha256, so any later edit needs a new one. `--draft` renders it
anyway with a DRAFT stamp. The audit dossier is never gated.

**The contractor sheet** (`--audience contractor`; the default stays `audit`) is two printed pages: the Bid Net Cost
Summary when the quote has a total (gross, ConEd expected and upside, net range; FlexTech beside because it pays for
the study, not the install; the 2030 LL97 fine at current energy use beside, never netted), the three columns as
Secured Today / Expected (If Sequenced) / Upside Potential, a pre-start callout when the floor is $0 only because the
program dates are open, what to send in plain English, and on page 2 the Do-Not-Forfeit Sequence Checklist ordered from
the live FATAL/RISK edges. Every row names its rule. Samples: `build/examples/contractor/O4.pdf`, `O3.pdf`.

## What the dossier says

1. **Intake.** Inconsistent inputs no rule can see: measure costs above total project cost (D14), or a completion
   dated before its install. Fix these before relying on any number.
2. **Before you rely on this.** Wording the gate requires: get ConEd's written confirmation that the FlexTech study is
   a separate project; the LL84 fuel-oil caveat; the bills that unlock ConEd's 100 kW test; the SMB alternative;
   "did you file before …?".
3. **The stack.** Each program line in floor, planning and upside.
4. **LL97 exposure.** Reported beside the stack, never netted.
5. **Why the three numbers differ.** Each floor or upside assumption, or open FATAL edge, that moved a verdict, with
   its basis.
6. **What to find out next.** The missing inputs, ranked by the upside-minus-floor dollars of the program lines each
   one holds. This is an attribution, not a marginal value.
7. **Points of no return.** Every FATAL edge: VIOLATED, OPEN (not both dated) or SATISFIED, with its effect in the
   source's words.
8. **Deadlines, traps, sequencing risks,** and the verdict on each program line with its source quote.

`explain` is the audit view. It shows a rule's lets, preconditions, exceptions, payout, caps and edges, each evaluated
in the mode asked for, plus the assumptions that mode applies and every cited quote.

## The BuildingState

`handoff/v0.1/schema/building_state.json`. `public` is what NYC open data says about the lot (PLUTO, the LL97
covered-buildings list, LL84); `private` is what the owner knows. **Every leaf may be null, and null means UNKNOWN.** It
is never false and never 0; the logic is three-valued throughout. Money and rates are decimal strings. Dates are ISO
strings in `private.events` (vocabulary in `schema/events.yaml`).

Per measure, `replaces` is `operational | failed | nothing | null`:

- `failed`: no C&I or NWS unless the project is a gut renovation;
- `nothing`: an add-on, which falls back to the building's answer;
- `null`: not answered, so the measure is PENDING in floor and planning.

## How it is verified

| check | what it establishes | run |
|---|---|---|
| gates G0–G8 | sources hash-locked, every citation quote found on its page, tables re-derived, chronology a DAG, every DSL expression lints | `cd handoff/v0.1 && python gates.py` |
| 189 golden vectors | solver = independent oracle (`tools/derive_expected.py`): every rule, edge, output, payout and missing input, the floor verdict of the 23 rules the floor reading touches, and all three totals | `pytest` |
| T1–T9 (Z3) | sequencing, caps, one outcome per rule, mode order (T2), monotonicity (T5a/b), invariants from review (T8), strict floor never decreases under refinement (T9: PROVED for every line under intake; the CE lines by lemma abstraction) | `python -m stackcheck.theorems --out THEOREMS.json` |
| T7 | the Python interpreter and the Z3 encoding agree to 28 digits on 10k random states | `python -m stackcheck.t7 --n 10000` |
| T9 fuzz | T9 by sampling on the interpreter, 20k refinement pairs in ~15 s; mutation-checked | `python -m stackcheck.t9fuzz` |
| mutation | how many rule mutants the vectors kill; survivors classified | `python -m stackcheck.mutate` then `mutclass` |
| blind diff | a second model family re-encoded the rules from the sources alone; Z3 diffs the two encodings | `python -m stackcheck.blind_diff` |

Results and their reading are in `build/THEOREMS.md`, `build/MUTATION.md` and `build/BLIND_DIFF.md`. Every
disagreement found, and how it was decided, is in `build/DISAGREEMENTS.md`.

## Changing a rule

Rules are YAML in `handoff/v0.1/rules/`, written in the DSL of `handoff/v0.1/schema/rule_dsl.md`, the contract
between the rules and the solver. A change goes:

1. edit the rule;
2. `gates.py`, for the lint and the citations;
3. update the oracle if the reading changed;
4. `python tools/build_vectors.py`;
5. `stackcheck verify --full`.

If the new rule reads an unknown favourably, for example "you can still do X", it needs a `floor_assumptions` entry
giving the strict reading. Without one, T9 and the fuzz will find it.

## Layout

```
handoff/v0.1/   the citation-pinned IR: sources, schema, rules, golden vectors, gates  (start at HANDOFF.md)
build/          the engine: stackcheck/{dsl,solve,intake,dossier,cli}.py, the intake pipeline fetch/enrich/ingest
                and contractor labels, the Z3 side z3enc/theorems/t7/t9fuzz,
                mutation and blind-diff tooling, tests/, and the result write-ups
tools/          fetch/parse/fixture tools, the vector builder and the independent oracle
review/         docs bundle (build_docs.py → docs.html)
```

## Known limits

- PY2026 only. ConEd's PY2027 manual changes the completion deadline and the account cap; v0.2 swaps the corpus
  (`BACKLOG.md`).
- LL97 uses LL84 as reported (NA fuels read as 0) and assumes today's energy use for 2030. Penalties are upper bounds.
- ConEd's 100 kW test is per account and not knowable from public data; electric measures stay PENDING without bills.
- Zones (Jamaica network, disadvantaged community) are hand-set or UNKNOWN.
- `ingest` reads the PDF text layer only (no OCR), and its rules extractor knows the line shapes its synthetic fixtures
  and common quotes use; on a real bill expect dropped candidates, which is the point of the review table. Only the
  rules extractor is tested end to end; the LLM path is tested with a stub model.
- ICAP is warnings only. The no-permit path is a RISK edge: the grammar has no deadline-offset edge.
- ConEd C&I counts in planning only once a completion is dated on or before 2026-10-15; later or undated it is $0 in
  planning and full rate in upside (A-CE-AFTER-OCT15).
- Bounded proofs cover up to 4 measures, 6 LL84 property uses and 5 prior incentives (K in THEOREMS.md).

Pinned sources (31, sha256 in `handoff/v0.1/sources.lock.json`):

- **LL97:** LL97/2019 as enacted, 1 RCNY 103-14 and 103-18, the DOB Article 320 guide, the CBL 2026, and DOB
  enforcement pages.
- **ConEd:** the C&I EE&E Program Manual 2026, the 2026 incentive fact sheet, the application, and the Neighborhood
  Program summary.
- **NYSERDA:** the PON 4192 summary and revisions, Attachments B-2 and B-3, and the FlexTech eligibility and fact
  sheets.
- **ICAP:** the DOF rules adopted 2025-09-18, the DOF page, and RPTL 489-aaaaaa through 489-gggggg.
- **Data:** PLUTO and LL84 metadata.
