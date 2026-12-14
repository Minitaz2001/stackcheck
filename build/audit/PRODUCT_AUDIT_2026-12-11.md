# Stackcheck | product and engineering audit

December 11–12, 2026 · local working tree · PY2026 v0.3

## Decision

Pilot a second review of NYC retrofit bids with the estimator or incentive coordinator at a mechanical contractor. The deliverable is a marked-up allowance and a release checklist. The most valuable moment is when an estimator is about to subtract incentive dollars from a quote, or a project manager is about to authorize installation. Test whether the review changes either decision before investing in broader coverage.

Use the commercial example first. The multifamily example demonstrates a compelling $6,000 routing decision but applies an October schedule to a June evaluation. It belongs in a demonstration with the date warning visible. I would keep 485-x in a separate diligence workflow. Its user, decision point, supporting evidence and sales cycle differ from a retrofit estimate.

## What changed the answer

| Finding | Reproduction and impact | Disposition |
|---|---|---|
| Future events counted as complete | O3 evaluated March 1 counted a March 10 FlexTech application and start toward a $24,000 floor. The old sheet reported a single $194,000 net installation figure. | Contractor floor now removes future event dates. The bid shows $0 floor, $128,000 planning including the study, and $194,000–$298,000 installation cost. Audit mode preserves the full schedule for replay. |
| Wrong equipment selected | A 40-unit AMEEP case, $100,000 base and empty allowed set produced 11 measures and $85,000 in ratio mode. | The optimizer now respects the plant, exclusions and forced pathways. The same input produces zero. A separate test enumerates all 32 subsets of five measures. |
| Inputs outside the proof domain | O3 with a negative $1,000 study passed the schema, paid negative $500 and gave $103,500 planning versus $103,250 upside. | Intake now reports signed costs, negative physical quantities and fractions outside 0–1. Contractor release requires a corrected input or marked draft. Raw research solves still return the arithmetic with findings. |
| Threshold rounding | Eleven 100 kW months and one 100.01 kW month average 100.000833… kW. Rounding to hundredths reversed the strict greater-than-100 test. Twelve copies of one month also qualified as a year. | Preserve Decimal precision and require distinct consecutive month/year labels. Numeric evidence must match a whole value. |
| Version and review drift | The CLI selected v0.1 while the README described v0.3. An approved state could be altered in memory with --set, and pending JSON could leave without its review warning. | CLI selects v0.3 and reports the edition. Use explicit --handoff for historical replays. Contractor overrides on approved files require drafts, including JSON. PDF output is replaced only after a successful fresh render. |
| Verification blind spots | A successful Python exit could mask unresolved theorem rows and T7 mismatches. The standard T9 run compared only three individual lines plus the total. | Full verification inspects result contents. T9 now includes every available multifamily line. Optimizer certification also rejects intake errors. |

The original 3,625 tests passed before these corrections. That is consistent with the defects above. Assertions that a report repeats the solver faithfully cannot establish that the solver used the right accounting date.

## How far the evidence travels

The v0.3 gates passed on 34 pinned documents, 71 rules, 287 citation checks, 315 table rows and 230 vectors. Independent replay of all 230 bid projections found 33 changed floors, zero ordering failures and zero discrepancies between displayed line sums and totals. Pricing checks flagged 58 vectors. These are deliberately selected cases, so neither fraction estimates production incidence. A separate all-line T9 run used seeds 80000–82499. Of 2,500 generated pairs, 1,098 were skipped, 1,402 exercised comparisons and 143 raised the floor. Zero decreases or execution errors were observed.

The stored THEOREMS_v03.json has 598 PROVED, nine grid proofs, 74 documented counterexamples, three inapplicable rows, one witness and one UNKNOWN on MF-PAYP-001 as written. The later [stress work](V03_STRESS.md) addresses that last result under intake assumptions. Keep the artifact date and antecedents with each claim. The bounded model uses four measures per list, six property uses and five prior incentives. Larger bids run through the interpreter. Grid checks and hand-labeled exceptions merit individual review. This audit did not repeat the entire theorem or mutation campaign.

