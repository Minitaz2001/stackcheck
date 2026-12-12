# CLIFF_ARB_REPORT: incentive cliffs and timing arbitrage on frozen v0.3 (Track 2)

2026-12-10. Every dollar below is solve.py's (three modes) for a concrete BuildingState that also went through
intake.py (`cliff_arb.certify_state`, the S3 contract). Optimizers (CP-SAT, HiGHS, Z3) only propose; each proposal's
own model value is compared to solve.py and any gap over $0.01 is a failure. Nothing here edits handoff/v0.1-v0.3.
The one non-v0.3 figure, the $2.5M cap, appears only as **H-CAP-2.5M (not v0.3)**: a scratch copy of handoff/v0.3
with `cap_per_account_year_usd` set to 2,500,000, deleted after the run. No names, addresses or contacts anywhere.

Tests: `build/tests/test_cliff_arb.py` (|opt - solve| <= $0.01 for the split MILP, the MF cap readings, a rent-grid
cell and two stored cash witnesses; regression for the Z3 memo bug below) and `build/tests/test_bbl_ext.py`.
11 pass.

## Bottom line

- **Rent-roll crossing of MF-ELIG-002 is the cheapest cliff in the program.** All 24 cells certify. Moving a
  building from under 25% to 25% of units at or below 80% AMI is worth $26k (10 DU) to $660k (300 DU). The minimum
  1-year concession on the SCENARIO rent roll is $180 to $6.6k, an arb multiple of 34x to 1,132x. The
  break-even monthly rent gap per pulled unit is $1,083 to $18,333 for one unregulated year, or $181 to $3,056
  if the unit is stabilized and the preferential rent persists for six years. It is also the most fragile: at the
  line, one turnover drops the building back below 25% and the certified payout to $0 (`drops_to_fall_below` = 1
  in every cell).
- **Splitting a C&I scope across account-years pays under v0.3's $1M cap.** Splitting gains $306k at $3M, $724k at
  $5M and $647k at $10M, net of the extra LL97 penalty from finishing later. Under H-CAP-2.5M (not v0.3) only $10M
  gains ($1.01M). The NTP/PCP preview never binds, because no optimum uses 2030.
- **The AMEEP-E per-phase cap question (H-MF-PHASE, new: not in the v0.3 ambiguity log, and distinct from A-MF-CAP-BASE, which is about the base of the % cap) is worth up to $3M on a $6M scope.** If the $1M electrification cap is per phase (R1),
  four yearly phases earn $4M; if it is per building (R2), $1M. This is the largest single reading-dependence
  in Track 2, and it is an ambiguity, not an arbitrage, until ConEd rules on it.
- **All seven projects need additional funding at installation.** Even crediting the entire modeled incentive up front leaves a shortfall. Including three years of maximum avoided penalties in 2030–32 produces an undiscounted surplus of $7.8k to $151k under the scenario assumptions.
- **Pre-permit DOB filings.** 445 regulated or HDFC lots with 2026 mechanical/boiler filings and no permit carry
  $99.4M of certified floor stake that would be forfeited if equipment went in before ConEd's NTP. That is
  exposure, not a loss that has happened.

## 2.1 Rent-roll crossing of MF-ELIG-002 (`stackcheck/arb_rent.py`, `audit/arb/rent_grid.json`)

Units [10,20,40,75,150,300] x starting share [18,20,22,24]%, against the HPD 2026 80%-AMI rent limits
(`audit/arb/inputs/ami_2026.json`, sourced and hashed). CP-SAT picks which units to pull under the limit for one
year (greedy cross-check agrees). The reductions are modelled as real, truthfully reported lease reductions; for
stabilized units the HSTPA preferential rent persists, so the break-even horizon is the tenancy (SCENARIO: 6
years). The opt.search bundle is the largest-paying AMEEP comprehensive bundle. Each cell certifies three states:
at the line, below it (MFEEP, same scope), and one turnover later. floor = planning = upside in every cell.

Arb multiple = certified floor delta / concession, on a SCENARIO roll with a $150 mean monthly gap. Payback =
months until the incentive is in hand: install (6 months), plus one.

