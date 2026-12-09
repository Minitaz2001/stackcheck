# installer savings audit (PY2026 rules, frozen v0.1 engine)

66 jobs = 11 real lots x 6 synthetic scopes. Engine facts first, then the band.

Excluded (residential class; ConEd C&I does not apply, its Multifamily program is out of scope): 167 PERRY STREET
clean schedules with a violated edge: 0 (must be 0)

## engine facts per archetype (means over the lots in the portfolio)

| scope | brochure promise | bid floor | bid planning | bid upside | realised (clean) | brochure over-promise | worst single mistake |
|---|---|---|---|---|---|---|---|
| A1 BAS+VFD office | $198,500 | $0 | $30,000 | $160,909 | $156,818 | $41,682 | $132,273 |
| A2 gas controls | $77,100 | $0 | $15,000 | $61,227 | $59,182 | $17,918 | $46,909 |
| A3 electrification | $300,000 | $0 | $40,000 | $258,182 | $252,727 | $47,273 | $220,000 |
| A4 steam envelope | $160,000 | $0 | $25,000 | $138,864 | $135,455 | $24,545 | $115,000 |
| A5 mixed, one failed unit | $92,800 | $0 | $20,000 | $59,545 | $56,818 | $35,982 | $40,455 |
| A6 small account | $26,900 | $0 | $12,500 | $16,659 | $14,955 | $11,945 | $12,500 |

## dollars a single mistake forfeits (engine fact), across all jobs where it can happen

| mistake | jobs where it costs > $0 | mean loss when it bites | max |
|---|---|---|---|
| dob_first_permit_issued (early) | 0/66 | — | $0 |
| equipment_install_start (early) | 54/66 | $108,667 | $260,000 |
| flextech_study_work_start (early) | 66/66 | $23,750 | $40,000 |
| completion_after_oct15 (late) | 54/66 | $108,667 | $260,000 |

## bid accuracy (engine fact): error of each bid figure against the realised clean incentive

| bid figure | mean abs error | mean over-promise | jobs over-promised by > $25k |
|---|---|---|---|
| brochure (fact sheet, no gates) | $29,891 | $29,891 | 19/66 |
| engine upside | $3,239 | $3,239 | 0/66 |
| engine planning | $88,909 | $0 | 0/66 |
| engine floor | $112,659 | $0 | 0/66 |

## the band: installer savings per job (Monte Carlo, 20k draws over jobs x priors)

| channel | p10 | median | mean | p90 |
|---|---|---|---|---|
| forfeiture avoided | $234 | $1,963 | $3,228 | $8,073 |
| mis-promise avoided | $0 | $853 | $2,570 | $6,771 |
| bid labour saved | $154 | $258 | $266 | $390 |
| **total** | **$1,518** | **$4,501** | **$6,064** | **$12,135** |

one installer-year of 20 jobs (priors shared across the year, 5k reps): p10 $64,864, median $112,782, p90 $189,504

## which prior carries the band (swing: mean total with that prior pinned at low vs high)

| prior | low | high | swing |
|---|---|---|---|
| installer_share | $1,947 | $8,833 | $6,887 |
| late_haircut | $3,112 | $6,513 | $3,401 |
| dispute_share | $3,184 | $6,547 | $3,363 |
| p_late | $3,585 | $5,946 | $2,362 |
| p_brochure | $3,408 | $5,650 | $2,242 |
| p_early_install | $4,102 | $5,852 | $1,750 |
| catch | $3,857 | $4,798 | $942 |
| p_early_study | $4,277 | $5,034 | $757 |
| hours_saved | $4,379 | $4,754 | $375 |
| rate_usd_h | $4,469 | $4,634 | $165 |
| p_early_other | $4,529 | $4,529 | $0 |
