> **Demo, 2026-12-11.** Public block: 290 Bergen St's own records (PLUTO 26v3 via `stackcheck fetch 3003880021`, owner fields never fetched). Zone and zoned capacity: `stackcheck x485 prefill` from the uapcap database. Everything in `private` (99 rental units, 20 affordable at 80% weighted AMI, commencement 2024-03-01) is **synthetic**: nothing here is known about the real project.

# stackcheck dossier

290 BERGEN STREET · BBL 3003880021 · as of 2026-12-10 · rules x485-v0.3

## before you rely on this

Get ConEd's written confirmation that the FlexTech study is a separate project before filing the FlexTech application (ConEd's same-project clause says "applied for").

Send 12 months of ConEd bills to unlock the electric-measure estimate (A-CE-PEAK-ACCOUNT).

ConEd's Small and Medium Business program is an alternative this tool does not model; a $0 C&I electric line is not $0 utility eligibility.

## the stack

The scenario floor includes every supplied event date. Planning uses the rules as encoded. Upside applies the favorable readings listed below.

| program | floor | planning | upside |
|---|---|---|---|
| ConEd C&I incentive (CE-PAY-001) | $0 (pending) | $0 (pending) | $0 (pending) |
| ConEd Jamaica NWS bonus (CE-NWS-001) | — | — | — |
| NYSERDA FlexTech cost-share (FT-PAY-001) | $0 (pending) | $0 (pending) | $0 (pending) |
| ConEd AMEEP-E electrification (MF-PAYE-001) | $0 (pending) | $0 (pending) | $0 (pending) |
| ConEd MFEEP-E electrification (MF-PAYM-001) | $0 (pending) | $0 (pending) | $0 (pending) |
| **incentive stack** | **$0** | **$0** | **$0** |

## RPTL 485-x (ANNY): opt-in module, no dollars in the stack

485-x eligibility, the obligations it brings at the 100 and 150 unit lines, and where it meets ICAP, ConEd, AMEEP, LL97 and the zoning UAP. The exemption amount is not computed (it needs the post-completion assessed value). Upside readings: A-X485-S1, A-X485-UAP-DOUBLE, A-X485-YEAR, A-X485-COMPLETE.

| rule | what | floor | planning | upside | values |
|---|---|---|---|---|---|
| ANNY-WIN-001 | Commencement after 2022-06-15 and on or before 2034-06-15 (eligible multiple dwelling) | yes | yes | yes |  |
| ANNY-WIN-002 | Completion (first certificate of occupancy for all residential areas) on or before 2038-06-15 | pending | pending | yes |  |
| ANNY-APP-001 | 485-x application filed not later than one year after the completion date | pending | pending | pending |  |
| ANNY-CLS-001 | Statutory rental class of the eligible site (modest / large / very large; a 150+ site in Zone A or B is both large and very large) | yes | yes | yes | class modest; units_over_99 0 |
| ANNY-AFF-001 | The affordability option the site's class requires is met (B: 20% of units, 80% weighted AMI; A: 25%, 80%, or 60% for a very large site) | yes | yes | yes | required_share 0.2; required_max_wami 0.8; share_485x_only 0.202; share_all_affordable 0.202 |
| ANNY-ELIG-001 | 485-x eligible: windows met and the required affordability option satisfied | pending | pending | pending |  |
| ANNY-WAGE-001 | Construction wage floor: an eligible site of 100 or more units pays at least $40/hr (escalating 2.5% each July 1 from 2025); 150+ in Zone A $72.45, Zone B $63.00 (or 65% / 60% of the greatest prevailing rate, if lower) | no | no | no | tier base; base_floor_usd_per_hr 42.025; zone_a_ceiling_usd_per_hr 76.1178; zone_b_ceiling_usd_per_hr 66.1894 |
| ANNY-BSW-001 | Building service employees: prevailing wage applies to an eligible multiple dwelling of 30 or more units | yes | yes | yes |  |
| ANNY-FEE-001 | Filing fee the agency may require, per dwelling unit, at most: $3,000 (6-10 rental), $4,000 (12-99), $5,000 (100+); no bracket covers an 11-unit rental site | yes | yes | yes | max_fee_per_unit_usd 4000; max_fee_usd 396000 |
| ANNY-CLIFF-001 | At 100 units the site takes on the construction wage and the affordable share rises from 20% to 25% of units | no | no | no | units_over_99 0; required_share_at_99 0.2; required_share_here 0.25 |
| ANNY-ZON-001 | Zoned capacity crosses a 485-x unit line: UAP floor area takes the site from 99 or fewer units to 100 or more | no | no | no |  |
| STK-ANNYICAP-001 | 485-x and ICAP cannot both apply: a 485-x building receives no other real property tax exemption or abatement | yes | yes | yes |  |
| STK-ANNYCONED-001 | New construction: the ConEd C&I and multifamily programs this tool models open only once the building exists; LL97 and those programs are the retrofit horizon | yes | yes | yes |  |
| STK-ANNYAMEEP-001 | AMEEP after completion: a 485-x regulatory agreement is not on ConEd's Table 3 proxy list; the rent-roll route needs 25% of units at or below 80% AMI | yes | yes | yes | affordable_share 0.202; may_clear_rent_roll false |
| STK-ANNYLL97-001 | LL97 pathway of a 485-x building: rent-regulated share over 35% -> Article 321 (prescriptive measures); 1 unit to 35% -> Article 320 limits from 2026; never the 2035 income-restricted extension | yes | yes | yes | regulated_share 0.202; regulated_share_floor 0.202; pathway article_320_from_2026 |
| STK-ANNYUAP-001 | UAP and 485-x on one site: whether one affordable unit counts toward both is not stated; planning counts UAP units once | no | no | no | share_counted_once 0.202; share_counted_twice 0.202 |

