# non-participant gap, ConEd C&I: first sizing (2026-12-09)

Question: how much ConEd C&I incentive goes unclaimed by eligible buildings that never apply, and is the pool
actually undersubscribed (real money on the table) or rationed (zero-sum between buildings)?

## denominator: LL84 benchmarking, calendar 2024 (NYC Open Data 5zyy-y8am, report_year 2025)
43,016 properties >=25k sf: 29,707 multifamily, 13,309 non-residential. Peak kW estimated as annual grid kWh /
(8760 x load factor), since the demand field is blank. Non-res with est. peak >=100 kW: 4,894 / 5,804 / 6,483 at
LF 0.65 / 0.50 / 0.40. Mix at LF 0.5: office 1,686, K-12 school 1,152, hotel 586, mixed use 278, retail 189,
college 143. Public schools and city buildings are mostly NYPA-supplied; whether they pay into ConEd's EE programs is
unverified (memory says mostly not), so ~1,200-1,500 are netted out: ~4,400 private large non-res buildings
(central), x1.1-1.6 for >=100 kW sites under 25k sf, which LL84 doesn't cover (guess; no source).
`ll84size.py` reproduces the counts.

## numerator: CED scorecard
C&I participants 2023-25: 907 electric, 335 gas, 31 fuel-switch. ~400-450 buildings/yr against ~4,400-7,000 large
private non-res buildings: ~6-10% a year. Over 5 years, with repeats, reach 25-50% (central 35%). Parallels: ACEEE says
the best large-C&I custom programs reach 50-70% over several years; Massachusetts C&I overall runs 2.2% of accounts a
year (all sizes); a 1994 LBNL table had a ConEd lighting rebate at ~0.6%/yr vs ~4% average. ConEd's large-building
reach is mid-pack, not a desert.

## is the pool undersubscribed?
- EE (electric non-LMI): yes, historically. SEEP: $29.6M unspent in 2019, $31.6M in 2020; $472M of non-LMI EE was
  moved to Clean Heat. C&I spent $25-51M/yr (2021-25) vs a 2026-30 plan of $51M rising to $85M. Headroom vs the
  2021-25 average ($38.6M): ~$12M in 2026, ~$46M by 2030.
- Electrification (Clean Heat): rationed. Funds exhausted April 2022, ASHP intake paused, GSHP waitlist; relaunched
  2023; 2025 completed-project spend capped at $10M/month. Here an unclaimed slice goes to the next building in line:
  the value is queue position and speed, not net new money.
- 2026 YTD: C&I custom shows 6 participants / $0.43M through Q3, vs 168 / $8.5M in Q1-Q3 2025. Spend is Q4-heavy
  every year (2025 Q4 = $31.8M), and Instant Lighting booked $55.7M / 3,657 in 2026 Q1 (probably a backlog or ID
  change), so this is not yet evidence. Reread when the Q4 2026 scorecard lands.

## Monte Carlo (triangular, 200k draws)
N private large non-res tri(3.9k, 4.4k, 5.3k) x small-site multiplier tri(1.1, 1.3, 1.6); 5-yr reach tri(.25, .35, .50);
annual chance a non-participant has an eligible project tri(.04, .08, .15), anchored on equipment cycles plus Mass Save's
29% of projects starting from failed equipment; their incentive = $82.4k x selection haircut tri(.3, .5, .8).

- non-participant buildings: p10 3.2k / p50 3.8k / p90 4.5k
- **unclaimed C&I incentive: p10 $9M / p50 $14M / p90 $22M a year** (mean $15M)

## reading
1. The gap is about the size of the 2026 budget headroom (~$12M), and the budget outgrows it by 2028-30. For EE the
   money is genuinely unclaimed, not zero-sum, for at least the next few years. Electrification is the exception:
   there the claim is speed, not entitlement.
2. Per hit, the pitch's 10x holds: a non-participant project is worth ~$41k median vs the installer-side $2.9k/job.
   Per building-year it doesn't: x8% hit rate = ~$3.3k expected, the same order as the installer number. The value
   is concentrated in finding which ~300 buildings a year have a live project.
