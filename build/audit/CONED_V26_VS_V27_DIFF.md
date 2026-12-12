# ConEd C&I calculators, PY2026 (v26) → PY2027 (v27)

**status: PREVIEW_UNPINNED_UNTIL_DEC15.** Nothing here touches `handoff/` or changes any v0.3 figure.

The PY2027 numbers below come from ConEd's posted v27 workbooks, not from a program manual:

- The PY2027 manual isn't posted. The live `program-manual.pdf` and `program-application.pdf` are byte-identical to the v0.3 pins (PY2026 v1.1).
- The tools-page notice: "Incentive rates will be effective with the release of the Program Manual, scheduled for December 15, 2026, and remain subject to change."
- The v27 workbooks name their own rate source: "Using 2027 BAS Incentive Rates and capping from C&I Program Email" (BAS) and "Based on C&I Email on 2027 rate" (envelope `Results Summary!AQ2`).

Treat every v27 figure as ConEd's working draft until the 12-15 manual lands.

## How this was produced, and what each artifact proves

| step | artifact | what it proves |
|---|---|---|
| fetch | `build/audit/coned_tools/files/` (26 xlsx), `forms/` (4 PDFs), `MANIFEST.json` (URL, rev, bytes, SHA-256 per file), `pairs.json` (12 v26↔v27 pairs, matched by string-cell Jaccard; runner-up ≤ 0.06 for every pair) | what was live on 2026-12-10 |
| decompile | `tools/xlsx_decompile.py` + `tools/xlsx_formula.py` → `coned_tools/json/` (gitignored, regenerable) | every cell, formula AST, table, defined name, validation and DAG. The exact evaluator reproduces Excel's cached value on **100% of ~849k formula cells across all 26 workbooks** |
| diff | `tools/xlsx_diff.py` → `coned_tools/diff/<calc>.json` | coordinate-level change groups (copied-down formulas collapse into one group); sheet renames matched by content |
| claims | `tools/coned_v27_claims.py`, checked by `tools/xlsx_verify_claims.py` | **137/137 cell claims verified** against the raw xlsx with plain openpyxl (independent of the decompiler); 24/24 file hashes match MANIFEST |
| preview | `build/audit/coned_rates_v27_preview.yaml` | 77 v27 entries, each carrying file, sha256, `sheet!cell`, the v26 twin, and verified=true |

Raw diff volume (groups / cells): BAS 35/35, envelope 38/38, chiller 24/26, DCV 11/210, display case 307/4,841, booster 23/23, electric 320/664, elevator 6/11, energy valve 21/21, guest-room EMS 232/295, HRC/HPC 14/22, pipe 305/7,905. Most of the large counts are layout churn: picklist rows shifting by 4 in electric, inserted columns in display case, re-banded rows in pipe. The tables below are the curated subset that moves dollars.

Fuel Switch v26.2 has no v27 counterpart on the page yet. That's absence of a posting, not evidence the measure was dropped.

## 1. C&I energy rates: one uniform step

| calculator | electric $/kWh | gas $/therm | steam $/Mlb | cells (v26 → v27) |
|---|---|---|---|---|
| BAS | 0.35 → **0.45** | 5 → **8** | 80 → **100** | `2026 Incentive Calc!D3:F3` → `2027 Incentive Calc!D3:F3` |
| DCV (row formula) | 0.35 → 0.45 | 5 → 8 | 80 → 100 | `DCV!T17:T216` |
| energy valve | 0.35 → 0.45 | 5 → 8 | 80 → 100 | `2026 Incentive Calc!D3:F3` → `2026-2027 Incentive Calc!D3:F3` (also D10:F10) |
| guest-room EMS | 0.35 → 0.45 | 5 → 8 | 80 → 100 | `Results Summary!P9:R9` constants → refs to the new sheet `2027 Incentive Rate!B3:D3` |
| chiller | 0.35 → 0.45 | – | – | `Picklists & Lookups!C51` → new sheet `Incentive Rate!C2` |
| elevator | 0.30 → 0.45 | – | – | `Summary!J13:J18` |
| display case (C&I) | 0.19 → 0.45 | – | – | `Refrigeration Components!BR7` → `CE7` (58 rows) |
| electric tool, VFDs + evaporator fan control | 0.19 → 0.45 | – | – | `Measure&Incentive Picklist!I158:I163` → `I162:I167` |
| electric tool, EC motor HVAC blower | 0.35 → 0.35 | – | – | `I182` → `I186`: **not raised**, see bugs |