## LL97 exposure (beside the stack, never netted)

| rule | what | verdict | amount |
|---|---|---|---|
| LL97-PEN-001 | Maximum annual excess-emissions penalty, 2024-2029 limits | no | — |
| LL97-PEN-003 | Maximum annual excess-emissions penalty, 2030-2034 limits (projection at current energy use) | no | — |
| LL97-PEN-002 | Late-report penalty | no | — |

## why the three numbers differ

| rule | mode | assumption | basis |
|---|---|---|---|
| CE-WIN-001 | floor | undated_application_not_counted | Strict floor: only a dated filing counts; 'you can still file' is a planning reading (D9/D11). |
| CE-NWS-004 | upside | install_ready_not_known_late | Outcome deadline 2027-05-01 not yet evidenced; upside assumes the project is ready in time unless a date already shows it is not (parallel to CE-PAY-001's completion_reduction_not_applied). |
| FT-WIN-001 | floor | undated_application_not_counted | Strict floor: only a dated filing counts; 'you can still file' is a planning reading (D9/D11). |
| ICAP-WIN-001 | floor | undated_prelim_not_counted | Strict floor: only a dated filing counts; 'you can still file' is a planning reading (D9/D11). |
| ICAP-WIN-001 | floor | undated_permit_not_counted | Strict floor: an undated permit is not known to fall before the cutoff. |
| ANNY-WIN-002 | upside | completes_in_time | Upside: a project not yet completed is assumed to receive its first CO by 2038-06-15 (A-X485-COMPLETE). |

## what to find out next

ranked by the upside-minus-floor dollars of the program lines each input holds (an attribution, not a marginal value: two inputs holding one line each carry its whole gap). 27 more in the JSON output.

| input | holds | gap | missing in | what it is |
|---|---|---|---|---|
| `private.building.new_construction` | CE-PAY-001, MF-PAYE-001, MF-PAYM-001 | — | floor, planning, upside |  |
| `private.events.equipment_install_complete` | CE-PAY-001, MF-PAYE-001, MF-PAYM-001 | — | floor, planning, upside | 100% of incentivized measures installed and operational |
| `private.multifamily.min_units_per_building` | MF-PAYE-001, MF-PAYM-001 | — | floor, planning, upside | residential dwelling units in the smallest participating building (manual p9: five or more in each) |
| `private.coned_account.account_class` | CE-PAY-001 | — | floor, planning, upside |  |
| `private.events.coned_application_submitted` | CE-PAY-001 | — | floor, planning | complete C&I application package submitted |
| `private.multifamily.affordable_proxy_documented` | MF-PAYE-001, MF-PAYM-001 | — | floor, planning, upside | an active regulatory agreement / Table 3 proxy document (HUD, DHCR contract, LIHTC >=50%, HPD, HDFC deed, Mitchell-Lama...) |
| `private.multifamily.hdfc_coop` | MF-PAYE-001, MF-PAYM-001 | — | floor, planning, upside | v0.2/v0.3 (2026-12-09): multifamily program facts (ConEd MFEEP / AMEEP / AMEEP-E). Every leaf null = UNKNOWN. |
| `private.multifamily.rent_roll_share_units_le_80ami` | MF-PAYE-001, MF-PAYM-001 | — | floor, planning, upside | share (0-1) of units whose rent implies household income <= 80% of AMI/SMI (whichever higher) at 30% of income, from the AMEEP rent-roll… |
| `private.building.existing_equipment_fully_operational` | CE-PAY-001 | — | floor, planning, upside |  |
| `private.building.gut_renovation` | CE-PAY-001 | — | floor, planning, upside |  |
| `private.building.is_multifamily_per_coned` | CE-PAY-001 | — | floor, planning, upside | per ConEd Multifamily EE Program Manual definition (not in v0.1 corpus) |
| `private.coned_account.directly_metered` | CE-PAY-001 | — | floor, planning, upside |  |
| `private.coned_account.rolling12_avg_peak_kw` | CE-PAY-001 | — | floor, planning, upside | per ACCOUNT, from 12 months of ConEd bills |
| `private.events.mf_ntp_issued` | MF-PAYE-001, MF-PAYM-001 | — | floor, planning, upside | multifamily Implementation Contractor issues the Notice to Proceed (installation clock starts, manual Table 2) |
| `private.coned_account.gas_service_class` | CE-PAY-001 | — | floor, planning, upside | e.g. 'SC-14' or 'negotiated' |

## points of no return

FATAL edges: taking the later step before the earlier one forfeits the rule. OPEN = not both dated yet; the strict floor counts the rule only once every FATAL edge is SATISFIED.

| status | must come first | then | rule | effect |
|---|---|---|---|---|
| OPEN | coned_piol_signed (?) | equipment_install_start (?) | CE-PAY-001 | Equipment installed before the signed Preliminary Incentive Offer Letter is returned forfeits the incentive. |
| OPEN | coned_pre_inspection_complete (?) | equipment_install_start (?) | CE-PAY-001 | Work may not begin until ConEd's pre-inspection of existing conditions is complete. |
| OPEN | coned_ntp_issued (?) | equipment_install_start (?) | CE-PAY-001 | Work may not begin until ConEd sends the Notice to Proceed. |
| OPEN | mf_ntp_issued (?) | equipment_install_start (?) | MF-PAYE-001 | New equipment cannot be installed before a Notice to Proceed is issued. |
| OPEN | mf_ntp_issued (?) | equipment_install_start (?) | MF-PAYM-001 | New equipment cannot be installed before a Notice to Proceed is issued. |
| OPEN | flextech_application_complete (?) | flextech_study_work_start (?) | FT-PAY-001 | Study work completed before NYSERDA receives the complete application (application, Scope of Work, schedule and budget) is ineligible for cost-share. |
| DEAD | coned_nws_pre_mv_complete (?) | equipment_install_start (?) | CE-NWS-001 | Custom NWS pathway: installation may not start before NWS pre-installation measurement is completed or waived (bonus is lost, base C&I incentive unaffected). |
| DEAD | mf_ntp_issued (?) | equipment_install_start (?) | MF-PAYP-001 | New equipment cannot be installed before a Notice to Proceed is issued. |
| DEAD | mf_ntp_issued (?) | equipment_install_start (?) | MF-PAYC-001 | New equipment cannot be installed before a Notice to Proceed is issued. |
| DEAD | icap_preliminary_filed (?) | dob_first_permit_issued (?) | ICAP-SEQ-001 | No ICAP benefits for any construction work whose first building permit issued before the preliminary application was filed (statute: 'on or before'). Irreversible. |

## deadlines

| rule | deadline | dates | floor | planning | upside |
|---|---|---|---|---|---|
| CE-WIN-001 | Program Year 2026 rates and conditions: applications first submitted 2026-01-01 .. 2026-12-31 | 2026-01-01, 2026-12-31 | pending | yes | yes |
| CE-TIME-001 | Completion by 2026-10-15 to guarantee 2026 incentive rates | 2026-10-15 | pending | pending | pending |
| CE-NWS-004 | Jamaica NWS bonus deadlines: apply by 2026-12-31, ready for post-inspection by 2027-05-01 | 2026-12-31, 2027-05-01 | pending | pending | yes |
| FT-WIN-001 | Application window open (first-come, first-served, subject to funds) | 2030-12-31 | pending | yes | yes |
| FT-TIME-001 | Study must be completed within two years of the PO |  | no | no | no |
| ICAP-WIN-001 | Preliminary applications accepted until 2029-03-01; no benefits for work under permits issued after 2029-04-01 | 2029-03-01, 2029-04-01 | pending | yes | yes |

## traps that apply

| rule | verdict | trap | source |
|---|---|---|---|
| MF-TRAP-001 | pending | Routing trap: an AMEEP-eligible building filed under market-rate MFEEP gives up the affordable cap (85% vs 70% of project cost) and comprehensive pathway | coned_mf_factsheet_2026 p2: "All MFEEP (market rate) project incentives will be capped at 70% of the project cost and all AMEEP (affordable housing) project incentives will be capped at 85% of project cost." |
| ICAP-EXCL-001 | yes | Residential share of rentable SF >= 20% bars ICAP entirely; < 5% is ignored | rptl_489_cccccc p1: "No abatement benefits under this title shall be granted for construction work for residential purposes, or for work on a structure or building where twenty percent or more of the total rentable…" |
| ICAP-SEQ-002 | pending | TRAP: no-permit work needs a notarized architect/engineer letter within 30 days of construction start | rptl_489_cccccc p1: "a notarized letter from the project's architect or engineer notifying the department of this fact shall be filed within thirty calendar days of the commencement of construction." |
| ICAP-MIN-001 | pending | Minimum required expenditure: 30% of taxable AV within 4 years of the first permit; typical retrofits fall short | rptl_489_bbbbbb p1: "the minimum required expenditure is thirty percent of the property's taxable assessed value in the tax year with a taxable status date immediately preceding the issuance of the first building permit" |
| ANNY-BSW-001 | yes | Building service employees: prevailing wage applies to an eligible multiple dwelling of 30 or more units | rptl_485x p1: "(i) an eligible multiple dwelling containing less than thirty dwelling units" |
| STK-EXCL-001 | pending | Same-project clause: FlexTech study and ConEd C&I measures counted as distinct projects; confirm with ConEd in writing before filing FlexTech | coned_ci_manual_2026 p8: "The customer, or any other entity, must not have applied for or received an incentive from the New York State Energy Research and Development Authority (NYSERDA), Con Edison or another…" |
| STK-ANNYICAP-001 | yes | 485-x and ICAP cannot both apply: a 485-x building receives no other real property tax exemption or abatement | rptl_485x p1: "An eligible multiple dwelling receiving ANNY Program benefits shall not receive any exemption from or abatement of real property taxation under any other law." |

## sequencing risks (not fatal)

| status | first | then | rule | effect |
|---|---|---|---|---|
| OPEN | coned_application_submitted | coned_piol_issued | CE-PAY-001 | PIOL is issued after ConEd reviews the complete application package. |
| OPEN | coned_piol_issued | coned_piol_signed | CE-PAY-001 | PIOL expires 30 days after issue if not returned. |
| OPEN | coned_piol_signed | coned_pre_inspection_complete | CE-PAY-001 | Pre-inspection is scheduled after the signed PIOL names a site contact. |
| OPEN | coned_pre_inspection_complete | coned_ntp_issued | CE-PAY-001 | NTP follows the post-pre-inspection review. |
| OPEN | equipment_install_complete | coned_completion_submitted | CE-PAY-001 | Completion paperwork only after 100% of incentivized measures are installed. |
| OPEN | flextech_po_issued | flextech_study_work_start | FT-PAY-001 | Work begun before the Purchase Order is issued is at the customer's own risk; NYSERDA is not committed until the PO. |
| OPEN | construction_start | icap_no_permit_letter_filed | ICAP-SEQ-002 | Letter must follow commencement and land within 30 calendar days (deadline output below). |
| OPEN | x485_completion | x485_application_filed | ANNY-APP-001 | The application is filed against a completed building; filing before the CO is not contemplated by 17(a). |

## verdicts and their sources

| rule | planning | flag | source |
|---|---|---|---|
| CE-PAY-001 | pending | DETERMINISTIC | coned_ci_manual_2026 p8: "Prescriptive and custom incentives cannot exceed 50% of the customer's project cost for eligible measure(s) and 100% of each measure cost." |
| CE-NWS-001 | no | HUMAN_REVIEW_REQUIRED | coned_ci_manual_2026 p11: "may receive the Neighborhood Bonus in the amount of $2,000/kW saved, up to 100% of each measure cost, and 100% of the total project cost, including all offers through the C&I Energy Efficiency Program" |
| FT-PAY-001 | pending | HUMAN_REVIEW_REQUIRED | nyserda_pon4192_summary p3: "up to $500,000 or up to 20% Annual Energy Expenditure, whichever is less" |
| MF-PAYE-001 | pending | HUMAN_REVIEW_REQUIRED | coned_mf_factsheet_2026 p5: "AMEEP E incentives will be capped at $1,000,000 per project or 85% of project costs, whichever is lower." |
| MF-PAYM-001 | pending | HUMAN_REVIEW_REQUIRED | coned_mf_factsheet_2026 p5: "MFEEP-E incentives will be capped at $1,000,000 per project or 50% of project costs, whichever is lower." |
