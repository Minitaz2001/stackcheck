# installer savings audit (PY2026 rules, frozen v0.1 engine)

72 jobs = 12 real lots x 6 synthetic scopes. Engine facts first, then the band.

clean schedules with a violated edge: 0 (must be 0)

## engine facts per archetype (means over the 12 lots)

| scope | brochure promise | bid floor | bid planning | bid upside | realised (clean) | brochure over-promise | worst single mistake |
|---|---|---|---|---|---|---|---|
| A1 BAS+VFD office | $198,500 | $0 | $30,000 | $150,000 | $146,250 | $52,250 | $123,750 |
| A2 gas controls | $77,100 | $0 | $15,000 | $57,375 | $55,500 | $21,600 | $44,250 |
| A3 electrification | $300,000 | $0 | $40,000 | $240,000 | $235,000 | $65,000 | $205,000 |
| A4 steam envelope | $160,000 | $0 | $25,000 | $129,375 | $126,250 | $33,750 | $107,500 |
| A5 mixed, one failed unit | $92,800 | $0 | $20,000 | $56,250 | $53,750 | $39,050 | $38,750 |
| A6 small account | $26,900 | $0 | $12,500 | $16,312 | $14,750 | $12,150 | $12,500 |

## dollars a single mistake forfeits (engine fact), across all jobs where it can happen

| mistake | jobs where it costs > $0 | mean loss when it bites | max |
|---|---|---|---|
| dob_first_permit_issued (early) | 0/72 | — | $0 |
| equipment_install_start (early) | 54/72 | $108,667 | $260,000 |
| flextech_study_work_start (early) | 72/72 | $23,750 | $40,000 |
| completion_after_oct15 (late) | 54/72 | $108,667 | $260,000 |

## bid accuracy (engine fact): error of each bid figure against the realised clean incentive

| bid figure | mean abs error | mean over-promise | jobs over-promised by > $25k |
|---|---|---|---|
| brochure (fact sheet, no gates) | $37,300 | $37,300 | 24/72 |
| engine upside | $2,969 | $2,969 | 0/72 |
| engine planning | $81,500 | $0 | 0/72 |
| engine floor | $105,250 | $0 | 0/72 |

## the band: installer savings per job (Monte Carlo, 20k draws over jobs x priors)

| channel | p10 | median | mean | p90 |
|---|---|---|---|---|
| forfeiture avoided | $508 | $2,984 | $5,118 | $13,079 |
| mis-promise avoided | $0 | $979 | $3,271 | $9,864 |
| bid labour saved | $214 | $360 | $371 | $545 |
| **total** | **$2,055** | **$6,844** | **$8,760** | **$17,945** |

one installer-year of 20 jobs (priors shared across the year, 5k reps): p10 $96,385, median $162,036, p90 $263,897

## which prior carries the band (swing: mean total with that prior pinned at low vs high)

| prior | low | high | swing |
|---|---|---|---|
| installer_share | $3,011 | $13,735 | $10,724 |
| dispute_share | $5,354 | $9,550 | $4,196 |
| p_early_install | $5,647 | $9,111 | $3,464 |
| late_haircut | $5,734 | $8,851 | $3,117 |
| p_brochure | $5,634 | $8,431 | $2,798 |
| p_late | $6,166 | $8,331 | $2,165 |
| catch | $5,802 | $7,525 | $1,723 |
| p_early_study | $6,528 | $7,739 | $1,211 |
| hours_saved | $6,812 | $7,362 | $550 |
| rate_usd_h | $6,927 | $7,152 | $225 |
| p_early_other | $7,032 | $7,032 | $0 |
