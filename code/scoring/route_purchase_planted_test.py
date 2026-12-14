"""Planted-anomaly test for the full routing score: shipped-from model + purchase model.

Train on a sample of 2019 foreign-route lines; test on January 2020 (same data and seeds as
route_planted_anomaly_test.py, so the shipped-from fakes are the same lines). Four kinds of fakes,
0.5% of lines each:
  sf_easy   shipped-from replaced by another line's (not the real one, not the origin)
  sf_hard   shipped-from replaced by a shipping hub (PAN, HKG, USA, BEL, NLD, SGP)
  pur_easy  purchase replaced by another line's (not the real one, the origin or the shipped-from)
  pur_hard  purchase replaced by an invoicing hub (CHE, SGP, GBR, URY, PAN, USA)

Scores (surprisal, -log P):
  sf      shipped-from given the other fields
  pur     purchase given the other fields and the shipped-from country
  route   sf + pur (the routing score we'd use)
Two ways to get each P: smoothed rarity and logistic regression with origin x HS2 (the chosen model).

Run: uv run python -u code/scoring/route_purchase_planted_test.py [sample fraction]
"""
import csv
import sys
import time
from pathlib import Path

from pyspark.ml import Pipeline
from pyspark.ml.classification import LogisticRegression
from pyspark.ml.evaluation import BinaryClassificationEvaluator
from pyspark.ml.feature import OneHotEncoder, StringIndexer, VectorAssembler
from pyspark.ml.functions import vector_to_array
from pyspark.sql import SparkSession, Window, functions as F

FRAC = float(sys.argv[1]) if len(sys.argv) > 1 else 0.1
MASTER_IP = "172.31.44.217"
SHIP_HUBS = ["PAN", "HKG", "USA", "BEL", "NLD", "SGP"]
INVOICE_HUBS = ["CHE", "SGP", "GBR", "URY", "PAN", "USA"]
K = 10
N_COUNTRIES = 250
TOP_CLASSES = 40
OUT = Path(__file__).resolve().parents[2] / "outputs" / "routing_purchase_planted_test_results.csv"

spark = (SparkSession.builder.appName("route-purchase-planted-test").master(f"spark://{MASTER_IP}:7077")
         .config("spark.driver.host", MASTER_IP).config("spark.driver.memory", "3g")
         .config("spark.executor.memory", "5g").config("spark.executor.cores", "2")
         .config("spark.sql.shuffle.partitions", "16")
         .config("spark.jars.packages", "org.apache.hadoop:hadoop-aws:3.4.2")
         .config("spark.hadoop.fs.s3a.aws.credentials.provider",
                 "org.apache.hadoop.fs.s3a.auth.IAMInstanceCredentialsProvider")
         .config("spark.hadoop.fs.s3a.endpoint.region", "us-east-1")
         .config("spark.ui.showConsoleProgress", "false").getOrCreate())
spark.sparkContext.setLogLevel("ERROR")
S = "s3a://colombia-import-fraud-data/"
T0 = time.time()
log = lambda msg: print(f"[{time.time() - T0:5.0f}s] {msg}", flush=True)


def load(year, months):
    r = (spark.read.parquet(S + "routing_inputs")
         .where((F.col("year") == year) & F.col("month").isin(months)).where("route_group = 'foreign'"))
    f = (spark.read.parquet(S + "fact_imports").where((F.col("year") == year) & F.col("month").isin(months))
         .select("line_id", "importer_city_code", "net_weight_kg"))
    return (r.join(f, "line_id", "left")
            .select("line_id", "origin", "hs2", "hs4", "entry_type", "customs_office", "shipped_from", "purchase",
                    F.coalesce("importer_city_code", F.lit("none")).alias("city"),
                    F.log1p("cif_usd").alias("log_cif"),
                    F.log1p(F.greatest("net_weight_kg", F.lit(0.0))).alias("log_kg"))
            .withColumn("origin_hs2", F.concat_ws("_", "origin", "hs2")))


