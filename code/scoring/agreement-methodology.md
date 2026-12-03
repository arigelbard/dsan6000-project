# Trade agreement origin signal: how it works

Part of the Customs Risk Watchlist. This signal gives every import line from 2013 to 2025 that **claims a trade agreement preference** a score from 0 to 1. The score combines how likely the claim is to be wrong with how much duty it saves.

A high score means a claim is worth a closer look, not that it is illegal. We have no fraud labels, and most odd-looking claims have ordinary explanations.

## What it looks for

Colombia has trade agreements with the US, the EU, Mexico, Mercosur and about twenty other partners. Goods made in a member country can claim a lower tariff, usually 0% instead of about 10%. Over 2012–2025, about 6.6 million lines (14.5%) claimed a preference, saving an estimated USD 30 billion in duty.

Customs guidance (World Customs Organization, EU anti-fraud office reports) describes how preferential origin is abused:

| Pattern | What it looks like |
|---|---|
| **False origin** (origin disguise) | Goods from a country with no agreement, often China, are relabeled as made in a member country so they pay the lower rate |
| **Transshipment** | The goods pass through a third country on the way, where they may be relabeled or swapped. Most agreements require direct shipment or proof that the goods stayed under customs control in transit |
| **Wrong or ineligible claim** | The origin country isn't in the claimed agreement, or wasn't in it yet (or any more) at that date |

Our EDA found that the declared origin almost always matches the agreement: only 0.06% of claims name a non-member origin, and 88% of those are Venezuelan goods in 2012–13 during a known transition. Checking membership alone would flag almost nothing. Fraud would hide where the paperwork says "member" but the shipment or the product doesn't fit.

## How a claim is scored

**agreement score = suspicion × duty weight**

### 1. Three checks

Each check gives a number from 0 to 1 and is kept as its own column.

