"""Planted test: can a model of "what each origin's shipments look like" beat counting for check 3?

Check 3 of the trade agreement score asks whether the declared origin is plausible for the line. Today it
counts how often the origin sent this HS6 in the past 36 months (rarity). That can't see a relabel to a big
producer: Chinese goods declared as made in the USA look fine, because the USA sends almost everything.

A relabel changes the paperwork, not the shipment. The goods still arrive where, how and at the price that
Chinese goods do. So: a multinomial logistic regression (Spark MLlib) predicts the origin from the shipment's
physical side only (product, customs office, transport mode, vessel flag, value and weight, chapter x office)
and never from paperwork a fraudster would change (shipped-from, purchase country, claimed agreement).
Model surprise = -ln P(declared origin | shipment).

Train: a sample of 2019 foreign-origin lines (claimed or not). Test: January-February 2020 foreign-origin claims
plus planted fakes built from Chinese lines that paid 5%+ duty (a claim would save at least that):
  relabeled origin  origin, shipped-from and purchase = a member country (the paperwork is clean)
  lazy relabel      origin = a member country, still shipped and sold from China
Member country and agreement are drawn in proportion to real claims (mostly USA and EU).
The fakes keep the Chinese line's port, transport, vessel, value and weight: that is the typology (paper changed,
goods unchanged). It is not realistic for transshipment through the member, where the port would change too.

Compared: counting rarity (the current check 3), logistic regression surprise, and random forest surprise
(categorical features capped at 250 levels, 30 trees, depth 12; the routing RF test's settings).
Caught = above the real claims' 99th / 97th / 95th percentile.

Run: uv run python -u code/scoring/agreement_origin_model_test.py [sample fraction, default 0.1]
"""
import sys
import time
from pathlib import Path

import numpy as np
from pyspark.ml import Pipeline
from pyspark.ml.classification import LogisticRegression, RandomForestClassifier
from pyspark.ml.feature import OneHotEncoder, StringIndexer, VectorAssembler
from pyspark.ml.functions import vector_to_array
from pyspark.sql import SparkSession, Window, functions as F

FRAC = float(sys.argv[1]) if len(sys.argv) > 1 else 0.1
MASTER_IP = "172.31.44.217"
TOP_CLASSES = 40          # origins predicted by name; the rest share OTHER (split by training share)
N_COUNTRIES = 250
N_FAKE = 1500
C3_ZERO_AT = 50
TOP_LEVELS = 250          # random forest: categories capped at their 250 most common values (the rest = 'other'), as in the routing RF test
ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs" / "agreement_origin_model_test_results.csv"
OUT_BY = ROOT / "outputs" / "agreement_origin_model_test_by_member.csv"