3. Under-stacking, dual-fuel: ~60% of large non-res sits in ConEd gas territory, ~85% of those burn gas, so at most
   ~50% of electric participants could carry a gas component; observed gas/electric participant ratio is 37%. Gap is
   real but modest (records aren't linked, so it's a ceiling argument). Mass Save: of 26 participants encouraged to
   widen scope, 15 did.
4. LL97 is the demand shock: Urban Green finds 43% of covered buildings already meet 2030 limits (57% don't); the
   Comptroller's 2022 projection was 72% over. The propensity prior should rise toward 2030.

## weakest joints
NYPA netting (unverified), the small-site multiplier (pure guess), unlinked fuel records, propensity (analogy, no
data), and the size haircut for non-participants (selection argument, no data). The single number that would
collapse most of the band: ConEd's count of accounts >100 kW by service class, from a rate-case filing.

# multifamily (ConEd): the absorption gap

## universe: PLUTO (NYC Open Data 64uk-42ks), queried 2026-12-09
- lots with 5+ residential units: 74,347 lots / 2.56M units (MN 22.7k/938k, BK 29.1k/680k, QN 12.0k/440k,
  BX 9.8k/466k, SI 0.7k/33k). Rockaways are PSEG-LI electric, not netted here (small).
- publicly owned (ownertype C/X/M/O): 5,422 lots / 519k units. NYCHA is NYPA-supplied, so mostly out of ConEd's
  programs (it had its own scorecard line, $1.6M in 2021).
- "Hard to Electrify" proxy (built before 1979 and 25+ units or 25k+ sf residential; steam not observable in PLUTO):
  17,545 lots / 1.48M units, public included. The upper bound for the AMEEP-E hard-to-electrify tier.
- LL84 (>=25k sf): 29,707 multifamily properties.

## uptake: CED scorecard, ConEd multifamily programs (Clean Heat MF reported elsewhere after 2022)
| year | spend (ex Clean Heat) | of which AMEEP | AMEEP participants (dwelling units) | market-rate MF participants |
|---|---|---|---|---|
| 2023 | $54.9M | $33.9M | ~85k | 2,227 |
| 2024 | $113.0M | $74.0M | ~146k | 1,275 |
| 2025 | $64.3M | $33.1M | ~126k | 1,456 |
Market-rate MF participant counts are "customers": at $16k average they read as buildings or accounts, not units
(AMEEP's $390 average reads as units). Against ~60-69k private 5+ unit lots that's ~1-5% a year: the thinnest
penetration anywhere in the portfolio.

## budgets: ConEd 2026-30 Non-LMI plan, Table 5 ($M total spend), + joint LMI plan Table 14 (AMEEP)
| line | 2026 | 2030 |
|---|---|---|
| MF electrification (electric) | 49.0 | 51.0 |
| MF other EE, electric + gas | 16.0 | 22.7 |
| MF weatherization, electric + gas | 9.2 | 140.3 |
| AMEEP (ConEd) | 53.0 | 107.9 |
| **total** | **127.2** | **321.9** |
AMEEP's plan is 126k units / 1,618 buildings (2026) rising to 155k / 1,991 (2030): ~$33k a building now, ~$54k later.

## reading
1. Like for like (non-electrification lines + AMEEP), 2026 is $78M against a 2023-25 average of $77M: on pace.
   The cliff is 2028-30: $271M a year of non-electrification multifamily money against a $77M historical pace,
   mostly the new weatherization program ($0.6M → $99M electric, $8.6M → $41M gas) and AMEEP doubling. At flat
   uptake, ~$150-190M a year of MF budget has no taker by 2030.
2. Unlike C&I's ~$14M, this isn't money buildings fail to claim. It's money the utility has to find takers for.
   History says unfilled budget gets swept (2019-21 EE → Clean Heat), or stimulated: the 2026 MF fact sheet already
   runs Limited Time Offers. So expect richer rates and LTOs in 2028-30: a buyer's market for owners and installers,
   and a moving rate table, which is exactly the diff-the-manual case.
3. Market-rate MF has the biggest pool of non-participants (tens of thousands of lots at 1-5% a year). AMEEP-E pays
   $12-14.4k per unit for full-load electrification (+$2k per end use comprehensive), capped at $1M per project, so a
   50-unit pre-war building is a ~$0.7-0.9M incentive. A handful of those outweighs the whole C&I non-participant gap.
   But it's the electrification line, which is rationed (Clean Heat history), so there the value is speed again.
4. Caveats: Clean Heat MF spend after 2022 isn't in this scorecard, so the electrification line has no historical
   pace here. AMEEP eligibility needs regulated-affordable status (HPD/DHCR/LIHTC...), and how many private units
   qualify is unknown; rent stabilization alone probably doesn't qualify (unverified). Participant units are mixed
   across programs.

## docket hunt (ConEd accounts over 100 kW)
- Found: ConEd 2025-26 Outreach & Education Plan: 338,445 commercial electric customers (also 160,000 gas and
  1,555 steam). No demand split. If 3-5% of commercial accounts exceed 100 kW (a national-pattern guess, not
  sourced), that's 10-17k accounts, consistent with ~4.4k large buildings x multiple tenant accounts.
- Not downloadable (the DPS case page is JavaScript-only): Case 25-E-0072 electric rate panel exhibits / ECOS
  billing determinants (customers by SC 9 rate), and the ConEd potential-study appendix in Case 25-M-0248, if one
  was filed.

# update: the denominator from ConEd's own rate case (Case 25-E-0072, filed 2025-01-31)

Exhibit ERP-3, Schedule 5 (2023 bill-frequency distribution by monthly kWh), via `sc9bands.py`. Exhibit ERP-2
Schedule 7 agrees on class sizes (SC 9 Rate I 1,558,434 bills; Rate II 8,286; Rate III 54,968, on a 2023 base).

| SC 9 rate (≥10 kW demand-billed) | accounts | ≥30k kWh/mo | ≥40k | ≥50k | ≥100k |
|---|---|---|---|---|---|
| Rate I low tension | 131,658 | 7,776 | 5,737 | 4,485 | 1,886 |
| Rate I high tension | 58 | 30 | 26 | 24 | 14 |
| Rate II (mandatory TOD, >1,500 kW) LT+HT | 694 | 672 | 670 | 670 | 664 |
| Rate III (voluntary TOD) LT+HT | 4,695 | 820 | 673 | 577 | 343 |
| **total** | **137k** | **9.3k** | **7.1k** | **5.8k** | **2.9k** |

100 kW peak = 29.2k / 36.5k / 47.5k kWh a month at load factor 0.40 / 0.50 / 0.65, so **ConEd has ~5.8-9.3k
accounts over 100 kW, ~7.8k central**. These are ConEd's own customers; NYPA delivery customers are a separate
schedule, so the public-building netting is already done (the NWS Q3 2026 report's 17 NYPA-partnership projects
fit that). Consistent with the LL84 estimate (~4.4k large private buildings x1.1-1.6) once multi-tenant accounts are
counted. The total of 338k commercial accounts includes ~132k SC 9.

C&I reach becomes ~400-450 participants on ~7.8k accounts = ~5-6% a year, 5-yr reach tri(.18, .25, .35).
**Re-run: non-participant accounts p10 4.8k / p50 5.6k / p90 6.4k; unclaimed $13M / $21M / $33M a year.** Higher
than the building-based $9-22M because accounts outnumber buildings. Tenant accounts can't do base-building work,
so the selection haircut matters more here; read $14-21M as the central range. Against the plan's headroom ($12M in
2026, rising to ~$46M), the EE pool stays undersubscribed: the conclusion holds.

Side datum, NWS Q3 2026 (Jamaica network, with adders): 3 C&I projects vs 2,201 small businesses and 62
multifamily buildings, the same stall as the citywide 6 C&I participants through Q3 2026. That nudges the reading
toward a real 2026 C&I slowdown rather than Q4 bunching; one area, so not settled.