# ---------- data and planted fakes ----------
train = load(2019, list(range(1, 13))).sample(fraction=FRAC, seed=1).localCheckpoint()
test0 = load(2020, [1]).withColumn("u", F.rand(7)).localCheckpoint()


def donor_map(lo, hi, col, seed):
    """Lines with lo <= u < hi get the `col` value of a random other line."""
    lines = (test0.where((F.col("u") >= lo) & (F.col("u") < hi)).withColumn("r", F.rand(seed + 1))
             .withColumn("rn", F.row_number().over(Window.orderBy("r"))).select("line_id", "rn"))
    donors = (test0.select(F.col(col).alias("donor")).withColumn("r", F.rand(seed))
              .withColumn("rn", F.row_number().over(Window.orderBy("r"))).select("rn", "donor"))
    return lines.join(donors, "rn").select("line_id", "donor")


def pick(hubs, exclude, seed):
    options = F.array_except(F.array(*[F.lit(h) for h in hubs]), F.array(*exclude))
    return F.element_at(options, (F.floor(F.rand(seed) * F.size(options)) + 1).cast("int"))


u = F.col("u")
test = (test0.join(donor_map(0.0, 0.005, "shipped_from", 11).withColumnRenamed("donor", "d_sf"), "line_id", "left")
        .join(donor_map(0.01, 0.015, "purchase", 21).withColumnRenamed("donor", "d_pur"), "line_id", "left")
        .withColumn("fake_sf",
                    F.when((u < 0.005) & (F.col("d_sf") != F.col("shipped_from")) & (F.col("d_sf") != F.col("origin")), F.col("d_sf"))
                    .when((u >= 0.005) & (u < 0.01), pick(SHIP_HUBS, ["origin", "shipped_from"], 13)))
        .withColumn("fake_pur",
                    F.when((u >= 0.01) & (u < 0.015) & ~F.col("d_pur").isin(F.col("purchase"), F.col("origin"), F.col("shipped_from")),
                           F.col("d_pur"))
                    .when((u >= 0.015) & (u < 0.02), pick(INVOICE_HUBS, ["origin", "shipped_from", "purchase"], 23)))
        .withColumn("kind", F.when(F.col("fake_sf").isNotNull() & (u < 0.005), "sf_easy")
                    .when(F.col("fake_sf").isNotNull(), "sf_hard")
                    .when(F.col("fake_pur").isNotNull() & (u < 0.015), "pur_easy")
                    .when(F.col("fake_pur").isNotNull(), "pur_hard").otherwise("clean"))
        .withColumn("shipped_from", F.coalesce("fake_sf", "shipped_from"))
        .withColumn("purchase", F.coalesce("fake_pur", "purchase"))
        .drop("u", "d_sf", "d_pur", "fake_sf", "fake_pur").localCheckpoint())
KINDS = ["sf_easy", "sf_hard", "pur_easy", "pur_hard"]
counts = {r["kind"]: r["count"] for r in test.groupBy("kind").count().collect()}
n_all = train.count()
log(f"train {n_all:,} lines | test {test.count():,} lines | planted {counts}")


# ---------- smoothed rarity ----------
def smoothed(target, levels):
    """P(target | levels[-1]) smoothed toward P(target | levels[-2]) ... toward the overall share."""
    out = test.select("line_id", "kind", *{c for lv in levels for c in lv}, target)
    g = train.groupBy(target).agg(((F.count("*") + 1) / (n_all + N_COUNTRIES)).alias("p"))
    out = out.join(g, target, "left").withColumn("p", F.coalesce("p", F.lit(1.0 / (n_all + N_COUNTRIES))))
    for i, lv in enumerate(levels):
        c = train.groupBy(*lv, target).agg(F.count("*").alias(f"c{i}"))
        n = train.groupBy(*lv).agg(F.count("*").alias(f"n{i}"))
        out = (out.join(c, [*lv, target], "left").join(n, lv, "left").fillna(0, [f"c{i}", f"n{i}"])
               .withColumn("p", (F.col(f"c{i}") + K * F.col("p")) / (F.col(f"n{i}") + K)))
    return out.select("line_id", "kind", (-F.log("p")).alias("s"))