spark = (SparkSession.builder.appName("agreement-origin-model-test").master(f"spark://{MASTER_IP}:7077")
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
MI = F.col("year") * 12 + F.col("month") - 1
CATS = ["hs4", "customs_office", "transport_mode", "flag", "hs2_office"]


def physical(df):
    """Shipment features a relabel doesn't change."""
    return (df.withColumn("flag", F.coalesce("vessel_flag_iso3", F.lit("none")))
            .withColumn("hs2_office", F.concat_ws("_", "hs2", "customs_office"))
            .withColumn("log_cif", F.log1p("cif_usd"))
            .withColumn("log_kg", F.log1p(F.greatest("net_weight_kg", F.lit(0.0)))))


FACT_COLS = ["line_id", "year", "month", "hs2", "hs4", "hs6", "customs_office", "transport_mode", "vessel_flag_iso3",
             "cif_usd", "net_weight_kg", "tariff_rate_pct", "trade_agreement", F.col("origin_country_iso3").alias("fact_origin")]
fact = lambda year, months: (spark.read.parquet(S + "fact_imports")
                             .where((F.col("year") == year) & F.col("month").isin(months)).select(*FACT_COLS))

# ---- train ----
train = (physical(fact(2019, list(range(1, 13))).where(F.col("fact_origin").isNotNull() & ~F.col("fact_origin").isin("COL", "FZ"))
                  .withColumnRenamed("fact_origin", "origin"))
         .sample(fraction=FRAC, seed=1).localCheckpoint())
n_train = train.count()
top = [r[0] for r in train.groupBy("origin").count().orderBy(F.desc("count")).limit(TOP_CLASSES).collect()]
lab = F.when(F.col("origin").isin(top), F.col("origin")).otherwise("OTHER")
other = train.where(~F.col("origin").isin(top))
n_other = other.count()
w_other = other.groupBy("origin").agg(((F.count("*") + 1) / (n_other + N_COUNTRIES)).alias("w_other")).cache()
stages = [StringIndexer(inputCol=c, outputCol=c + "_i", handleInvalid="keep") for c in CATS]
stages += [OneHotEncoder(inputCols=[c + "_i" for c in CATS], outputCols=[c + "_v" for c in CATS], handleInvalid="keep"),
           StringIndexer(inputCol="y_cat", outputCol="label", handleInvalid="keep"),
           VectorAssembler(inputCols=[c + "_v" for c in CATS] + ["log_cif", "log_kg"], outputCol="features")]
tr0 = train.withColumn("y_cat", lab)
MODELS = {}
# logistic regression: one-hot categories
prep = Pipeline(stages=stages).fit(tr0)
t_fit = time.time()
lr = LogisticRegression(maxIter=50, regParam=0.001, family="multinomial").fit(prep.transform(tr0).select("label", "features"))
MODELS["logit"] = {"prep": prep, "model": lr, "fit_s": time.time() - t_fit, "inputs": len(lr.coefficientMatrix.toArray()[0]), "cap": lambda d: d}
log(f"logit: trained on {n_train:,} lines of 2019 ({FRAC:.0%}), {MODELS['logit']['inputs']} inputs, fit {MODELS['logit']['fit_s']:.0f}s")

# random forest: indexed (categorical) features, each capped at its TOP_LEVELS most common values
keep_levels = {c: [r[0] for r in train.groupBy(c).count().orderBy(F.desc("count")).limit(TOP_LEVELS).collect()] for c in CATS}
def cap(d):
    for c in CATS:
        d = d.withColumn(c + "_rf", F.when(F.col(c).isin(keep_levels[c]), F.col(c)).otherwise("other"))
    return d
rf_stages = [StringIndexer(inputCol=c + "_rf", outputCol=c + "_ri", handleInvalid="keep") for c in CATS]
rf_stages += [StringIndexer(inputCol="y_cat", outputCol="label", handleInvalid="keep"),
              VectorAssembler(inputCols=[c + "_ri" for c in CATS] + ["log_cif", "log_kg"], outputCol="features")]
tr_rf = cap(tr0)
prep_rf = Pipeline(stages=rf_stages).fit(tr_rf)
t_fit = time.time()
rf = RandomForestClassifier(numTrees=30, maxDepth=12, maxBins=TOP_LEVELS + 10, featureSubsetStrategy="0.6",
                            subsamplingRate=0.8, seed=1).fit(prep_rf.transform(tr_rf).select("label", "features"))
MODELS["rf"] = {"prep": prep_rf, "model": rf, "fit_s": time.time() - t_fit, "inputs": len(CATS) + 2, "cap": cap}
log(f"random forest: 30 trees, depth 12, fit {MODELS['rf']['fit_s']:.0f}s")


def model_surprise(df, name):
    m = MODELS[name]
    p_cls = F.element_at(vector_to_array("probability"), F.col("label").cast("int") + 1)
    w = F.when(F.col("y_cat") == "OTHER", F.coalesce("w_other", F.lit(1.0 / (n_other + N_COUNTRIES)))).otherwise(1.0)
    keep = df.columns
    out = (m["model"].transform(m["prep"].transform(m["cap"](df.withColumn("y_cat", lab)))).join(w_other, "origin", "left")
           .withColumn(f"{name}_surprise", -F.log(F.greatest(p_cls * w, F.lit(1e-9))))
           .withColumn(f"{name}_hit", (F.col("prediction") == F.col("label")).cast("double")))
    return out.select(*keep, f"{name}_surprise", f"{name}_hit")


# ---- test set: real claims + fakes ----
MONTHS = [1, 2]
claims = (spark.read.parquet(S + "agreement_inputs").where((F.col("year") == 2020) & F.col("month").isin(MONTHS))
          .where("origin_group = 'foreign'").select("line_id", "agreement", "origin", "shipped_from", "purchase"))
real = physical(claims.join(fact(2020, MONTHS).drop("fact_origin"), "line_id")).withColumn("kind", F.lit("real")).cache()
n_real = real.count()

tg = (claims.groupBy("agreement", "origin").count()
      .withColumn("hi", F.sum("count").over(Window.orderBy("agreement", "origin").rowsBetween(Window.unboundedPreceding, 0)) / n_real)
      .select("agreement", F.col("origin").alias("member"), (F.col("hi") - F.col("count") / n_real).alias("lo"), "hi"))
pool = (physical(fact(2020, MONTHS).where(F.col("trade_agreement").isNull() & (F.col("fact_origin") == "CHN") & (F.col("tariff_rate_pct") >= 5)))
        .withColumn("k", F.rand(1)).orderBy("k").limit(2 * N_FAKE)
        .withColumn("rn", F.row_number().over(Window.orderBy("k"))).withColumn("u", F.rand(11) * 0.999999).localCheckpoint())
pool = pool.join(F.broadcast(tg), (F.col("u") >= F.col("lo")) & (F.col("u") < F.col("hi")))
cols = real.columns
relabel = (pool.where("rn <= %d" % N_FAKE).withColumn("origin", F.col("member")).withColumn("shipped_from", F.col("member"))
           .withColumn("purchase", F.col("member")).withColumn("kind", F.lit("relabeled origin")))
lazy = (pool.where("rn > %d" % N_FAKE).withColumn("origin", F.col("member")).withColumn("shipped_from", F.lit("CHN"))
        .withColumn("purchase", F.lit("CHN")).withColumn("kind", F.lit("lazy relabel")))
test = real.unionByName(relabel.withColumn("line_id", -F.col("line_id")).select(*cols)) \
           .unionByName(lazy.withColumn("line_id", -F.col("line_id")).select(*cols))

# counting rarity, as in the scoring notebook (36 months before the month; HS4 caps it at 0.7 + 0.3 x HS4 rarity)
hist = spark.read.parquet(S + "scores/agreement/history/origin_hs6").where(F.col("year").between(2016, 2020))
ts = [2020 * 12 + m - 1 for m in MONTHS]
h = hist.withColumn("h", MI).where((F.col("h") >= min(ts) - 36) & (F.col("h") <= max(ts) - 1))
win = h.withColumn("t", F.explode(F.sequence(F.col("h") + 1, F.col("h") + 36))).where(F.col("t").isin(ts))
n6 = win.groupBy("t", "origin", "hs6").agg(F.sum("lines").alias("n6"))
n4 = win.withColumn("hs4", F.substring("hs6", 1, 4)).groupBy("t", "origin", "hs4").agg(F.sum("lines").alias("n4"))
rar = lambda c: F.greatest(F.lit(0.0), 1 - F.log1p(F.coalesce(c, F.lit(0))) / float(np.log1p(C3_ZERO_AT)))
test = (test.withColumn("t", MI).join(n6, ["t", "origin", "hs6"], "left").join(n4, ["t", "origin", "hs4"], "left")
        .withColumn("count_rarity", F.least(rar(F.col("n6")), 0.7 + 0.3 * rar(F.col("n4")))))
t_sc = time.time()
scored = model_surprise(model_surprise(test, "logit"), "rf").select(
    "line_id", "kind", "origin", "shipped_from", "hs6", "customs_office", "transport_mode", "flag", "cif_usd", "net_weight_kg",
    "n6", "count_rarity", "logit_surprise", "logit_hit", "rf_surprise", "rf_hit").cache()
scored.count()
log(f"scored {n_real:,} real claims + fakes in {time.time() - t_sc:.0f}s")

# ---- compare (small: collected to the master) ----
pdf = scored.toPandas()
r = pdf[pdf.kind == "real"]
METHODS = ["count_rarity", "logit_surprise", "rf_surprise"]
print("accuracy on real claims (declared origin = top prediction):", {m: round(r[f"{m}_hit"].mean(), 3) for m in ["logit", "rf"]})
for c in METHODS:     # percentile of each line among real claims
    ref = np.sort(r[c].values)
    pdf[c + "_pct"] = np.searchsorted(ref, pdf[c].values, side="right") / len(ref)


def auc(pos, neg):
    allv = np.concatenate([pos, neg]); ranks = allv.argsort().argsort() + 1
    return (ranks[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg))


EU = ["AUT", "BEL", "BGR", "HRV", "CYP", "CZE", "DNK", "EST", "FIN", "FRA", "DEU", "GRC", "HUN", "IRL", "ITA", "LVA", "LTU",
      "LUX", "MLT", "NLD", "POL", "PRT", "ROU", "SVK", "SVN", "ESP", "SWE"]
rows = []
for kind in ["relabeled origin", "lazy relabel"]:
    f = pdf[pdf.kind == kind]
    groups = {"all": f, "posing as USA": f[f.origin == "USA"], "posing as EU": f[f.origin.isin(EU)],
              "posing as others": f[~f.origin.isin(EU + ["USA"])]}
    for g, sub in groups.items():
        for m in METHODS:
            pc = sub[m + "_pct"]
            real_pc = pdf.loc[pdf.kind == "real", m + "_pct"]
            cuts = {q: q for q in [0.99, 0.97, 0.95]}
            rows.append({"fake": kind, "group": g, "fakes": len(sub), "method": m,
                         "real_above_1pct_cut": (real_pc > cuts[0.99]).mean(),   # ties can push this above 1%
                         "top_1pct": (pc > cuts[0.99]).mean(), "top_3pct": (pc > cuts[0.97]).mean(), "top_5pct": (pc > cuts[0.95]).mean(),
                         "auc": auc(sub[m + "_pct"].values, pdf.loc[pdf.kind == "real", m + "_pct"].values) if len(sub) else np.nan})
import pandas as pd  # noqa: E402
res = pd.DataFrame(rows)
res.round(3).to_csv(OUT, index=False)
pd.set_option("display.width", 220)
print(res[res.group == "all"].round(3).to_string(index=False))
print(res[(res.fake == "relabeled origin") & (res.group != "all")].round(3).to_string(index=False))
for m in ["logit", "rf"]:
    print(f"\nTop 10 real claims by {m} surprise (what would it flag?):")
    print(r.sort_values(f"{m}_surprise", ascending=False).head(10)[
        ["origin", "shipped_from", "hs6", "customs_office", "transport_mode", "flag", "cif_usd", "n6", "logit_surprise", "rf_surprise"]].round(2).to_string(index=False))
    print(f"share of real claims with {m} surprise above 4 / 7 / 10 points:", [round((r[f"{m}_surprise"] > x).mean(), 4) for x in (4, 7, 10)])
print("fit seconds:", {k: round(v["fit_s"]) for k, v in MODELS.items()})
log(f"done; train {n_train:,} lines; results {OUT}")
