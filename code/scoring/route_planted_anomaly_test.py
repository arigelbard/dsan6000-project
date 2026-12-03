"""Planted-anomaly test for the routing signal, on the standalone cluster.

Train on a sample of 2019 foreign-route lines; test on January 2020. In the test month,
0.5% of lines get an "easy" fake shipped-from country (taken from a random other line)
and 0.5% a "hard" fake (a real hub: PAN, HKG, USA, BEL, NLD, SGP). Fakes that equal the
real shipped-from or the origin are not planted. Features are never changed, only the
shipped-from country, so a good method finds the fakes from the other fields.

Each method scores every test line by surprisal, -log P(shipped_from | other fields):
  rarity    smoothed share of the route in origin + HS2, falling back to origin, then all
  logit     multinomial logistic regression (one-hot origin, HS4, entry type, office, city, log CIF, log kg)
  logit_x   same, plus an origin x HS2 input
  rf        random forest on the categories directly (top 250 levels each)
  mlp       neural net (MLlib multilayer perceptron): logit's inputs, one hidden layer of 64

Run: uv run python -u code/scoring/route_planted_anomaly_test.py [sample fraction] [methods, comma-separated]
The sample shifts slightly between runs, so compare methods from the same run.
"""
import csv
import sys
import time
from pathlib import Path

from pyspark.ml import Pipeline
from pyspark.ml.classification import LogisticRegression, MultilayerPerceptronClassifier, RandomForestClassifier
from pyspark.ml.evaluation import BinaryClassificationEvaluator
from pyspark.ml.feature import OneHotEncoder, StringIndexer, VectorAssembler
from pyspark.ml.functions import vector_to_array
from pyspark.sql import SparkSession, Window, functions as F

FRAC = float(sys.argv[1]) if len(sys.argv) > 1 else 0.1
METHODS = sys.argv[2].split(",") if len(sys.argv) > 2 else ["rarity", "logit", "logit_x", "rf", "mlp"]
MASTER_IP = "172.31.44.217"
HUBS = ["PAN", "HKG", "USA", "BEL", "NLD", "SGP"]
K = 10                 # smoothing strength for rarity (pseudo-lines)
N_COUNTRIES = 250      # for add-one smoothing of country shares
TOP_CLASSES = 40       # shipped-from classes the models predict; the rest are OTHER
TOP_LEVELS = 250       # random forest: levels kept per category
OUT = Path(__file__).resolve().parents[2] / "outputs" / (
    "routing_planted_test_results.csv" if len(sys.argv) <= 2 else f"routing_planted_test_results_{'_'.join(METHODS)}.csv")

spark = (SparkSession.builder.appName("route-planted-test").master(f"spark://{MASTER_IP}:7077")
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
            .select("line_id", "origin", "hs2", "hs4", "entry_type", "customs_office", "shipped_from",
                    F.coalesce("importer_city_code", F.lit("none")).alias("city"),
                    F.log1p("cif_usd").alias("log_cif"),
                    F.log1p(F.greatest("net_weight_kg", F.lit(0.0))).alias("log_kg"))
            .withColumn("origin_hs2", F.concat_ws("_", "origin", "hs2")))


# ---------- data and planted fakes ----------
train = load(2019, list(range(1, 13))).sample(fraction=FRAC, seed=1).localCheckpoint()
test0 = load(2020, [1]).withColumn("u", F.rand(7)).localCheckpoint()

easy = (test0.where("u < 0.005").withColumn("r", F.rand(12))
        .withColumn("rn", F.row_number().over(Window.orderBy("r"))).select("line_id", "rn"))
donors = (test0.select(F.col("shipped_from").alias("donor")).withColumn("r", F.rand(11))
          .withColumn("rn", F.row_number().over(Window.orderBy("r"))).select("rn", "donor"))
hub_options = F.array_except(F.array(*[F.lit(h) for h in HUBS]), F.array("origin", "shipped_from"))
hub_pick = F.element_at(hub_options, (F.floor(F.rand(13) * F.size(hub_options)) + 1).cast("int"))
fake = (F.when((F.col("u") < 0.005) & (F.col("donor") != F.col("shipped_from")) & (F.col("donor") != F.col("origin")),
               F.col("donor"))
        .when((F.col("u") >= 0.005) & (F.col("u") < 0.01), hub_pick))
