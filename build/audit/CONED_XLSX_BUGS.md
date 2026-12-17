# ConEd C&I calculator bugs and Excel-vs-v0.3 divergences (2026-12-10)

There are two kinds of entry here:

- **Part A** comes from the z3 comparison of ConEd's own PY2026 calculators against the v0.3 rules: `tools/xlsx_vs_manual.py` → `build/audit/coned_tools/xlsx_vs_manual.json`.
- **Part B** is defects in the workbooks themselves, found in the v26→v27 diff and confirmed by evaluating the workbook.

Every A-witness is certified on both sides:

- **Excel side:** `xlsx_formula.evaluate()` on the real file. It's exact rational arithmetic, and the evaluator matches Excel's cached values on 100% of 849k formula cells.
- **v0.3 side:** a concrete BuildingState run through `solve.py` (3 modes) + `intake.py` via `cliff_arb.certify_state`. CE-PAY-001 equals the z3 value within $0.01 in every case, with zero intake errors.

All 21 witnesses certified. The witness template is golden vector O1 (all C&I gates TRUE), with one measure swapped in.

**Method.** Each workbook's payout cell is translated to z3 over its savings / cost / peak-kW cells, with the program fixed to C&I. v0.3's single-measure C&I payout is read from `handoff/v0.3/rules`:

- `min(rate × qty, measure cost, 50% × cost, $1M)`
- CE-ELIG-003 (peak > 100 kW) gates electric-account measures.

z3 checks `Excel ≠ Manual` and maximises both directions, with bounds kWh ≤ 20M, therm ≤ 2M, MMBtu ≤ 200k, HP ≤ 5k, cost ≤ $20M, integer inputs. It then finds the smallest project with a ≥$1 gap.

There are two regimes:

- **eligible:** peak fixed at 650 kW. This isolates rates and caps.
- **gate-free:** peak free. This exposes the eligibility gate.

## Part A: Excel_v26 vs Manual_v03

