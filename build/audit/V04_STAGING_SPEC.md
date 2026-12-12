# v0.4 staging spec (2026-12-10)

What is staged for v0.4 out of the r8/r9 sprints. `handoff/v0.1`–`v0.3` are untouched. There are three kinds of change.

**Applied now** (backward-compatible): `stackcheck/intake.py` and `stackcheck/z3enc.py`. Tests: `build/tests/test_v04_staging.py`.

**Rule and schema edits.** These live as a script that writes a *scratch* copy of v0.3 (`build/v04_staging/apply.py`). Tests: `build/tests/test_v04_scratch.py`, which builds the scratch copy and checks it against all 230 v0.3 vectors.

**Log entries** for the Dec 15 v0.4 ambiguity log. They are drafted in full in §4; nothing is written into v0.3's log.

## 1. Applied now (backward-compatible with v0.1–v0.3)

### 1a. D14 mirrored onto `private.multifamily.measures` (`intake.py`)

`MEASURE_COST_EXCEEDS_PROJECT_COST` now fires when the known measure costs, C&I plus multifamily, sum past `total_project_cost_usd`. It fires only when at least one multifamily cost is known; the C&I-only case keeps its own message.

**Why.** The multifamily lines split their cap bases the same way C&I does:
- MF-PAYP-001 caps on its measures' costs, as CE-PAY-001 does.
- MF-PAYC, PAYE and PAYM-001 cap on total project cost, as CE-NWS-001 does.

So they need the same antecedent. The pricer had to say so in its domain note ("MF measure costs above the total project cost are intake-valid"). It no longer has to.

**The Z3 side.** `Encoder.mf_cost_consistency()` is now part of `intake_valid()`, so the theorem antecedent and `intake.py` stay one statement.

**Compatibility.** No v0.1, v0.2 or v0.3 golden vector trips it (tested). Neither does any r9 stress vector outside the repetition class.

### 1c. Multifamily filing under five units (`intake.py`, r9 discrepancy 4c)

`MF_PROJECT_UNDER_FIVE_UNITS`: a multifamily filing (an `applying_program` or any multifamily measure) whose `dwelling_units_in_project` is known and under 5 is an intake error. On a multi-building lot MF-ELIG-001 reads the smallest building's count, and the one-building PLUTO check never runs, so 0 DU was intake-valid and MF-PAYC-001 / MF-PAYE-001 went TRUE at $0 (R9-PAYC-du0, R9-PAYE-du0). Source: MF manual p9, "five (5) or more residential dwelling units in each participating building". It isn't reported twice when `UNIT_COUNT_CONFLICTS_WITH_PLUTO` already names the same leaf. It trips no golden vector in v0.1–v0.3, and exactly four r9 vectors: the two 0-DU ones and the two 4-unit boundary vectors (`test_v04_staging.py`). Like the unit-count and end-use checks, it's Python-only. `z3enc.intake_valid` mirrors the cost and date checks, and an extra intake check only narrows the states the floor must be sound on.

### 1b. Domain tier tightened (`z3enc.valid_state("domain")`)

- `public.pluto.year_built >= 1600` when known. PLUTO's `0` placeholder is never passed through as a year.
- `public.pluto.units_res > 0 ⇒ num_buildings` is known and `>= 1`.

All 230 v0.3 vectors still satisfy domain + intake (tested, by concretizing each state into the encoder).

**Consequence.** The A-MF-HTE-PROXY pricing ran on the old domain. A witness with `year_built` below 1600 or a 0-building lot would now be outside it.

## 2. Rule and schema edits (scratch copy only: `build/v04_staging/apply.py OUT_DIR`)

