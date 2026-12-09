# installer savings audit (PY2026 rules, frozen v0.1 engine)

66 jobs = 11 real lots x 6 synthetic scopes. Engine facts first, then the band.

Excluded (residential class; ConEd C&I does not apply, its Multifamily program is out of scope): 167 PERRY STREET
clean schedules with a violated edge: 0 (must be 0)

## engine facts per archetype (means over the lots in the portfolio)

| scope | brochure promise | bid floor | bid planning | bid upside | realised (clean) | brochure over-promise | worst single mistake |
|---|---|---|---|---|---|---|---|
| A1 BAS+VFD office | $198,500 | $0 | $30,000 | $184,018 | $179,927 | $18,573 | $149,927 |
| A2 gas controls | $78,720 | $0 | $15,000 | $69,278 | $67,233 | $11,487 | $52,233 |
| A3 electrification | $300,000 | $0 | $40,000 | $296,945 | $291,491 | $8,509 | $251,491 |
| A4 steam envelope | $160,000 | $0 | $25,000 | $158,991 | $155,582 | $4,418 | $130,582 |
| A5 mixed, one failed unit | $92,800 | $0 | $20,000 | $66,255 | $63,527 | $29,273 | $43,527 |
| A6 small account | $26,900 | $0 | $12,500 | $17,106 | $15,402 | $11,498 | $12,500 |

## dollars a single mistake forfeits (engine fact), across all jobs where it can happen

| mistake | jobs where it costs > $0 | mean loss when it bites | max |
|---|---|---|---|
| dob_first_permit_issued (early) | 0/66 | — | $0 |
| equipment_install_start (early) | 66/66 | $105,110 | $260,000 |
| flextech_study_work_start (early) | 66/66 | $23,750 | $40,000 |
| completion_after_oct15 (late) | 66/66 | $105,110 | $260,000 |

## bid accuracy (engine fact): error of each bid figure against the realised clean incentive

| bid figure | mean abs error | mean over-promise | jobs over-promised by > $25k |
|---|---|---|---|
| brochure (fact sheet, no gates) | $13,960 | $13,960 | 15/66 |
| engine upside | $3,239 | $3,239 | 0/66 |
| engine planning | $105,110 | $0 | 0/66 |
| engine floor | $128,860 | $0 | 0/66 |

## the band: installer savings per job (Monte Carlo, 20k draws over jobs x priors)

| channel | p10 | median | mean | p90 |
|---|---|---|---|---|
| forfeiture avoided | $318 | $2,603 | $3,733 | $8,514 |
| mis-promise avoided | $0 | $845 | $1,199 | $2,838 |
| bid labour saved | $193 | $320 | $327 | $473 |
| **total** | **$1,575** | **$4,371** | **$5,260** | **$10,097** |

one installer-year of 20 jobs (priors shared across the year, 5k reps): p10 $57,257, median $98,628, p90 $164,750

### scaled to ConEd's actual mean C&I incentive ($82.4k per participant, CED 2021-2025; synthetic scopes realise $128,860, so x0.64)

per job: p10 $1,128, median $2,910, mean $3,482, p90 $6,579. installer-year: p10 $38,936, median $65,537, p90 $107,711. The real book is right-skewed, so its median job is smaller than $82k and its tail larger; a flat scale keeps the synthetic shape.

## which prior carries the band (swing: mean total with that prior pinned at low vs high)

| prior | low | high | swing |
|---|---|---|---|
| installer_share | $1,736 | $7,481 | $5,745 |
| late_haircut | $2,215 | $6,236 | $4,020 |
| p_late | $2,774 | $5,566 | $2,792 |
| p_early_install | $3,386 | $5,454 | $2,068 |
| dispute_share | $3,262 | $4,833 | $1,570 |
| catch | $3,112 | $4,202 | $1,090 |
| p_brochure | $3,367 | $4,414 | $1,047 |
| p_early_study | $3,638 | $4,395 | $757 |
| hours_saved | $3,690 | $4,190 | $500 |
| rate_usd_h | $3,815 | $3,950 | $135 |
| p_early_other | $3,890 | $3,890 | $0 |