test = (test0.join(easy.join(donors, "rn").select("line_id", "donor"), "line_id", "left")
        .withColumn("fake", fake)
        .withColumn("kind", F.when(F.col("fake").isNull(), "clean").when(F.col("u") < 0.005, "easy").otherwise("hard"))
        .withColumn("true_shipped_from", F.col("shipped_from"))
        .withColumn("shipped_from", F.coalesce("fake", "shipped_from"))
        .drop("u", "donor", "fake").localCheckpoint())
kinds = {r["kind"]: r["count"] for r in test.groupBy("kind").count().collect()}
log(f"train {train.count():,} lines | test {test.count():,} lines | planted {kinds}")

# ---------- method 1: smoothed rarity ----------
n_all = train.count()
g = train.groupBy("shipped_from").agg(((F.count("*") + 1) / (n_all + N_COUNTRIES)).alias("p_g"))
o_sf = train.groupBy("origin", "shipped_from").agg(F.count("*").alias("c_o"))
o_n = train.groupBy("origin").agg(F.count("*").alias("n_o"))
oh_sf = train.groupBy("origin", "hs2", "shipped_from").agg(F.count("*").alias("c_oh"))
oh_n = train.groupBy("origin", "hs2").agg(F.count("*").alias("n_oh"))
rar = (test.select("line_id", "kind", "origin", "hs2", "shipped_from")
       .join(g, "shipped_from", "left").join(o_sf, ["origin", "shipped_from"], "left").join(o_n, "origin", "left")
       .join(oh_sf, ["origin", "hs2", "shipped_from"], "left").join(oh_n, ["origin", "hs2"], "left")
       .fillna(0, ["c_o", "n_o", "c_oh", "n_oh"])
       .withColumn("p_g", F.coalesce("p_g", F.lit(1.0 / (n_all + N_COUNTRIES))))
       .withColumn("p_o", (F.col("c_o") + K * F.col("p_g")) / (F.col("n_o") + K))
       .withColumn("p", (F.col("c_oh") + K * F.col("p_o")) / (F.col("n_oh") + K))
       .select("line_id", "kind", (-F.log("p")).alias("score")))
scores = {"rarity": rar} if "rarity" in METHODS else {}
log("rarity scored")

# ---------- shared label setup for the models ----------
top = [r[0] for r in train.groupBy("shipped_from").count().orderBy(F.desc("count")).limit(TOP_CLASSES).collect()]
lab = F.when(F.col("shipped_from").isin(top), F.col("shipped_from")).otherwise("OTHER")
train, test = train.withColumn("y_cat", lab), test.withColumn("y_cat", lab)
# Within OTHER, split the probability by each country's share of OTHER in training
other = train.where("y_cat = 'OTHER'")
n_other = other.count()
w_other = other.groupBy("shipped_from").agg(((F.count("*") + 1) / (n_other + N_COUNTRIES)).alias("w_other"))
label_ix = StringIndexer(inputCol="y_cat", outputCol="label", handleInvalid="keep").fit(train)


def model_scores(pred):
    p_cls = F.element_at(vector_to_array("probability"), F.col("label").cast("int") + 1)
    return (pred.join(w_other, "shipped_from", "left")
            .withColumn("w", F.when(F.col("y_cat") == "OTHER",
                                    F.coalesce("w_other", F.lit(1.0 / (n_other + N_COUNTRIES)))).otherwise(1.0))
            .select("line_id", "kind", (-F.log(F.greatest(p_cls * F.col("w"), F.lit(1e-9)))).alias("score")))


# ---------- methods 2 and 3: logistic regression ----------
def one_hot_prep(cats):
    stages = [StringIndexer(inputCol=c, outputCol=c + "_i", handleInvalid="keep") for c in cats]
    stages += [OneHotEncoder(inputCols=[c + "_i" for c in cats], outputCols=[c + "_v" for c in cats], handleInvalid="keep"),
               VectorAssembler(inputCols=[c + "_v" for c in cats] + ["log_cif", "log_kg"], outputCol="features")]
    return Pipeline(stages=stages).fit(train)


