# Routing mismatch signal: how it works

Part of the Customs Risk Watchlist. This signal gives every foreign-route import line from 2013 to 2025 a score from 0 to 1 for how unusual its **route** is: where the goods were made, where they were shipped from, and who sold them.

A high score means a line is worth a closer look, not that it is illegal. We have no fraud labels, and most unusual routes have ordinary explanations.

## What it looks for

Every import declaration names three countries:

- **origin:** where the goods were made
- **shipped from:** where they physically left from
- **purchase:** where the seller is (who issued the invoice)

In normal trade these hang together. Goods come straight from the maker, or through a distributor, or are invoiced by a parent company. Customs and anti-money-laundering guidance (FATF, the World Customs Organization) describe illicit routes where they don't:

| Pattern | What it looks like |
|---|---|
| **Hub laundering** (contraband) | Goods pass through a free-trade hub *and* are invoiced by a company in a hub or offshore centre |
| **Third-party invoicing** (trade-based money laundering) | The goods move normally, but the money goes to a country that neither made nor shipped them, often a shell company offshore |
| **Origin disguise** (duty evasion) | The paperwork claims one origin, but the shipping or invoicing trail points to another country |

The signal looks for routes that are unusual for **that kind of shipment**, not routes where "the countries differ". About half of all lines involve more than one country, almost always for legitimate reasons.

## How a line is scored

### 1. Learn what's normal, one year at a time

For each year, two models are trained on the **previous year's** imports, then used on each month of the year. A month is never judged with data from its own future, so the scores can be replayed month by month as if the data were arriving.

- **Model 1** predicts the **shipped-from** country.
- **Model 2** predicts the **purchase** country, also knowing the shipped-from country.

Both use what a customs officer would see on the declaration: the origin, the product (4-digit HS heading), how and where the goods entered (transport type, customs office), the importer's city, the value and the weight. Model 1 also uses the combination of origin and product chapter, so it can learn, for example, that Chinese electronics often come via the USA while Chinese steel comes direct.

The models predict the route's **shape** first: is the shipped-from country the same as the origin, is the seller the same as the shipper? Only then do they predict which third country. Without this, a direct shipment from a rare country (say Belarus → Belarus → Belarus) looked unusual just because Belarus is rare.

The models are **multinomial logistic regressions** in Spark MLlib. The 40 most common countries of each kind are predicted by name; rarer ones share an "other" group.

### 2. Measure the surprise

For each line, the models give a probability for the route actually on the declaration. The **surprise** is −ln(probability), in points:

| Points | Probability | Meaning |
|---|---|---|
| 0 | 1 | Exactly what the model expected |
| 4 | about 1 in 55 | Uncommon (90% of lines score below this) |
| 10 | about 1 in 22,000 | Rare (about the top 1%) |
| 16 | about 1 in 9 million | Very rare |

The route's surprise is the shipped-from surprise plus the purchase surprise: how unlikely the **whole route** is. A line that is odd on both sides (the physical path *and* the paper trail) ranks above a line that is odd on one.

### 3. Add context

Some context makes an unusual route more worrying. Each one adds points to the surprise:

| Context | Points | Applies when | Why |
|---|---|---|---|
| Invoicing-risk jurisdiction | +3 | The seller is in a listed jurisdiction that neither made nor shipped the goods | Shell-company invoicing |
| Possible origin disguise | +2 | The origin isn't China, but the goods were shipped or sold from China; textiles, apparel, footwear (HS 50–64) or steel (HS 72–73) | Colombia applies extra duties to Chinese goods in these sectors, which gives a reason to change the stated origin |
| Contraband-prone product | +1 | Spirits (22), tobacco (24), textiles, apparel and footwear (50–64), computers (8471), phones (8517), audio (8518), TVs and monitors (8528) | Contraband concentrates in these goods; our EDA found them routed far more than average |
| Border crossing | +1 | Cleared at a land-border office (Maicao, Cúcuta, Ipiales, Arauca, Leticia, Puerto Carreño, Inírida, Puerto Asís) | Known contraband corridors |

Context only raises a route that is already unusual. A normal, direct shipment of shoes through Maicao gets +2 but stays far below the level that matters.

**The invoicing-risk list** (`code/lookups/invoicing_risk_jurisdictions.csv`):

- **Colombia's official list** of non-cooperative, low- or no-tax jurisdictions, using the version in force at the time:
  - Decreto 1966 de 2014 as amended by Decreto 2095 de 2014 (37 jurisdictions), through December 2024, and applied back to 2012
  - Decreto 1496 de 2024 (25 jurisdictions) from January 2025
- **Hong Kong and Panama are left out.** Both are huge physical trading hubs where invoicing is routine, and our models already judge unusual routes through them.
- **Added:** the British Virgin Islands, the Cayman Islands and Bermuda, the top three of the Tax Justice Network's Corporate Tax Haven Index. They are on neither Colombian list but are the classic shell-company locations.

