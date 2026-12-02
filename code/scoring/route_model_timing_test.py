import sys, time
from pyspark.sql import SparkSession, functions as F
from pyspark.ml import Pipeline
from pyspark.ml.feature import StringIndexer, OneHotEncoder, VectorAssembler
from pyspark.ml.classification import LogisticRegression, RandomForestClassifier

FRAC = float(sys.argv[1]) if len(sys.argv) > 1 else 0.1
spark = (SparkSession.builder.appName("route-model-test").master("local[2]")
         .config("spark.driver.memory", "4g")
         .config("spark.jars.packages", "org.apache.hadoop:hadoop-aws:3.4.2")
         .config("spark.hadoop.fs.s3a.aws.credentials.provider",
                 "org.apache.hadoop.fs.s3a.auth.IAMInstanceCredentialsProvider")
         .config("spark.hadoop.fs.s3a.endpoint.region", "us-east-1")
         .config("spark.sql.shuffle.partitions", "8")
         .config("spark.ui.showConsoleProgress", "false").getOrCreate())
spark.sparkContext.setLogLevel("ERROR")
S = "s3a://colombia-import-fraud-data/"

def load(year, months):
    r = (spark.read.parquet(S + "routing_inputs").where((F.col("year") == year) & F.col("month").isin(months))
         .where("route_group = 'foreign'"))
    f = (spark.read.parquet(S + "fact_imports").where((F.col("year") == year) & F.col("month").isin(months))
         .select("line_id", "importer_city_code", "net_weight_kg"))
    return (r.join(f, "line_id", "left")
            .select("line_id", "origin", "hs4", "entry_type", "customs_office", "shipped_from",
                    F.coalesce("importer_city_code", F.lit("none")).alias("city"),
                    F.log1p("cif_usd").alias("log_cif"), F.log1p(F.greatest("net_weight_kg", F.lit(0.0))).alias("log_kg")))

t = time.time()
train = load(2019, list(range(1, 13))).sample(fraction=FRAC, seed=1).cache()
test = load(2020, [1]).cache()
print(f"train rows {train.count():,} | test rows {test.count():,} | load {time.time()-t:.0f}s", flush=True)

top = [r[0] for r in train.groupBy("shipped_from").count().orderBy(F.desc("count")).limit(40).collect()]
lab = lambda d: d.withColumn("y_cat", F.when(F.col("shipped_from").isin(top), F.col("shipped_from")).otherwise("OTHER"))
train, test = lab(train), lab(test)

cats = ["origin", "hs4", "entry_type", "customs_office", "city"]
stages = [StringIndexer(inputCol=c, outputCol=c + "_i", handleInvalid="keep") for c in cats]
stages += [OneHotEncoder(inputCols=[c + "_i" for c in cats], outputCols=[c + "_v" for c in cats], handleInvalid="keep"),
           StringIndexer(inputCol="y_cat", outputCol="label", handleInvalid="keep"),
           VectorAssembler(inputCols=[c + "_v" for c in cats] + ["log_cif", "log_kg"], outputCol="features")]
prep = Pipeline(stages=stages).fit(train)
tr, te = prep.transform(train).select("label", "features").cache(), prep.transform(test).select("label", "features", "y_cat", "origin", "shipped_from").cache()
print("feature size", tr.first()["features"].size, "| classes", len(top) + 1, flush=True)

def evaluate(name, model, secs):
    p = model.transform(te)
    probs = F.udf(lambda v, l: float(v[int(l)]) if int(l) < len(v) else 0.0, "double")
    p = p.withColumn("p_true", probs("probability", "label"))
    a = p.agg(F.avg(F.expr("int(prediction = label)")).alias("acc"),
              F.avg(-F.log(F.greatest("p_true", F.lit(1e-9)))).alias("logloss"),
              F.avg(F.expr("int(p_true < 0.01)")).alias("share_p_under_1pct")).first()
    print(f"{name}: fit {secs:.0f}s | accuracy {a.acc:.3f} | log-loss {a.logloss:.3f} | lines with p<1%: {a.share_p_under_1pct:.3%}", flush=True)

base = te.agg(F.avg(F.expr("int(shipped_from = origin)"))).first()[0]
print(f"baseline 'shipped from = origin' accuracy: {base:.3f}", flush=True)

t = time.time(); lr = LogisticRegression(maxIter=50, regParam=0.001, family="multinomial").fit(tr)
evaluate("logistic", lr, time.time() - t)
t = time.time(); rf = RandomForestClassifier(numTrees=30, maxDepth=12, seed=1).fit(tr)
evaluate("random forest", rf, time.time() - t)