| units | start share | k (units to pull) | floor delta | concession | arb multiple | payback months | break-even gap $/mo/unit, unregulated 1 yr | stabilized 6 yr |
|---|---|---|---|---|---|---|---|---|
| 10 | 18% | 2 | $26,000 | $765 | 34.0x | 7 | $1,083 | $181 |
| 10 | 20% | 1 | $26,000 | $180 | 144.4x | 7 | $2,167 | $361 |
| 10 | 22% | 1 | $26,000 | $180 | 144.4x | 7 | $2,167 | $361 |
| 10 | 24% | 1 | $26,000 | $180 | 144.4x | 7 | $2,167 | $361 |
| 20 | 18% | 2 | $52,000 | $563 | 92.4x | 7 | $2,167 | $361 |
| 20 | 20% | 1 | $52,000 | $180 | 288.9x | 7 | $4,333 | $722 |
| 20 | 22% | 1 | $52,000 | $180 | 288.9x | 7 | $4,333 | $722 |
| 20 | 24% | 1 | $52,000 | $180 | 288.9x | 7 | $4,333 | $722 |
| 40 | 18% | 3 | $88,000 | $844 | 104.3x | 7 | $2,444 | $407 |
| 40 | 20% | 2 | $88,000 | $465 | 189.4x | 7 | $3,667 | $611 |
| 40 | 22% | 2 | $88,000 | $465 | 189.4x | 7 | $3,667 | $611 |
| 40 | 24% | 1 | $88,000 | $180 | 488.9x | 7 | $7,333 | $1,222 |
| 75 | 18% | 6 | $165,000 | $1,877 | 87.9x | 7 | $2,292 | $382 |
| 75 | 20% | 4 | $165,000 | $1,050 | 157.2x | 7 | $3,438 | $573 |
| 75 | 22% | 3 | $165,000 | $708 | 233.2x | 7 | $4,583 | $764 |
| 75 | 24% | 1 | $165,000 | $180 | 916.7x | 7 | $13,750 | $2,292 |
| 150 | 18% | 11 | $330,000 | $3,441 | 95.9x | 7 | $2,500 | $417 |
| 150 | 20% | 8 | $330,000 | $2,202 | 149.8x | 7 | $3,438 | $573 |
| 150 | 22% | 5 | $330,000 | $1,179 | 279.8x | 7 | $5,500 | $917 |
| 150 | 24% | 2 | $330,000 | $389 | 849.0x | 7 | $13,750 | $2,292 |
| 300 | 18% | 21 | $660,000 | $6,557 | 100.7x | 7 | $2,619 | $437 |
| 300 | 20% | 15 | $660,000 | $4,124 | 160.0x | 7 | $3,667 | $611 |
| 300 | 22% | 9 | $660,000 | $2,121 | 311.2x | 7 | $6,111 | $1,019 |
| 300 | 24% | 3 | $660,000 | $583 | 1132.4x | 7 | $18,333 | $3,056 |

CP-SAT never pulls a stabilized unit when an unregulated one is available (pulled_stabilized = 0 in every
scenario). The general case is smaller. With MFEEP earning priced dollars below the line (SCENARIO 2 MMBtu/DU of
envelope savings), the delta is $17.2k at 10 DU and $396k at 300 DU, because AMEEP non-comprehensive pays the MFEEP
rate on wall cavity and windows (aff = mr for those rows).

## 2.2 Multi-year cap split (`stackcheck/arb_split.py`, `audit/arb/split.json`)

HiGHS MILP over 2027-2030 phase fractions; objective = min(sum of LL97 penalties 2026-2034 - sum of incentives).
The pure-penalty optimum (everything in 2027) is the reference. Every phase's CE-PAY-001 / MF-PAYE-001 and every
year's LL97-PEN-001 (2026-29) or PEN-003 (2030-34) is certified, and the MILP's linear model, evaluated exactly at
the whole-dollar plan, is handed to solve.py as the prediction.

