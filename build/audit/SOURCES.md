# sources for the installer savings audit

Every prior in `installer_savings.py` is listed here with what backs it. "No data" means I searched and found nothing
better than judgement; those are the questions to ask installers at the 2027 update.

## round 3: ConEd's own filings (12-09)

- **Job size, calibrated.** CECONY Clean Energy Dashboard scorecard (Q3 2026 filing, xlsx), C&I programs
  CE-E-M-C-3N, CE-G-M-C-3N, CE-E-M-C-3N1. Incentives & services / participants acquired:

  | year | electric | gas | fuel-switch | total | participants | $/participant |
  |---|---|---|---|---|---|---|
  | 2021 | $32.3M | $10.8M | - | $43.1M | 637 | $68k |
  | 2022 | $14.2M | $11.2M | $0.0M | $25.4M | 436 | $58k |
  | 2023 | $26.8M | $5.9M | $0.4M | $33.2M | 571 | $58k |
  | 2024 | $33.4M | $12.7M | $5.2M | $51.3M | 314 | $163k |
  | 2025 | $32.0M | $6.4M | $1.8M | $40.2M | 388 | $104k |

  2021-25: $193.2M over 2,346 participants = $82.4k mean (a customer on both fuels counts twice, so per-project
  mean is somewhat higher). The six synthetic scopes realise $128.9k mean, so the audit now also prints the band
  scaled x0.64. ConEd runs 300-640 C&I participants a year, not ~150 as the external review inferred from a $16.7M/yr
  spend figure, which these numbers contradict (C&I spends $25-51M/yr).
- ConEd SEEP 2019-2025 (filed 10/01/2024): C&I = >100 kW, 50% cap on eligible-measure cost, $1M/account/yr (now
  $2.5M for PY2027); "typical project life cycles are under eight months", lengthening with custom/complex jobs and
  supply chain; NTG for downstream C&I 72.7% (DNV PY2021-22); independent third-party QA/QC on-site/virtual
  inspections for C&I; Better Factoring pilot (lower contractor factoring costs on utility incentives) paused Q3 2024.
- ConEd 2026-2030 Non-LMI EE/BE Updated Implementation Plan (Mar 2026): C&I incentive budget $42.5M electric +
  $8.4M gas in 2026, rising to $70.7M + $14.0M in 2030; delivered by an in-house ConEd team; customers 100-300 kW can
  choose Small Biz instead.
- ConEd/National Grid Multifamily manual (Mar 2026, v1.1): 5+ dwelling units per building; installation windows from
  NTP of 3/6 months (EE prescriptive/custom), 12/24 (electrification), cancellation on a miss unless extended; 30-day
  pre-inspection cure; no extensions past Dec 31 2030. Much harder clocks than C&I: material for a future MF channel.
- DNV/NMR, Mass Save C&I Custom Pathway Process Study (Apr 2024, n=78 participants): ~94% of custom electric
  applications are "small" (<250 MWh) while 50-60% of savings come from large ones (right skew confirmed); 29% of
  projects originated in broken, failed or aging equipment (the failed-equipment gate is not an edge case);
  timeline was the lowest-rated aspect. And: "some PAs require ... approval prior to purchasing and installing
  equipment, while other PAs ... do not require authorization prior to purchase". Correction below.
- Correction: the pre-approval forfeiture rule is common (ConEd, Focus, SFPUC, Pepco, MidAmerican, Ameren, PG&E), not
  universal; some Mass Save PAs don't require it.
- Misfiled upload: DocRefId {50089699-...} is NYSEG/RG&E's 2019-2025 SEEP (upstate), not ConEd's. Not used.

## revision after external review (12-09)

- Mixed-use input error: 521 E 72 and 3119 Webster have PLUTO res_area > 0, so CE-ELIG-002 needs a per-measure
  scope_share; the audit left it null and the engine paid $0. That, not multifamily, was most of the old $30k gap.
  Now scope_share = PLUTO non-residential floor share (0.72, 0.92). Gap: $30.2k -> $14.0k per job.
