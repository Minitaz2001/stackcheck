# stackcheck

An auditable rule and bid-review engine for New York City commercial and multifamily building retrofits.

- **Who it is for:** NYC retrofit estimators, mechanical contractors, and owners reviewing utility/regulatory incentive allowances before issuing a bid or authorizing equipment release.
- **What decision it changes:** Turns a lot (BBL/address), contractor quote, utility bills, and filing timeline into conditional **floor / planning / upside** net-cost bounds—with every modeled figure traced to a verbatim page quote—and surfaces irreversible filing-order traps that forfeit eligibility.
- **What it found:** A Z3 equivalence audit of Con Edison's published PY2026 Excel calculators against the official program manuals uncovered payout overstatements (missing 50% and $1M manual caps) and a missing Non-Wires Solutions exclusion in Stackcheck's own v0.3 rules; a v26→v27 workbook diff with an exact formula evaluator surfaced two live PY2027 payout bugs (a stale gas/steam rate table and an evaporator-fan rate hardcoded at 42% of the published value) ([ConEd calculator audit](build/audit/CONED_XLSX_BUGS.md)). The two PY2027 payout defects were reported to Con Edison; the engine is awaiting the delayed PY2027 manual/rate release.
- **Verification & sample output:** Encodes 71 ConEd, NYSERDA FlexTech, ICAP, and LL97 rules across 34 hash-pinned source documents, validated on 230 golden vectors and seeded rule mutations (1,379 of 1,603 caught). See the [product and technical audit](build/audit/PRODUCT_AUDIT_2026-12-11.md) and an [illustrative contractor bid sheet (synthetic owner inputs)](build/examples/contractor/O3.pdf).
- **How it was built:** Built with Claude Code. I own the specification, program-manual rule readings, audit and test design, and every reported number.

The CLI uses the PY2026 v0.3 rules for Con Edison commercial and multifamily incentives, the Jamaica bonus, NYSERDA FlexTech study cost-share, LL97 exposure and ICAP timing. Select a frozen edition with `--handoff`. The 485-x module is opt-in. PY2027 workbook previews belong to research until the applicable manual and rates are pinned.

## Reading the estimate

| column | what counts |
|---|---|
| model floor | the strict rule reading on the supplied facts. On a contractor sheet only event dates through the evaluation date count. |
| planning | the base reading and supplied schedule. Pending payouts contribute zero to the sum. |
| upside | the named favorable readings that can change an amount. |

These are conditional estimates. Utility authorization, inspection, completion, and payment each have their own evidence. The audit dossier and research API can replay a hypothetical schedule in full, including future dates in the scenario floor. The output identifies the ruleset and floor basis. Installation net cost runs from gross less upside installation incentives to gross less floor installation incentives. FlexTech pays for a separate study. LL97 is an annual exposure at the modeled energy use.

## Quick start

From this checkout in PowerShell, install the engine with its versioned data directories beside it.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ./build
.\.venv\Scripts\python -m stackcheck solve build/examples/O3.json --audience contractor
```

For the complete local test environment use `pip install -e "./build[test,opt,geo]"` in the activated environment. PDF printing uses a Chromium-family browser. From the activated environment, work through a bid with:

```
stackcheck fetch "295 Madison Ave, Manhattan" -o lot.json --mn-zone south59
stackcheck ingest lot.json --bill bill.pdf --quote quote.pdf -o draft.json
stackcheck review draft.json --approve
stackcheck check draft.json
stackcheck solve draft.json --audience contractor -f pdf -o bid.pdf
```

`template` starts a blank state, `explain STATE RULE` shows the arithmetic, and `whatif STATE --set PATH=VALUE` compares a scenario against its base. Money inputs are decimal strings. `solve -f json` exports the analysis and `verify --full` runs the longer verification suite.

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
and the schema + intake check. `--extractor llm` lets an optional local OpenAI-compatible model (`--spawn-llm` manages its lifecycle) propose fields, which then face the same checks at confidence 0.5.

**Review and release.** Keep the state and its extraction sidecar together. Approval is bound to the state's bytes. On contractor exports, an outstanding extraction review, an override on an approved file, a material pricing exception or an intake error requires a labeled draft. The JSON export includes the draft reason. The audit view preserves the input and the solver result for investigation.

**The contractor sheet** puts the bid range, conditions and missing documents on the first page and the sequencing checklist on the second. Each priced line names the rule used. Samples use real public lot data with synthetic project and owner inputs.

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

`handoff/v0.3/schema/building_state.json`. `public` is what NYC open data says about the lot (PLUTO, the LL97
covered-buildings list, LL84); `private` is what the owner knows. **Every leaf may be null, and null means UNKNOWN.** It
is never false and never 0; the logic is three-valued throughout. Money and rates are decimal strings. Dates are ISO
strings in `private.events` (vocabulary in `schema/events.yaml`).

Per measure, `replaces` is `operational | failed | nothing | null`:

- `failed`: no C&I or NWS unless the project is a gut renovation;
- `nothing`: an add-on, which falls back to the building's answer;
- `null`: not answered, so the measure is PENDING in floor and planning.

## How it is verified

| check | evidence and boundary |
|---|---|
| source gates | v0.3 checks 71 rules, 287 citation occurrences, 315 table rows and 230 golden vectors. Run `python gates.py` from `handoff/v0.3/`. |
| interpreter and oracle | replaying vectors checks the encoded reading, arithmetic and outputs. Official calculator cells give a second source for selected rates. |
| Z3 | bounded checks cover mode order, sequence, caps and refinement, on each theorem's stated domain. Some checks use lemmas or a grid. |
| T7 and T9 sampling | exact-encoding comparison and floor-refinement testing catch implementation drift. |
| mutation and blind review | v0.3 r9 killed 1,379 of 1,603 generated mutants. The historical blind C&I comparison covers one program. An independent blind multifamily reading remains open. |

Read [the proof assumptions](build/THEOREMS.md), [the v0.3 stress results](build/audit/V03_STRESS.md), and [the newer r9 mutation breakdown](build/audit/V03_R9_MUTATION.md).

## Changing a rule

Start a new handoff from the selected edition. Pin the source bytes, quote the applicable provision and document its effective cohort. Update the rule, any independent expected calculation and boundary vectors. Re-run that edition's gates and verification. Compare changed dollar lines and ambiguities before making the edition the CLI default. The v0.4 scratch changes are described in [the staging spec](build/audit/V04_STAGING_SPEC.md).

## Layout

```
handoff/v0.3/   the current CLI ruleset and citation-pinned IR: sources, schema, rules, golden vectors, gates  (start at HANDOFF.md)
build/          the engine: stackcheck/{dsl,solve,intake,dossier,cli}.py, the intake pipeline fetch/enrich/ingest
                and contractor labels, the Z3 side z3enc/theorems/t7/t9fuzz,
                mutation and blind-diff tooling, tests/, and the result write-ups