| # | calculator | regime | result | largest certified gap (in bounds) | smallest certified witness | who's right |
|---|---|---|---|---|---|---|
| A1 | BAS (electric and gas) | eligible | sat; Excel ≥ v0.3 always (Manual − Excel unsat) | Excel $7,000,000 vs v0.3 $1,000,000 (kWh 20M, cost $14,000,001) | cost $2,000,002, kWh 5,714,292: $1,000,001 vs $1,000,000 | **v0.3.** `2026 Incentive Calc!D39 = MIN(D37,D38)` has no $1M cap; manual p8 caps total incentives at $1,000,000 per account per year. v27 adds the cap (and raises it to $2.5M). |
| A2 | Electric Measure Tool: VFD | eligible | sat; Excel ≥ v0.3 | $3,800,000 vs $1,000,000 (kWh 20M, cost $3,800,001) | cost $2: $2.00 vs $1.00 | **v0.3.** The per-row cap is 100% of row cost (`AL8 = MIN(U8, rate × kWh)`); there's no 50%-of-project cap and no $1M cap anywhere in the tool (`Project Summary` only sums). Manual p8 has both. |
| A3 | Electric Measure Tool: air compressor | eligible | sat; Excel ≥ v0.3 | $1,250,000 vs $625,000 (5,000 HP, cost $1,250,000) | 1 HP, cost $2: $2.00 vs $1.00 | v0.3, same cause as A2 (`S8 = MIN(rate × qty × HP, N8)`) |
| A4 | Chiller (custom_electric mapping) | eligible | **unsat: equivalent to v0.3 within bounds** | – | – | agree |
| A5 | Fuel Switch, outside NWS area | eligible | **unsat: equivalent** | – | – | agree |
| A6 | Fuel Switch, NWS area | eligible | sat; v0.3 ≥ Excel | v0.3 $1,000,000 vs Excel $0 (14,286 MMBtu, cost $2,000,001) | 1 MMBtu, cost $2: v0.3 $1.00 vs $0 | **Excel. This is a v0.3 bug, below.** |
| A7 | Chiller and Fuel Switch | gate-free | sat | $1,000,000 vs $0 at **peak = 100 kW** | kWh 8, cost $2, peak 100 kW | **v0.3.** Workbooks test `C10<100` / `C8<100` → ineligible, so exactly 100 kW is eligible. Manual p9: "over 100 kW average peak demand", and v0.3 encodes `> 100`. |
| A8 | BAS and Electric tool | gate-free | sat | BAS $7,000,000 vs $0 at peak 100; VFD $3,800,000 vs $0 | VFD: kWh 6, cost $1, peak 0 kW: $1.00 vs $0 | v0.3 (or rather, the calculators don't check the gate at all; the application does). Same for every peak value ≤ 100. |

Reading A1–A3: in each case the calculator *displays* more than the program can pay. A contractor quoting off a calculator overstates the incentive whenever:

- (BAS) `0.5 × cost > $1M` and uncapped > $1M; or
- (Electric tool) rate × qty > 50% of cost.

The Electric-tool case is the common one. A VFD at $0.19/kWh with a cheap install hits it easily: per the smallest witness, any VFD row whose kWh × 0.19 exceeds half its cost.

Reading A4/A5: where the calculator does carry all three caps, the v0.3 encoding of the C&I payout matches ConEd's own math exactly. That's a nice independent check on CE-PAYE/CE-PAY-001.

### A6 in full: v0.3 pays HVAC fuel switching inside NWS areas

Manual p20, §2.2.2 Fuel Switching – HVAC: "To qualify for Fuel Switching incentives, a project must: … 4. Not be located in a Non-Wires Solutions (NWS) area."

v0.3 has no rule that reads this. With `public.zones.coned_jamaica_network = true` and a single `hvac_fuel_switch` measure, `solve.py` still pays CE-PAY-001 = **$1,000,000 in floor, planning and upside**. That's certified, with no intake error. The Fuel Switch workbook (`Inputs!I7`/`I13`) zeroes the incentive for any NWS territory.

The gap is wider than Jamaica:

- The workbook's `List_NWSTerritory` (`Picklists & Lookups!J6:J8`) lists **BQDM, Jamaica, Newtown**.
- v0.3 can only represent Jamaica (`coned_jamaica_network`).

Building electrification (§2.1.2, p16–17) carries no NWS-area exclusion in the manual text, so the fix is scoped to `hvac_fuel_switch`.

Not fixed (v0.3 is frozen). For v0.4 this needs two things:

- An exclusion on CE-PAYE-001 for `rate.commodity == 'electrification'` measures with `rate_id == hvac_fuel_switch` in an NWS area.
- A zone flag for BQDM/Newtown.

**Consequence for this sprint:** the cliff_arb project scenarios in family (a) (C&I + Jamaica NWS + FlexTech) must not contain `hvac_fuel_switch`. arb_cash is checked for this in INCENTIVE_CLIFF_ANALYSIS.md.

## Part B: workbook defects

| # | workbook | cell(s) | defect | evidence | dollar effect |
|---|---|---|---|---|---|
| B1 | Chiller **v27** | `Chiller_Inputs!C48` | "Estimated Total Incentive" is the constant `` ` `` (a stray backtick). v26 had `=IFERROR(IF(OR($C$43="Eligible",…),MIN($C$44*$C$6,$C$7*($C$23+$C$24),1000000),"-"),"-")` | claim `chiller.total.v27` verified (no formula, value "`") | the calculator shows no incentive at all. `D48` still tests and prints "$1,000,000" (claim `chiller.msg.v27`), so the cap message also disagrees with the 2.5M cap used everywhere else |
| B2 | Electric **v27** | `'EC Motors - HVAC Blower Fan'!AA7:AA207` | `INDEX(#REF!,MATCH($B8,#REF!,0))`: `Table14` was deleted; 201 incentive formulas lost their lookup | evaluated: a filled row (U8 = 5,000, V8 = 10,000 kWh) gives **#REF!** in v27 and **$3,500** in v26 | **none downstream (corrected 12-10, Part D):** the sheet is hidden, and Project Summary does not read it, so the error never reaches a total. An earlier version of this row said the summary breaks; it doesn't |
| B3 | Booster pump **v27** | `'Booster Pump Tool'!M9` | `=IF(C7=DATE(2027,1,1),0.45,IF(ISBLANK($C$7),0,IF(AND($C$7>=Picklists!$M$8,$C$7<=Picklists!$M$9),0.45,0.35)))`. The bonus window `M8:M9` is 2024-12-01..2025-05-01 (long past), so 0.45 applies **only to a submission dated exactly 2027-01-01** | evaluated: 2026-12-31 → 0.35, **2027-01-01 → 0.45**, 2027-01-02 → 0.35, 2027-06-01 → 0.35 | every other 2027 submission is priced at the 2026 rate, while every other v27 C&I tool uses 0.45. Almost certainly meant `C7>=DATE(2027,1,1)`. Underpays by 0.10 $/kWh |
| B4 | Electric **v27** | `Measure&Incentive Picklist!I186` | EC motor HVAC blower stays at 0.35 $/kWh while VFDs and evaporator fan control go 0.19 → 0.45 | claim `elec.ecm_blower` | inconsistent; maybe intended (EC motors were already 0.35). Same hidden sheet as B2, not summed: no payout effect |
| B5 | Display case **v27** | `Refrigeration Components!CE7:CE64` | the 2,500,000 cap sits inside the **per-row** MIN; nothing caps the project total (`CE65 = SUBTOTAL(109, …)`) | claim `case.rate.v27` | the project can exceed $2.5M in the calculator. Same class of error as A1/A2 |
| B6 | Energy valve **v27** | `Project Summary!E36` | flat `2500000` for every program, MF included; other v27 tools keep MF at $1M | claim `valve.total.v27` | an MF energy-valve project shows up to $2.5M |
| B7 | Electric **v26 and v27** (pre-existing) | `'Evaporator Fan Control'!Y8:Y207` | row "Error Checks" flag references `#REF!` three times | evaluated: any filled row → #REF! | the error checker can't flag errors on that sheet; no direct dollar effect |
| B8 | Pipe **v26** (pre-existing) | `'Prescriptive Pipe Insulation'!AV7:` | "Filtered Insulation Dropdown" is `INDEX(#REF!,…)` | decompiler | dropdown filtering broken; no dollar effect |
| B9 | HRC/HPC v26 | `Project Info!B82` = 2.5 | the tools page links the file as "version 2.4" | MANIFEST page label vs cell | provenance only |
| B10 | Electric v26 (cosmetic) | `Measure&Incentive Picklist!J169:J173` | air-compressor unit text "Per Compressor", though `'Air Compressor'!S7` computes rate × qty × **HP** (= manual's $250/HP) | formula read | none; fixed in v27 ("Per Horsepower") |

## Part C: the six remaining v27 workbooks (2026-12-10, second pass)

**Method.** `tools/xlsx_lint.py` runs seven checks over the decompiled JSON of every v26/v27 pair:

- L1 REF: a formula containing `#REF!`.
- L2 HOLE: a copied-down formula column with a constant or blank row in the middle, or a v26 formula cell that is a constant in v27.
- L3 DATE_EQ: a date compared with `=` rather than a range.
- L4 EXPIRED: a date window that closed before the program year.
- L5 STALE: a 2026 number (0.19, 0.3, 0.35, 1000000) left in a v27 formula or constant.
- L6 ROW_CAP: a list or validation range that stops short of its table.
- L7 NEW_ERR: a cached error value that v26 did not have.
- L8 LIST_DRIFT: list validations on one column whose source ranges start on the same row of the same column but end on different rows. Read from the raw xlsx, because openpyxl drops x14 (cross-sheet) validations and the decompiler JSON never sees them.

Copied-down runs collapse to one finding. Output: `build/audit/coned_tools/lint.json`.

**Calibration.** On the workbooks Part B already covered, the lint independently re-finds B1 (L2: constant where v26 had a formula), B2 and B7 (L1), B3 (L3 + L4) and B5 (L6 on the cap column). L8 was added after B11 was found by hand, and then re-finds it (`tests/test_xlsx_lint.py`). It misses B4 and B6, which are judgement calls about which rate is right, not structural defects. So a clean lint means "no structural defect of the Part B kind". It does not mean "rates correct".

| workbook | lint hits | read by hand | verdict |
|---|---|---|---|
| DCV | none | rate cells and the cap cell checked against the preview yaml | clean |
| Elevator | none | same | clean |
| Energy valve | L5 ×5 | four of them are the `1000000` Btu→MMBtu / lb→Mlb conversions in the steam rows. One is the `0.3` in `'Chilled Water Pump'!K34`, inside a flow-reduction `MIN`, not a rate | no new defect (B6 stands) |
| Guest-room EMS | L2 ×10, L7 ×1, L5 ×5 | the L2 hits come from a column insert shifting the layout. The `#N/A` comes from the blank template: all 12 dropdown combinations exist in `Table1`, so a filled row resolves. The L5 hits are Btu/Mlb conversions | clean |
| HRC/HPC | L4 ×2, L2 ×1 | it compares against a "2025 LTO Deadlines" window ending 2025-05-31. This is an expired limited-time offer still wired into the tool. It is linked under 2026 Tools and still carries v26-era structure | stale LTO (no 2027 dollar effect found, since the window just never opens) |
| Display case | L2 ×2, L7 ×2, L6 ×1, L8 ×1 | the AE/AG holes come from a column insert. The `AF841:AF868` `#VALUE!` rows sit below the table's end (row 840) and are harmless. The L6 hit is B5 again. **The L8 hit is B11** | **new defect** |

**B11.** In display-case v27, the model dropdown on `Refrigeration Components!F8:F64` (case rows 2 through 58) is a list validation over `'Appliance Database'!$AJ$7:$AJ$415`. Row 1 (`F7`) uses `$AJ$7:$AJ$840`.

- **What is cut off.** 425 of the 834 current models (51%) cannot be selected on any row after the first: every Zero Zone (24), Kysor Warren (52) and Novum (4) model, plus Hussmann 228 (+4 lowercase "hussmann"), Hillphoenix 85 and Arneg 28.
- **Typing doesn't get around it.** The raw sheet XML has `showErrorMessage="1"`, so Excel rejects a typed-in model too.
- **Cause.** In v26, `AJ7:AJ415` was the Manufacturer column. v27 moved Model into AJ and extended the database to row 840, but only F7's validation range was extended.
- **Dollar effect.** A multi-case project whose cases include these manufacturers can't be priced in the calculator past its first row. Nothing is mispaid; the applicant is just stuck.
- **Fix.** Extend the `F8:F64` validation range to `$AJ$7:$AJ$840`. A table reference would be better, since it can't fall out of step again.

**L8 over every v27 tool.** It finds three cases. B11 is above. The other two are in the electric measure tool, and both were already there in v26:

| # | workbook | cell | defect | dollar effect |
|---|---|---|---|---|
| B12 | Electric v26 and v27 | `'Bi-Level Lighting Control'!B7` | row 1's measure list is `'Measure&Incentive Picklist'!$E$140:$E$141`: a blank and "LED Refrigerated Display Case - 5 Foot Luminaire". None of the sheet's six bi-level measures (`E144:E149`) can be picked on row 1; rows 2+ list through `E149` | none if the user starts on row 2; a first-row entry cannot be a bi-level measure at all |
| B13 | Electric v26 and v27 | `'Air Sourced Heat Pump'!B7` | row 1 lists `E32:E35`, rows 2+ list `E32:E36`: "ASHP Single Package or Split System GTE 20 Tons" can't be picked on row 1 | none (use row 2) |

The first L8 draft also flagged four BAS validations and two more electric-tool sheets. On a read, those were different lists that happen to share a source column, starting on different rows, so the check now requires the same start row.

**Drop-day recheck.** `tools/py2027_drop_diff.py` re-tests B1–B7 and B11 on whatever ConEd has live (PATCHED / STILL_PRESENT / MOVED). On the 2026-12-10 copies all eight are STILL_PRESENT (`build/tests/test_py2027_drop_diff.py::test_bug_checks_on_12_10_copies`).

## Part D: live v27.0 payout bugs, and what doesn't reach a payout (2026-12-10)

Travis reported the two bugs below to ConEd on 12-10. I re-verified both against the 12-10 copies (cell reads and
dependency trace, below). B11 (Part C) was held back for the ConEd reply thread and stays tracked by the drop-day
script.

| # | workbook | cells | defect | trace to the payout | dollar effect |
|---|---|---|---|---|---|
| B14 | BAS **v27** | `'2027 Incentive Calc'!D26` | the fossil-fuel rate reads `INDEX(D10:G13, …)`, a second copy of the rate table that v27 did not update: C&I row 10 still holds gas **5** $/therm and steam **80** $/Mlb. The updated row 3 (`E3` = 8, `F3` = 100) feeds nothing on the fuel side. v26 carried the same two copies, both at 5 / 80; the MF and Small Biz rows agree across both copies | `D26` → `D34` (uncapped fuel incentive) → `D38` → `D40 = IFERROR(MIN(D37,D38,D39),0)` → `'Inputs & Savings'!C75` → `Summary!N9`. The caps are applied correctly in `D40`; the rate going in is stale | a C&I BAS project's fuel savings are priced at the 2026 rate: $3/therm and $20/Mlb short (37.5% and 20% under) until a cap binds. Electric is unaffected (`D25` reads row 3) |
| B15 | Electric **v27** | `'Evaporator Fan Control'!W7:W207`, `S8:S207` | (a) `W = MIN(0.19*S, R)` hardcodes **0.19** instead of reading `'Measure&Incentive Picklist'!I167` (0.45, REF-CONTROL-EVAP-FAN-001). (b) `S8 = F8*G8*K8*(1+(1/M7))`: every row from 8 down takes the COP from the row above (`S9` reads `M8`, …, `S207` reads `M206`); only `S7` is right | `W` → `W5 = SUM` → `'Project Summary'!L5` → `L7` (project total). `R` is the 100% per-measure cost cap, intentional per `Updates!B10` ("Added incentive caps, where applicable, to cap incentive at 100% of total measure cost.") | (a) pays 0.19/0.45 = 42% of the intended rate until the cost cap binds. (b) mixed-equipment projects get each row's savings from its neighbour's COP: wrong in either direction, and zero error when every row has the same COP |

**Side effect on the preview yaml.** `coned_rates_v27_preview.yaml` reads `bas.ci.gas` and `bas.ci.steam` from
`E3`/`F3`. Those are the values ConEd evidently intends, but the calculator doesn't pay them (B14). The preview values
stand as the expected PY2027 rates; the calculator is wrong, not the yaml.

**Zero downstream impact.** These `#REF!`s are real, but no live payout reads them. Every one was checked by an exact
dependency search: no formula anywhere in the workbook references the cell or a range containing it. The drop-day
script reports them as inactive, so the Dec 15 diff stays on payout bugs.

| bug / cells | where | why it never reaches a payout |
|---|---|---|
| B2 `'EC Motors - HVAC Blower Fan'!AA7:AA207` (and B4, same sheet) | Electric v27 | hidden sheet; Project Summary sums only Air Compressor, Anti-Sweat, Evaporator Fan and VFD; other sheets name it only in text |
| B8 / `'Prescriptive Pipe Insulation'!AV7:AV1007` | Pipe v26 and v27 | hidden column (filtered dropdown helper); no dependents |
| `'Project Summary'!F49:F55` | Pipe v27 | hidden rows; no dependents |
| `Boiler!AC11:AC12` | Pipe v27 | hidden column; no dependents |
| `Peak_Consump_LF!I106:AN110` (93 cells) | Chiller v27 | hidden sheet; no dependents |

B7 (`'Evaporator Fan Control'!Y8:Y207` error checks) is in a live sheet, but it's a flag column, not a dollar column.
B1 (chiller total) is live.