The [r9 results](V03_R9_MUTATION.md) show 1,379/1,603 killed overall, 246/260 multifamily and 588/759 rate mutations. A second transcription can share the same interpretation. The external rate comparison covers 38 mappings across 27 rows. I inspected the rendered fact sheet, page 2. Wall cavity is $200/MMBtu and windows $240/MMBtu. The workbook's broader wall category requires a measure mapping decision. [Rate evidence](V03_STRESS.md)

For MF-P14 the raw market rate is 50,000 × $0.25 + 100 × $240 = $36,500. The affordable column is $41,500. The binding caps on $40,000 reduce these to $28,000 and $34,000. The entire $6,000 gap comes from the cap. Its collectible value still depends on filing eligibility and the applicable rate schedule. [Pinned fact sheet](../../handoff/v0.3/sources/raw/coned_mf_factsheet_2026.pdf)

## Remaining release risks

1. **Establish the applicable offer.** The event cutoff fixes future sequencing. It cannot establish that a public record, quote or later rate schedule was available on the evaluation date. Keep offer version, approval evidence, eligible costs and actual versus planned milestones on each file. Apply the program's transition rule to the application or offer cohort. The utility lists December 15 as the scheduled 2027 C&I rate release. [Con Edison tools](https://www.coned.com/en/save-money/rebates-incentives-tax-credits/rebates-incentives-tax-credits-for-commercial-industrial-buildings-customers/save-with-energy-efficiency-upgrades/program-tools-technical-guidelines)
2. **Resolve overlapping costs.** v0.3 can pay comprehensive tiers on the wrong filing and apply multiple caps to one cost base. The bid review flags wrong-route payments, missing or insufficient comprehensive measure costs, wall mapping conflicts, unresolved fuel-switch networks and combined installation payouts above cost. Below-cost totals can still reuse eligible costs. Require a documented allocation for each scope and verify the mixed-pathway reading. The [staged changes](V04_STAGING_SPEC.md) remain a scratch edition. The frozen rules lack BQDM and Newtown answers, so fuel-switch bids need review.
3. **Close the evidence chain.** The sidecar follows the file name. Copying a state alone or passing it through stdin loses that history. A hash binds reviewed bytes, while a human must still check the address, account, line items, units, work dates and approvals. Text-layer extraction has synthetic end-to-end coverage. The local-model path has stub coverage. Automatic release would need real documents, a portable review record and explicit handling of contradictory evidence.
4. **Price uncertainty explicitly.** A missing input can inherit an entire program gap already assigned to several other questions. Adding those values inflates opportunity. The checklist now labels the overlap. A stronger ordering would rerun plausible answers and prioritize irreversible steps first. LL84 missing fuels can understate actual emissions even when the penalty rate gives an upper bound for the reported inputs. [DOB penalty framework](https://www.nyc.gov/site/buildings/codes/greenhouse-gas-emissions-reductions-violations.page)

## Economics and performance

All seven stored scenarios require $20,000–$356,000 after crediting the full incentive immediately. Three future annual maximum penalty reductions produce the positive undiscounted balances. With an illustrative 5% discount rate from end-2026, equal benefits at end-2030, 2031 and 2032, and immediate incentive receipt, five of seven still clear zero. In a1 the $120,374.88 maximum avoidance has $94,392 present value against a $98,000 gap. Its $22,375 nominal surplus becomes a $3,608 deficit. b4 falls to negative $2,318. A full investment model also needs payment timing, actual mitigation, financing, energy and maintenance changes. [Scenario data](arb/cash/summary.json)

The ratio solver now minimizes positive cost within each feasible tier and electrification route. For a fixed route, each payout divided by cost is the minimum of a constant cap share and fixed dollar ceilings divided by cost. Every term is nonincreasing. Comparing the feasible minima by integer cross-products avoids recurring decimal objective coefficients. Cost-table entries that are absent still contribute zero incremental cost. Only compare priced scopes with explicit allowed equipment and complete costs. A time-limited feasible solution can understate the attainable maximum.

| Local measurement | Before | After |
|---|---:|---:|
| Solver construction, median of 9 | 581 ms | 96 ms |
| Fresh contractor JSON CLI, median of 7 | 1,278 ms | 818 ms |
| Reused solver, median of 51 | 5.34 ms | 6.25 ms |
| Analysis and bid Markdown, median of 31 | 7.45 ms | 9.24 ms |
| Covered-buildings lookup, single run | 27.24 s | 3.59 s |

Measurements used the checkout's Python 3.10.6 environment, O3 with explicit v0.3, and BBL 1012750050 for the workbook. Concurrent test load limits precision. Safe libyaml parsing cut initialization time. The pinned worksheet extends to row 1,048,014 with the last populated BBL at 61,149. I checked the A-column XML and found 119 decreases in BBL order. Stopping at the first larger BBL would lose records. The optimized scan uses a SHA-256 guarded endpoint and scans replacement workbooks fully. For portfolios reuse the solver and index the workbook once. The network, OCR and owner review time are outside these measurements.

## Business test

The strongest buyer hypothesis is a contractor with repeat Con Edison jobs who includes a rebate allowance in the proposed owner price and absorbs at least some shortfall. Ask who bears the loss under the contract. If that is the owner, sell the review to the owner's representative or the energy consultant managing multiple scopes. Public guidance and utility calculators already cover discovery. The paid question is whether the estimator can support this allowance and release this work today. [NYC Accelerator](https://accelerator.nyc/technical-assistance) · [Con Edison affordable multifamily resources](https://www.coned.com/en/save-money/rebates-incentives-tax-credits/rebates-incentives-for-multifamily-customers/affordable-buildings)

The [DOB analysis](DOB_PREFILE_CLIFFS.md) narrows 18,284 filings to 8,333 distinct pre-permit lots and 445 regulated or HDFC candidates. Its $99.4 million prices optimized hypothetical bundles. The [gap model](GAP_SIZING.md) derives $14 million median annual unclaimed incentives from load factors, participation assumptions and guessed project incidence. The [installer model](INSTALLER_SAVINGS.md) uses 66 synthetic scopes on 11 lots. The $2,910 scaled median depends on loss sharing and modeled mistake rates. None establishes addressable revenue, observed savings or willingness to pay.

**Pilot offer.** Test $250 for one reviewed bid with a one-business-day turnaround. Deliver an allowance calculation, missing evidence, source references and a dated release checklist. At an illustrative $100/hour loaded cost, 45 minutes of review and $25 of handling leave $150 contribution before acquisition, rule maintenance and overhead. At two hours it falls to $25. A buyer saving only 45 minutes at that rate needs another $175 of expected benefit. For a $10,000 loss borne entirely by the buyer, the check must reduce absolute loss probability by 1.75 percentage points. At 25% loss sharing it needs seven points.

**Decision experiment.** Recruit three firms and replay 20 consecutive closed files with the original allowance, eventual offer and payment hidden from the reviewer. Include denials and withdrawals. Freeze bid-date evidence, record abstentions and time, then adjudicate differences attributable to scope changes separately. Measure excess dollars promised, missed eligible dollars, missed stop-work conditions, false alarms and total staff time. Follow with ten live reviews. My proposed continuation test is two repeat paying firms, median handling below 45 minutes and zero missed irreversible conditions. Even zero misses in 20 independent opportunities permits a one-sided 95% upper error bound around 14%. Count actual opportunities and clustering by firm before making reliability claims.

The pilot should produce the first defensible commercial evidence. Additional program coverage is valuable when a recurring lost bid or a repeated manual exception identifies where to spend it.

## Final checks

The full suite completed with 3,633 passes and seven warnings in 290 seconds. A subsequent verification-report regression passed separately. A fresh T7 comparison on v0.3 matched all 230 vectors and 250 random states (seeds 80000–80249, 172 perturbed and 78 uniform). All three sample PDFs rendered to two pages and were visually inspected. The last populated BBL returned 35 rows with the shortened workbook scan. The audit used recorded inputs and synthetic project facts. Actual award accuracy, live retrieval latency and buyer behavior remain unmeasured.
