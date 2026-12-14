"""Random forest route model, on the standalone cluster.

Same data as route_model_timing_test.py: a sample of 2019 foreign-route lines for
training, January 2020 for testing. Difference: categories go in as categories
(indexed, top levels kept) instead of 1,500 one-hot columns. No Python UDFs, so the
workers need no Python.

Run: uv run python code/scoring/route_model_rf_cluster_test.py [sample fraction]
"""
import sys
import time

from pyspark.ml import Pipeline
from pyspark.ml.classification import RandomForestClassifier
from pyspark.ml.feature import StringIndexer, VectorAssembler
from pyspark.ml.functions import vector_to_array
from pyspark.sql import SparkSession, functions as F

FRAC = float(sys.argv[1]) if len(sys.argv) > 1 else 0.1
TOP_LEVELS = 250                     # per categorical column; the rest become "other"
MASTER_IP = "172.31.44.217"

spark = (SparkSession.builder.appName("route-rf-cluster-test").master(f"spark://{MASTER_IP}:7077")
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


def load(year, months):
    r = (spark.read.parquet(S + "routing_inputs")
         .where((F.col("year") == year) & F.col("month").isin(months)).where("route_group = 'foreign'"))
    f = (spark.read.parquet(S + "fact_imports").where((F.col("year") == year) & F.col("month").isin(months))
         .select("line_id", "importer_city_code", "net_weight_kg"))
    return (r.join(f, "line_id", "left")
            .select("line_id", "origin", "hs2", "hs4", "entry_type", "customs_office", "shipped_from",
                    F.coalesce("importer_city_code", F.lit("none")).alias("city"),
                    F.log1p("cif_usd").alias("log_cif"),
                    F.log1p(F.greatest("net_weight_kg", F.lit(0.0))).alias("log_kg")))


t0 = time.time()
train = load(2019, list(range(1, 13))).sample(fraction=FRAC, seed=1)
test = load(2020, [1])

# Keep the most common levels of each category (from training data only)
cats = ["origin", "hs2", "hs4", "entry_type", "customs_office", "city"]
for c in cats:
    keep = [r[0] for r in train.groupBy(c).count().orderBy(F.desc("count")).limit(TOP_LEVELS).collect()]
    capped = F.when(F.col(c).isin(keep), F.col(c)).otherwise("other")
    train, test = train.withColumn(c, capped), test.withColumn(c, capped)

top = [r[0] for r in train.groupBy("shipped_from").count().orderBy(F.desc("count")).limit(40).collect()]
lab = F.when(F.col("shipped_from").isin(top), F.col("shipped_from")).otherwise("OTHER")
train, test = train.withColumn("y_cat", lab).cache(), test.withColumn("y_cat", lab).cache()
print(f"train rows {train.count():,} | test rows {test.count():,} | prep {time.time() - t0:.0f}s", flush=True)

stages = [StringIndexer(inputCol=c, outputCol=c + "_i", handleInvalid="keep") for c in cats]
stages += [StringIndexer(inputCol="y_cat", outputCol="label", handleInvalid="keep"),
           VectorAssembler(inputCols=[c + "_i" for c in cats] + ["log_cif", "log_kg"], outputCol="features")]
prep = Pipeline(stages=stages).fit(train)
tr = prep.transform(train).select("label", "features").cache()
te = prep.transform(test).select("label", "features", "origin", "shipped_from").cache()
tr.count(), te.count()

t = time.time()
rf = RandomForestClassifier(numTrees=30, maxDepth=12, maxBins=TOP_LEVELS + 10, featureSubsetStrategy="0.6",
                            maxMemoryInMB=1024, cacheNodeIds=True, seed=1).fit(tr)
fit_s = time.time() - t

p = rf.transform(te).withColumn("p_true", F.element_at(vector_to_array("probability"), F.col("label").cast("int") + 1))
a = p.agg(F.avg(F.expr("int(prediction = label)")).alias("acc"),
          F.avg(-F.log(F.greatest("p_true", F.lit(1e-9)))).alias("logloss"),
          F.avg(F.expr("int(p_true < 0.01)")).alias("p_under_1pct"),
          F.avg(F.expr("int(shipped_from = origin)")).alias("baseline")).first()
print(f"baseline 'shipped from = origin' accuracy: {a.baseline:.3f}", flush=True)
print(f"random forest (categorical): fit {fit_s:.0f}s | accuracy {a.acc:.3f} | log-loss {a.logloss:.3f} "
      f"| lines with p<1%: {a.p_under_1pct:.3%}", flush=True)
names = ["origin", "hs2", "hs4", "entry_type", "customs_office", "city", "log_cif", "log_kg"]
print("feature importance:", {n: round(float(v), 3) for n, v in zip(names, rf.featureImportances.toArray())}, flush=True)
print(f"total {time.time() - t0:.0f}s", flush=True)
