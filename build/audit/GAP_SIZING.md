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