What v0.3 cannot price, stated rather than modelled:
- **No 2035.** v0.3's LL97 has no 2035+ limits, so the horizon is 2026-2034, not 2026-2035 as asked.
- **No PY2027+ rates.** Every phase is priced at PY2026 rates; the year is a label. The v27 calculators raise C&I
  rates 25-60% by commodity (electric +29%, gas +60%, steam +25%) (CONED_V26_VS_V27_DIFF.md), which would favour later phases.
- **The PCP clock is a preview.** The "complete by 2029-10-15 to keep 2027 rates" rule comes from the PY2027 form, not
  v0.3. The `pcp` variant forbids a 2030 phase.
- **FT-CAP-002.** The $1M two-year FlexTech soft cap is FALSE on every phase state. There is one $40k study, and
  FlexTech is not split.

SCENARIO building: a 1,000,000 sf gas-heated office, 25 GWh/yr and 120,000 MMBtu/yr gas, with large LL97
exposure in both periods. Savings per dollar come from golden O1's own measures (80% BAS electric, 20% custom gas).
The insulation variant puts 10% of scope into pipe insulation <= 2" and forces it into one phase, per the manual's
insulation-phasing clause ("complete only when all phases", cumulative cost).

### C&I split (no insulation, no PCP preview; those variants change little, see split.json)

| scope | cap | plan (share of scope per year 2027/28/29/30) | incentives (floor) | LL97 2026-34 | net (incentive - penalty) | one-shot net | split gain | max opt-solve gap |
|---|---|---|---|---|---|---|---|---|
| $1,500,000 | v0.3 $1M | 1.00/0.00/0.00/0.00 | $750,000 | $14,575,562 | $-13,825,562 | $-13,825,562 | $0 | $0.00e+0 |
| $1,500,000 | H-CAP-2.5M (not v0.3) | 1.00/0.00/0.00/0.00 | $750,000 | $14,575,562 | $-13,825,562 | $-13,825,562 | $0 | $0.00e+0 |
| $3,000,000 | v0.3 $1M | 0.67/0.33/0.00/0.00 | $1,500,000 | $13,102,801 | $-11,602,801 | $-11,908,786 | $305,985 | $4.74e-9 |
| $3,000,000 | H-CAP-2.5M (not v0.3) | 1.00/0.00/0.00/0.00 | $1,500,000 | $12,908,786 | $-11,408,786 | $-11,408,786 | $0 | $0.00e+0 |
| $5,000,000 | v0.3 $1M | 0.40/0.40/0.20/0.00 | $2,500,000 | $11,462,479 | $-8,962,479 | $-9,686,418 | $723,938 | $4.74e-9 |
| $5,000,000 | H-CAP-2.5M (not v0.3) | 1.00/0.00/0.00/0.00 | $2,500,000 | $10,686,418 | $-8,186,418 | $-8,186,418 | $0 | $4.74e-9 |
| $10,000,000 | v0.3 $1M | 0.60/0.20/0.20/0.00 | $3,000,000 | $6,294,590 | $-3,294,590 | $-3,941,474 | $646,885 | $4.74e-9 |
| $10,000,000 | H-CAP-2.5M (not v0.3) | 0.50/0.50/0.00/0.00 | $5,000,000 | $6,428,105 | $-1,428,105 | $-2,441,474 | $1,013,369 | $4.74e-9 |

Insulation variant (10% of scope as pipe insulation, forced into one phase): split gain $1,500,000 v0.3: $0 (insulation in [2027]), $1,500,000 H-CAP-2.5M: $0 (insulation in [2027]), $3,000,000 v0.3: $332,164 (insulation in [2028]), $3,000,000 H-CAP-2.5M: $0 (insulation in [2027]), $5,000,000 v0.3: $767,571 (insulation in [2028]), $5,000,000 H-CAP-2.5M: $0 (insulation in [2027]), $10,000,000 v0.3: $764,045 (insulation in [2029]), $10,000,000 H-CAP-2.5M: $1,236,520 (insulation in [2028])

PCP preview (no 2030 phase): changes the plan in 0 of 16 cells; the optimum never used 2030 anyway.