| Check | Question | Score |
|---|---|---|
| **1. Membership** | Was the origin country in the claimed agreement **in that month**? | 0 if yes. 1 if not. 0.2 in a known transition. 0.3 within 3 months of a country joining or leaving (goods already on the way) |
| **2. Shipped from outside** | The origin is a member, but were the goods shipped from a country outside the agreement? | 1 on a rare path. 0.5 on a common one (used by 5%+ of that origin's claims under the agreement in the past 12 months, such as Bolivian goods through Chilean ports). Colombian free zones don't count as outside |
| **3. Unlikely origin** | Does the shipment look like it came from the declared origin? | From a model (below): 0 at 1 surprise point or less, 0.5 at 2, 1 at 3 or more |

Membership dates come from `code/lookups/agreement_member_dates.csv`. Two known transitions are not treated as evasion:

- **UK:** UK goods kept claiming the EU code after Brexit, until the UK's own agreement took effect in June 2022. UK claims under the EU code after that count as outside.
- **Venezuela:** Venezuelan goods claimed the Andean code in 2012–13, after Venezuela had left the Andean Community.

**Check 3's model.** A relabel changes the paperwork, not the shipment: Chinese goods declared as US-made still arrive where, how and at the price Chinese goods do. So for each year, a **multinomial logistic regression** (Spark MLlib) learns what each origin's shipments look like and predicts the origin from:

- the product (4-digit HS heading)
- the customs office, and the product chapter × customs office combination
- the transport mode and the vessel's flag
- the value and the weight (log scale)

It never sees the shipped-from or purchase country or the claimed agreement, which a fraudster can change on paper. It learns from a random sample of 1.5 million foreign-origin lines (claimed or not) from the **previous 3 years**. Three years, because bulk and one-off goods (grain, bus fleets) arrive in a few big lines, not every year. The 40 most common origins are predicted by name; rarer ones share an "other" group.

The **surprise** compares the model's probability of the declared origin for this shipment with that origin's share of all shipments: surprise = ln(usual share ÷ probability for this shipment), and 0 if the origin is at least as likely as usual. Each point makes the declared origin about 2.7 times less likely than for an average shipment. So 2 points (check 3 = 0.5) means about 7 times less likely, and 3 points (check 3 = 1) about 20 times.

Comparing with the usual share matters. A first version used the raw probability, −ln(probability). Small suppliers (Luxembourg, Paraguay, El Salvador) get a low probability on every shipment simply because they ship little, so 40–60% of their claims were flagged: origins with under 20,000 claims were 2.8% of claims but 30% of the flags. After the adjustment, check 3 fires about equally for big and small origins (1.0% vs 0.9% of claims in the test months).

The reason text also gives how many lines of the product (6-digit HS) the origin sent in the past 36 months, as context.

### 2. Suspicion

suspicion = 1 − (1 − check 1) × (1 − check 2) × (1 − check 3)

Two weak signs add up, and one strong sign is enough.

### 3. Duty weight

- **Usual rate:** the median tariff rate paid on the same 6-digit product in the past 12 months by foreign lines that claim nothing. If the product has fewer than 20 such lines, the 4-digit group is used, then the 2-digit chapter.
- **Points saved** = usual rate − rate paid.
- **Duty weight** = points saved ÷ 10, capped at 1. A claim that saves nothing has no reason to cheat, so it scores 0.
- **Duty saved (USD)** = points saved × CIF value. It is a separate column, used to rank flagged claims by money at stake.

### 4. Reading the score

| Score | Meaning |
|---|---|
| 0 | Checked, looks normal (or saves no duty) |
| 0.5 or more | Worth a look |
| 1 | A strong sign, on a claim saving 10+ tariff points |

Every claim with a score above 0 gets a **reason**, for example:

> shipped from USA, outside the agreement (rare path); saves 35 tariff points (about USD 78,672)

> shipment unusual for origin DNK (3.6 points; DNK sent 6 lines of HS6 100390 in the past 36 months); saves 54 tariff points (about USD 4,105,156)

**Time:** each month is judged only with data from before it (12 months for the usual rate and shipping paths, 3 years for check 3's model), so the scores can be replayed as if the data were arriving. 2012 is history only, so the 2013 and 2014 models learn from 1 and 2 years.

## How we tested it

With no fraud labels, we **planted fake claims** in January–February 2020 and scored them along with the 81,062 real claims. Each fake copies a real line and changes it to match one of the patterns above. The member country and agreement are drawn in proportion to real claims, so most fakes pretend to be from the USA or the EU. Fakes were built only on products that save at least 5 tariff points, because nobody fakes an origin to save nothing.

| Planted pattern | Fakes | Score 0.5 or more | In the top 1% |
|---|---|---|---|
| **Lazy relabel**: Chinese goods relabeled as a member's, still shipped and sold from China | 1,500 | 100% | 80% |
| **Wrong agreement**: a real claim switched to an agreement its origin isn't in | 1,500 | 100% | 77% |
| **Relabeled origin**: Chinese goods relabeled as a member's, with a member's shipping and invoice trail | 1,500 | 51% | 44% |
| (real claims) | 81,062 | 1.7% | 1% |

The fully consistent relabel is the hard case. The fakes keep the Chinese shipment's port, vessel, value and weight, because only the paperwork changes. About half score 0.5 or more whatever member they pose as: 53% as US goods, 63% as Brazilian, 57% as German, 33–42% as Spanish, Italian or French. The **price signal** can help with the rest: relabeled goods keep their original, often lower, price. And if the goods are also shipped through the member country first, the shipment itself looks local, and check 3 can't see it.

Results: `outputs/agreement_sample_fakes_results.csv`, `outputs/agreement_sample_fakes_by_member.csv` and `outputs/agreement_sample_surprise_adjustment.csv`.

### Choosing check 3's method

Three ways to measure "unlikely origin" were compared on the same relabeled fakes (models trained on 10% of 2019; `code/scoring/agreement_origin_model_test.py`). The share of fakes is measured among the real claims' top 1%, 3% and 5% for that measure alone:

| Method | Top 1% | Top 3% | Top 5% | Posing as USA, top 3% | Training time |
|---|---|---|---|---|---|
| Counting: how often the origin sent this 6-digit product in 36 months | 27% | 37% | 43% | 17% | none |
| **Logistic regression** (origin from the shipment) | **31%** | **50%** | **60%** | **28%** | 56 s |
| Random forest (same features, 30 trees, depth 12) | 13% | 30% | 41% | 4% | 323 s |

The logistic regression was best on every measure. In the scoring run (trained on 3 years), adjusting its surprise for the origin's usual share raised its catch further: 55% of relabeled fakes in the top 1% instead of 44%, and 55% instead of 22% for fakes posing as US goods. The random forest was overconfident: it often gave an ordinary shipment's real origin a probability of exactly 0 (Argentine biscuits arriving at Buenaventura got the maximum surprise), which makes a poor anomaly score. The same pattern held for the routing signal's models. Results: `outputs/agreement_origin_model_test_results.csv`.

An earlier version used counting for check 3, first over 12 months and then 36. The 12-month count flagged bulk and one-off goods (barley, bus fleets, army vehicles) from regular suppliers that hadn't shipped that year.

## Results at a glance

- **6,162,838 claims scored** (2013–2025, every month). All monthly counts match the input; no empty scores.
- **2.0% score 0.5 or more** overall: 2.3–2.5% a year in 2013–16, 1.5–2.0% from 2017.
- **What drives high scores:** shipped from outside (check 2) appears in 55% of claims scoring 0.5 or more, unlikely origin (check 3) in 48%, and a non-member origin (check 1) in 1.3%.
- **Small origins are no longer over-flagged by check 3:** it fires on 1.5% of claims from origins with under 20,000 claims and 1.3% from the rest. Those origins are 2.8% of claims and 8% of flags (30% before the adjustment). The extra flags come from check 2: Bolivian goods shipped from Argentina or Chile (35% of Bolivian claims flagged) and Honduran goods (32%).
- **Non-member origins** are rare (1,860 claims outside, 8,605 in a known transition). They rise in 2022–24 (184, 567 and 450 claims, at most 0.11%): mostly UK goods still claiming the EU code after the UK's own agreement took effect (1,108 claims), plus Irish goods under the UK code (40).
- **Agreements with the highest flag shares:** Paraguay ACE 59 (16%), Canada (13%), the Northern Triangle (13%), EFTA (8%), Argentina ACE 59 (8%), against 1.3–1.5% for the EU and US agreements.
- **Top flags by duty saved** fall into two groups:
  - **"Bolivian" soybean oil and soybean meal shipped from Argentina or Chile** under the Andean Community code (40 of the top 50): 2,325 flagged claims paying 0% where the usual rate is 26% (median), about USD 327 million of estimated duty saved. It fits the classic pattern of a big producer's goods (here Argentina's) labeled as a neighbour's to get the Andean Community's full exemption. But Bolivia is landlocked and does export soy through those countries, so a certificate check would settle each case. Check 2 flags these; check 3 does not (the shipments look like ordinary Bolivian soy once Bolivia's small size is allowed for).
  - **Large one-off purchases flagged by check 3** (10 of the top 50): malting barley for a brewery from Denmark, France and Canada, feed wheat from Brazil, Peruvian palm oil, Uruguayan rice, Polish vehicles. The origin is plausible, but the shipment is unusual for that country. An analyst can clear these quickly.

Yearly figures: `outputs/agreement_scores_by_year.csv`. By agreement: `outputs/agreement_scores_by_agreement.csv`. The 50 flagged claims with the most duty saved: `outputs/agreement_top_flagged.csv`.

## Limits

- **Odd is not illegal.** Many top claims have plain explanations an analyst sees at once. For example, the central bank imports Swiss banknote ink shipped from Germany, and Mexican-made Can-Am vehicles come via the USA.
- **A consistent lie is only half seen.** Check 3 catches about half of fully consistent relabels. See the test above.
- **Check 2 overlaps with the routing signal.** Both can fire on the same route. The combined score must count that fact once.
- **The usual rate is an approximation** of the general (MFN) tariff, from what non-claiming importers paid. Other exemptions can pull it down.
- **Colombian and free-zone origins aren't scored** (138,983 claims in 2013–2025, 2.2%; 24% of Andean Community claims). Membership can't be checked for them, and a breakdown shows they are a different mechanism: almost all are **vehicles and vehicle parts finishing an assembly program** (customs regimes C46/C48, "import preceded by an import for processing or assembly", 92%) or **goods leaving a Colombian free zone** (C20, 7%). They are declared as made in Colombia, claim the Andean Community code and pay 0%. The importers are the country's car and bus assemblers (GM Colmotores, SOFASA-Renault, Hino, Superpolo) and their parts suppliers; the parts were shipped from Japan, China, Korea, Brazil and France. Only 338 claims (USD 0.9 million) are ordinary imports declaring a Colombian origin, too few to matter. Whether an assembler's local content really earns the preference is a question for the assembly program's rules, not for this signal.
- **Check 3 judges the shipment, not the paperwork.** A legitimate but unusual shipment (a rare port, an odd vessel, an unusual price) can score high; the reason text gives the context.
- **Thresholds are reasoned defaults** (1–3 surprise points, 5%, 10 tariff points), not tuned on labeled cases. The surprise cut-offs were set so that about 1.7% of real claims in the test months score 0.5 or more, the same as before the adjustment.

## Reproduce

- **Scoring:** `code/scoring/agreement-scoring.ipynb` (`AGREEMENT_RUN=sample` or `full`, years via `AGREEMENT_YEARS`; `AGREEMENT_MASTER=local` runs without the cluster). It is generated by `code/scoring/runs/build_agreement_notebook.py`. Executed runs are in `code/scoring/runs/`.
- **Membership dates:** `code/lookups/agreement_member_dates.csv` (sources in `code/lookups/README.md`).
- **Method test (check 3):** `code/scoring/agreement_origin_model_test.py`.
- **Compute:** the same standalone Spark cluster as routing (project instance as master, two t3.large workers): each year's model takes about 3 minutes to train and its year about 1 more to score; all 13 years took 61 minutes, plus 3 for the final checks.
- **Output:** `s3a://colombia-import-fraud-data/scores/agreement/` (`agreement_scores`; `models/year=…/origin/` with each year's fitted model and input pipeline; `history/` with the monthly counts the windows use). Columns are in `code/cleaning/DATA_DICTIONARY.md`.