rar_sf = smoothed("shipped_from", [["origin"], ["origin", "hs2"]])
rar_pur = smoothed("purchase", [["shipped_from"], ["origin", "shipped_from"], ["origin", "hs2", "shipped_from"]])
log("rarity scored")


# ---------- logistic regression ----------
def logistic(target, cats):
    top = [r[0] for r in train.groupBy(target).count().orderBy(F.desc("count")).limit(TOP_CLASSES).collect()]
    lab = F.when(F.col(target).isin(top), F.col(target)).otherwise("OTHER")
    tr0, te0 = train.withColumn("y_cat", lab), test.withColumn("y_cat", lab)
    other = tr0.where("y_cat = 'OTHER'")
    n_other = other.count()
    w_other = other.groupBy(target).agg(((F.count("*") + 1) / (n_other + N_COUNTRIES)).alias("w_other"))
    stages = [StringIndexer(inputCol=c, outputCol=c + "_i", handleInvalid="keep") for c in cats]
    stages += [OneHotEncoder(inputCols=[c + "_i" for c in cats], outputCols=[c + "_v" for c in cats], handleInvalid="keep"),
               StringIndexer(inputCol="y_cat", outputCol="label", handleInvalid="keep"),
               VectorAssembler(inputCols=[c + "_v" for c in cats] + ["log_cif", "log_kg"], outputCol="features")]
    prep = Pipeline(stages=stages).fit(tr0)
    tr = prep.transform(tr0).select("label", "features").cache()
    t = time.time()
    m = LogisticRegression(maxIter=50, regParam=0.001, family="multinomial").fit(tr)
    log(f"logistic for {target} fitted in {time.time() - t:.0f}s ({tr.first()['features'].size} inputs)")
    tr.unpersist()
    p_cls = F.element_at(vector_to_array("probability"), F.col("label").cast("int") + 1)
    return (m.transform(prep.transform(te0)).join(w_other, target, "left")
            .withColumn("w", F.when(F.col("y_cat") == "OTHER",
                                    F.coalesce("w_other", F.lit(1.0 / (n_other + N_COUNTRIES)))).otherwise(1.0))
            .select("line_id", "kind", (-F.log(F.greatest(p_cls * F.col("w"), F.lit(1e-9)))).alias("s"))
            .localCheckpoint())


base = ["origin", "hs4", "entry_type", "customs_office", "city", "origin_hs2"]
log_sf = logistic("shipped_from", base)
log_pur = logistic("purchase", base + ["shipped_from"])


def combine(sf, pur):
    return (sf.withColumnRenamed("s", "sf").join(pur.select("line_id", F.col("s").alias("pur")), "line_id")
            .withColumn("route", F.col("sf") + F.col("pur")))


scored = {"rarity": combine(rar_sf, rar_pur).localCheckpoint(), "logistic": combine(log_sf, log_pur).localCheckpoint()}

# ---------- evaluation ----------
auc = BinaryClassificationEvaluator(labelCol="is_fake", metricName="areaUnderROC")
rows = []
for method, df in scored.items():
    df = df.withColumn("is_fake", (F.col("kind") != "clean").cast("double")).cache()
    for score in ["sf", "pur", "route"]:
        q99, q97 = df.approxQuantile(score, [0.99, 0.97], 0.0)
        r = {"method": method, "score": score}
        agg = (df.groupBy("kind").agg(F.avg((F.col(score) >= q99).cast("int")).alias("top1"),
                                      F.avg((F.col(score) >= q97).cast("int")).alias("top3")).collect())
        agg = {a["kind"]: a for a in agg}
        for kind in KINDS:
            r[f"{kind}_top1"] = round(agg[kind]["top1"], 3)
            r[f"{kind}_top3"] = round(agg[kind]["top3"], 3)
            r[f"{kind}_auc"] = round(auc.setRawPredictionCol(score).evaluate(df.where(F.col("kind").isin("clean", kind))), 3)
        rows.append(r)
        log({k: v for k, v in r.items() if not k.endswith("_auc")})
    df.unpersist()

with OUT.open("w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
log(f"saved {OUT}")
