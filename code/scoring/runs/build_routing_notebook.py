import json
import sys

cells = []
md = lambda s: cells.append({"cell_type": "markdown", "metadata": {}, "source": s.strip("\n")})
code = lambda s: cells.append({"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [], "source": s.strip("\n")})

md(r"""
# Customs Risk Watchlist: routing mismatch scoring

**What this notebook does.** For every foreign-route import line, it measures how unusual the **whole route** is (shipped-from and purchase country), given what the line is (origin, product, entry point, importer city, value, weight). Then it notes which risk contexts apply.

**Method (decided 2026-12-03, from the planted tests in `code/scoring/`):**
- **Two logistic regression models**, trained on the previous calendar year, then used on each month of the next:
  1. Shipped-from country, given origin, HS4, entry type, customs office, importer city, origin × HS2, log CIF and log weight.
  2. Purchase country, given the same inputs **plus** the shipped-from country.
- **Route surprise** = −log P(shipped-from) − log P(purchase | shipped-from) = −log P(whole route). Higher means more unusual. Both parts are kept, so each line shows which side is odd: the physical path, the paper trail, or both.
- **Boosts** (context that raises an already odd route; sizes set later from the score distribution):
  1. Invoicing-risk jurisdiction: purchase country on `code/lookups/invoicing_risk_jurisdictions.csv` and different from both origin and shipped-from
  2. Contraband-prone product: chapters 22, 24, 50–64; headings 8471, 8517, 8518, 8528
  3. Border crossing: cleared at a border customs office
  4. Possible origin disguise: origin isn't China but shipped-from or purchase is, for chapters 50–64 and 72–73

This notebook writes the **route surprise table** (one row per line) to the team bucket, `s3a://colombia-import-fraud-data/scores/routing/` (a test run writes to `scores/routing_sample/`). The final 0–1 score is computed from it afterwards, so boost sizes can change without retraining.

**Scope:** `route_group = 'foreign'` only. Lines shipped from or made in Colombia or a Colombian free zone are a domestic step, not an international route, and are left out for now.
""")

md("## 1. Setup")
code(r'''
import os
import time
from pathlib import Path

import pandas as pd
from pyspark.ml import Pipeline
from pyspark.ml.classification import LogisticRegression
from pyspark.ml.feature import OneHotEncoder, StringIndexer, VectorAssembler
from pyspark.ml.functions import vector_to_array
from pyspark.sql import SparkSession
from pyspark.sql import functions as F

MASTER_IP = "172.31.44.217"      # this machine; the workers connect to it (see outputs/aws-spark-cluster-setup.md)
spark = (
    SparkSession.builder.appName("routing-scoring")
    .master(f"spark://{MASTER_IP}:7077")
    .config("spark.driver.host", MASTER_IP)
    .config("spark.driver.memory", "3g")
    .config("spark.executor.memory", "5g")
    .config("spark.executor.cores", "2")
    .config("spark.sql.shuffle.partitions", "16")
    .config("spark.jars.packages", "org.apache.hadoop:hadoop-aws:3.4.2")      # matches Spark's bundled Hadoop
    .config("spark.hadoop.fs.s3a.aws.credentials.provider",
            "org.apache.hadoop.fs.s3a.auth.IAMInstanceCredentialsProvider")    # EC2's IAM role, no keys
    .config("spark.hadoop.fs.s3a.endpoint.region", "us-east-1")
    .config("spark.sql.session.timeZone", "UTC")
    .config("spark.ui.showConsoleProgress", "false")
    .getOrCreate()
)
spark.sparkContext.setLogLevel("ERROR")
pd.set_option("display.max_columns", 30)
pd.set_option("display.width", 200)

ROOT = next(p for p in [Path.cwd(), *Path.cwd().parents] if (p / "pyproject.toml").exists())
SOURCE = "s3a://colombia-import-fraud-data/"      # shared cleaned tables (read only)

# ---- Run settings ----
RUN = os.environ.get("ROUTING_RUN", "sample")   # "sample": quick check on a small slice; "full": every year, all training data
if RUN == "sample":
    TRAIN_FRAC, YEARS, MONTHS = 0.1, [2020], [1, 2]
    OUT = "s3a://colombia-import-fraud-data/scores/routing_sample/"
else:
    TRAIN_FRAC, YEARS, MONTHS = 1.0, list(range(2013, 2026)), list(range(1, 13))
    OUT = "s3a://colombia-import-fraud-data/scores/routing/"
if os.environ.get("ROUTING_YEARS"):   # run a chunk of years, e.g. ROUTING_YEARS=2013,2014
    YEARS = [int(y) for y in os.environ["ROUTING_YEARS"].split(",")]
REBUILD = False          # True: redo months that are already written (needed after changing the models)
# Output goes to the team bucket: with a cluster, each worker writes its own share of the files,
# so a local folder would scatter them across machines. S3 is reachable from all of them.
JPath = spark._jvm.org.apache.hadoop.fs.Path
FS = JPath(OUT).getFileSystem(spark._jsc.hadoopConfiguration())
done = lambda path: FS.exists(JPath(path + "/_SUCCESS"))

TOP_CLASSES = 40         # countries each model predicts by name; the rest are grouped as OTHER
N_COUNTRIES = 250        # for add-one smoothing of shares within OTHER
workers = spark.sparkContext._jsc.sc().getExecutorMemoryStatus().size() - 1
print(f"Spark {spark.version} | {workers} workers | run = {RUN} | years {YEARS[0]}-{YEARS[-1]} | months {MONTHS} | train fraction {TRAIN_FRAC}")
''')

md("""
## 2. Boost lookups

The invoicing-risk list changes over time: Colombia's 2014 list applies through December 2024 (and, as an approximation, back to 2012, before any list existed), the 2024 list from January 2025. The Corporate Tax Haven Index top 3 apply to all years. Hong Kong and Panama are left out (large physical hubs). Sources are in `code/lookups/README.md`.
""")
code(r'''
risk = pd.read_csv(ROOT / "code/lookups/invoicing_risk_jurisdictions.csv", dtype=str).fillna("")
risk = risk[risk.used == "true"]
RISK_UNTIL_2024 = sorted(set(risk[risk.list.isin(["colombia_2014", "cthi_top3"])].iso3))
RISK_FROM_2025 = sorted(set(risk[risk.list.isin(["colombia_2024", "cthi_top3"])].iso3))

CONTRABAND_HS2 = ["22", "24"] + [f"{c}" for c in range(50, 65)]
CONTRABAND_HS4 = ["8471", "8517", "8518", "8528"]
BORDER_OFFICES = ["34", "37", "38", "39", "42", "43", "46", "89"]   # Arauca, Ipiales, Leticia, Maicao, P. Carreño, Inírida, P. Asís, Cúcuta
DISGUISE_HS2 = [f"{c}" for c in range(50, 65)] + ["72", "73"]
print(f"invoicing-risk jurisdictions: {len(RISK_UNTIL_2024)} until Dec 2024, {len(RISK_FROM_2025)} from Jan 2025")
''')

md("""
## 3. Loading one slice

Routing columns from `routing_inputs`, plus importer city, destination department and net weight from `fact_imports`, read from the team bucket. Only the requested year/month folders are read.
""")
code(r'''
def load(year, months):
    r = (spark.read.parquet(SOURCE + "routing_inputs")
         .where((F.col("year") == year) & F.col("month").isin(months))
         .where("route_group = 'foreign'"))
    f = (spark.read.parquet(SOURCE + "fact_imports")
         .where((F.col("year") == year) & F.col("month").isin(months))
         .select("line_id", "importer_city_code", "dest_department", "net_weight_kg"))
    return (r.join(f, "line_id", "left")
            .select("line_id", "year", "month", "origin", "shipped_from", "purchase", "hs2", "hs4",
                    "entry_type", "customs_office", "dest_department", "cif_usd", "n_route_countries",
                    F.coalesce("importer_city_code", F.lit("none")).alias("city"),
                    F.log1p("cif_usd").alias("log_cif"),
                    F.log1p(F.greatest("net_weight_kg", F.lit(0.0))).alias("log_kg"))
            .withColumn("origin_hs2", F.concat_ws("_", "origin", "hs2")))
''')

md("""
## 4. The two models

`fit_model` trains a multinomial logistic regression that predicts one country column. It predicts the route's **shape** first:
- shipped-from: `SAME_AS_ORIGIN` (direct), or else the third country
- purchase: `SAME_AS_ORIGIN`, `SAME_AS_SHIPPED_FROM` (e.g. a distributor), or else the third country

Third countries: the 40 most common are classes of their own; the rest share an OTHER class, whose probability is split by each country's share of OTHER in the training year. Predicting the shape first matters: in a first test, which predicted country names only, direct shipments from rare countries (Belarus → Belarus → Belarus) topped the list just because the country is rare. `surprise` turns the model's probability for what is actually on the line into −log P.
""")
code(r'''
BASE = ["origin", "hs4", "entry_type", "customs_office", "city", "origin_hs2"]


def shape_label(target):
    """The route's shape first: same as the origin (and, for purchase, same as shipped-from)."""
    e = F.when(F.col(target) == F.col("origin"), "SAME_AS_ORIGIN")
    if target == "purchase":
        e = e.when(F.col("purchase") == F.col("shipped_from"), "SAME_AS_SHIPPED_FROM")
    return e


def fit_model(train, target, cats):
    third = shape_label(target).isNull()           # lines where the country is a third country
    top = [r[0] for r in train.where(third).groupBy(target).count().orderBy(F.desc("count")).limit(TOP_CLASSES).collect()]
    lab = shape_label(target).when(F.col(target).isin(top), F.col(target)).otherwise("OTHER")
    tr0 = train.withColumn("y_cat", lab)
    other = tr0.where("y_cat = 'OTHER'")
    n_other = other.count()
    w_other = (other.groupBy(target).agg(((F.count("*") + 1) / (n_other + N_COUNTRIES)).alias("w_other")).cache())
    stages = [StringIndexer(inputCol=c, outputCol=c + "_i", handleInvalid="keep") for c in cats]
    stages += [OneHotEncoder(inputCols=[c + "_i" for c in cats], outputCols=[c + "_v" for c in cats], handleInvalid="keep"),
               StringIndexer(inputCol="y_cat", outputCol="label", handleInvalid="keep"),
               VectorAssembler(inputCols=[c + "_v" for c in cats] + ["log_cif", "log_kg"], outputCol="features")]
    prep = Pipeline(stages=stages).fit(tr0)
    tr = prep.transform(tr0).select("label", "features").cache()
    model = LogisticRegression(maxIter=50, regParam=0.001, family="multinomial").fit(tr)
    tr.unpersist()
    return {"target": target, "top": top, "lab": lab, "prep": prep, "model": model,
            "w_other": w_other, "n_other": n_other, "n_inputs": len(model.coefficientMatrix.toArray()[0])}


def surprise(m, df, name):
    """Adds column `name` = -log P(the country on the line)."""
    t = m["target"]
    p_cls = F.element_at(vector_to_array("probability"), F.col("label").cast("int") + 1)
    w = F.when(F.col("y_cat") == "OTHER", F.coalesce("w_other", F.lit(1.0 / (m["n_other"] + N_COUNTRIES)))).otherwise(1.0)
    keep = df.columns
    out = (m["model"].transform(m["prep"].transform(df.withColumn("y_cat", m["lab"])))
           .join(m["w_other"], t, "left")
           .withColumn(name, -F.log(F.greatest(p_cls * w, F.lit(1e-9)))))
    return out.select(*keep, name)
''')

md("## 5. Boosts")
code(r'''
def add_boosts(df, year, month):
    risk_list = RISK_UNTIL_2024 if (year, month) <= (2024, 12) else RISK_FROM_2025
    third = (F.col("purchase") != F.col("origin")) & (F.col("purchase") != F.col("shipped_from"))
    china_trail = (F.col("shipped_from") == "CHN") | (F.col("purchase") == "CHN")
    o, s, p = F.col("origin"), F.col("shipped_from"), F.col("purchase")
    shape = (F.when((o == s) & (s == p), "direct")
             .when((o != s) & (s == p), "distributor")          # made elsewhere, bought and shipped from one country
             .when((o == s) & (s != p), "invoiced_elsewhere")   # shipped from the origin, invoiced by a third country
             .when((o != s) & (p == o), "transit")              # bought from the origin, shipped via another country
             .otherwise("triangle"))                            # all three differ
    return (df
            .withColumn("route_shape", shape)
            .withColumn("b_invoice_risk", F.col("purchase").isin(risk_list) & third)
            .withColumn("b_contraband_product", F.col("hs2").isin(CONTRABAND_HS2) | F.col("hs4").isin(CONTRABAND_HS4))
            .withColumn("b_border", F.col("customs_office").isin(BORDER_OFFICES))
            .withColumn("b_origin_disguise", (F.col("origin") != "CHN") & china_trail & F.col("hs2").isin(DISGUISE_HS2)))
''')

md("""
## 6. Train and score

For each year: train both models on the previous year (all of it, or a sample in a test run), save the models, then score each month and write it to `OUT/routing_surprise/year=/month=`. Rows come back from Spark in no particular order; everything is keyed on `line_id`. Finished months are skipped, so the run can be stopped and resumed.
""")
code(r'''
COLS = ["line_id", "year", "month", "origin", "shipped_from", "purchase", "route_shape", "n_route_countries", "hs2", "hs4",
        "entry_type", "customs_office", "dest_department", "cif_usd",
        "sf_surprise", "pur_surprise", "route_surprise",
        "b_invoice_risk", "b_contraband_product", "b_border", "b_origin_disguise"]
fit_log = []
t_all = time.time()
for year in YEARS:
    todo = [m for m in MONTHS if REBUILD or not done(f"{OUT}routing_surprise/year={year}/month={m}")]
    if not todo:
        print(f"{year}: all months already written")
        continue
    t0 = time.time()
    train = load(year - 1, list(range(1, 13)))
    if TRAIN_FRAC < 1:
        train = train.sample(fraction=TRAIN_FRAC, seed=1)
    train = train.localCheckpoint()
    n_train = train.count()
    m_sf = fit_model(train, "shipped_from", BASE)
    m_pur = fit_model(train, "purchase", BASE + ["shipped_from"])
    for name, m in [("shipped_from", m_sf), ("purchase", m_pur)]:
        m["model"].write().overwrite().save(f"{OUT}models/year={year}/{name}/model")
        m["prep"].write().overwrite().save(f"{OUT}models/year={year}/{name}/prep")
    fit_s = time.time() - t0
    for month in todo:
        t1 = time.time()
        df = load(year, [month])
        df = surprise(m_sf, df, "sf_surprise")
        df = surprise(m_pur, df, "pur_surprise")
        df = add_boosts(df.withColumn("route_surprise", F.col("sf_surprise") + F.col("pur_surprise")), year, month)
        path = f"{OUT}routing_surprise/year={year}/month={month}"
        df.select(*COLS).drop("year", "month").coalesce(2).write.mode("overwrite").parquet(path)
        print(f"  {year}-{month:02d} scored in {time.time() - t1:.0f}s")
    train.unpersist()
    fit_log.append({"year": year, "train_lines": n_train, "fit_min": round(fit_s / 60, 1)})
    print(f"{year}: trained on {n_train:,} lines of {year - 1} in {fit_s / 60:.1f} min")
print(f"total {(time.time() - t_all) / 60:.1f} min")
pd.DataFrame(fit_log)
''')

md("## 7. Checks")
code(r'''
in_run = F.col("year").isin(YEARS) & F.col("month").isin(MONTHS)     # checks cover this run's years only
rs = spark.read.parquet(OUT + "routing_surprise").where(in_run)
expected = (spark.read.parquet(SOURCE + "routing_inputs").where("route_group = 'foreign'")
            .where(F.col("year").isin(YEARS) & F.col("month").isin(MONTHS))
            .groupBy("year", "month").count().withColumnRenamed("count", "expected"))
got = rs.groupBy("year", "month").agg(F.count("*").alias("scored"),
                                      F.sum(F.expr("int(route_surprise is null)")).alias("null_scores"),
                                      F.countDistinct("line_id").alias("distinct_ids"))
check = expected.join(got, ["year", "month"], "left").orderBy("year", "month").toPandas()
assert (check.expected == check.scored).all() and (check.null_scores == 0).all() and (check.distinct_ids == check.scored).all()
check
''')

md("""
**How the surprise is spread.** Percentiles of each part (in surprise points, natural log). A point is a factor of about 2.7 in probability: a line at 7 points is about e⁷ ≈ 1,100 times less likely than a certain route.
""")
code(r'''
qs = [0.5, 0.9, 0.95, 0.99, 0.999]
spread = pd.DataFrame({c: rs.approxQuantile(c, qs, 0.001) for c in ["sf_surprise", "pur_surprise", "route_surprise"]},
                      index=[f"p{q * 100:g}" for q in qs]).round(2)
spread
''')

md("**By route shape.** Direct routes should score lowest and triangles highest, without every triangle being extreme.")
code(r'''
shapes = (rs.groupBy("route_shape").agg(F.count("*").alias("lines"),
                                        F.percentile_approx("route_surprise", 0.5).alias("median"),
                                        F.percentile_approx("route_surprise", 0.99).alias("p99"))
          .withColumn("share", F.col("lines") / rs.count()).orderBy("median").toPandas().round(3))
shapes
''')

md("**How often each boost applies,** and the median and 99th-percentile route surprise with and without it.")
code(r'''
rows = []
for b in ["b_invoice_risk", "b_contraband_product", "b_border", "b_origin_disguise"]:
    for flag in [True, False]:
        sub = rs.where(F.col(b) == flag)
        n = sub.count()
        med, p99 = sub.approxQuantile("route_surprise", [0.5, 0.99], 0.001) if n else (None, None)
        rows.append({"boost": b, "applies": flag, "lines": n, "share": n / rs.count(), "median_surprise": med, "p99_surprise": p99})
pd.DataFrame(rows).round(3)
''')

md("**The most unusual routes,** with the importer (names are published until November 2022). Before boosts.")
code(r'''
names = (spark.read.parquet(SOURCE + "fact_imports").where(F.col("year").isin(YEARS) & F.col("month").isin(MONTHS))
         .select("line_id", "importer_tax_id", "importer_name"))
top = (rs.orderBy(F.desc("route_surprise")).limit(20).join(names, "line_id", "left")
       .orderBy(F.desc("route_surprise"))
       .select("year", "month", "origin", "shipped_from", "purchase", "route_shape", "hs4", "customs_office", F.round("cif_usd", 0).alias("cif_usd"),
               F.round("sf_surprise", 1).alias("sf"), F.round("pur_surprise", 1).alias("pur"), F.round("route_surprise", 1).alias("route"),
               "importer_tax_id", "importer_name")
       .toPandas())
top
''')

md(r"""
## 8. Final routing score (0–1)

Cheap to recompute: it only reads the route surprise table, so the settings below can change without retraining.

1. **Boosts** add surprise points: invoicing-risk jurisdiction +3, possible origin disguise +2, contraband-prone product +1, border crossing +1.
2. **Curve:** a fixed straight line on the boosted points, the same every month so trends over time mean something. 4 points or less → 0 (about the most common 90% of lines), 10 → 0.5 ("worth a look", about the top 1%), 16 or more → 1.
3. **Reason:** a short text for each line with a score above 0: the route, which side is unusual, and which boosts applied.

Written to `OUT/routing_scores/year=/month=` with every scored line (score 0 means "checked, looks normal").
""")
code(r'''
BOOST_POINTS = {"b_invoice_risk": 3.0, "b_origin_disguise": 2.0, "b_contraband_product": 1.0, "b_border": 1.0}
ZERO_AT, ONE_AT = 4.0, 16.0          # surprise points where the score is 0 and 1
BOOST_LABEL = {"b_invoice_risk": "invoicing-risk jurisdiction", "b_origin_disguise": "possible origin disguise",
               "b_contraband_product": "contraband-prone product", "b_border": "border crossing"}
PART_UNUSUAL = 4.0                   # a part counts as "unusual" in the reason text from this many points


def final_scores(rs):
    boost = sum(F.when(F.col(b), F.lit(p)).otherwise(F.lit(0.0)) for b, p in BOOST_POINTS.items())
    adj = F.col("route_surprise") + F.col("boost_points")
    route_txt = F.concat_ws(" → ", "origin", "shipped_from", "purchase")
    parts = F.concat_ws(" and ",
                        F.when(F.col("sf_surprise") >= PART_UNUSUAL, F.format_string("shipped-from unusual (%.1f)", "sf_surprise")),
                        F.when(F.col("pur_surprise") >= PART_UNUSUAL, F.format_string("purchase unusual (%.1f)", "pur_surprise")))
    boosts = F.concat_ws(", ", *[F.when(F.col(b), F.lit(f"{BOOST_LABEL[b]} (+{p:g})")) for b, p in BOOST_POINTS.items()])
    nonempty = lambda c: F.when(c != "", c)          # concat_ws gives "" when every part is empty
    parts, boosts = nonempty(parts), nonempty(boosts)
    return (rs.withColumn("boost_points", boost)
            .withColumn("adjusted_surprise", adj)
            .withColumn("score", F.least(F.lit(1.0), F.greatest(F.lit(0.0), (adj - ZERO_AT) / (ONE_AT - ZERO_AT))))
            .withColumn("reason", F.when(F.col("score") > 0, F.concat_ws("; ",
                        F.concat(F.col("route_shape"), F.lit(" "), route_txt), parts, boosts))))


scores = final_scores(spark.read.parquet(OUT + "routing_surprise").where(in_run))
for (y, m) in scores.select("year", "month").distinct().orderBy("year", "month").collect():
    scores.where((F.col("year") == y) & (F.col("month") == m)).drop("year", "month") \
          .coalesce(2).write.mode("overwrite").parquet(f"{OUT}routing_scores/year={y}/month={m}")
sc = spark.read.parquet(OUT + "routing_scores").where(in_run).cache()
print(f"{sc.count():,} lines in routing_scores")
''')

md("**How many lines land at each score level,** overall and by route shape (share of lines).")
code(r'''
band = (F.when(F.col("score") == 0, "0")
        .when(F.col("score") < 0.5, "0–0.5")
        .when(F.col("score") < 1, "0.5–1")
        .otherwise("1"))
levels = sc.withColumn("band", band)
overall = levels.groupBy("band").count().withColumn("share", F.col("count") / sc.count()).orderBy("band").toPandas()
by_shape = (levels.groupBy("route_shape").pivot("band", ["0", "0–0.5", "0.5–1", "1"]).count().fillna(0).toPandas()
            .set_index("route_shape"))
by_shape = by_shape.div(by_shape.sum(axis=1), axis=0).round(4)
display(overall.round(4))
by_shape
''')

md("**Effect of the boosts:** lines at 0.5 or more with and without them, and which boosts the high scorers carry.")
code(r'''
no_boost = F.least(F.lit(1.0), F.greatest(F.lit(0.0), (F.col("route_surprise") - ZERO_AT) / (ONE_AT - ZERO_AT)))
eff = sc.agg(F.sum(F.expr("int(score >= 0.5)")).alias("score_0.5_plus"),
             F.sum((no_boost >= 0.5).cast("int")).alias("without_boosts")).toPandas()
display(eff)
hi = sc.where("score >= 0.5")
pd.DataFrame([{"boost": BOOST_LABEL[b], "share_of_lines_scoring_0.5_plus": hi.where(F.col(b)).count() / hi.count(),
               "share_of_all_lines": sc.where(F.col(b)).count() / sc.count()} for b in BOOST_POINTS]).round(3)
''')

md("**Examples:** a random sample of lines scoring 0.5 or more, with their reasons (not just the extremes).")
code(r'''
(sc.where("score >= 0.5").orderBy(F.rand(3)).limit(12)
   .select("year", "month", F.round("score", 2).alias("score"), "hs4", "customs_office", F.round("cif_usd", 0).alias("cif_usd"), "reason")
   .toPandas().style.hide(axis="index"))
''')

nb = {"cells": cells, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                                    "language_info": {"name": "python"}}, "nbformat": 4, "nbformat_minor": 5}
for i, c in enumerate(nb["cells"]):
    c["id"] = f"cell-{i}"
json.dump(nb, open(sys.argv[1], "w"), indent=1, ensure_ascii=False)
print("written", sys.argv[1], len(cells), "cells")