Other C&I rate moves:

- **Envelope:** 0.85 → 1.10 $/kWh, 150 → 250 $/Mlb, 25 → 32.5 $/therm (`Results Summary!AQ5:AQ7`). Film ($1/sqft) and oil ($15/gal) are unchanged.
- **Pipe insulation:** prescriptive ≤2″ 7+2 bonus → 12+0; >2″ 10+2 → 12+0. A new >8″ band at 12 (`Incentive Structure!G15`). Custom 2 → 5 $/therm, and that row moves G15 → G16.
- **HRC/HPC electrification:** C&I categories 4/4a/4a/10 go 120/120/150/70 → **200** each (`Picklists & Lookups!E73:E77`). The LTO column F is unchanged.
- **Air compressor:** 250 → 300. The unit text goes "Per Compressor" → "Per Horsepower" (`I169:J173` → `I173:J177`). The payout formula was already per-HP in v26 (`'Air Compressor'!S7 = rate × qty × HP`), so the v26 label was cosmetic and the effective change is $250 → $300/HP.

## 2. C&I absolute cap: $1M → $2.5M, and where it now sits

Every v27 C&I calculator that carries an absolute cap uses 2,500,000. The structure of the cap is not the same across tools:

| calculator | v26 total formula | v27 total formula |
|---|---|---|
| BAS | `D39 = MIN(D37,D38)`: **no absolute cap at all** | new column K (C&I 2,500,000; MF-MR, AMEEP, SMB 1,000,000); `D39 = VLOOKUP(...,9)`, `D40 = MIN(D37,D38,D39)`, `Inputs & Savings!C75 → D40` |
| DCV | `B12 = MIN(B11, total, 1000000)` | `… 2500000)` |
| energy valve | `Project Summary!E36 = MIN(E34,E35*E30)` | `MIN(E34,E35*E30,2500000)`: **flat 2.5M for every program row, MF included** |
| elevator | `J19 = MIN(SUM, 0.5*I19)` | `MIN(SUM(J13:J18),0.5*I19,2500000)` |
| envelope | `X10 = MIN(sum, cost×cap%, 1000000)` | cap looked up per program from new `Table9[Incentive Cap]` (`BF4:BF7`: MF-MR 1M, AMEEP 1M, C&I **2.5M**, SMB 1M) |
| guest-room EMS | `O9 = MIN(N9+S9, 0.5*E9, 1000000)` | `MIN(energy×rates, $S$9*$E$9, $T$9)`, with S9/T9 from `2027 Incentive Rate!E3:F3` (0.5, 2,500,000) |
| pipe | `Project Summary!G12 = MIN(sum, cap%×cost)`: **no absolute cap** | `Incentive Structure!F3 = 2500000` added (C&I row only) |
| booster pump | `MIN(L7*M9, C23*0.5)` | `MIN(L7*M9, C23*0.5, 2500000)` in the C&I branch |
| display case | per row `MIN(kWh*0.19, 0.5*cost)` | per row `MIN(kWh*0.45, 0.5*cost, 2500000)`: the cap is applied **per case row**, not per project |
| chiller | `C48 = MIN(kWh×rate, cap%×cost, 1000000)` | `C48` is a backtick constant (see bugs); `D48` still tests 1,000,000 |

Two things fall out of this:

- The v26 BAS and pipe calculators never applied the $1M cap that v0.3 encodes (`cap_per_account_year_usd`, manual p8). Section 4 measures that gap.
- v0.3's cap is per account per year. Every calculator caps per project. For one project per account-year the two coincide.

## 3. Multifamily: carried forward, explicitly

- **Labelled as 2026 rates carried forward:**
  - BAS `L4:L5`: "Using 2026 MF Incentive Rate".
  - Chiller `Incentive Rate!H3:H4`: "2026 Incentive rate".
  - Envelope `Results Summary!AU2`: "Based on 2026 Program Mannual".
  - Pipe `Incentive Structure!J17:J25`: "Using 2026 Rate".
- **Energy valve:** MF rows are unchanged and unlabelled.
- **MF absolute cap:** stays 1,000,000 wherever one exists. The exception is energy valve's flat 2.5M, which applies to every program row.

**For v0.3 this means:** nothing in the posted PY2027 tools contradicts the v0.3 MF rate rows (53 `mf_*` rows). The MF side of PY2027 is unknown, not changed.

## 4. Structural changes worth knowing

- **Chiller:** rates moved to a new sheet, `Incentive Rate` (`B2:H4`, keyed to `Picklists & Lookups!I5:I7`). `Chiller_Inputs!C6`/`C7` now XLOOKUP into it.
- **Guest-room EMS:** a "Fossil Fuel Chiller" cooling path is added (new sheet `Fossil Fuel Chiller Calcs`; `Results Summary!G9:J9` now three-way). `Inputs` rows re-numbered (C16 → C14 cooling type, C17 → C18 terminal type). The eligibility gate is now explicit: `Inputs!C6`, and `O9` pays only if "Eligible".
- **Pipe:** C&I prescriptive gains a >8″ band; lookup ranges extended to row 25; the bonus column is retired for C&I. `Component Insulation!AO` ("Coding - Pipe incentive") changes 3 → 4 across 201 cells, matching Custom moving from category 3 to 4.
- **HRC/HPC:** capacity sums change SUBTOTAL → SUMPRODUCT (looks like a units/visibility fix). The declared version moves 2.5 → 2.6 (`Project Info!B82`), though the tools page links the file as "v2.4" for v26: the page and the cell disagree.
- **Electric tool:**
  - `Table14` (the measure/incentive table, `A1:P182`) is deleted; the EC-motor sheet still points at it (bugs §B2).
  - The refrigerated-case LED and bi-level lighting rows are re-ordered.
  - The `Updates` sheet goes hidden → visible.
- **Display case:** labour/material/total-cost columns re-ordered (`R6:U6`); the incentive moves BR → CE; the energy-use-limit term is split into terms A/B/C.

## 5. What would change in a v0.4 C&I rule set if the 12-15 manual matches these tools

A preview, not a plan:

| v0.3 item | v0.3 value | v27 tools value |
|---|---|---|
| `bas_electric`, `custom_electric` | 0.35 | 0.45 |
| `bas_gas`, `custom_gas` | 5 | 8 |
| `bas_steam` | 80 | 100 |
| `vfd_prescriptive`, `refrig_case_replace` | 0.19 | 0.45 |
| `elevator_modernization` | 0.30 | 0.45 |
| `air_compressor` | 250/HP | 300/HP |
| `envelope_*` | 0.85 / 150 / 25 | 1.10 / 250 / 32.5 |
| `pipe_insul_le2in` | 7 | 12 |
| `elec_space_heat_full` | 120 | 200 (HRC tool, Cat 4) |
| `elec_space_heat_phased` | 70 | 200 (HRC tool, Cat 10) |
| `cap_per_account_year_usd` | 1,000,000 | 2,500,000 (and possibly per project rather than per account-year) |

The cap is the one that moves the most money. It's also the one where "per account per year" vs "per project" matters, and the calculators can't answer that.
