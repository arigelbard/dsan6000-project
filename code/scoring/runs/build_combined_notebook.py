"""Builds code/scoring/combined-scoring.ipynb (the combined risk score notebook).

Run: uv run python code/scoring/runs/build_combined_notebook.py
"""
import json
from pathlib import Path

cells = []
md = lambda s: cells.append({"cell_type": "markdown", "metadata": {}, "source": s.strip("\n")})
code = lambda s: cells.append({"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [], "source": s.strip("\n")})

md(r"""
# Customs Risk Watchlist: the combined risk score

**What this notebook does.** It joins the four signal scores on `line_id` and gives every import line, January 2013 – December 2025, one **combined score** from 0 to 1. 0 means nothing looks unusual; **0.5 or more means "worth a look."**

| Signal | Question it asks | Table |
|---|---|---|
| Routing mismatch | Were the goods shipped from, or bought from, countries that are unusual for this origin and product? | `scores/routing/routing_scores` |
| Trade agreement origin | Does a duty-free (or reduced-duty) trade deal claim look wrong? Weighted by the duty it saves | `scores/agreement/agreement_scores` |
| Price anomaly | Is the declared price per kg far from what this product normally costs? | `scores/price/price_scores` |
| City–product mismatch | Does the importer's city rarely import this product, compared with the rest of Colombia? | `scores/city_product/city_product_scores` |

## How the four scores are combined

```
  Routing mismatch           Trade agreement origin
            \                    /
        ┌─────────────────────────────┐
        │ Do they point at the SAME   │
        │ problem? (the deal looks    │
        │ wrong because the goods     │
        │ were shipped from a country │
        │ outside the deal)           │
        │  yes → keep only the higher │
        │  no  → count both           │
        └──────────────┬──────────────┘
                  "route + deal"
                       │
   Price anomaly ──────┼────── City–product mismatch × 0.55
                       ▼
        ┌─────────────────────────────┐
        │ Combine: each warning adds  │
        │ to the total, never over 1  │
        └──────────────┬──────────────┘
                       ▼
               COMBINED SCORE (0–1)
```

**combined = 1 − (1 − route+deal) × (1 − price) × (1 − 0.55 × city–product)**

- Read `(1 − score)` as "the chance this warning is a false alarm." Multiplying them gives the chance that *all* the warnings are false alarms; one minus that is the chance that *at least one* is real.
- **One strong warning is enough; two medium ones add up.** Route+deal 0.4 and price 0.4 give 1 − 0.6 × 0.6 = 0.64: neither alone is worth a look, together they are. That is how an analyst reads a shipment: two independent oddities on the same line deserve a second look.
- **A signal that didn't check the line counts as 0** (no evidence either way). For example, price doesn't score electricity or fuel, and routing doesn't score goods made in Colombia.

**Why routing and trade agreement can count as one.** A "Bolivian" claim under the Andean Community deal, shipped from Argentina, is caught twice: routing sees an unusual route, and the trade agreement signal sees goods shipped from a country outside the deal. That is one fact, so when the trade agreement score includes "shipped from outside the deal," only the higher of the two counts. Otherwise the two signals saw different things and both count.

## Default weights, and why

| Signal | Default weight | Why |
|---|---|---|
| Routing mismatch | 1 | Each of these three scores was tuned so that 0.5 means "worth a look," checked against planted fake frauds, and each flags about 1–2% of lines on its own. Equal weights are the fair starting point. |
| Trade agreement origin | 1 | (same; its score already grows with the duty the claim saves) |
| Price anomaly | 1 | (same) |
| City–product mismatch | **0.55** | Its 0.5 is looser: "this city imports the product at half the national rate." An analyst treats an unusual product for a city (the front-company pattern) as *supporting* evidence. At 0.55 it can flag a line by itself only when the city imports the product at **under a tenth** of the national rate (score 0.91 or more), the cut-off the city–product EDA used. Milder mismatches only add to price or route warnings. |

Customs agencies refine weights like these from inspection results (which warnings led to seizures or fines). We have no inspection results, so the defaults rest on what each score means. **The dashboard lets the user switch signals off (weight 0) and change weights**; the formula is the same one, with each score multiplied by its weight.

**Run modes** (environment variable `COMBINED_RUN`):
- `sample` (default): January–February 2020. Writes nothing to the team bucket; small result CSVs go to `outputs/` with a `combined_sample_` prefix.
- `full`: 2013–2025, written to `s3a://colombia-import-fraud-data/scores/combined/combined_scores/`, one year at a time; finished years are skipped (`COMBINED_REBUILD=1` redoes them, `COMBINED_YEARS=2013,2014` runs a chunk).
- `COMBINED_MASTER=local` runs on this machine only, without the cluster.
""")

md("## 1. Setup")
code(r'''
import os
import time
from pathlib import Path

import numpy as np
import pandas as pd
from pyspark.sql import SparkSession, Window
from pyspark.sql import functions as F

MASTER_IP = "172.31.44.217"      # this machine; the workers connect to it (see outputs/aws-spark-cluster-setup.md)
LOCAL = os.environ.get("COMBINED_MASTER") == "local"
builder = SparkSession.builder.appName("combined-scoring")
if LOCAL:
    builder = builder.master("local[2]").config("spark.driver.memory", "4g")
else:
    builder = (builder.master(f"spark://{MASTER_IP}:7077")
               .config("spark.driver.host", MASTER_IP)
               .config("spark.driver.memory", "3g")
               .config("spark.executor.memory", "5g")
               .config("spark.executor.cores", "2"))
spark = (
    builder
    .config("spark.sql.shuffle.partitions", "8" if LOCAL else "32")
    .config("spark.jars.packages", "org.apache.hadoop:hadoop-aws:3.4.2")      # matches Spark's bundled Hadoop
    .config("spark.hadoop.fs.s3a.aws.credentials.provider",
            "org.apache.hadoop.fs.s3a.auth.IAMInstanceCredentialsProvider")    # EC2's IAM role, no keys
    .config("spark.hadoop.fs.s3a.endpoint.region", "us-east-1")
    .config("spark.sql.session.timeZone", "UTC")
    .config("spark.ui.showConsoleProgress", "false")
    .getOrCreate()
)
spark.sparkContext.setLogLevel("ERROR")
pd.set_option("display.max_columns", 40)
pd.set_option("display.width", 220)
pd.set_option("display.max_colwidth", 160)

ROOT = next(p for p in [Path.cwd(), *Path.cwd().parents] if (p / "pyproject.toml").exists())
SOURCE = "s3a://colombia-import-fraud-data/"      # shared cleaned tables and signal scores (read only here)

RUN = os.environ.get("COMBINED_RUN", "sample")
if RUN == "sample":
    YEARS, MONTHS = [2020], [1, 2]
    OUT = None                                      # a test run writes nothing to the bucket
    PREFIX = "combined_sample_"
else:
    YEARS, MONTHS = list(range(2013, 2026)), list(range(1, 13))
    OUT = SOURCE + "scores/combined/combined_scores/"
    PREFIX = "combined_"
if os.environ.get("COMBINED_YEARS"):
    YEARS = [int(y) for y in os.environ["COMBINED_YEARS"].split(",")]
REBUILD = os.environ.get("COMBINED_REBUILD") == "1"
if OUT:
    JPath = spark._jvm.org.apache.hadoop.fs.Path
    FS = JPath(OUT).getFileSystem(spark._jsc.hadoopConfiguration())
    done = lambda year: FS.exists(JPath(f"{OUT}year={year}/_SUCCESS"))

workers = spark.sparkContext._jsc.sc().getExecutorMemoryStatus().size() - 1
print(f"Spark {spark.version} | {'local' if LOCAL else f'{workers} workers'} | run = {RUN} | years {YEARS[0]}-{YEARS[-1]} | months {MONTHS}")
''')

md(r"""
## 2. Weights and the combining formula

`combine(weights)` builds the combined score as a Spark expression from the four signal columns. The dashboard uses the same formula with the user's weights: a signal that is switched off has weight 0.

`FLAG_AT` is the "worth a look" line. `n_strong_signals` counts the signals that reach it **by themselves**, after weighting. Lines with a combined score of 0.5 or more but no strong signal are the ones only the combination catches.
""")
code(r'''
SIGNALS = ["routing", "agreement", "price", "city_product"]
LABELS = {"routing": "Routing", "agreement": "Trade agreement", "price": "Price", "city_product": "City-product"}
WEIGHTS = {"routing": 1.0, "agreement": 1.0, "price": 1.0, "city_product": 0.55}
FLAG_AT = 0.5

def combine(w=WEIGHTS):
    """Combined score: 1 - (1 - route+deal)(1 - price)(1 - city-product), each score times its weight.
    route+deal = the higher of routing and trade agreement when the trade agreement score includes
    'shipped from outside the deal' (the same fact as an unusual route); otherwise both count."""
    s = {k: F.coalesce(F.col(f"{k}_score"), F.lit(0.0)) * F.lit(float(w[k])) for k in SIGNALS}
    same_fact = F.coalesce(F.col("agreement_shipped_outside"), F.lit(False)) & F.col("routing_score").isNotNull()
    route_deal = F.when(same_fact, F.greatest(s["routing"], s["agreement"])) \
                  .otherwise(1 - (1 - s["routing"]) * (1 - s["agreement"]))
    return 1 - (1 - route_deal) * (1 - s["price"]) * (1 - s["city_product"])

def combine_py(r, w=WEIGHTS):
    """The same formula in plain Python, for hand-checking rows (and for the dashboard)."""
    s = {k: (0.0 if pd.isna(r[f"{k}_score"]) else r[f"{k}_score"]) * w[k] for k in SIGNALS}
    same = bool(r["agreement_shipped_outside"]) is True and not pd.isna(r["routing_score"])
    rd = max(s["routing"], s["agreement"]) if same else 1 - (1 - s["routing"]) * (1 - s["agreement"])
    return 1 - (1 - rd) * (1 - s["price"]) * (1 - s["city_product"])

# Quick check of the worked examples in the introduction
ex = lambda **k: combine_py({**{f"{s}_score": np.nan for s in SIGNALS}, "agreement_shipped_outside": False, **k})
print("route 0.4 + price 0.4         ->", round(ex(routing_score=0.4, price_score=0.4), 3))
print("same route fact, 0.7 and 0.6  ->", round(ex(routing_score=0.7, agreement_score=0.6, agreement_shipped_outside=True), 3))
print("city-product 0.91 alone       ->", round(ex(city_product_score=0.91), 3))
''')

md(r"""
## 3. Join the four scores to every import line

One year at a time. Each signal table keeps **all** the lines it checked (score 0 = checked and normal); a line a signal didn't check has an empty score there. The price table also lists lines it couldn't score (`scorable` false, e.g. electricity, fuel); those count as not checked.

Kept with the scores, for the watchlist and the dashboard: who imported (name and tax ID, published until Nov 2022), where (city, department, customs office), what (tariff line, HS4), the route (origin, shipped from, bought from), the value, and the money at stake from the price signal (gap between declared and expected value) and the trade agreement signal (duty saved).
""")
code(r'''
def read(table, year, months):
    return spark.read.parquet(SOURCE + table).where((F.col("year") == year) & F.col("month").isin(months))

def build_year(year, months):
    lines = read("fact_imports", year, months).select(
        "line_id", "year", "month",
        F.col("importer_tax_id").alias("importer_id"), "importer_name", "importer_city_code", "importer_department",
        "customs_office", "tariff_line", "hs4",
        F.col("origin_country_iso3").alias("origin"), F.col("shipped_from_country_iso3").alias("shipped_from"),
        F.col("purchase_country_iso3").alias("purchase"), "trade_agreement", "cif_usd")
    routing = read("scores/routing/routing_scores", year, months).select(
        "line_id", F.col("score").alias("routing_score"), F.col("reason").alias("routing_reason"))
    agreement = read("scores/agreement/agreement_scores", year, months).select(
        "line_id", F.col("score").alias("agreement_score"), F.col("reason").alias("agreement_reason"),
        (F.col("check2_shipped_outside") > 0).alias("agreement_shipped_outside"),
        F.col("duty_saved_usd").alias("agreement_duty_saved_usd"))
    price = read("scores/price/price_scores", year, months).where("scorable").select(
        "line_id", F.col("score").alias("price_score"), F.col("reason").alias("price_reason"),
        F.col("direction").alias("price_direction"), F.col("value_gap_usd").alias("price_value_gap_usd"),
        F.col("extreme_ratio").alias("price_extreme_ratio"))
    city = read("scores/city_product/city_product_scores", year, months).where("scorable").select(
        "line_id", F.col("score").alias("city_product_score"), F.col("reason").alias("city_product_reason"))
    return (lines.join(routing, "line_id", "left").join(agreement, "line_id", "left")
                 .join(price, "line_id", "left").join(city, "line_id", "left"))
''')

md(r"""
## 4. Score

Columns added:

- `route_deal_score`: routing and trade agreement together (the higher of the two when both are about the route)
- `combined_score`: the combined score with the default weights; empty only if no signal checked the line
- `signals_checked`: how many of the four signals checked the line
- `n_strong_signals`: signals that reach 0.5 by themselves, after weighting
- `top_signal`: the signal with the highest weighted score (empty if all are 0)
- `reasons`: each signal's reason, for the signals that scored above 0, highest weighted score first
""")
code(r'''
def score(df, w=WEIGHTS):
    weighted = {k: F.coalesce(F.col(f"{k}_score"), F.lit(0.0)) * F.lit(float(w[k])) for k in SIGNALS}
    same_fact = F.coalesce(F.col("agreement_shipped_outside"), F.lit(False)) & F.col("routing_score").isNotNull()
    checked = sum(F.col(f"{k}_score").isNotNull().cast("int") for k in SIGNALS)
    # top signal: the highest weighted score; ties go to the earlier signal in SIGNALS
    best = F.greatest(*weighted.values())
    top = F.lit(None).cast("string")
    for k in reversed(SIGNALS):
        top = F.when((weighted[k] == best) & (best > 0), F.lit(LABELS[k])).otherwise(top)
    # reasons, highest weighted score first
    parts = F.array(*[F.struct((-weighted[k]).alias("order"),
                               F.when(F.col(f"{k}_score") > 0,
                                      F.concat(F.lit(LABELS[k] + ": "), F.coalesce(F.col(f"{k}_reason"), F.lit("(no reason given)"))))
                                .alias("text")) for k in SIGNALS])
    reasons = F.array_join(F.transform(F.array_sort(parts), lambda p: p["text"]), " | ")
    return (df
        .withColumn("route_deal_score", F.when(same_fact, F.greatest(weighted["routing"], weighted["agreement"]))
                                         .otherwise(1 - (1 - weighted["routing"]) * (1 - weighted["agreement"])))
        .withColumn("signals_checked", checked)
        .withColumn("combined_score", F.when(checked > 0, combine(w)))
        .withColumn("n_strong_signals", sum((weighted[k] >= FLAG_AT).cast("int") for k in SIGNALS))
        .withColumn("top_signal", top)
        .withColumn("reasons", F.when(F.length(reasons) > 0, reasons))
        .drop(*[f"{k}_reason" for k in SIGNALS]))

COLUMNS = ["line_id", "combined_score", "route_deal_score",
           "routing_score", "agreement_score", "price_score", "city_product_score",
           "agreement_shipped_outside", "signals_checked", "n_strong_signals", "top_signal", "reasons",
           "importer_id", "importer_name", "importer_city_code", "importer_department", "customs_office",
           "tariff_line", "hs4", "origin", "shipped_from", "purchase", "trade_agreement", "cif_usd",
           "price_direction", "price_value_gap_usd", "price_extreme_ratio", "agreement_duty_saved_usd",
           "year", "month"]

t0 = time.time()
if RUN == "sample":
    scored = score(build_year(YEARS[0], MONTHS)).select(COLUMNS).cache()
    print(f"{scored.count():,} lines scored in {time.time() - t0:.0f} s")
else:
    for year in YEARS:
        if done(year) and not REBUILD:
            print(f"{year}: already written, skipped")
            continue
        t1 = time.time()
        (score(build_year(year, MONTHS)).select(COLUMNS).drop("year")
            .repartition(12, "month")
            .write.mode("overwrite").partitionBy("month").parquet(f"{OUT}year={year}"))
        print(f"{year}: written in {time.time() - t1:.0f} s")
    scored = spark.read.option("basePath", OUT).parquet(*[f"{OUT}year={y}" for y in YEARS])
    print(f"all years done in {time.time() - t0:.0f} s")
''')

md(r"""
## 5. Integrity checks

These must all pass before the table is used:

1. one row per import line in the period, and no line twice
2. every line each signal checked made it into the join (counts match the signal tables)
3. scores are between 0 and 1, and the combined score is empty only when no signal checked the line
4. the combined score is never below the highest weighted single score
5. 2,000 random lines recomputed by hand in plain Python give the same combined score
""")
code(r'''
def source_count(table, where=None):
    df = spark.read.parquet(SOURCE + table).where(F.col("year").isin(YEARS) & F.col("month").isin(MONTHS))
    return (df.where(where) if where else df).count()

stats = scored.agg(
    F.count("*").alias("rows"), F.countDistinct("line_id").alias("distinct_ids"),
    *[F.count(f"{k}_score").alias(f"n_{k}") for k in SIGNALS],
    F.min("combined_score").alias("min_c"), F.max("combined_score").alias("max_c"),
    F.sum(F.when(F.col("combined_score").isNull() != (F.col("signals_checked") == 0), 1).otherwise(0)).alias("null_mismatch"),
    F.sum(F.when(F.col("combined_score") < F.greatest(*[F.coalesce(F.col(f"{k}_score"), F.lit(0.0)) * WEIGHTS[k] for k in SIGNALS]) - 1e-12, 1)
           .otherwise(0)).alias("below_max"),
    *[F.sum(F.when((F.col(f"{k}_score") < 0) | (F.col(f"{k}_score") > 1), 1).otherwise(0)).alias(f"out_{k}") for k in SIGNALS],
).first()

expected = {
    "rows": source_count("fact_imports"),
    "routing": source_count("scores/routing/routing_scores"),
    "agreement": source_count("scores/agreement/agreement_scores"),
    "price": source_count("scores/price/price_scores", "scorable"),
    "city_product": source_count("scores/city_product/city_product_scores", "scorable"),
}
sample_rows = scored.sample(fraction=min(1.0, 4000 / stats["rows"]), seed=7).limit(2000).toPandas()
hand = sample_rows.apply(combine_py, axis=1)
hand_diff = float(np.nanmax(np.abs(hand - sample_rows["combined_score"].astype(float))))

checks = [
    ("1. one row per import line", stats["rows"] == expected["rows"], f"{stats['rows']:,} rows vs {expected['rows']:,} in fact_imports"),
    ("1. no line twice", stats["distinct_ids"] == stats["rows"], f"{stats['distinct_ids']:,} distinct line_id"),
    *[(f"2. all {LABELS[k]} lines joined", stats[f"n_{k}"] == expected[k], f"{stats[f'n_{k}']:,} vs {expected[k]:,} in the signal table") for k in SIGNALS],
    ("3. scores within 0-1", all(stats[f"out_{k}"] == 0 for k in SIGNALS) and 0 <= stats["min_c"] and stats["max_c"] <= 1,
        f"combined {stats['min_c']:.3f} to {stats['max_c']:.3f}"),
    ("3. combined empty only when nothing checked", stats["null_mismatch"] == 0, f"{stats['null_mismatch']} mismatches"),
    ("4. combined >= highest weighted single score", stats["below_max"] == 0, f"{stats['below_max']} lines below"),
    ("5. hand recomputation matches", hand_diff < 1e-9, f"max difference {hand_diff:.1e} on {len(sample_rows):,} lines"),
]
check_table = pd.DataFrame(checks, columns=["check", "passed", "detail"])
display(check_table)
assert check_table["passed"].all(), "an integrity check failed: don't use this table"
''')

md(r"""
## 6. Results

### 6.1 How many lines are worth a look, by year

`share_flagged` = combined score 0.5 or more. `only_by_combining` = flagged lines where no single signal reaches 0.5 by itself: the extra lines the combination finds.
""")
code(r'''
by_year = (scored.groupBy("year").agg(
        F.count("*").alias("lines"),
        F.avg((F.col("combined_score") >= FLAG_AT).cast("double")).alias("share_flagged"),
        F.sum((F.col("combined_score") >= FLAG_AT).cast("int")).alias("flagged"),
        F.sum(((F.col("combined_score") >= FLAG_AT) & (F.col("n_strong_signals") == 0)).cast("int")).alias("only_by_combining"),
        F.sum((F.col("n_strong_signals") >= 2).cast("int")).alias("two_plus_strong"),
        F.avg((F.col("combined_score") >= 0.8).cast("double")).alias("share_0_8_plus"),
        F.avg((F.col("signals_checked") == 0).cast("double")).alias("share_unchecked"))
    .orderBy("year").toPandas())
by_year.to_csv(ROOT / f"outputs/{PREFIX}scores_by_year.csv", index=False)
by_year.style.format({"lines": "{:,}", "flagged": "{:,}", "only_by_combining": "{:,}", "two_plus_strong": "{:,}",
                      "share_flagged": "{:.2%}", "share_0_8_plus": "{:.2%}", "share_unchecked": "{:.2%}"})
''')

md(r"""
### 6.2 What drives the flags

For flagged lines: which signal is strongest, and how many signals are strong by themselves. Also the effect of counting the route once: lines where routing and trade agreement both saw the same unusual route.
""")
code(r'''
flagged = scored.where(F.col("combined_score") >= FLAG_AT)
drivers = (flagged.groupBy("top_signal", "n_strong_signals").count()
           .withColumn("share", F.col("count") / F.sum("count").over(Window.partitionBy()))
           .orderBy(F.desc("count")).toPandas())
drivers.to_csv(ROOT / f"outputs/{PREFIX}flag_drivers.csv", index=False)
display(drivers.style.format({"count": "{:,}", "share": "{:.1%}"}))

same = scored.where(F.col("agreement_shipped_outside") & (F.col("routing_score") > 0) & (F.col("agreement_score") > 0))
print(f"Lines where routing and trade agreement saw the same unusual route (counted once): {same.count():,}")
print(f"  ... of which flagged: {same.where(F.col('combined_score') >= FLAG_AT).count():,}")
''')

md(r"""
### 6.3 Top leads

The highest combined scores, then the largest values. Lines with a price 100× or more off (`price_extreme_ratio`, usually data errors) are left out of this list but stay in the table.
""")
code(r'''
top = (flagged.where(~F.coalesce(F.col("price_extreme_ratio"), F.lit(False)))
       .orderBy(F.desc("n_strong_signals"), F.desc("combined_score"), F.desc("cif_usd"))
       .select("year", "month", "importer_name", "importer_city_code", "tariff_line", "origin", "shipped_from", "purchase",
               "cif_usd", "combined_score", "routing_score", "agreement_score", "price_score", "city_product_score",
               "n_strong_signals", "top_signal", "reasons")
       .limit(50).toPandas())
top.to_csv(ROOT / f"outputs/{PREFIX}top_leads.csv", index=False)
top.head(20)
''')

md("## 7. Done")
code(r'''
print(f"run = {RUN} | {stats['rows']:,} lines | flagged {flagged.count():,} | {time.time() - t0:.0f} s")
print("written to:", OUT or "(sample run: nothing written to the bucket)")
print("summaries:", ", ".join(f"outputs/{PREFIX}{n}.csv" for n in ["scores_by_year", "flag_drivers", "top_leads"]))
spark.stop()
''')

nb = {"cells": cells, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                                   "language_info": {"name": "python"}}, "nbformat": 4, "nbformat_minor": 5}
out = Path(__file__).resolve().parents[1] / "combined-scoring.ipynb"
out.write_text(json.dumps(nb, indent=1, ensure_ascii=False))
print("wrote", out)
