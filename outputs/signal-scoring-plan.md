# Signal scoring plan: one option

For the team meeting, December 1, 2026

## The proposal in brief

This is one option for discussion; nothing here is decided. Every signal gives a line a score from 0 to 1, using only data from before that month, and 0.5 means "worth a look". We combine the four scores, flag the top 1% each month, and rank the flags by dollars.

Each signal reads its `*_inputs` table from the team bucket and writes one score table: `line_id`, `score`, `reason`. 2012 is the baseline year, so scores run from January 2013 to December 2025. The number cutoffs below are starting points to test, not findings.

## How each signal is scored

| Signal | Compare each line with | Score | Why (from the EDA) |
|---|---|---|---|
| **Price** | Last year's typical price per kg for the product, adjusted for shipment size. Use the 10-digit code, else HS6, else HS4, each needing 500 lines | 0 at \|z\| ≤ 2, 0.5 at 4, 1 at 6 or more. Mark cheap or expensive | Unadjusted prices mostly measure shipment size. Adjusting cuts flags from 1.3–1.8% to 0.7–0.9% of lines |
| **Sector, firm** (to Nov 2022) | HS4 products the same importer brought in last year, for importers with at least 20 lines | 0.5 if the product is new to the importer, 1 if its whole HS2 chapter is new | 3.7% of comparable lines are new products for the importer (2014–2022) |
| **Sector, city** (Dec 2022 on) | HS4 products the city imported last year, for cities with at least 1,000 lines. Skip products new to the HS classification | Same 0.5 and 1 | Catches only about 4% of firm flags, but 66% of its flags match one |
| **Trade agreement** (lines with a claim) | Member countries of the claimed agreement | Origin outside: 1. Shipped from outside: 0.6. Invoiced outside: 0.2. Take the highest, then multiply by min(1, tariff points saved ÷ 10) | Origin outside is only 0.06% of claims, so it can't carry the signal alone |
| **Routing** | Share of the past 12 months' lines with that origin and HS2 chapter that used the same route | Rarity (0 if the route is common, up to 1 if very rare) × 0.8 if all three countries differ, × 0.5 if two do; add 0.2 if a rare route uses a hub | About half of all lines involve two or more countries, so "countries differ" is too broad |

- **Kept apart:** Colombian and free-zone origins are scored separately in price and agreement, and in routing also when shipped from there. Electricity is left out of price, because price per kg means nothing for it.
- **Placeholder weights:** lines of exactly 1 kg worth over USD 10,000 aren't scored for price.
- **Agreement tariff saved:** 83% of claims pay 0%, so we compare with a usual rate: the prior year's median for the same HS6 product without a claim. Venezuelan goods under the Andean code in 2012–13 aren't scored as evasion.
- **Hubs:** the EDA found hubs using all years at once. Here the list is rebuilt each year from earlier data only, so its dollar cutoff needs setting. Lines marked as doubtful El Salvador shipments don't count as hub routes.

## Combining and flagging

Combine with a noisy-OR, which treats each score as a separate chance that something is off, then flag the top 1% of lines each month.

```
composite = 1 - (1 - w1*s1) * (1 - w2*s2) * (1 - w3*s3) * (1 - w4*s4)

s = signal score (0 to 1), w = signal weight
```

- **Weights:** start with w = 0.7 for all four, then adjust after the sanity check. Example: one score of 1 gives 0.70; two give 0.91. Signals that don't apply to a line are skipped.
- **Overlap:** agreement and routing can both fire on the same "shipped from outside" fact. For those lines, count only the higher of the two.
- **Flag:** top 1% of composite scores per month, about 2,700 lines on average. Ties go to the larger CIF value. We also write one list per signal, for scores of 0.5 or more.
- **Rank:** the combined list by composite × CIF value; the price list by price gap; the agreement list by duty saved. Duty-free goods then still appear.

Two limits to know:

- A fixed 1% means the overall flag rate can't rise or fall, so our trends will be about where flags concentrate.
- The sector signal changes in December 2022, so its results before and after should not be compared.

## What we need to decide

| Question | This option | Alternative |
|---|---|---|
| Which sector version? | Firm through Nov 2022, then city, reported separately | City throughout (2014 on), or drop sector after Nov 2022 |
| How do scores combine? | Noisy-OR, ranked by dollars | Weighted sum × tariff rate (detailed proposal), which sends duty-free goods to zero |
| What gets flagged? | Top 1% each month | Above the 99th percentile of the previous 12 months, or two or more signals fired (pipeline page). Lets the flag rate vary |
| Are the score cutoffs and weights reasonable? | The starting points above | Each signal owner proposes changes |

## After we agree

1. Each owner scores their signal (Fareeza: routing and trade agreement; teammates: price and sector).
2. Combine, flag, and sanity-check: flag counts by signal and year, how often signals overlap, and a hand-read sample of the top flags.
3. Build the headline results for the slides, due December 6.
4. Finish the analysis and write the report, due December 13.

A flag means a line is worth reviewing, not that it is illegal: we have no fraud labels to measure accuracy against.