| id | rule / schema | edit | source |
|---|---|---|---|
| S1 (A6) | CE-PAYE-001 | new let `nws_area` = Jamaica, BQDM or Newtown network. `raw` and `cost` pay 0 for an `hvac_fuel_switch` measure when `nws_area`. | Manual p20 §2.2.2 item 4: "Not be located in a Non-Wires Solutions (NWS) area". Fuel Switch workbook `List_NWSTerritory` (`Picklists & Lookups!J6:J8`): BQDM, Jamaica, Newtown. |
| S2 | schema `public.zones` | `coned_bqdm_network`, `coned_newtown_network` (tri) | ConEd CE_NWS_Networks_Prod (below) |
| ~~S3a~~ | MF-PAYP-001 | **dropped by S5.** (Was: let `cap_base = cost`; floor `min(cost, total_project_cost_usd)`.) PAYP keeps v0.3's cap on its measures' costs, which is the manual's definition | A-MF-CAP-BASE (retired) |
| S3b | MF-PAYC-001 | lets `cap_base` (S5: Σ measure cost in every mode), `deadline`, `hte_size`; floor: `deadline` = MF-TIME-001 TRUE, `hte_size` reads `conditioned_area_sf` | A-MF-RATE-YEAR, A-MF-HTE-PROXY |
| S3c | MF-PAYE-001 | precondition 4 moved into let `deadline`; floor: MF-TIME-001 TRUE | A-MF-RATE-YEAR |
| S3d | MF-PAYM-001 | let `column_ok = true` as a precondition; floor: `existing_air_source_heat_pumps == true` | A-MF-MFEEPE-COLUMN |
| S3e | schema `private.multifamily` | `existing_air_source_heat_pumps` (tri), `conditioned_area_sf` (decimal) | the two facts the strict floor asks for |
| S5 | MF-PAYC-001 (+ PAYP citation) | `cap_base = sum_over(private.multifamily.measures, m, m.cost_usd)` in every mode (was `total_project_cost_usd`); the cap-base floor assumptions on PAYP and PAYC are removed; the manual sentence is added to both rules' citations | MF manual v1.1 p6, under Table 1: "Project costs are calculated as the sum of approved costs for all measures included in the approved project scope, as determined by the applicable Utility in its sole discretion." Retires A-MF-CAP-BASE. **MF-PAYE-001 / MF-PAYM-001 too (12-11):** the sentence sits over Table 1's electrification column, but no `mf_*` rate record carries a heat pump, so a sum over `measures` would be unanswerable. Their share caps read a new leaf instead, `private.multifamily.electrification_cost_usd`: the approved cost of every measure in the electrification application's scope (heat pumps, distribution, anything filed under it). Until it is stated both lines are PENDING in every mode. Intake: `ELECTRIFICATION_COST_EXCEEDS_PROJECT_COST` when it is over `total_project_cost_usd` |
| S4 | MF-PAYC-001 | new first precondition `private.multifamily.applying_program == 'AMEEP'` | v0.3 checks only MF-ELIG-002, so it pays the AMEEP comprehensive tiers to a building filed under market-rate MFEEP. That contradicts MF-TRAP-001's own title (filing MFEEP "gives up ... comprehensive pathway") and MF-PAYP-001, which reads the program. Found by STAB_AMEEP_CANDIDATES.md: the MFEEP-vs-AMEEP stake came out $0 under v0.3. Test: `test_v04_scratch.py::test_s4_comprehensive_tiers_need_ameep` (du 40 opt bundle: PAYC TRUE under v0.3, FALSE staged). |

**The four floor assumptions.** These are the entries where the applied reading paid more than the alternative *in floor* (from `AMBIGUITY_PRICING_MF.md`):

| entry | applied > alt in floor | floor assumption (draft) | floor after it |
|---|---|---|---|
| ~~A-MF-CAP-BASE~~ | retired by S5 (MF manual p6): no longer a floor assumption, the manual's base applies in every mode | — | — |
| A-MF-RATE-YEAR | $1,100,000 (`rate_year__all_projects`) | comprehensive PAYC and AMEEP-E also need MF-TIME-001 TRUE (2026-10-30 Install Complete) | comprehensive counts only if completed by 2026-10-30 |
| A-MF-MFEEPE-COLUMN | $600,000 (`mfeepe_column__literal`) | MFEEP-E needs `existing_air_source_heat_pumps == true` | $0 until the owner states it |
| A-MF-HTE-PROXY | $62,400 (`hte_proxy__area_unknown`); `units_only` cuts both ways | below 25 DU, an asterisked measure counts only on `conditioned_area_sf >= 25000` | waits for a conditioned-area figure |

Each is drafted with a `basis:` sentence in the patch. Planning and upside are untouched: they are `floor_assumptions`, not rule edits.

**Effect on the v0.3 golden vectors under the scratch v0.4** (`test_v04_scratch.py`, after S5). The floor never rises. Planning and upside are identical on 217 of 230. The other thirteen all wait for a cost figure S5 now asks for:

- **MF-P19, MF-P20, MF-P21** file comprehensive AMEEP with measures but no measure costs. MF-PAYC-001 waits for them.
- **MF-P01–P07, P11, P12, P24** are electrification filings with no `electrification_cost_usd`. MF-PAYE-001 or MF-PAYM-001 waits for it.

Entering costs equal to the stated total project cost gives back v0.3's figure exactly, in all three modes (`test_s5_measure_costs_restore_the_comprehensive_payout`, `test_s5_electrification_cost_restores_v03_and_binds_below_it`). A smaller figure now binds where the whole-project base did not. The floor drops on the twelve of those that had one. MF-P11's floor was already $0. The four that predate the electrification move:

| vector | floor v0.3 | floor v0.4 | which assumption |
|---|---|---|---|
| MF-P12 | $250,000 | $0 | MFEEPE-COLUMN (ASHP unstated) |
| MF-P19 | $40,000 | $0 | S5: measure costs unknown (planning and upside too) |
| MF-P20 | $52,000 | $0 | S5, and HTE-PROXY (20 DU, area from PLUTO) |
| MF-P21 | $40,000 | $0 | S5 |

MF-P14 and MF-P15 dropped to $0 under the old CAP-BASE floor assumption. With S5 they keep their floor ($28,000, $34,000).

S5 settles the question the softer option was for: the manual names the base, so no reading is left to soften. The cost moved from floor to intake. A comprehensive AMEEP bid now needs a cost on every measure line, and the contractor sheet asks for them ("List the efficiency measures with … cost"). `opt.py`, which has no cost table, now spreads its no-binding project cost over the bundle's measures so its certificates still hold (`opt._measure_cost`).

**A6 checks (scratch).** Fuel switch in Jamaica, BQDM or Newtown pays $0 (v0.3 pays it). Outside all three it still pays 500 MMBtu × $70 = $35,000. With BQDM and Newtown unanswered, CE-PAYE-001 is PENDING and CE-PAY-001 counts $0.

**S2 answerability.** The new leaves are answerable offline. ConEd publishes the NWS networks as a public ArcGIS FeatureServer: `services.arcgis.com/ciPnsNFi1JLWVjva/arcgis/rest/services/CE_NWS_Networks_Prod/FeatureServer/0` (layer `NWS_IMPACTED_NETWORKS`, 12 polygons, WGS84, last edit 2026-03-06). It is linked from the Hosting Capacity web app's Non-Wires Solutions page. It is pinned at `build/audit/cache/coned_nws_networks.geojson`, sha256 `b4839ab2…d31d2`. `stackcheck.geo.NWS` resolves a point to jamaica / bqdm / newtown (tests: `test_geo_nws.py`).