All 32 C&I cells certified (both plans): True; max gap $4.74e-9

### MF AMEEP-E split (H-MF-PHASE readings: R1 per-phase $1M, R2 per-building $1M)

| scope | DU | gas x | reading | DU per year 2027/28/29/30 | incentive (floor) | LL97 2026-34 | net | one-shot net | split gain |
|---|---|---|---|---|---|---|---|---|---|
| $1,000,000 | 40 | 1 | R1 | 40/0/0/0 | $736,000 | $0 | $736,000 | $736,000 | $0 |
| $1,000,000 | 40 | 1 | R2 | 40/0/0/0 | $736,000 | $0 | $736,000 | $736,000 | $0 |
| $1,000,000 | 40 | 5/2 | R1 | 40/0/0/0 | $736,000 | $25,686 | $710,314 | $710,314 | $0 |
| $1,000,000 | 40 | 5/2 | R2 | 40/0/0/0 | $736,000 | $25,686 | $710,314 | $710,314 | $0 |
| $2,000,000 | 80 | 1 | R1 | 54/26/0/0 | $1,472,000 | $0 | $1,472,000 | $1,000,000 | $472,000 |
| $2,000,000 | 80 | 1 | R2 | 80/0/0/0 | $1,000,000 | $0 | $1,000,000 | $1,000,000 | $0 |
| $2,000,000 | 80 | 5/2 | R1 | 54/26/0/0 | $1,472,000 | $51,372 | $1,420,628 | $948,628 | $472,000 |
| $2,000,000 | 80 | 5/2 | R2 | 80/0/0/0 | $1,000,000 | $51,372 | $948,628 | $948,628 | $0 |
| $4,000,000 | 160 | 1 | R1 | 54/54/52/0 | $2,944,000 | $0 | $2,944,000 | $1,000,000 | $1,944,000 |
| $4,000,000 | 160 | 1 | R2 | 160/0/0/0 | $1,000,000 | $0 | $1,000,000 | $1,000,000 | $0 |
| $4,000,000 | 160 | 5/2 | R1 | 54/54/52/0 | $2,944,000 | $118,628 | $2,825,372 | $897,256 | $1,928,116 |
| $4,000,000 | 160 | 5/2 | R2 | 160/0/0/0 | $1,000,000 | $102,744 | $897,256 | $897,256 | $0 |
| $6,000,000 | 240 | 1 | R1 | 75/55/55/55 | $4,000,000 | $0 | $4,000,000 | $1,000,000 | $3,000,000 |
| $6,000,000 | 240 | 1 | R2 | 240/0/0/0 | $1,000,000 | $0 | $1,000,000 | $1,000,000 | $0 |
| $6,000,000 | 240 | 5/2 | R1 | 75/55/55/55 | $4,000,000 | $198,281 | $3,801,719 | $845,884 | $2,955,835 |
| $6,000,000 | 240 | 5/2 | R2 | 240/0/0/0 | $1,000,000 | $154,116 | $845,884 | $845,884 | $0 |

All 16 MF rows certified: True



R2 (aggregated) prices the whole building's electrification as one project; R1 lets each yearly phase be its own
project, each with a $1M cap. Phases must be 0 or at least 5 DU (intake's UNIT_COUNT_CONFLICTS_WITH_PLUTO otherwise).
The MF-P03 template has tiny LL97 exposure; the x2.5 gas variant makes it bite and does not change the plans.

## 2.3 Undiscounted project balance through 2032 (`stackcheck/arb_cash.py` + `arb_cash_run.py`, `audit/arb/cash/`)

The inequality per mode: STK-TOT-001(before) + 3 x [PEN-003(before) - PEN-003(after)] >= outlay, where `full` outlay
= project cost + FlexTech study fee. Z3 over the encoder's terms finds the largest project cost that still holds (the
frontier, proved tight: no allocation holds one cent higher). The witness sits at 90% of it, rounded down to $1,000,
with Z3's best measure-cost allocation. Both states of every pair are certified, and the encoder's per-rule
predictions match solve.py within $0.01. Synthetic BBLs (tax block 99999), no real building.