### 4. Turn points into a 0–1 score

| Points (after context) | Score |
|---|---|
| 4 or less | 0: checked, looks normal |
| 10 | 0.5: worth a look |
| 16 or more | 1 |

Between those points the score rises in a straight line. The scale is the same in every month and year, so the share of high-scoring lines can rise or fall over time, which is what makes trends meaningful.

Every line with a score above 0 gets a **reason**, for example:

> triangle CHN → PAN → VGB; shipped-from unusual (7.1) and purchase unusual (9.4); invoicing-risk jurisdiction (+3)

## How we chose the method

With no fraud labels, we tested methods by **planting fake anomalies** in real data (January 2020, models trained on a sample of 2019) and counting how many each method put among its most unusual lines.

**Model comparison** (fakes with one changed shipped-from country, share caught in the top 1%):

| Method | Random fakes | Hub fakes | Training time |
|---|---|---|---|
| Smoothed route rarity (simple counting) | 26% | 22% | seconds |
| Logistic regression | 32% | 29% | about 1 min |
| **Logistic regression + origin × chapter** | **33%** | **30%** | **about 1 min** |
| Random forest | 29% | 30% | about 5 min |
| Neural network (multilayer perceptron) | 33% | 18% | about 13 min |

The more flexible models didn't beat the logistic regression with the origin × chapter combination, and they took much longer.

**Typology test** of the final setup (both models, combined surprise, before context points). Fakes mimic the patterns above:

| Planted pattern | Fakes | Caught in the top 1% | Caught in the top 3% |
|---|---|---|---|
| Hub laundering (direct line given a shipping hub and an invoicing hub) | 879 | 81% | 96% |
| Third-party invoicing (invoice moved to an offshore centre) | 1,351 | 29% | 68% |
| Origin disguise (Chinese goods relabelled as Southeast Asian) | 977 | 5% | 19% |

The signal is strong on hub laundering, moderate on third-party invoicing (the context points add to it), and weak on origin disguise. Southeast Asian goods routed through China are common in legitimate trade, so routing alone can't tell them apart. The price and trade agreement signals are better placed for that.

## Results at a glance

- **41.6 million lines scored** (2013–2025, every month).
- **1.3–2.1% of lines score 0.5 or more** each year. The highest years are 2018 (2.1%) and 2015 (1.9%).
- **By route shape**, share scoring 0.5 or more: direct 0.01%, invoiced elsewhere 1.5%, distributor 1.9%, transit 2.9%, triangle 10.8%.
- **Recurring flagged routes include offshore invoicing.** Examples: Chinese goods invoiced from Samoa and from the British Virgin Islands (about 2,100 lines each, every year 2013–2025), and Brazilian goods invoiced from the Cayman Islands.

Yearly figures are in `outputs/routing_scores_by_year.csv`; the 30 flagged routes carrying the most value are in `outputs/routing_top_flagged_routes.csv`.

## Limits

- **Unusual is not illegal.** Some of the highest scores are oilfield service companies moving their own equipment between operations (for example, US-made tools shipped from Uganda or Tunisia). An analyst recognizes these quickly; the score's job is to surface them.
- **A fully consistent lie is invisible.** If all three countries say "Vietnam", the route looks normal. Other signals have to catch that.
- **Foreign routes only.** Goods made in or shipped from Colombia or a Colombian free zone are a domestic step, so they aren't scored.
- **2013 models lack the importer's city,** because the city is missing for all of 2012, the year they learn from.
- **The context lists and points are reasoned defaults,** not tuned on labelled cases.
- **Data-entry errors score high too.** A wrongly coded country looks like a very unusual route. For example, two 2025 lines say "shipped from St Pierre and Miquelon", but the exporter's city is San Pedro Sula, in Honduras: someone most likely picked the wrong "San Pedro". The exporter's city is worth reading for any top-scoring line. (We checked that DANE's January 2025 switch of country codes is decoded correctly; these are individual typos, not a systematic problem.)

## Reproduce

- **Scoring:** `code/scoring/routing-scoring.ipynb` (`ROUTING_RUN=full`, years via `ROUTING_YEARS`). Executed runs are in `code/scoring/runs/`.
- **Method tests:** `code/scoring/route_planted_anomaly_test.py`, `route_purchase_planted_test.py`, `route_typology_planted_test.py`; results in `outputs/routing_*planted_test_results*.csv`.
- **Summary:** `code/scoring/routing_scores_summary.py`.
- **Output:** `s3a://colombia-import-fraud-data/scores/routing/` (`routing_scores`, `routing_surprise`, `models/`). Columns are in `code/cleaning/DATA_DICTIONARY.md`.
- **Compute:** a standalone Spark 4.1.4 cluster on AWS (the project instance as master plus two t3.large workers, 4 cores in total); about 15 minutes per year, 3 hours 40 minutes for all 13 years. Setup: `outputs/aws-spark-cluster-setup.md`.