| project (layer `Project_Name`) | networks | status (layer) |
|---|---|---|
| Jamaica Substation Project | Jamaica | Active, need 2026-2027 |
| BQDM | Crown Heights, Richmond Hill (QN), Richmond Hill (BK), Ridgewood | RFP closed, need 2026 |
| Newtown | Maspeth, Sunnyside, Borden | RFP closed, need 2021 |
| Water/Plymouth Street Cooling | Williamsburg, Prospect Park, Borough Hall | RFP closed (not in the workbook's NWS list) |
| Avenue A Substation | Cooper Square | RFP open, need 2030-2033 (not in the workbook's NWS list) |

**v0.3's premise on this is stale.** v0.3's schema says of `coned_jamaica_network` "ConEd publishes only a map image; UNKNOWN unless ConEd/owner confirms", and A-SPATIAL-JAMAICA says "no public boundary". There is now a public polygon. It is the network ConEd keys NWS on. That makes it stronger evidence than an address, but the C&I manual does not cite the layer, so it should come in as an `A-SPATIAL-NWS` reading, not a silent fact (§4).

## 3. DSL footgun found while staging

A `let` that reads a let defined *after* it evaluates to UNKNOWN, silently. Lets evaluate in order, and an unbound name is UNKNOWN, not an error. I hit it twice writing S1 and S3b: the planning total on MF-P20 went to $0, and every fuel-switch measure went PENDING. The tests caught both.

No rule in v0.1–v0.3 has a forward let reference (checked by a scan of every let in every rule file). Any v0.4 rule author can hit it. **Proposal: make a forward or unbound let reference a load-time error in `solve.py`.** That is a code change, not a rule change, and it should land before v0.4's rules are edited.


**Now a load-time error** (12-10). `stackcheck.solve.check_let_order` runs in `Solver._compile`. A let that reads itself or a later let is refused with `ForwardLetError`, and so is a let that reads one through a floor or upside replacement it uses. A sum_over loop variable is not a let reference, and a replacement may name the let it replaces. v0.1–v0.3 and the staged v0.4 all load. `tests/test_let_order.py` reproduces the S3b slip and gets the error at load instead of a $0 planning total. This is a `solve.py` check over `dsl.parse` output, not a `dsl.py` change.
## 4. Ambiguity log entries for Dec 15 (drafts)

### A-CE-NWS-FUELSWITCH (A6)

**Question.** Manual p20 excludes HVAC fuel switching "located in a Non-Wires Solutions (NWS) area". Which areas?

**Reading staged.** The Fuel Switch workbook's own territory list: BQDM, Jamaica, Newtown. These map to the ConEd layer's networks for those three projects.

**Alternative.** Every network on ConEd's NWS layer, adding Water/Plymouth and Avenue A (Cooper Square, Williamsburg, Prospect Park, Borough Hall). Or only networks with an *active* solicitation, which today is Jamaica alone.

**Stakes.** Up to the $1M per account-year cap per fuel-switch project inside the disputed networks. CONED_XLSX_BUGS A6 has a certified $1,000,000 witness.

**Ask ConEd** whether a closed-RFP NWS network still counts as an NWS area for p20.

### A-SPATIAL-NWS (replaces A-SPATIAL-JAMAICA's "no public boundary")

**Question.** Is a lot inside ConEd's `NWS_IMPACTED_NETWORKS` polygon in the "Jamaica network" (and BQDM / Newtown) for the NWS bonus and for A6?

**Reading staged.** Yes, by point-in-polygon on the pinned layer, with `margin_m` reported. A lot within a few metres of a boundary stays UNKNOWN.

**Alternative.** UNKNOWN unless ConEd confirms, as in v0.3.

**Stakes.** The NWS bonus (CE-NWS-001) and A6.

### A-MF-WALL-RATE ($200 vs $240)

**Question.** Fact sheet p2 pays wall cavity insulation (dense-pack / hole injection) at **$200 per MMBtu**, market rate and affordable. ConEd's Building Envelope calculator (`building-envelope-calc.xlsx`, `'Results Summary'!AU7` / `AV7`) carries **$240** on its "Opaque Shell: Wall" row. $240 is also the fact sheet's window rate.

**Reading applied (v0.3).** $200 (fact sheet).

**Caution.** The rate-oracle mapping is "near measure", not "same measure". "Opaque Shell: Wall" may cover exterior wall assemblies the fact sheet does not price separately, or it may be a copy of the window row. This is not yet a proven conflict.

**Stakes.** $40 per MMBtu on a wall cavity measure, before the 70% / 85% cap. On a capped project it is $0.

**Ask ConEd** which applies to dense-pack cavity insulation.

### H-MF-PHASE (AMEEP-E $1M cap: per phase or per building)

**Question.** AMEEP-E is "capped at $1,000,000 per project". Is a building electrified in phases (separate NTPs, separate install windows) one project or several?

**Readings.**
- **R1 (per phase).** Each phase is a project with its own $1M.
- **R2 (per building).** The building is one project.

This is distinct from A-MF-CAP-BASE, which is about the base of the 85% cap, not the $1M.

**Stakes** (certified, `CLIFF_ARB_REPORT.md`): up to **$3,000,000** on a $6M, 240-DU scope ($4.0M under R1 vs $1.0M under R2). $472k on a $2M scope.

**Reading applied.** R2 for any floor figure, since R1 needs ConEd's written agreement. MF-PAYE-001 already reads per project, so the floor is R2 by construction as long as a phased scope is entered as one project.

**Ask ConEd** whether a phased building may file separate AMEEP-E projects.

### A-MF-CAP-BASE: RETIRED

MF manual v1.1 p6, under Table 1: "Project costs are calculated as the sum of approved costs for all measures included in the approved project scope, as determined by the applicable Utility in its sole discretion." The 70% / 85% caps are on measure costs, not the whole project. v0.3 already applied that to non-comprehensive MF-PAYP-001; v0.4 applies it to MF-PAYC-001 (S5). It was priced at up to $1.1M in floor (`cap_base__measures`), and that bracket now prices a settled question. "Approved" and "sole discretion" leave ConEd room to strike a cost line; that is a fact about the application, not an ambiguity in the rule.

## 5. Not staged, and why


- **MF-ELIG / TRAP / INFO window in the v0.3 oracle.** `tools/derive_expected_v03.py` (through v0.2's `mf()`) does not apply the 2026-01-01 effective window to MF-ELIG-001/002/003, MF-TRAP-001 or MF-INFO-001. The solver does. r9's `as_of 2025-12-31` vectors are marked disputed on exactly those keys (`V03_R9_MUTATION.md`). No dollar is affected, since every payout rule reads ELIG-001. Fixing the oracle would not change a single golden expectation (every golden `as_of` is in 2026 or later), but it is a tool change made after the fact, so it is logged rather than made.
- **MF-PAYM-001's $1M cap is unreachable.** `du <= 100` × ($5,000 + $1,000) = $600,000 max. r9 confirms it: dropping the cap survives every vector. That is harmless, and it means the fact sheet's $1M figure never binds for MFEEP-E prescriptive.
