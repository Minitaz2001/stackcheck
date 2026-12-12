# ambiguity log — v0.1 (program year 2026)

Every `HUMAN_REVIEW_REQUIRED` rule and every policy points here. Each entry: what the sources leave open, the
default encoded right now, and what flipping it would change. **Triage = accept the default, flip it, or turn it into
an owner question.** Entries marked RESOLVED need no decision; they record why something that looked open isn't.

Default philosophy: the conservative stack never counts a dollar an ambiguity could take away, and the trap layer
always warns when an ambiguity could take one away later. Upside is shown separately and labelled with the
assumption it rides on.

## gate decisions (travis, 2026-12-08)

| entry | call | encoded as |
|---|---|---|
| A-CE-AFTER-OCT15 | accept | CE-PAY-001 PENDING after 10-15: conservative $0, upside full. Q4 2026 is closeout-only per ConEd's 2027 launch deck (reported at gate, not in corpus); PY2027 manual queued for v0.2 |
| A-STACK-FLEXTECH-CONED | **flip** | study and measures are distinct projects; both count in both modes; STK-EXCL-001 is now a warning trap. Guardrail: study fees never enter ConEd's 50% cap base (measure costs only) |
| A-CE-SAMEDAY | accept | strict `<`; date-only inputs can't order install vs NTP within a day |
| A-ICAP-PRELIM-SAMEDAY | accept | FATAL `<=` (statute) + RISK `<` (DOF) |
| A-LL84-NA-ZERO | accept | NA → 0 when any numeric energy field; dossier asks the owner to confirm no unmetered oil deliveries |
| A-CE-PEAK-ACCOUNT | accept | electric PENDING until 12 bills; dossier prints the bill-upload prompt |
| A-CE-MF-DEF | accept | owner question; even with the MF manual, PLUTO only clears 0-unit lots (mixed-use is ConEd's case-by-case dominant use) |
| all medium / low | accept | as encoded; v0.2 notes in `../../BACKLOG.md` |

---

## high stakes — these move dollars or arm FATAL traps

### A-STACK-FLEXTECH-CONED
ConEd manual p8: the customer "must not have applied for or received an incentive from … NYSERDA … for the same
project". FlexTech is a NYSERDA incentive. Is a FlexTech **study** the "same project" as the ConEd **installed
measures** it recommends? PON 4192 p5 cuts the other way: FlexTech funds are "technical assistance only and may not be
used toward implementation". Neither source defines "project".
**decided (flip, 2026-12-08):** distinct projects; both count in conservative and upside. The earlier default
(conservative keeps the larger) is retired. The dossier tells the owner to get ConEd's answer in writing *before* the
FlexTech application, because the clause says "applied for", so filing FlexTech first is what creates the risk.
**effect:** O1 conservative $305k → $345k, O3 $104k → $128k. STK-EXCL-001 stays as a warning trap.

### A-ICAP-PRELIM-SAMEDAY
Statute 489-cccccc(5)(a)(i)(A): preliminary application "on or before the date of issuance of the first building
permit". DOF's ICAP page: "prior to obtaining a building permit".
**default (revised after review):** the FATAL edge follows the statute (`<=`); a separate RISK edge follows DOF (`<`).
Filing on the permit date reads as "warning: DOF's page says file before", not "ICAP forfeited". The boundary vector
pins both edges.
**flip →** FATAL `<`: same-day filing becomes a forfeiture in the dossier.

### A-CE-SAMEDAY
ConEd p9: equipment "must be installed **after**" the signed PIOL, the pre-inspection and the NTP. p6: work "may not
begin until" pre-inspection and NTP.
**default:** strict `<` for all three FATAL edges. Install on the NTP date = violation.
**flip →** `<=` ("not begin until" reads as allowing same day).

### A-ICAP-RES
Statute 489-cccccc(3)(a): no benefits where "twenty percent or more of the total rentable square footage" is
residential (<5% ignored). DOF page: "No more than 20% … If so, apportionment is required", which reads as apportioning
rather than barring. (I told you the opposite earlier; your brief was right and the statute agrees with you.)
**default:** statute; residential share ≥ 20.0% → ICAP barred trap. 5–20% → mixed-use apportionment per
489-bbbbbb(2)(e) (mentioned only; ICAP is trap-only).
**flip →** apportionment above 20%: no effect on dollars in v0.1, only on the trap wording.

### A-LL84-NA-ZERO
LL84 marks every fuel a building doesn't buy as "Not Available": #4 oil is NA on every golden lot, #2 oil on almost
all. Read literally as UNKNOWN, no golden lot gets an emissions number.
**default:** POL-LL84-FUEL. NA reads as 0 when the row has at least one numeric energy field; a fully NA row
(38 Elizabeth 2023) is UNKNOWN. Risk: a building that burns oil but left it unreported gets understated emissions. The
dossier labels LL97 numbers "from LL84 as reported".
**flip →** NA = UNKNOWN always. Every LL97 penalty goes PENDING until the owner confirms fuels.

### A-CE-PEAK-ACCOUNT
The ConEd >100 kW test is per **account** (rolling 12-month average peak). Public data is per lot: LL84 annual kWh ÷
8760 is the lot's average load, a lower bound on its peak, but large buildings split load across many tenant
accounts. LL84 `annual_max_demand_kw` is empty for every golden lot.
**default:** CE-ELIG-003 stays PENDING (conservative $0 for electric measures) until 12 bills are supplied; POL-PEAK-HINT
prints the hint. Gas measures (CE-ELIG-004) are not affected.
**flip →** treat hint > 100 kW as TRUE: puts electric-measure dollars into conservative on public data alone. Not
recommended.

### A-CE-MF-DEF
ConEd p8 excludes "Multifamily buildings, as defined in the Con Edison Multifamily Energy Efficiency Program Manual".
That manual is not in the v0.1 corpus.
**default:** `is_multifamily_per_coned` is an owner question; PENDING until answered. 167 Perry (D4) and 521 E 72
(27.6% residential mixed-use) exercise it.
**flip →** add the MF manual to the corpus (v0.2) and derive it from PLUTO bldgclass/units.

### A-CE-AFTER-OCT15
Completion after 2026-10-15: incentives "may be reduced", with no published formula. Every as-of-today run
(2026-12-08) lands here for a new project.
**default (revised after review):** CE-PAY-001 goes PENDING: $0 in the conservative stack, full rate in upside
(`completion_reduction_not_applied`). Point-of-no-return edges stay live. O4 shows it: conservative $40,000 (FlexTech
only) vs upside $345,000.
**flip →** count the full rate in conservative with a RISK flag (the earlier default).

## medium — change wording or edge cases, rarely the headline number

### A-LL97-MULTIBLDG
§28-320.1 (ii): two or more buildings on one lot are covered if *together* they exceed 50,000 sf; but any single
building over 25,000 sf is covered by (i) on its own. PLUTO gives the lot total and a building count, not the
per-building split.
**default:** lot ≤ 25k → not covered; one building > 25k → covered; several buildings with lot > 50k → covered;
several buildings with lot in (25k, 50k] → UNKNOWN (one of them might be > 25k). The CBL is the oracle: 38 Elizabeth
(off CBL) vs 3119 Webster (on CBL), both 30,000 sf / 2 buildings, are exactly this case.
**flip →** none sensible without per-building GSF; v0.2 could join DOB BIS/PLUTO building footprints.

### A-LL97-CBL-VS-PLUTO
3541-49 11 St (E2, 40,000 sf, 1 building) is not on the 2026 CBL although the statutory test says covered. The CBL is
"for reference only"; DOB enforces against its own list.
**default:** the CBL is operative: penalties are computed only for lots on the CBL (pathway CP0/CP1, or CP2 from
2035). An off-CBL lot that passes the statutory test gets LL97-COV-003 ("DOB's list and the floor-area test disagree;
confirm with DOB") and no penalty number. The reverse case (on the CBL, statutory test says not covered) still gets
penalties plus the same flag.
**flip →** compute an upper-bound penalty whenever either source says covered.

### A-LL97-CONDO
Condo towers appear under a billing BBL (75xx lot) on the CBL, while PLUTO splits them across unit lots. v0.1 has no
condo vector.
**default:** coverage taken from the CBL row on the billing BBL; statutory test HUMAN_REVIEW for any lot with condo
flag. Revisit if you want a condo golden vector.

### A-LL97-GFA-BASIS
Limits use ESPM per-use GFA (LL84); coverage uses DOF GSF. They differ: 2121 Broadway's LL84 rows claim 56k/86k GFA
against PLUTO's 42,864.
**default:** POL-LL84-GFA. Flag > 10% gaps; never substitute.

### A-LL84-MULTIROW
Several 2025 LL84 records for one BBL that disagree (2121 Broadway, 521 E 72).
**default:** POL-LL84-ROW → MULTIPLE_CONFLICT → LL97 emissions PENDING + HUMAN_REVIEW. Coverage unaffected.

### A-LL97-OCC-MAP
For CY2024–2025, §28-320.3.1 permits limits by occupancy group; DOB's ESPM→occupancy mapping isn't in the corpus.
**default:** LL97-LIM-003 disabled; ESPM path only. That can only overstate 2024–25 penalties, so the stated numbers
are upper bounds.

### A-FT-RATE-RANGE
PON 4192 cost-share table gives ranges (Commercial 50–75%, Industrial 50–75%, MF Affordable 75–100%). The tops apply
to specific cases (hospitals in DACs, industrial electrification) or are discretionary.
**default:** bottom of the range; tops only as upside (`rate_mf_affordable`, `rate_industrial`). Commercial 75% is
hospital-only (fn 6), so it is never an upside for an office.

### A-FT-HOSP-TIER (raised at the 2026-12-08 review; resolved at the gate, D3)
PON 4192 p3 footnote 6: first-time Safety Net Hospitals "and Hospitals located in a Disadvantaged Community" are
"eligible for up to 75% cost-share, up to $250,000, and up to 50% cost-share after that, capped at $500,000". Two
readings of "$250,000": a bracket on **study cost** (75% of the first $250k of cost, so at most $187,500 of cost-share
from the tier) or a cap on **cost-share** (75% until NYSERDA has paid $250,000, i.e. the first $333,333.33 of cost),
parallel to "capped at $500,000", which is cost-share. The schema also has no DAC flag, so a DAC hospital falls to the
commercial 50%.
**encoded now:** study-cost bracket, safety-net only (FT-PAY-001 `hospital_first_tier_cap_usd: 250000` applied to
study cost; the oracle does the same, so 47/47 agreement could not see it). Study $400k: $262,500.
**flip →** cost-share cap: `min(cost × 0.75, 250000 + (cost − 250000/0.75) × 0.50)`, $283,333.33 on $400k; plus a
`private.building.in_disadvantaged_community` leaf and the DAC-hospital branch. No golden vector has a hospital
sector, so no dollar in v0.1 moves. Reviewer's reading (cost-share) is the more natural one for parallel wording.
**resolved (gate D3, 2026-12-08, research agent's pick adopted):** cost-share cap, $283,333.33 on $400k. The DAC branch
reads the existing `public.zones.nys_disadvantaged_community` leaf (no new leaf). An unknown first-time or DAC answer
gets the commercial 50% (the tier can only raise the share). Vectors B46 (moved), B82-B84 (new).

### A-FT-CAP-DISCRETION
NYSERDA "may limit the cost share associated with a study" and may cap an entity at $1M per two years (fn 10).
**default:** shown as an estimate; FT-CAP-002 fires a warning (not a reduction) when the entity's 2-yr total crosses $1M.

### A-FT-SBC
FlexTech requires the site to pay the System Benefits Charge through its electric utility. NYPA-served buildings
(most city-owned, e.g. 156-25 Liberty) don't.
**default:** owner question; PENDING until answered. Not inferred from ConEd account class.

### A-CE-MIXED-USE
Mixed-use: "only the commercial or industrial portion of the building is eligible". Shared systems (central plant)
are unaddressed.
**default:** shared-system measures scaled by `commercial_share_of_mixed_use` (owner-supplied); PENDING without it.

### A-CE-NWS-MEASURES
Which measures earn the $2,000/kW NWS bonus: the fact sheet marks "NWS Eligible" per row; I mapped each encoded
rate to none / prescriptive / custom. kW saved is the owner's or ConEd's estimate, and the bonus is
performance-based (final may differ from the PIOL).
**default:** mapping as encoded in coned_rates.yaml; bonus always labelled "estimate, performance-based".

### A-ICAP-RENOV-AREA
Manhattan south of the 59th St centerline is a *renovation area* (489-gggggg(3)): renovation work can qualify, but
under the 489-bbbbbb(3)(d) schedule, which I couldn't capture (nysenate 403s; the browser capture stopped at 3(a)).
**default:** trap says "renovation-area schedule applies; amount not modelled". Eligibility and location bars are
fully cited from gggggg. Only matters if ICAP leaves trap-only mode.

### A-ICAP-AV
Minimum expenditure = 30% of *taxable* AV (the tax year before the first permit). PLUTO gives actual AV
(`assesstot`), which is ≥ taxable for class 4.
**default:** POL-ICAP-AV: PLUTO can arm the "spend too small" warning, never clear it. 295 Madison: 30% × $44.38M
≈ $13.3M, which is why ICAP is a trap for retrofits.

### A-ICAP-RES-PROXY
Residential share needs *rentable* SF; PLUTO only has gross res_area/bldgarea.
**default:** POL-ICAP-RES-PROXY; 15–25% band → HUMAN_REVIEW. 521 E 72 (27.6% gross) sits just above the band.

### A-ICAP-EXEMPT
A fully exempt lot has no tax to abate, unless the exempt owner sells or leases to a taxable party who co-applies
(489-cccccc(5)(b)(ii)).
**default:** trap "ICAP moot unless a taxable lessee/purchaser applies". 89-30 161 St and 156-25 Liberty.

### A-SPATIAL-MN
No street-centerline geometry in the corpus, so "south of the 59th / 96th St centerline" can't be computed.
**default:** set by hand per golden vector with the reason recorded (e.g. 295 Madison at E 41st St → south of 59th);
UNKNOWN for anything else. v0.2: add LION centerlines.

### A-SPATIAL-JAMAICA
ConEd's NWS bonus is limited to the "Jamaica network"; no public boundary. A Jamaica address (89-30 161 St) is
suggestive, not proof.
**default:** UNKNOWN unless ConEd confirms; NWS bonus upside-only until then.

### A-CE-PY-END
The 2026 manual governs applications "as of January 1, 2026" with "rates and conditions in effect on the date of
application". It doesn't say when it stops; a 2027 manual will supersede it for new applications.
**default:** CE-WIN-001 requires the application date to fall in 2026. Dated later → FALSE, "2026 terms no longer
apply; re-run against the 2027 manual". Undated: TRUE through 2026-12-31, PENDING after (gates D9/D11: never FALSE for
want of a date).
**flip →** no upper bound (2026 rates projected forward). Not recommended.

### A-CE-SMALLBIZ
100–300 kW commercial accounts may choose the Small Biz program instead. Its terms aren't in the corpus.
**default:** mention only.

### A-ASOF
Which evaluation date the golden vectors use.
**default:** primary vectors at `as_of = 2026-03-01` (all 2026 windows open; matches CBL26 date); one expiration
variant at `as_of = 2026-12-08` (today: ConEd completion guarantee passed, NWS application window closes 2026-12-31).
Since the 2026-12-08 gate (D9/D11) deadlines sit on event dates, so the synthetic owner carries a planned ConEd
completion of 2026-09-30 and the real-owner vectors carry dated install and completion; vectors that test "nothing
dated" say so.

## low / housekeeping

### A-CE-PIPE-RATE
Pipe insulation >2"–8" ($10/LF) and >8"–16" ($2/Therm) rows extract cleanly in raw mode but scramble in layout mode.
Only the ≤2" rate is encoded. **default:** leave out until a vector needs them.

### A-LL97-AMENDED — RESOLVED
The 2024–29 coefficients and the $268 price are cited to as-enacted LL97/2019. Corroborated against current sources:
1 RCNY 103-14(c)(3)(i) adopts the §28-320.3.1.1 coefficients, and Info Guide v1.4 (2025) p118 restates $268/tCO2e.
Both are now cited alongside.

### A-ICAP-DEADLINE — RESOLVED
A secondary summary seen during research said 2030. Statute 489-dddddd(1)(a) (rev. 2025-05-16) and DOF's 2025 rule
amendment both say preliminary applications until **2029-03-01**, permits issued after **2029-04-01** excluded.
Encoded as 2029; the secondary source isn't in the corpus.

### A-MF-AMEEPE-SCOPE
**Question.** Who can use AMEEP-E? The manual (coned.com copy, p23, §5.3.4.1) says regulated affordable or HDFC co-op
only, "rent roll without an affordable housing agreement will not be accepted", and "Must use oil for heating". The
October 2026 fact sheet (p5) lists "regulated unsubsidized buildings (25% affordable)" among eligible buildings and
"Current heat with oil only".
**Reading applied.** The manual governs: rent-roll-only buildings are excluded; only `heating_fuel == 'oil'` passes,
so dual-fuel (oil + gas) buildings read as not eligible (stricter). Resolve with ConEd's multifamily team or the
2027 manual (due 2026-12-15).

### A-MF-MONTHS
**Question.** Manual Table 2 counts installation clocks in calendar months from NTP; the DSL has no month arithmetic.
**Reading applied.** m months is at least 30m-2 days and at most 31m days: d <= 30m-2 is TRUE, d > 31m is FALSE
(cancelled), the band between is PENDING (check the calendar). AMEEP comprehensive past 24 months is PENDING (needs an
approved multi-year plan), FALSE only after 2030-12-31.

### A-MF-RATE-YEAR
**Question.** The October 30, 2026 Install Complete deadline (fact sheet p6) names non-comprehensive projects; the
manual (p8) says "All projects". Comprehensive and electrification clocks run 24 months.
**Reading applied.** Non-comprehensive EE, MFEEP-E and non-comprehensive AMEEP-E are gated (FALSE → payout PENDING,
"revised or reduced"); comprehensive pathways are not.

### A-MF-CAP-BASE
**Question.** "Capped at 70% / 85% of the project cost": the whole project, or the cost of the incentivized measures?
**Reading applied.** Non-comprehensive measures: cost of the measures in MF-PAYP-001 (narrow, as CE-PAY-001).
Comprehensive and electrification: private.project.total_project_cost_usd.

### A-MF-PATHWAY-STACK
**Question.** Can one project take non-comprehensive measure incentives, AMEEP comprehensive and AMEEP-E together?
**Reading applied.** An AMEEP-E comprehensive project absorbs its efficiency measures (they earn its 50 points), so
MF-PAYP-001 and MF-PAYC-001 do not also pay. Electrification plus a separate non-comprehensive EE scope stack. Ask the
Implementation Contractor.

### A-MF-HTE-PROXY
**Question.** Hard to Electrify needs 25+ units or 25,000 sq ft of conditioned space; PLUTO has residential floor
area, not conditioned area.
**Reading applied.** 25+ dwelling units in the project, or PLUTO res_area >= 25,000.

### A-MF-MFEEPE-COLUMN
**Question.** The fact sheet's only MFEEP-E rate column is headed "Buildings With Existing Air-Source Heat Pumps",
which read literally limits the rates to buildings that already have heat pumps. Probably a header left from a
deleted column.
**Reading applied.** The rates apply to all MFEEP-E prescriptive projects. Confirm with the 2027 fact sheet.

## x485-v0.3 (2026-12-10): RPTL 485-x and its fusion with the v0.3 programs

### A-X485-S1
**Question.** A rental site of 150+ units in Zone A or B is both a "large rental project" (1(bb): 100 or more, no zone
or upper bound) and a "very large rental project" (1(ss)). Which terms govern?
**Reading applied.** Planning applies the very-large terms (60% weighted AMI), the more specific definition and the
stricter test. Upside applies the large terms (80%). HPD's workbook resolves it without saying so (xcliff S1).

### A-X485-UAP-DOUBLE
**Question.** May an affordable unit provided to satisfy the zoning Universal Affordability Preference (ZR 27-111)
also count toward the 485-x affordable share? 485-x 11 bars only other tax exemptions; ZR 23-22's "counted only once"
is about zoning floor area. Neither text addresses it.
**Reading applied.** Planning counts UAP units once (they do not count toward 485-x); upside counts them twice.

### A-X485-WAMI
**Question.** 1(a)/(b) "weighted average of all income bands for all of the affordable housing units" leaves the
weight unstated; HPD's workbook weights by zoning rooms (xcliff D2).
**Reading applied.** The input `weighted_ami` is unit-weighted. A room-weighted figure can be entered instead; the
rule compares whatever is entered.

### A-X485-SITE
**Question.** The eligible site is a tax lot, or a zoning lot whose two or more buildings are "part of a single
application" (1(s)). Whether the applicant chooses what goes in one application decides the unit count (xcliff Q2).
**Reading applied.** `dwelling_units` is the count on the site as the applicant files it; no rule aggregates lots.

### A-X485-COMPLETE
**Question.** Completion by 2038-06-15 is an outcome deadline; a project not yet complete cannot know it.
**Reading applied.** PENDING in planning until the first residential CO is dated; upside assumes completion in time.

### A-X485-YEAR
**Question.** "Not later than one year after the completion date": the DSL has days, not calendar years.
**Reading applied.** 365 days in planning, 366 in upside; the calendar anniversary is one of the two.

### A-X485-FEE11
**Question.** 18(a) charges $3,000 per unit for "more than five and less than eleven" rental units and $4,000 for
"more than eleven ... and less than one hundred". An 11-unit rental site is in neither bracket (xcliff S4).
**Reading applied.** The fee is UNKNOWN at 11 units, as written.

### A-X485-AMEEP-PROXY
**Question.** Does a 485-x regulatory agreement count as a ConEd Table 3 proxy ("NYCHPD-Regulated Affordable
Housing": "loans, mortgages, or deeds of purchase")? A tax-exemption regulatory agreement is none of the three.
**Reading applied.** Not a proxy; the note reports only whether the plan could clear the 25% rent-roll test. Confirm
with the AMEEP administrator.

### A-X485-LL97-35
**Question.** At exactly 35% rent-regulated units, LL97 as amended (28-320.3(8)(i)) says the 2026 extension covers
"fewer than 35%", the DOB Article 320 guide says "not more than 35%", and Article 321 covers "above 35%".
**Reading applied.** The pathway output names the conflict at exactly 35% instead of choosing.