### Seven synthetic project scenarios

| id | family | outlay (project, + study for a1/a2) | incentives (floor) | 3 yr avoided LL97 2030 | margin (floor, full) | largest project cost that holds (floor, full) | incentives alone cover? |
|---|---|---|---|---|---|---|---|
| a1-bas-gas-envelope | a | $436,000 | $338,000 | $120,375 | $22,375 | $440,749.76 | False |
| a2-bas-only | a | $351,000 | $331,000 | $46,632 | $26,632 | $346,632.00 | False |
| a3-no-study | a | $359,000 | $299,500 | $99,025 | $39,525 | $399,024.66 | False |
| b1-ameepe-noncomp-60du | b | $960,000 | $816,000 | $202,717 | $58,717 | $1,066,717.02 | False |
| b2-ameepe-noncomp-150du | b | $1,356,000 | $1,000,000 | $506,793 | $150,793 | $1,506,792.55 | False |
| b3-ameepe-comp-80du | b | $1,143,000 | $971,550 | $270,289 | $98,839 | $1,270,289.36 | False |
| b4-ameep-rentroll-gas-60du | b | $261,000 | $221,850 | $46,970 | $7,820 | $290,970.48 | False |

Family (a) leaves out `hvac_fuel_switch` on purpose. v0.3 pays it inside an NWS area, where ConEd's own calculator
pays $0 and the manual (p20) excludes it (CONED_XLSX_BUGS A6), so a witness built on it would be an engine bug, not
an arbitrage. In a1 the binding terms are CE-PAY-001 at its 50%-of-cost cap ($198k), CE-NWS-001 $120k and FT-PAY-001
$20k. In b2, MF-PAYE-001 hits its $1M cap and LL97 carries the rest.

**Bug found and fixed:** `arb_cash.Problem.S` memoized on Z3 AST ids of temporary terms. Z3 reuses an id once its
expression is collected, so PEN-003 and STK-TOT-001 got the late-report term's value (0.5 x GFA). solve.py caught it:
every witness failed certification on mismatch until the fix (the memo now holds the expression).

## 2.4 Tabular BBL extensions

**DEP CATS x PLUTO / Furman SHD / HPD / HDFC** (`audit/cats_join.py`, AMEEPE_COUNT.md "CATS boilers" section). CATS
(f4rp-2kvy) still returns 0 rows on 2026-12-10, re-probed today: count(requestid) = 0, while the metadata lists
90,929 rows, last updated 2026-11-20. The oil-boiler count and the cooking-gas vs dual-fuel reconciliation are
therefore **not computable**. The join is written and unit-tested. The ceiling is computed: 5,423 small (<25k sf)
regulated or HDFC lots with 74,559 units have no LL84 record; 1,904 of them are HDFC. On the LL84 side, 153 of 167
central-tier oil lots also report gas, and only CATS can say whether that gas is cooking or a dual-fuel boiler.

**DOB NOW (w9ak-ipjd) 2026 mechanical/boiler pre-permit filings** (`audit/dob_prefile.py`, `audit/DOB_PREFILE_CLIFFS.md`,
`audit/dob/dob_prefile_top100.csv`). 18,284 filings -> 10,803 pre-permit -> 8,333 lots -> 1,996 on 5+ unit lots ->
445 regulated or HDFC (ranked), 1,476 market rate (counted only; opt has no MFEEP track), 75 NYCHA (excluded). The
stake for each ranked lot is the certified floor payout of opt's best bundle minus the same state with install
starting one day before NTP (FATAL on MF-PAYC-001 / MF-PAYE-001). All 445 certify: $99.4M in total; the top 100
hold $66.3M, from $1.38M down to $374k each. Ids are salted HMACs; the salt and key stay in gitignored `dob/raw/`. 98
of the top 100 are on the AMEEP track (gas 62, unknown fuel 33, mixed 3), and only 2 are AMEEP-E oil, because CATS
is empty and unknown-fuel lots default to AMEEP.