def logistic(name, cats):
    if name not in METHODS:
        return
    prep = one_hot_prep(cats)
    tr = label_ix.transform(prep.transform(train)).select("label", "features").cache()
    t = time.time()
    m = LogisticRegression(maxIter=50, regParam=0.001, family="multinomial").fit(tr)
    log(f"{name} fitted in {time.time() - t:.0f}s ({tr.first()['features'].size} inputs)")
    tr.unpersist()
    scores[name] = model_scores(m.transform(label_ix.transform(prep.transform(test)))).localCheckpoint()


base = ["origin", "hs4", "entry_type", "customs_office", "city"]
logistic("logit", base)
logistic("logit_x", base + ["origin_hs2"])

# ---------- method 5: neural net (multilayer perceptron) ----------
if "mlp" in METHODS:
    prep = one_hot_prep(base)
    tr = label_ix.transform(prep.transform(train)).select("label", "features").cache()
    n_in, n_out = tr.first()["features"].size, len(label_ix.labelsArray[0])
    t = time.time()
    mlp = MultilayerPerceptronClassifier(layers=[n_in, 64, n_out], maxIter=100, blockSize=128, seed=1).fit(tr)
    log(f"mlp fitted in {time.time() - t:.0f}s ({n_in} inputs, 64 hidden, {n_out} outputs)")
    tr.unpersist()
    scores["mlp"] = model_scores(mlp.transform(label_ix.transform(prep.transform(test)))).localCheckpoint()

# ---------- method 4: random forest on categories ----------
rf_cats = ["origin", "hs2", "hs4", "entry_type", "customs_office", "city"]
if "rf" in METHODS:
    rtr, rte = train, test
    for c in rf_cats:
        keep = [r[0] for r in train.groupBy(c).count().orderBy(F.desc("count")).limit(TOP_LEVELS).collect()]
        capped = F.when(F.col(c).isin(keep), F.col(c)).otherwise("other")
        rtr, rte = rtr.withColumn(c + "_c", capped), rte.withColumn(c + "_c", capped)
    prep = Pipeline(stages=[StringIndexer(inputCol=c + "_c", outputCol=c + "_i", handleInvalid="keep") for c in rf_cats]
                    + [VectorAssembler(inputCols=[c + "_i" for c in rf_cats] + ["log_cif", "log_kg"], outputCol="features")]).fit(rtr)
    tr = label_ix.transform(prep.transform(rtr)).select("label", "features").cache()
    t = time.time()
    rf = RandomForestClassifier(numTrees=30, maxDepth=12, maxBins=TOP_LEVELS + 10, featureSubsetStrategy="0.6",
                                maxMemoryInMB=1024, cacheNodeIds=True, seed=1).fit(tr)
    log(f"rf fitted in {time.time() - t:.0f}s")
    scores["rf"] = model_scores(rf.transform(label_ix.transform(prep.transform(rte)))).localCheckpoint()

# ---------- evaluation ----------
rows = []
auc = BinaryClassificationEvaluator(rawPredictionCol="score", labelCol="is_fake", metricName="areaUnderROC")
for name, s in scores.items():
    s = s.withColumn("is_fake", (F.col("kind") != "clean").cast("double")).cache()
    q99, q97 = s.approxQuantile("score", [0.99, 0.97], 0.0)
    r = {"method": name}
    for kind in ["easy", "hard"]:
        k = s.where(F.col("kind") == kind)
        a = k.agg(F.avg((F.col("score") >= q99).cast("int")).alias("top1"),
                  F.avg((F.col("score") >= q97).cast("int")).alias("top3")).first()
        r[f"{kind}_caught_top1pct"] = round(a.top1, 3)
        r[f"{kind}_caught_top3pct"] = round(a.top3, 3)
        r[f"{kind}_auc"] = round(auc.evaluate(s.where(F.col("kind").isin("clean", kind))), 3)
    fakes_in_top1 = s.where(F.col("score") >= q99).agg(F.avg("is_fake")).first()[0]
    r["share_of_top1pct_that_are_fakes"] = round(fakes_in_top1, 3)
    rows.append(r)
    log(r)
    s.unpersist()

OUT.parent.mkdir(exist_ok=True)
with OUT.open("w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
log(f"saved {OUT}")