tools/          fetch/parse/fixture tools, the vector builder and the independent oracle
review/         docs bundle (build_docs.py → docs.html)
```

## Option: RPTL 485-x (handoff/x485-v0.3)

`handoff/x485-v0.3` is v0.3 plus RPTL 485-x (Affordable Neighborhoods for New Yorkers) as an opt-in module, ported
from the xcliff statute model, with notes where 485-x meets what stackcheck already knows. v0.3 stays the default and
is untouched. A state without `private.residential.x485_project = true` evaluates exactly as on v0.3.

```
python -m stackcheck x485 prefill lot.json --project         # zone (485-x 1(uu)/(vv)) and zoned units from uapcap
python -m stackcheck --handoff ../handoff/x485-v0.3 solve lot.json --set private.residential.dwelling_units=120 ...
```

The dossier gains a "RPTL 485-x (ANNY)" table, which covers:

- eligibility windows;
- the affordability option the unit count requires (B 20% below 100 units, A 25% at 100+, 60% weighted AMI for
  150+ in Zones A/B);
- the construction wage at 100/150, escalated to `as_of`;
- the building-service wage at 30 units per building;
- the filing fee (the encoded schedule leaves 11 units unresolved);
- whether zoned UAP capacity crosses 100.

Five fusion notes:

- **485-x and ICAP.** 485-x §11 bars any other exemption, ICAP included.
- **ConEd.** ConEd C&I and multifamily exclude new construction.
- **AMEEP.** A 485-x regulatory agreement is not on Table 3. The rent roll needs 25% of units at or below 80% AMI,
  which Option B's 20% does not reach.
- **LL97.** 485-x affordable units stay rent stabilized (8(c)), so a building over 35% regulated goes to Article 321
  and 1–35% to Article 320 from 2026. Exactly 35% is a law/guide conflict, reported as such.
- **UAP double counting.** Planning counts UAP units once, upside twice.

The exemption amount is not computed: it needs the post-completion assessed value.

Upside readings:

| ambiguity | planning reads | upside reads |
|---|---|---|
| A-X485-S1 | very-large terms for 150+ in Zone A/B | large terms |
| A-X485-UAP-DOUBLE | UAP units count once | count twice |
| A-X485-YEAR | one year = 365 days | 366 days |
| A-X485-COMPLETE | completion by 2038 PENDING until dated | assumed in time |

## Known limits

- The utility dollars use PY2026 source schedules. Confirm the applicable schedule for each filing or offer. The PY2027 workbooks are preview material.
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

The v0.3 lock includes 34 documents, with hashes in `handoff/v0.3/sources.lock.json`. Its source families include:

- **LL97:** LL97/2019 as enacted, 1 RCNY 103-14 and 103-18, the DOB Article 320 guide, the CBL 2026, and DOB
  enforcement pages.
- **ConEd:** the C&I EE&E Program Manual 2026, the 2026 incentive fact sheet, the application, the Neighborhood Program summary, and the multifamily manual and fact sheet.
- **NYSERDA:** the PON 4192 summary and revisions, Attachments B-2 and B-3, and the FlexTech eligibility and fact
  sheets.
- **ICAP:** the DOF rules adopted 2025-09-18, the DOF page, and RPTL 489-aaaaaa through 489-gggggg.
- **Data:** PLUTO and LL84 metadata.
