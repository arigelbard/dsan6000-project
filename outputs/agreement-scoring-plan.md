# Trade agreement scoring: plan

Status: approved by the user 2026-12-03. Thresholds and weights are Claude's defaults; change any of them and the run is redone.

## What gets scored

Every import line from 2013 to 2025 that claims a trade agreement and whose goods come from a foreign country (`agreement_inputs`, about 6.4M lines). 2012 is used only as history, the same as routing.

Not scored: claims whose origin is Colombia or a Colombian free zone (about 2.4% of claims). Membership can't be checked for them. They are counted and listed as an open question.

## The score

**agreement score = suspicion × duty weight**, from 0 to 1.

Suspicion combines three checks. Each check is a number from 0 to 1, and each has its own column in the table.

| Check | Question | Score |
|---|---|---|
| 1. Membership | Was the origin country in the agreement in that month? | 1 if not. 0.2 for Venezuelan goods under the Andean code in 2012–13 (a known transition). 0.3 within 3 months of a country joining or leaving (paperwork lag) |
| 2. Shipped from outside | Origin is a member, but the goods were shipped from a country outside the agreement? | 1 if this shipped-from country is rare for this origin and agreement (under 5% of its claims in the previous 12 months). 0.5 if common, such as Canadian goods shipped from the USA. A Colombian free zone doesn't count as outside |
| 3. Does the country make this product? | How many lines of this product (HS6) came from this origin in the previous 12 months, counting all imports, claimed or not? | 1 if none, falling to 0 at 50 or more lines (on a log scale). If the HS6 count is 0 but the wider product group (HS4) is common, use 0.7 instead of 1 |

**Combining the checks:** suspicion = 1 − (1 − c1)(1 − c2)(1 − c3). Two weak signs add up, and one strong sign is enough.

**Duty weight:** the tariff points the claim saves, compared with the usual rate.
- Usual rate = the median rate paid on the same HS6 product in the previous 12 months by foreign lines that make no claim. Fall back to HS4, then HS2, when there are too few lines. Rates above 100% are left out.
- Points saved = usual rate − rate paid. Duty weight = points saved ÷ 10, capped at 1. A claim that saves nothing has no reason to cheat, so it scores 0.
- **Duty saved in USD** = points saved × CIF value. It is its own column, used to rank the agreement list by dollars.

**Double counting with routing:** this is left to the combined score (check 2 is in its own column).

## Output table

`agreement_scores`, one row per scored line, partitioned by year and month.

Columns:
- `line_id`
- the three check scores, suspicion, usual rate, points saved, duty weight, duty saved USD, agreement score
- a plain-text reason, e.g. "origin MEX shipped from CHN (rare path); MEX rarely sends HS6 852872; saves 15 pts"
- context for the dashboard: agreement, origin, shipped-from, purchase, HS6, CIF value, customs office, "invoiced outside" (yes/no, not scored)

History tables are also saved so they can be reused: monthly origin × HS6 counts, and monthly HS6 rate counts.

## Where it's written

- Notebook: `code/scoring/agreement-scoring.ipynb`, with sample and full modes like the routing notebook.
- Output: **only the final full run** goes to the team bucket, `s3a://colombia-import-fraud-data/scores/agreement/`. The sample run and the planted-fakes test write nothing to the bucket: their results are collected on the master and saved as small CSVs. Never write tables to a local folder from the cluster, because the workers would scatter the files.
- Member dates: a new lookup, `code/lookups/agreement_member_dates.csv`. It uses the real dates when each agreement took effect and when a country joined or left, not the first time a code shows up in the data, which would use later data. Known changes: the UK leaves the EU agreement at the end of 2020; Norway and Iceland join EFTA in late 2014; Mercosur ACE 72 starts per member in 2017–18.

## Steps

1. Build the member-dates lookup. Check the UK switch date in the data.
2. Write the notebook.
3. **Sample run** on the cluster: Jan–Feb 2020.
   - Checks: row counts match the input, no empty scores.
   - Look at the score spread (what share scores 0.5 or more) and read the top 20 lines.
4. **Planted-fakes test** on the same months. Each fake copies a real line and changes it to match a known smuggling pattern, then gets scored with the rest:
   - **Relabeled origin:** a Chinese line (or another non-member's) relabeled as made in, bought from and shipped from a member country, claiming that agreement and paying 0%. The paperwork looks clean. This is the case check 3 targets.
   - **Lazy relabel:** the same, but still shipped from China. Checks 2 and 3 target it.
   - **Wrong agreement:** a real claim switched to an agreement its origin country isn't in. Check 1 targets it.

   Source lines are taken only from products where the claim saves at least 5 tariff points. That's realistic, since nobody fakes origin to save nothing, but it also suits a score that is weighted by duty. Result: the share of each kind of fake scoring 0.5 or more, and the share in the month's top 1%, compared with real lines.
5. Set the cut-offs from the sample if needed (for example the 50-line point in check 3), then **full run**, 2013–2025.
   - The run goes in chunks of years, and finished months are skipped on a rerun, so an interrupted run (for example when the lab timer runs out) continues where it stopped.
6. Summary: share flagged by year, by agreement, and by check, plus the top lines by duty saved. Saved as CSVs in `outputs/`, with short notes in `outputs/agreement-scoring-notes.md`.
7. Docs, using the routing ones as templates:
   - an `agreement_scores` section in `code/cleaning/DATA_DICTIONARY.md`
   - `code/scoring/agreement-methodology.md`

**Stop rule:** if the sample checks fail, or more than 10% of claims score 0.5 or more, stop before the full run and write up what happened.

No git commands: the user commits.

## Open questions for later

- Claims with Colombian or free-zone origin (24% of Andean claims): what are they?
- Combined score: how to merge check 2 with routing.
- A boost for products under anti-dumping duties (origin disguise of Chinese goods), as in routing.