- Cap base settled from the manual already in the corpus (pp30-31, "Project Costs and Invoicing Requirements"):
  eligible = materials, equipment, direct contracted labor, mobilization, startup testing/commissioning,
  decommissioning/demolition; ineligible = design, permits, project management, warranty, separate training,
  in-house labor, shipping (unless in scope), taxes. The engine's narrow reading is correct; the Cadmus 18-31% is
  the size of the fact-sheet user's error, not an ambiguity. (The PY2027 webinar footnote says "50% of total project
  cost"; the manual's definition governs.)
- Inspection true-up: Con Edison-VGS-0107 (June 2023, PY2021 impact evaluation): realization 93% MWh, 98% MW, 97%
  MMBtu; non-lighting electric 96% MWh / 97% MW. And these are portfolio-level ex-post adjustments after payment,
  not cuts to a contractor's check. Dropped as a proposed channel; real check cuts come from inspection mismatches
  and unapproved scope changes, for which no rate exists.
- PY2027 (ConEd C&I launch webinar, Oct 2026): 2027 rates guaranteed for completion by Oct 15 2027; a Project
  Completion Plan can request the 2027 rates through Oct 15 2029 ("for consideration", not automatic); account cap
  $1M -> $2.5M; simplified electrification up to 186%; Scope of Work Change Form + new NTP before any changed work.
  Under PY2027 the late channel becomes "failed to file or get a PCP", so p_late / late_haircut are PY2026-only.
- Clean Heat 2025 Annual Report: for 2026-2030 Clean Heat is 1-4 family only; larger multifamily and commercial heat
  pumps go to utility programs (ConEd C&I).

## is the engine wrong where it disagrees with the fact sheet?

No. The fact-sheet ("brochure") figure is rate x quantity with the 50% cap and no eligibility checks. The gap to the
engine's realised figure, attributed by switching gates off one at a time over the first 72-job run:

| cause | $/job | source the engine cites |
|---|---|---|
| multifamily lots excluded from C&I | 27,167 | ConEd C&I manual 2026 p8: C&I accounts are non-residential "except for those associated with multifamily buildings" |
| failed equipment not incentivised | 4,167 | manual p9 (gate D12): failed / non-functional equipment gets no C&I or NWS incentive unless gut renovation |
| 50% cap measured on eligible-measure cost, not total project cost | 4,067 | manual p8: "cannot exceed 50% of the customer's project cost for eligible measure(s)" |
| electric measures need an account over 100 kW | 1,900 | manual p9: account "over 100 kW average peak demand on a rolling 12- month basis" |

The multifamily row was an audit error, not an engine error: those lots go to ConEd's Multifamily program, which the
engine does not model, so they are now out of the portfolio. The cap-base row is a genuine reading choice: whether soft
costs (general conditions, permits) count as "project cost for eligible measure(s)" is not settled by the text, and the
engine takes the narrower reading in every mode, including upside. Worth asking ConEd at the 2027 update.

## forfeiture by sequencing

- The rule is common, not ConEd-specific (but not universal; see round 3): equipment ordered or installed before pre-approval is ineligible at Focus
  on Energy, SFPUC, Pepco, MidAmerican, Ameren Illinois and PG&E (their program manuals and terms). ConEd: the manual's
  Notice to Proceed and pre-inspection requirement.
- Incidence, the only number found: Navigant/APPRISE/SERA, *Process Evaluation for Con Edison's C&I Incentive Programs
  2009-2011* (Dec 2013), p52-53. About 6% of applications discontinued (422 electric, 11 gas); "Project Already
  Completed" = 19 electric + 6 gas, about 0.37% of the ~6,700 applications, which "prevents participation because there
  could be no pre-installation inspection". This is a lower bound: a job that forfeited knowingly never applies.
  -> `p_early_install` triangular(0.37%, 1.5%, 5%).
- The survivors the ConEd floor misses: Research Into Action, *Process Evaluation: Existing Facilities Program*
  (NYSERDA, Feb 2012), s4.2. Among non-participant end users who knew the program (n=55), 25% rated "not aware of the
  program at the time of installation" a primary or secondary barrier, and 31% "had not installed qualifying
  equipment". So installing first and losing the incentive is common among people who never apply. It is not an
  installer-run in-pipeline rate, though: these customers never engaged a program at all, which is why the high end
  stays at 5% rather than 25%.
- FlexTech study-before-application: no incidence data. Navigant, *Process Evaluation: FlexTech Program* (NYSERDA,
  2014; PY2011-12 pipeline, 67 qualitative interviews) has no forfeiture count. What it does say: under 2014 rules the
  consultant "may proceed" only once NYSERDA issues the purchase order (App. B-3); initiation "can take a few months or
  more" and slow approval is participants' "biggest frustration" (s3.2.2), i.e. the pressure to start early is real;
  application-to-report runs about 10 months (4 for PLCPs, 15 for feasibility by independent providers); partial
  participants all blamed their own capital or timelines, none the program. -> `p_early_study` (0.5%, 3%, 8%) stays
  judgement. Note the 2014 trigger (PO) differs from the current gate the engine encodes; the engine follows the
  current PON, not this report.
- Late completion: no incidence data. The same 2013 evaluation reports pre-installation to completion averaging 74
  days (max 411), and trade allies asking for deadline flexibility, which ConEd says it grants. -> `p_late` and
  `late_haircut` stay judgement; the manual says late projects "may be reduced" with no published amount.

## paperwork errors (context, not a savings channel)

NYS Clean Heat 2022 annual report: error rate on applications 47% in Q1 to 39% in Q4, 42% for the year (non-ConEd
utilities); errors are corrected, not forfeited, and an uncorrected application is cancelled after the deadline.

## what the engine cannot see

- Offer vs paid: ConEd's application says the final incentive is set from inspection and may differ from the estimate.
  Navigant's 2019 Large C&I evaluation (PY2017) found evaluated realization rates of 92% kWh, 80% kW, 74% therms. Those
  are evaluation findings after payment, not payment haircuts, but they show claimed quantities run high. The engine
  pays on the quantity entered, so neither it nor the brochure covers this; it is a risk on top of the band.
- ICAP: abatement base = post-completion tax minus 115% of initial tax (19 RCNY 36-10, DOF rules adopted 2025-09-18
  in the corpus), and the project must spend at least 30% of taxable assessed value (IBO, *An Evaluation of ICAP*,
  Aug 2025). On the 11 lots only 2 of 66 jobs clear the 30% bar (the electrification scope on the two warehouses), and
  a retrofit rarely raises the assessment 15%. ICAP is worth about $0 to energy-retrofit installers at these sizes;
  the channel is real only for gut renovations.

## labour and soft costs

Cadmus for NYSERDA, *Energy Efficiency and Electrification Soft Costs in the NY Market* (2024; 2019/2021 waves agree):
- Downstate burdened labor rates (Table A-3/A-8): administrative $76/h, marketing and bid $101/h, design $110/h
  (BLS NYC cost-estimator median ~$40/h unburdened agrees after the 66% downstate adjustment and overhead).
  -> `rate_usd_h` (75, 100, 120), up from (55, 75, 110).
- Commercial bid preparation (Table 35, VRF retrofit, n=69): mean $4,228, IQR $1,012-6,040, i.e. about 10-60 h, mean
  ~42 h at $101. Building management systems (n=9): mean $8,269. Saving 1-6 h of that on the incentive arithmetic is
  -> `hours_saved` (1, 3, 6), now a share of a measured total rather than a free guess.
- Soft-cost multiplier. Cadmus counts installation labor as soft, so it doesn't map one-to-one. Non-install soft
  costs (design, marketing/bid, permits, QA, hiring) on top of installed cost: VRF $28.4k on $154.2k = 18%; lighting
  roughly 31% (smaller sample). -> `SOFT` 1.15 -> 1.18. This is also the size of the cap-base ambiguity: if ConEd
  counts those costs in "project cost for eligible measure(s)", the 50% cap base grows 18-31%, not 15%.
- Downstate permitting runs more than double upstate (VRF: $10.0k vs $4.6k).

## no numbers, read anyway

NYSERDA *Small Commercial Energy Efficiency Program Market and Process Evaluation* (2014): paperwork described as
long and tedious for small owners; no cancellation or forfeiture counts (its sample dropped cancelled projects).

## installer share of a lost incentive

No data. Contractor-risk guides say "net of rebate" pricing puts the shortfall on the contractor unless the contract
says otherwise. This prior carries more of the band than any other; it is the first question for installers.
